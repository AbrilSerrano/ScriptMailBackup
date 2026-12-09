import re
from pathlib import Path
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime, parseaddr, getaddresses


# ==============================================================================
# CONFIGURACIÓN
# ==============================================================================
CARPETA_THUNDERBIRD = "/home/cilssp04/snap/thunderbird/common/.thunderbird/2dxy60a3.default/Mail"
CARPETA_DESTINO = "/media/ssp/mail_respaldo/thunderbird_exportado"
EMAIL_USUARIO = "aserran1@rosario.gov.ar"
# ==============================================================================


EXTENSIONES_IGNORAR = {
    ".msf", ".dat", ".json", ".ini", ".sqlite", ".sqlite-wal",
    ".sqlite-shm", ".txt", ".rdf", ".html", ".xml", ".js",
    ".css", ".db", ".bak", ".tmp", ".lock", ".eml"
}


def limpiar_nombre_carpeta(texto):
    if not texto:
        return "carpeta"
    if texto.lower().endswith(".sbd"):
        texto = texto[:-4]
    texto = re.sub(r'[\\/:*?"<>|]', "_", texto)
    texto = re.sub(r"\s+", "_", texto.strip())
    return texto[:80]


def limpiar_texto(texto):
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


def fecha_mail(msg):
    try:
        d = parsedate_to_datetime(msg["Date"])
        return d.strftime("%Y-%m-%d")
    except Exception:
        return "Sin fecha"


def obtener_interlocutor(msg, email_usuario="", es_carpeta_enviados=False):
    _, mail_from = parseaddr(str(msg.get("From", "")))
    es_enviado = es_carpeta_enviados or (
        email_usuario and mail_from.lower() == email_usuario.lower()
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


def guardar_eml_crudo(raw_bytes: bytes, carpeta_salida: Path, email_usuario: str, es_enviados: bool) -> bool:
    """Parsea cabeceras para armar el nombre y guarda los bytes crudos intactos."""
    # Si empieza con la línea separadora de Mbox ("From - ..."), la quitamos para que sea un .eml estándar válido
    if raw_bytes.startswith(b"From "):
        salto = raw_bytes.find(b"\n")
        if salto != -1:
            raw_bytes = raw_bytes[salto + 1:]

    if len(raw_bytes.strip()) < 20:
        return False

    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    fecha_txt = fecha_mail(msg)

    asunto = limpiar_texto(msg.get("Subject", ""))
    if not asunto:
        asunto = "Sin asunto"
    asunto = asunto[:80]

    interlocutor = obtener_interlocutor(msg, email_usuario, es_enviados)

    nombre_archivo = f"{fecha_txt} - {interlocutor} - {asunto}.eml"
    archivo_destino = carpeta_salida / nombre_archivo

    contador = 2
    while archivo_destino.exists():
        archivo_destino = carpeta_salida / f"{fecha_txt} - {interlocutor} - {asunto} ({contador}).eml"
        contador += 1

    with open(archivo_destino, "wb") as f:
        f.write(raw_bytes)

    return True


def extraer_mensajes_de_archivo(ruta_archivo: Path):
    """Devuelve una lista de bloques bytes crudos, soportando tanto Mbox multi-mensaje como Maildir individual."""
    with open(ruta_archivo, "rb") as f:
        contenido = f.read()

    if not contenido:
        return []

    # Caso 1: Archivo Mbox estándar (puede tener 1 o miles de mails separados por "\nFrom ")
    if contenido.startswith(b"From "):
        bloques = re.split(rb'\r?\n(?=From )', contenido)
        return bloques

    # Caso 2: Archivo individual Maildir (empieza directo con cabeceras RFC822)
    cabeceras_inicio = (
        b"Return-Path:", b"Received:", b"X-Account-Key:",
        b"X-Mozilla-Status:", b"Date:", b"From:", b"Message-ID:"
    )
    if contenido.startswith(cabeceras_inicio):
        return [contenido]

    return []


def main():
    origen = Path(CARPETA_THUNDERBIRD)
    destino_raiz = Path(CARPETA_DESTINO)

    if not origen.exists() or not origen.is_dir():
        print(f"Error: La carpeta origen no existe -> {origen}")
        return

    destino_raiz.mkdir(parents=True, exist_ok=True)

    total_exportados = 0
    total_errores = 0
    carpetas_procesadas = set()

    print(f"Escaneando Thunderbird en: {origen}")
    print(f"Destino de exportación   : {destino_raiz}\n")

    for item in sorted(origen.rglob("*")):
        if not item.is_file():
            continue
        if item.name.startswith(".") or item.suffix.lower() in EXTENSIONES_IGNORAR:
            continue
        if item.stat().st_size == 0:
            continue

        mensajes_crudos = extraer_mensajes_de_archivo(item)
        if not mensajes_crudos:
            continue

        ruta_relativa = item.relative_to(origen)
        partes = list(ruta_relativa.parts)

        if len(partes) >= 2 and partes[-2].lower() in ("cur", "tmp", "new"):
            partes_carpeta = partes[:-2]
        else:
            partes_carpeta = partes

        partes_limpias = [limpiar_nombre_carpeta(p) for p in partes_carpeta]
        carpeta_salida = destino_raiz.joinpath(*partes_limpias) if partes_limpias else destino_raiz
        carpeta_salida.mkdir(parents=True, exist_ok=True)

        ruta_legible = "/".join(partes_limpias) or "Raiz"
        es_enviados = any(x in ruta_legible.lower() for x in ["sent", "enviado"])

        exp_archivo = 0
        for raw_bytes in mensajes_crudos:
            try:
                if guardar_eml_crudo(raw_bytes, carpeta_salida, EMAIL_USUARIO, es_enviados):
                    exp_archivo += 1
                    total_exportados += 1
            except Exception as e:
                total_errores += 1
                print(f"  [!] Error en {ruta_legible}: {e}")

        if exp_archivo > 0:
            carpetas_procesadas.add(ruta_legible)
            if len(mensajes_crudos) > 1:
                print(f"✓ {ruta_legible}: {exp_archivo} correos exportados")

    print("\n==========================================")
    print("Exportación de Thunderbird finalizada")
    print(f"Carpetas con mails  : {len(carpetas_procesadas)}")
    print(f"Correos exportados  : {total_exportados}")
    print(f"Errores             : {total_errores}")
    print("==========================================")


if __name__ == "__main__":
    main()
