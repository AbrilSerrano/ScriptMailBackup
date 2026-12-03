import os
import re
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime, parseaddr

CARPETA_BASE = "/media/SSP/mail_respaldo/cufcem02/cufcem02/INBOX"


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


def main():
    procesados = 0
    omitidos = 0
    errores = 0

    print("Renombrando archivos EML...")

    for archivo in os.listdir(CARPETA_BASE):
        if not archivo.lower().endswith(".eml"):
            continue

        # Evita reprocesar archivos que ya no tienen el formato viejo con UID
        if "__UID" not in archivo:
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

            # Remitente
            nombre, mail = parseaddr(str(msg.get("From", "")))
            remitente = limpiar_texto(nombre)

            if not remitente:
                if mail:
                    remitente = mail.split("@")[0]
                else:
                    remitente = "Desconocido"

            remitente = remitente[:40]

            nombre_archivo = f"{fecha_txt} - {remitente} - {asunto}.eml"
            destino = os.path.join(CARPETA_BASE, nombre_archivo)

            contador = 2
            while os.path.exists(destino):
                nombre_archivo = f"{fecha_txt} - {remitente} - {asunto} ({contador}).eml"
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
