import hashlib
import json
import logging
import os
import re
import sys
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from pathlib import Path


ARCHIVO_CONFIG = "config.json"
ARCHIVO_LOG = "exportar_thunderbird.log"

EXTENSIONES_IGNORAR = {
    ".msf", ".dat", ".json", ".ini", ".sqlite", ".sqlite-wal",
    ".sqlite-shm", ".txt", ".rdf", ".html", ".xml", ".js",
    ".css", ".db", ".bak", ".tmp", ".lock", ".eml", ".xpi", ".mozlz4", ".lz4"
}

CARPETAS_BASURA = {
    "trash", "papelera", "deleted", "deleted items",
    "spam", "junk", "correo no deseado", "unsent messages", "bandeja de salida"
}

CARPETAS_INTERNAS_PERFIL = {
    "extensions", "storage", "datareporting", "security_state",
    "crashes", "saved-telemetry-pings", "minidumps", "settings"
}


logging.basicConfig(
    filename=ARCHIVO_LOG,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


def imprimir(txt: str):
    print(txt)
    logging.info(txt)


def cargar_config() -> dict:
    ruta_cfg = Path(ARCHIVO_CONFIG)
    if not ruta_cfg.exists():
        raise FileNotFoundError(f"No se encontró el archivo {ARCHIVO_CONFIG} en el directorio actual.")
    with open(ruta_cfg, "r", encoding="utf-8") as f:
        return json.load(f)


def limpiar_nombre_carpeta(texto: str) -> str:
    if not texto:
        return "carpeta"
    if texto.lower().endswith(".sbd"):
        texto = texto[:-4]
    texto = re.sub(r'[\\/:*?"<>|]', "_", texto)
    texto = re.sub(r"\s+", "_", texto.strip())
    return texto[:80]


def limpiar_texto(texto: str) -> str:
    if not texto:
        return ""
    texto = str(texto)
    while True:
        nuevo = re.sub(r'^(RE|RV|FW|FWD)\s*:\s*', '', texto, flags=re.IGNORECASE)
        if nuevo == texto:
            break
        texto = nuevo
    texto = texto.strip()
    texto = re.sub(r'[\\/*?:"<>|]', "_", texto)
    texto = re.sub(r'\s+', " ", texto)
    return texto.strip()


def fecha_mail(msg) -> str:
    try:
        d = parsedate_to_datetime(msg["Date"])
        return d.strftime("%Y-%m-%d")
    except Exception:
        return "Sin fecha"


def obtener_interlocutor(msg, emails_usuario: set, es_carpeta_enviados: bool = False) -> str:
    _, mail_from = parseaddr(str(msg.get("From", "")))
    es_enviado = es_carpeta_enviados or (
        bool(emails_usuario) and mail_from.lower() in emails_usuario
    )

    if es_enviado:
        destinatarios = getaddresses([str(msg.get("To", ""))])
        if destinatarios:
            nombre_dest, mail_dest = destinatarios[0]
            interlocutor = limpiar_texto(nombre_dest)
            if not interlocutor:
                interlocutor = mail_dest.split("@")[0] if mail_dest else "Desconocido"
            extra = f" (+{len(destinatarios) - 1})" if len(destinatarios) > 1 else ""
            return f"Para {interlocutor[:33]}{extra}"
        return "Para Desconocido"

    nombre_rem, _ = parseaddr(str(msg.get("From", "")))
    remitente = limpiar_texto(nombre_rem)
    if not remitente:
        remitente = mail_from.split("@")[0] if mail_from else "Desconocido"
    return remitente[:40]


def detectar_emails_en_perfil(origen: Path) -> set[str]:
    emails = set()
    for candidato in [origen, origen.parent, origen.parent.parent]:
        prefs = candidato / "prefs.js"
        if prefs.exists():
            try:
                contenido = prefs.read_text(encoding="utf-8", errors="ignore")
                encontrados = re.findall(r'user_pref\("mail\.identity\.id\d+\.useremail",\s*"([^"]+)"\)', contenido)
                for mail in encontrados:
                    if "@" in mail:
                        emails.add(mail.strip().lower())
                if emails:
                    break
            except Exception:
                pass
    return emails


def cargar_indice_exportados(carpeta: Path) -> set[str]:
    indice = carpeta / ".tb_exportados.json"
    if indice.exists():
        try:
            return set(json.loads(indice.read_text(encoding="utf-8")))
        except Exception:
            return set()
    return set()


def guardar_indice_exportados(carpeta: Path, hashes: set[str]):
    indice = carpeta / ".tb_exportados.json"
    indice.write_text(
        json.dumps(sorted(list(hashes)), ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def extraer_mensajes_de_archivo(ruta_archivo: Path) -> list[bytes]:
    with open(ruta_archivo, "rb") as f:
        contenido = f.read()

    if not contenido:
        return []

    if contenido.startswith(b"From "):
        return re.split(rb'\r?\n(?=From )', contenido)

    cabeceras_inicio = (
        b"Return-Path:", b"Received:", b"X-Account-Key:",
        b"X-Mozilla-Status:", b"Date:", b"From:", b"Message-ID:"
    )
    if contenido.startswith(cabeceras_inicio):
        return [contenido]

    return []


def guardar_eml_crudo(
    raw_bytes: bytes,
    carpeta_salida: Path,
    emails_usuario: set,
    es_enviados: bool,
    hashes_conocidos: set
) -> str:
    """Devuelve 'exportado', 'omitido' o 'vacio'."""
    if raw_bytes.startswith(b"From "):
        salto = raw_bytes.find(b"\n")
        if salto != -1:
            raw_bytes = raw_bytes[salto + 1:]

    if len(raw_bytes.strip()) < 20:
        return "vacio"

    # Hash único del contenido para no duplicar si se corre más de una vez
    huella = hashlib.sha256(raw_bytes).hexdigest()[:24]
    if huella in hashes_conocidos:
        return "omitido"

    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    fecha_txt = fecha_mail(msg)

    asunto = limpiar_texto(msg.get("Subject", ""))
    if not asunto:
        asunto = "Sin asunto"
    asunto = asunto[:80]

    interlocutor = obtener_interlocutor(msg, emails_usuario, es_enviados)

    nombre_archivo = f"{fecha_txt} - {interlocutor} - {asunto}.eml"
    archivo_destino = carpeta_salida / nombre_archivo

    # Si ya existe un archivo con el mismo nombre exacto y mismo tamaño (ej. ya bajado por mailBackupV3)
    if archivo_destino.exists() and archivo_destino.stat().st_size == len(raw_bytes):
        hashes_conocidos.add(huella)
        return "omitido"

    contador = 2
    while archivo_destino.exists():
        archivo_destino = carpeta_salida / f"{fecha_txt} - {interlocutor} - {asunto} ({contador}).eml"
        contador += 1

    with open(archivo_destino, "wb") as f:
        f.write(raw_bytes)

    hashes_conocidos.add(huella)
    return "exportado"


def main():
    try:
        cfg = cargar_config()
    except Exception as e:
        imprimir(f"Error leyendo {ARCHIVO_CONFIG}: {e}")
        sys.exit(1)

    origen = Path(cfg["thunderbird_dir"])
    destino_raiz = Path(cfg["destino_dir"])
    incluir_basura = cfg.get("incluir_basura", False)
    aplanar_raiz = cfg.get("aplanar_raiz_cuenta", True)

    if not origen.exists() or not origen.is_dir():
        imprimir(f"Error: La carpeta thunderbird_dir no existe -> {origen}")
        sys.exit(1)

    # Verificar si Thunderbird está abierto (archivo .parentlock)
    for candidato in [origen, origen.parent, origen.parent.parent]:
        if (candidato / ".parentlock").exists():
            imprimir("ADVERTENCIA: Se detectó .parentlock (Thunderbird podría estar abierto). Se recomienda cerrarlo antes.")
            break

    emails_usuario = set()
    email_cfg = cfg.get("email_usuario", "").strip()
    if email_cfg:
        emails_usuario = {e.strip().lower() for e in email_cfg.split(",") if "@" in e}
    else:
        emails_usuario = detectar_emails_en_perfil(origen)

    destino_raiz.mkdir(parents=True, exist_ok=True)

    imprimir("==================================================")
    imprimir(f"Origen Thunderbird : {origen}")
    imprimir(f"Destino Backup     : {destino_raiz}")
    imprimir(f"Email(s) usuario   : {', '.join(emails_usuario) if emails_usuario else 'No especificado'}")
    imprimir("==================================================")

    total_exportados = 0
    total_omitidos = 0
    total_errores = 0
    carpetas_procesadas = set()

    for item in sorted(origen.rglob("*")):
        if not item.is_file():
            continue
        if item.name.startswith(".") or item.suffix.lower() in EXTENSIONES_IGNORAR:
            continue
        if item.stat().st_size == 0:
            continue

        ruta_relativa = item.relative_to(origen)
        partes = list(ruta_relativa.parts)

        if any(p.lower() in CARPETAS_INTERNAS_PERFIL for p in partes):
            continue

        # Quitar 'cur'/'tmp'/'new' si es Maildir
        if len(partes) >= 2 and partes[-2].lower() in ("cur", "tmp", "new"):
            partes_carpeta = partes[:-2]
        else:
            partes_carpeta = partes

        # Si aplanar_raiz está activo, quitar niveles contenedores como 'Mail', 'ImapMail', 'Local Folders' o el host ('pop.rosario.gob.ar')
        if aplanar_raiz and len(partes_carpeta) > 1:
            if partes_carpeta[0].lower() in ("mail", "imapmail"):
                partes_carpeta = partes_carpeta[1:]
            if len(partes_carpeta) > 1 and (
                partes_carpeta[0].lower() == "local folders" or "." in partes_carpeta[0]
            ):
                partes_carpeta = partes_carpeta[1:]

        partes_limpias = [limpiar_nombre_carpeta(p) for p in partes_carpeta]

        if not incluir_basura:
            if any(p.lower().replace("_", " ") in CARPETAS_BASURA for p in partes_limpias):
                continue

        mensajes_crudos = extraer_mensajes_de_archivo(item)
        if not mensajes_crudos:
            continue

        carpeta_salida = destino_raiz.joinpath(*partes_limpias) if partes_limpias else destino_raiz
        carpeta_salida.mkdir(parents=True, exist_ok=True)

        hashes_conocidos = cargar_indice_exportados(carpeta_salida)
        ruta_legible = "/".join(partes_limpias) or "Raiz"
        es_enviados = any(x in ruta_legible.lower() for x in ["sent", "enviado"])

        exp_archivo = 0
        omi_archivo = 0

        for raw_bytes in mensajes_crudos:
            try:
                res = guardar_eml_crudo(raw_bytes, carpeta_salida, emails_usuario, es_enviados, hashes_conocidos)
                if res == "exportado":
                    exp_archivo += 1
                    total_exportados += 1
                elif res == "omitido":
                    omi_archivo += 1
                    total_omitidos += 1
            except Exception as e:
                total_errores += 1
                logging.error(f"Error en {ruta_legible}: {e}")

        guardar_indice_exportados(carpeta_salida, hashes_conocidos)

        if exp_archivo > 0 or omi_archivo > 0:
            carpetas_procesadas.add(ruta_legible)
            imprimir(f"✓ {ruta_legible}: {exp_archivo} exportados | {omi_archivo} ya existentes")

    # Asegurar permisos abiertos en destino si se ejecutó como root (como en el instructivo)
    if os.name != "nt" and os.geteuid() == 0:
        os.system(f'chmod -R 777 "{destino_raiz}"')

    imprimir("--------------------------------------------------")
    imprimir("Exportación finalizada")
    imprimir(f"Carpetas procesadas : {len(carpetas_procesadas)}")
    imprimir(f"Correos exportados  : {total_exportados}")
    imprimir(f"Omitidos (ya exist.): {total_omitidos}")
    imprimir(f"Errores             : {total_errores}")
    imprimir("--------------------------------------------------")


if __name__ == "__main__":
    main()
