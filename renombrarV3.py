import os
import re
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime, parseaddr, getaddresses

CARPETA_BASE = "/media/SSP/mail_respaldo/cilssp04/cilssp04/prueba"
EMAIL_USUARIO = "aserran1@rosario.gob.ar"  # Completar con el email del dueño de la cuenta
SOLO_CON_UID = False  # Cambiar a True si solo querés tocar los archivos de la v1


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
    texto = re.sub(r'[\\/*?:"<>|]', "_", texto)  # Caracteres inválidos
    texto = re.sub(r'\s+', " ", texto)           # Espacios repetidos
    return texto.strip()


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


def main():
    procesados = 0
    omitidos = 0
    errores = 0

    es_enviados = any(x in CARPETA_BASE.lower() for x in ["sent", "enviado"])

    print("Renombrando archivos EML (v2)...")

    for archivo in os.listdir(CARPETA_BASE):
        if not archivo.lower().endswith(".eml"):
            continue

        if SOLO_CON_UID and "__UID" not in archivo:
            omitidos += 1
            continue

        ruta = os.path.join(CARPETA_BASE, archivo)

        try:
            with open(ruta, "rb") as f:
                msg = BytesParser(policy=policy.default).parse(f)

            try:
                fecha = parsedate_to_datetime(msg["Date"])
                fecha_txt = fecha.strftime("%Y-%m-%d")
            except Exception:
                fecha_txt = "Sin fecha"

            # Asunto
            asunto = limpiar_texto(msg.get("Subject", ""))
            if not asunto:
                asunto = "Sin asunto"
            asunto = asunto[:80]

            # Interlocutor (Remitente o Destinatario)
            interlocutor = obtener_interlocutor(msg, EMAIL_USUARIO, es_enviados)

            nombre_archivo = f"{fecha_txt} - {interlocutor} - {asunto}.eml"

            # Si el archivo ya tiene exactamente el nombre correcto, no hace nada
            if archivo == nombre_archivo:
                omitidos += 1
                continue

            destino = os.path.join(CARPETA_BASE, nombre_archivo)

            contador = 2
            while os.path.exists(destino):
                nombre_archivo = f"{fecha_txt} - {interlocutor} - {asunto} ({contador}).eml"
                destino = os.path.join(CARPETA_BASE, nombre_archivo)
                contador += 1

            os.rename(ruta, destino)
            procesados += 1
            print(f"✓ {nombre_archivo}")

        except Exception as e:
            errores += 1
            print(f"\nERROR procesando {archivo}: {e}")

    print("\nProceso finalizado")
    print(f"Correos procesados : {procesados}")
    print(f"Omitidos (ya ok)   : {omitidos}")
    print(f"Errores            : {errores}")


if __name__ == "__main__":
    main()
