1- Para el script

sudo apt update  
sudo apt install -y python3 python3-venv python3-pip nano

2- Carpeta

mkdir -p \~/mailbackup  
cd \~/mailbackup

3- Entorno Python

python3 -m venv venv  
source venv/bin/activate

4- Carpeta donde se guardan los mails

mkdir -p /media/ssp/mail_respaldo  
sudo chmod -R 777 /media/ssp/mail_respaldo  
cd \~/mailbackup  
source venv/bin/activate  
python mail\_backup.py

Para ver si hay archivos en ls /media/ssp/mail_respaldo

5- Archivo configuración

6- Script

7- Probar

source venv/bin/activate

python3 mail\_backup.py

8- Crear servicio systemd

deactivate

sudo nano /etc/systemd/system/mailbackup.service

\[Unit\]
Description=Backup correo IMAP municipal
After=network-online.target
Wants=network-online.target

\[Service\]
Type=oneshot
User=root
WorkingDirectory=/root/mailbackup
ExecStart=/root/mailbackup/venv/bin/python /root/mailbackup/mail\_backup.py

9- Timer

sudo nano /etc/systemd/system/mailbackup.timer

\[Unit\]

Description=Timer backup correo

\[Timer\]

OnBootSec=2min  
OnUnitActiveSec=10min  
Unit=mailbackup.service

\[Install\]

WantedBy=timers.target

10-  Activar

sudo systemctl daemon-reload  
sudo systemctl enable mailbackup.timer  
sudo systemctl start mailbackup.timer

11- Verificar: systemctl status mailbackup.timer

Para ver una última vez y cuándo se va a correr de vuelta: systemctl list-timers | grep mailbackup  
Ejecuciones reales: sudo journalctl -u mailbackup.service -n 50 --no-pager  
Para usar en windows cambiar base_dir, por ejemplo "base_dir": "Z:\\\\mail_respaldo"
