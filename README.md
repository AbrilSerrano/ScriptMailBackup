# Mail Backup V4 (`mailBackupV4.py`)

Sistema automatizado de respaldo incremental de cuentas de correo electrónico vía **IMAP SSL** hacia archivos individuales en formato estándar **`.eml`**. 

Esta versión (`V4`) incorpora trazabilidad global por mensaje (`Message-ID` / `SHA-256`) para evitar duplicados y reflejar movimientos de correos entre carpetas dentro del respaldo local sin volver a descargarlos.

---

## Características Principales

* **Backup Incremental por UID:** Consulta únicamente los mensajes nuevos (`UID ultimo+1:*`) en cada carpeta, reduciendo el consumo de ancho de banda y tiempo de ejecución.
* **Control Anti-Duplicados y Seguimiento de Movimientos (`.global_index.json`):** Si un usuario mueve un correo desde `INBOX` hacia otra carpeta en el servidor (ej. `Proyectos`), el script detecta que el mensaje ya existe en el respaldo y **mueve el archivo `.eml` localmente** hacia la nueva carpeta en lugar de duplicarlo.
* **Nomenclatura Estandarizada y Legible:** Guarda cada correo con el formato:
  * **Recibidos:** `YYYY-MM-DD - Remitente - Asunto.eml`
  * **Enviados:** `YYYY-MM-DD - Para Destinatario - Asunto.eml` *(incluye `(+N)` si hay múltiples destinatarios)*.
* **Limpieza Automática de Asuntos y Rutas:** Elimina prefijos repetidos (`RE:`, `RV:`, `FW:`, `FWD:`), reemplaza caracteres inválidos para el sistema de archivos y recorta longitudes excesivas.
* **Exclusión Inteligente de Carpetas:** Omite automáticamente carpetas de basura o spam (`Trash`, `Papelera`, `Deleted`, `Spam`, `Junk`, `Bin`) si no se especifica una lista manual de carpetas.
* **Bloqueo de Concurrencia (`flock`):** Utiliza `/tmp/mail_backup.lock` para impedir que dos instancias se ejecuten al mismo tiempo (ideal para tareas programadas con `cron` o `systemd` timers).
* **Escritura Atómica de Índices:** Actualiza los archivos de estado (`.uids.json` y `.global_index.json`) mediante archivos temporales (`.tmp`) para evitar corrupción ante cortes de energía o red.
* **Cero Dependencias Externas:** Desarrollado íntegramente con la librería estándar de Python 3.

---

## Requisitos

* **Sistema Operativo:** Linux / Ubuntu (requiere módulo `fcntl` para bloqueo de procesos).
* **Python:** Versión 3.8 o superior.
* **Red:** Acceso saliente al puerto IMAP SSL del servidor de correo (generalmente `993`).

---

## Estructura de Archivos

```text
proyecto_backup/
├── mailBackupV4.py       # Script principal de respaldo
├── config.json           # Archivo de configuración de destino y cuentas
├── backup.log            # Registro histórico de ejecuciones y errores
└── README.md             # Esta documentación
```

### Estructura generada en el directorio de respaldo (`base_dir`)

```text
/ruta/al/respaldo/
└── Nombre_Cuenta/
    ├── .global_index.json          # Índice maestro (huella del mail -> ruta relativa)
    ├── INBOX/
    │   ├── .uids.json              # Registro de UIDs procesados en INBOX
    │   └── 2026-12-09 - Juan Perez - Presupuesto.eml
    └── Sent/
        ├── .uids.json              # Registro de UIDs procesados en Sent
        └── 2026-12-09 - Para Maria Gomez - Informe mensual.eml
```

---

## Configuración (`config.json`)

Antes de ejecutar el script, debe existir un archivo `config.json` en el mismo directorio de trabajo con la siguiente estructura:

```json
{
  "base_dir": "/media/ssp/mail_respaldo",
  "accounts": [
    {
      "name": "usuario_principal",
      "imap_host": "mail.dominio.gob.ar",
      "imap_port": 993,
      "username": "usuario@dominio.gob.ar",
      "password": "CONTRASEÑA_AQUI",
      "timeout": 30
    },
    {
      "name": "otra_cuenta",
      "imap_host": "mail.dominio.gob.ar",
      "imap_port": 993,
      "username": "otra@dominio.gob.ar",
      "password": "CONTRASEÑA_AQUI",
      "folders": ["INBOX", "INBOX.Sent", "INBOX.Importante"]
    }
  ]
}
```

### Descripción de parámetros

| Parámetro | Obligatorio | Descripción |
| :--- | :---: | :--- |
| `base_dir` | Sí | Ruta raíz donde se crearán las subcarpetas por cada cuenta. |
| `accounts` | Sí | Lista de objetos con los datos de cada cuenta IMAP a respaldar. |
| `name` | Sí | Identificador de la cuenta (se usará como nombre de carpeta). |
| `imap_host` | Sí | Dirección del servidor IMAP. |
| `imap_port` | Sí | Puerto IMAP SSL (habitualmente `993`). |
| `username` | Sí | Dirección de correo / usuario de inicio de sesión. |
| `password` | Sí | Contraseña de la cuenta o contraseña de aplicación. |
| `timeout` | No | Tiempo máximo de espera en segundos para la conexión (por defecto: `30`). |
| `folders` | No | Lista explícita de carpetas a respaldar. Si se omite, el script detecta y respalda todas automáticamente (excepto Papelera y Spam). |

---

## Uso y Ejecución

### Ejecución manual
Ubicarse en la carpeta donde residen el script y `config.json`, y ejecutar:

```bash
python3 mailBackupV4.py
```

### Automatización con `systemd` (Recomendado en Ubuntu)

1. Crear el servicio `/etc/systemd/system/mailbackup.service`:
   ```ini
   [Unit]
   Description=Backup correo IMAP
   After=network-online.target
   Wants=network-online.target

   [Service]
   Type=oneshot
   User=root
   WorkingDirectory=/ruta/a/proyecto_backup
   ExecStart=/usr/bin/python3 /ruta/a/proyecto_backup/mailBackupV4.py
   ```

2. Crear el temporizador `/etc/systemd/system/mailbackup.timer` (ejemplo: cada 10 minutos):
   ```ini
   [Unit]
   Description=Ejecutar backup de correo cada 10 minutos

   [Timer]
   OnBootSec=2min
   OnUnitActiveSec=10min
   Persistent=true

   [Install]
   WantedBy=timers.target
   ```

3. Activar el servicio:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now mailbackup.timer
   ```

---

## Flujo Interno de Ejecución

1. **Verificación de Instancia Única:** Intenta adquirir bloqueo exclusivo en `/tmp/mail_backup.lock`. Si ya está corriendo, finaliza sin errores.
2. **Validación de Entorno:** Lee `config.json` y realiza una prueba de escritura (`.write_test`) en `base_dir` para asegurar que el disco o recurso compartido esté montado y disponible.
3. **Conexión y Descubrimiento:** Se conecta por `IMAP4_SSL` a cada cuenta y obtiene el listado de carpetas (limpiando el prefijo `INBOX.` en las rutas locales).
4. **Procesamiento de Mensajes:**
   * Abre cada carpeta en modo solo lectura (`readonly=True`) para no alterar el estado de *leído/no leído* en el servidor.
   * Calcula la huella única del correo (`id:<Message-ID>` o `sha256:<hash>`).
   * Si la huella ya existe en `.global_index.json` bajo otra carpeta, mueve el archivo `.eml` existente a la nueva ubicación.
   * Si es nuevo, formatea el nombre (`Fecha - Interlocutor - Asunto.eml`), resuelve colisiones agregando `(2)`, `(3)`, etc., y guarda los bytes crudos (`RFC822`).
5. **Cierre y Registro:** Guarda los índices actualizados, cierra la sesión IMAP (`logout`) y registra el resumen en `backup.log`.