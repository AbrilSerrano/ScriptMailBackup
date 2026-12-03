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

    # Caracteres inválidos
    texto = re.sub(r'[\\/*?:"<>|]', "_", texto)

    # Espacios repetidos
    texto = re.sub(r'\s+', " ", texto)

    return texto.strip()



procesados = 0
errores = 0


print(" Renombrando archivos EML")



for archivo in os.listdir(CARPETA_BASE):

    if not archivo.lower().endswith(".eml"):
        continue

    ruta = os.path.join(CARPETA_BASE, archivo)

    try:

        with open(ruta, "rb") as f:
            msg = BytesParser(
                policy=policy.default
            ).parse(f)

        
        try:
            fecha = parsedate_to_datetime(msg["Date"])
            fecha_txt = fecha.strftime("%Y-%m-%d")
        except:
            fecha_txt = "Sin fecha"

        # ----------------------------------
        # Asunto
        # ----------------------------------

        asunto = limpiar_texto(msg["Subject"])

        if asunto == "":
            asunto = "Sin asunto"

        asunto = asunto[:80]

     
        nombre, mail = parseaddr(msg["From"])

        remitente = limpiar_texto(nombre)

        if remitente == "":
            if mail:
                remitente = mail.split("@")[0]
            else:
                remitente = "Desconocido"

        remitente = remitente[:40]


        nombre_archivo = (
            f"{fecha_txt} - "
            f"{remitente} - "
            f"{asunto}.eml"
        )

        destino = os.path.join(
            CARPETA_BASE,
            nombre_archivo
        )

        contador = 2

        while os.path.exists(destino):

            nombre_archivo = (
                f"{fecha_txt} - "
                f"{remitente} - "
                f"{asunto} ({contador}).eml"
            )

            destino = os.path.join(
                CARPETA_BASE,
                nombre_archivo
            )

            contador += 1

        os.rename(ruta, destino)

        procesados += 1

        print(f"✓ {nombre_archivo}")

    except Exception as e:

        errores += 1

        print(f"\nERROR procesando {archivo}")
        print(e)



print("Proceso finalizado")


print(f"Correos procesados : {procesados}")
print(f"Errores            : {errores}")
