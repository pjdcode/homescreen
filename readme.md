Para instalar novamente:
Copiar tudo menos .venv e __pycache__

executar
    py -3.12 -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt

Instalar mkcert
    mkcert -install
    mkcert IP localhost
Teste
    uvicorn server:app --host 0.0.0.0 --port 8443 --ssl-certfile IP+1.pem --ssl-keyfile IP+1-key.pem

Firewall:
    netsh advfirewall firewall add rule name="Painel casa" dir=in action=allow protocol=TCP localport=8443 profile=private    


uvicorn server:app --port 8000    