import imaplib
import email
from email import policy
from email.utils import parsedate_to_datetime, parseaddr, getaddresses
import json
import logging
import re
import socket
import fcntl
import sys
import hashlib
import shutil
from pathlib import Path


ARCHIVO_CONFIG = "config.json"
ARCHIVO_LOG = "backup.log"
ARCHIVO_LOCK = "/tmp/mail_backup.lock"
TIMEOUT_DEFAULT = 30


logging.basicConfig(
    filename=ARCHIVO_LOG,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


def imprimir(txt):
    print(txt)
    logging.info(txt)


def adquirir_bloqueo():
    archivo_lock = open(ARCHIVO_LOCK, "w")

    try:
        fcntl.flock(archivo_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        archivo_lock.write("mail_backup_activo")
        archivo_lock.flush()
        return archivo_lock
    except BlockingIOError:
        print("Ya hay una ejecución en curso. Se cancela esta instancia.")
        sys.exit(0)


def cargar_config():
    with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as f:
        return json.load(f)


def limpiar_nombre_carpeta(texto):
    if not texto:
        return "carpeta"

    texto = re.sub(r'[\\/:*?"<>|]', "_", texto)
    texto = re.sub(r"\s+", "_", texto.strip())
    return texto[:80]


def limpiar_texto(texto):
    if not texto:
        return ""

    texto = str(texto)

    # Eliminar RE:, RV:, FW:, FWD: repetidos
    while True:
        nuevo = re.sub(
            r'^(RE|RV|FW|FWD)\s*:\s*',
            '',
            texto,
            flags=re.IGNORECASE
        )
        if nuevo == texto:
            break
        texto = nuevo

    texto = texto.strip()
    texto = re.sub(r'[\\/*?:"<>|]', "_", texto)  # Caracteres no válidos
    texto = re.sub(r'\s+', " ", texto)           # Espacios repetidos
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


def cargar_indice(path):
    if path.exists():
        try:
            return set(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return set()
    return set()


def guardar_indice(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(sorted(list(data)), ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    tmp.replace(path)


def cargar_indice_global(base_cuenta):
    path = base_cuenta / ".global_index.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def guardar_indice_global(base_cuenta, data):
    path = base_cuenta / ".global_index.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    tmp.replace(path)


def obtener_huella_mail(msg, raw_bytes):
    msg_id = str(msg.get("Message-ID", "")).strip()
    if msg_id:
        return f"id:{msg_id}"
    return f"sha256:{hashlib.sha256(raw_bytes).hexdigest()}"


def interpretar_carpeta(raw):
    linea = raw.decode("utf-8", errors="ignore").strip()

    m = re.search(r'\)\s+"[^"]+"\s+("?)(.+?)\1$', linea)
    if m:
        return m.group(2).strip()

    partes = linea.rsplit(" ", 1)
    if len(partes) == 2:
        return partes[1].strip().strip('"')

    return None


def listar_carpetas(mail):
    status, data = mail.list()

    if status != "OK":
        return ["INBOX"]

    excluir = [
        "papelera",
        "trash",
        "deleted",
        "deleted items",
        "spam",
        "junk",
        "bin"
    ]

    carpetas = []
    vistas = set()

    for item in data:
        carpeta = interpretar_carpeta(item)

        if not carpeta:
            continue

        if any(x in carpeta.lower() for x in excluir):
            continue

        if carpeta not in vistas:
            vistas.add(carpeta)
            carpetas.append(carpeta)

    return carpetas if carpetas else ["INBOX"]


def ruta_carpeta(base, carpeta):
    if carpeta.startswith("INBOX."):
        carpeta = carpeta.replace("INBOX.", "", 1)

    return base / limpiar_nombre_carpeta(carpeta)


def uid_ya_guardado(path, uid):
    if any(path.glob(f"*UID{uid}.eml")) or any(path.glob(f"*UID{uid}__*.eml")):
        return True
    return False


def obtener_ultimo_uid(conocidos):
    numeros = []

    for uid in conocidos:
        try:
            numeros.append(int(uid))
        except ValueError:
            continue

    return max(numeros) if numeros else 0


def buscar_uids_nuevos(mail, conocidos):
    ultimo_uid = obtener_ultimo_uid(conocidos)

    if ultimo_uid > 0:
        criterio = f"UID {ultimo_uid + 1}:*"
        status, data = mail.uid("search", None, criterio)
    else:
        status, data = mail.uid("search", None, "ALL")

    if status != "OK":
        return []

    if not data or not data[0]:
        return []

    return [uid.decode() for uid in data[0].split()]


def respaldar_carpeta(mail, base, carpeta, email_usuario="", global_idx=None):
    if global_idx is None:
        global_idx = {}

    path = ruta_carpeta(base, carpeta)
    path.mkdir(parents=True, exist_ok=True)

    indice_file = path / ".uids.json"
    conocidos = cargar_indice(indice_file)

    status, _ = mail.select(f'"{carpeta}"', readonly=True)

    if status != "OK":
        imprimir(f"{carpeta} → no accesible")
        return 0, 0

    uids_nuevos = buscar_uids_nuevos(mail, conocidos)

    if not uids_nuevos:
        imprimir(f"{carpeta} → 0 nuevos")
        guardar_indice(indice_file, conocidos)
        return 0, 0

    es_enviados = any(x in carpeta.lower() for x in ["sent", "enviado"])
    nuevos = 0
    movidos = 0

    for uid in uids_nuevos:
        if uid in conocidos:
            continue

        if uid_ya_guardado(path, uid):
            conocidos.add(uid)
            continue

        status, msg_data = mail.uid("fetch", uid, "(RFC822)")

        if status != "OK" or not msg_data or not msg_data[0]:
            continue

        raw = msg_data[0][1]
        msg = email.message_from_bytes(raw, policy=policy.default)
        huella = obtener_huella_mail(msg, raw)

        # Control anti-duplicados: si el mail ya existe en otra carpeta, se mueve en lugar de duplicar
        if huella in global_idx:
            ruta_relativa_anterior = global_idx[huella]
            archivo_anterior = base / ruta_relativa_anterior

            if archivo_anterior.exists():
                # Si ya está en esta misma carpeta, solo anotamos el UID
                if archivo_anterior.parent.resolve() == path.resolve():
                    conocidos.add(uid)
                    continue

                # Mover desde la carpeta anterior hacia la carpeta actual
                destino_movido = path / archivo_anterior.name
                contador = 2
                while destino_movido.exists():
                    destino_movido = path / f"{archivo_anterior.stem} ({contador}){archivo_anterior.suffix}"
                    contador += 1

                shutil.move(str(archivo_anterior), str(destino_movido))
                global_idx[huella] = str(destino_movido.relative_to(base))
                conocidos.add(uid)
                movidos += 1
                continue

        # Si es realmente nuevo en la cuenta, se descarga y registra
        fecha_txt = fecha_mail(msg)

        asunto = limpiar_texto(msg.get("Subject", ""))
        if not asunto:
            asunto = "Sin asunto"
        asunto = asunto[:80]

        interlocutor = obtener_interlocutor(msg, email_usuario, es_enviados)

        nombre_archivo = f"{fecha_txt} - {interlocutor} - {asunto}.eml"
        archivo = path / nombre_archivo

        contador = 2
        while archivo.exists():
            archivo = path / f"{fecha_txt} - {interlocutor} - {asunto} ({contador}).eml"
            contador += 1

        with open(archivo, "wb") as f:
            f.write(raw)

        global_idx[huella] = str(archivo.relative_to(base))
        conocidos.add(uid)
        nuevos += 1

    guardar_indice(indice_file, conocidos)
    detalle_mov = f" ({movidos} movidos)" if movidos else ""
    imprimir(f"{carpeta} → {nuevos} nuevos{detalle_mov}")
    return nuevos, movidos


def conectar(acc):
    socket.setdefaulttimeout(acc.get("timeout", TIMEOUT_DEFAULT))

    try:
        mail = imaplib.IMAP4_SSL(
            acc["imap_host"],
            acc["imap_port"]
        )

        mail.login(
            acc["username"],
            acc["password"]
        )

        return mail

    except Exception:
        imprimir(f"{acc['name']} → error de conexión o login")
        return None


def respaldar_cuenta(acc, base_dir):
    imprimir("")
    imprimir(f"Cuenta: {acc['name']}")

    base = Path(base_dir) / limpiar_nombre_carpeta(acc["name"])
    base.mkdir(parents=True, exist_ok=True)

    global_idx = cargar_indice_global(base)
    mail = conectar(acc)

    if not mail:
        return

    total_nuevos = 0
    total_movidos = 0
    email_usuario = acc.get("username", "")

    try:
        carpetas = acc.get("folders")

        if not carpetas:
            carpetas = listar_carpetas(mail)

        imprimir(f"Carpetas detectadas: {len(carpetas)}")

        for carpeta in carpetas:
            try:
                n, m = respaldar_carpeta(mail, base, carpeta, email_usuario, global_idx)
                total_nuevos += n
                total_movidos += m
            except Exception as e:
                imprimir(f"{carpeta} → error: {e}")

    finally:
        guardar_indice_global(base, global_idx)
        try:
            mail.logout()
        except Exception:
            pass

    imprimir(f"Total en {acc['name']}: {total_nuevos} nuevos, {total_movidos} movidos")
    imprimir("Backup terminado")


def main():
    lock = adquirir_bloqueo()

    try:
        cfg = cargar_config()
    except Exception as e:
        imprimir(f"Error leyendo config.json: {e}")
        return

    base = Path(cfg["base_dir"])

    if not base.exists():
        imprimir("Carpeta base no existe")
        return

    if not base.is_dir():
        imprimir("La ruta base no es una carpeta")
        return

    try:
        test_file = base / ".write_test"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)
    except Exception:
        imprimir("No se puede escribir en la carpeta base")
        return

    cuentas = cfg.get("accounts", [])

    if not cuentas:
        imprimir("No hay cuentas configuradas")
        return

    for acc in cuentas:
        try:
            respaldar_cuenta(acc, base)
        except Exception as e:
            imprimir(f"Error en cuenta {acc.get('name', 'sin_nombre')}: {e}")


if __name__ == "__main__":
    main()
