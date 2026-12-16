@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m uvicorn server:app --host 0.0.0.0 --port 8443 --ssl-certfile 192.168.1.251+1.pem --ssl-keyfile 192.168.1.251+1-key.pem
pause