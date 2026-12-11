# Painel da Casa

Painel doméstico leve, de cores claras, que corre num servidor local e se usa no browser (PC, tablet ou telemóvel). Mostra o tempo, o calendário, a lista de compras e as tarefas da família, controla luzes e estores e aceita **comandos de voz em português, processados localmente**.

> Projeto pessoal em desenvolvimento. Use por sua conta e risco e leia a secção [Segurança](#segurança).

<!-- Acrescente aqui uma captura de ecrã: ![Painel](docs/painel.png) -->

## Funcionalidades

- **Tempo:** temperatura atual e previsão a 5 dias, através do [Open-Meteo](https://open-meteo.com/) (gratuito, sem chave). Tem espaço reservado para sensores de temperatura interior e exterior.
- **Calendário:** vista mensal, com eventos que se adicionam e apagam.
- **Lista de compras:** adicionar, marcar como comprado, apagar e limpar os comprados.
- **Tarefas para 3 pessoas:** uma coluna por pessoa, com nomes editáveis.
- **Atalhos:** ligar e desligar luzes, abrir e fechar estores, através de pedidos HTTP configuráveis (por exemplo, webhooks do Home Assistant ou dispositivos Shelly).
- **Voz:** botão de microfone no painel. O áudio é transcrito no servidor com [faster-whisper](https://github.com/SYSTRAN/faster-whisper), sem enviar nada para a cloud.
- **Sincronização em tempo real:** as alterações aparecem em todos os dispositivos abertos (WebSocket).

## Como funciona

```
Browser (HTML + JavaScript)
   │  API REST + WebSocket
   ▼
Servidor Python (FastAPI)
   ├─ dados.json        → eventos, compras, tarefas, estado das luzes
   ├─ config.json       → dispositivos e URLs das ações
   ├─ faster-whisper    → voz para texto
   └─ interpretador     → regras em português que executam os comandos
        │
        ▼
Dispositivos (HTTP/webhooks)
```

## Requisitos

- **Python 3.12** (recomendado). Versões muito recentes podem não ter pacotes compatíveis. O Python 3.14 já deu um erro entre o `faster-whisper` e o `av`.
- Computador ou servidor sempre ligado na rede local (PC, mini PC ou Raspberry Pi; ver notas sobre desempenho).
- Para usar o microfone noutros dispositivos que não o próprio servidor: **HTTPS** (ver abaixo).

## Instalação

```bash
git clone <url-do-repositório>
cd <pasta>

python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux/macOS:  source .venv/bin/activate

pip install -r requirements.txt
```

### Arrancar para teste (só no próprio computador)

```bash
uvicorn server:app --port 8000
```

Abra `http://localhost:8000`. O microfone funciona em `localhost` sem HTTPS, mas **não** através do endereço IP.

### Arrancar com HTTPS (para usar noutros dispositivos)

Os browsers só permitem o microfone em HTTPS ou em `localhost`. Uma forma simples de obter um certificado local é o [mkcert](https://github.com/FiloSottile/mkcert):

```bash
mkcert -install
mkcert 192.168.1.20 localhost        # use o IP do servidor

uvicorn server:app --host 0.0.0.0 --port 8443 \
  --ssl-certfile 192.168.1.20+1.pem --ssl-keyfile 192.168.1.20+1-key.pem
```

Abra `https://192.168.1.20:8443`. Para o Android confiar no certificado, instale o ficheiro `rootCA.pem` (pasta indicada por `mkcert -CAROOT`) como certificado de autoridade. Nunca partilhe o `rootCA-key.pem`.

Na primeira utilização da voz, o modelo do Whisper é descarregado, o que demora um pouco.

## Configuração

### `config.json`

Define as luzes, os estores e o modelo de voz. Os `id` têm de coincidir com os do bloco `CONFIGURAÇÃO` no início do script de `painel-casa.html`.

```json
{
  "whisper_modelo": "small",
  "luzes": [
    {"id": "l1", "nome": "sala",
     "ligar": "http://192.168.1.10:8123/api/webhook/luz_sala_on",
     "desligar": "http://192.168.1.10:8123/api/webhook/luz_sala_off"}
  ],
  "estores": [
    {"id": "e1", "nome": "sala", "abrir": "", "fechar": ""}
  ]
}
```

- Cada ação é um URL chamado com `POST`. Se estiver vazio, o painel funciona em **modo demonstração** (muda o estado no ecrã mas não aciona nada).
- Os `nome` são os que a voz reconhece ("liga a luz da **sala**").
- `whisper_modelo`: `tiny`, `base`, `small` ou `medium`. Maior é mais fiável e mais lento.

### Localização do tempo

No início do script de `painel-casa.html`:

```js
const LOCAL = { nome: "Viana do Castelo", lat: 41.69, lon: -8.83 };
```

### Sensores de temperatura

O painel tem a função `definirSensores({interior: 21.4, exterior: 13.2})`, para ligar quando tiver sensores.

## Comandos de voz

Toque no botão 🎤, fale e toque outra vez para enviar.

| Quer fazer | Exemplo |
|---|---|
| Luzes | "Liga a luz da sala", "apaga todas as luzes" |
| Estores | "Fecha o estore do quarto", "abre todos os estores" |
| Lista de compras | "Adiciona leite à lista de compras" |
| Tarefas | "Nova tarefa para a Ana tirar o lixo" |
| Marcar eventos | "Marca dentista amanhã às 15 horas", "novo evento dia 20 de março às 14h30, reunião" |
| Consultar agenda | "O que tenho na agenda amanhã?" |

Notas:
- Para as tarefas, renomeie primeiro as pessoas no painel. A voz compara a primeira palavra do nome, sem acentos.
- Os eventos aceitam: hoje, amanhã, depois de amanhã, "dia 20", "dia 20 de março" e dias da semana. A hora é opcional.
- Os comandos são interpretados por **regras**, não por um modelo de linguagem. Frases muito livres podem não ser percebidas.

## Estrutura

```
server.py            servidor FastAPI, voz e interpretador de comandos
painel-casa.html     interface (HTML + CSS + JavaScript, um só ficheiro)
config.json          dispositivos e modelo de voz
requirements.txt     dependências Python
dados.json           criado automaticamente com os dados (não vai para o Git)
```

## Instalar como serviço

- **Windows:** crie uma tarefa no Agendador de Tarefas "Ao iniciar o computador" que execute `.venv\Scripts\python.exe -m uvicorn server:app ...`. Desative a suspensão e permita a porta na firewall.
- **Linux:** use um serviço `systemd` com `ExecStart` a apontar para `.venv/bin/uvicorn`.
- Reserve um IP fixo para o servidor no router, porque o certificado HTTPS é para esse IP.
- Num Raspberry Pi, o modelo `small` do Whisper pode ser muito lento. Experimente `base` ou `tiny`.

## Segurança

- **Não tem autenticação.** Qualquer pessoa que alcance o servidor pode ver e alterar os dados e acionar os dispositivos.
- Use apenas na **rede local** ou por **VPN** (WireGuard, Tailscale). Não exponha a porta à internet.
- Não ponha no Git os ficheiros `.pem`, o `dados.json` nem URLs com tokens no `config.json`.

## Limitações conhecidas

- Os dados ficam num ficheiro JSON, sem controlo de versões entre pedidos simultâneos (a última gravação prevalece).
- A voz exige tocar no botão. Não tem palavra de ativação.
- Não sincroniza com Google Calendar ou Outlook.
- Não é possível marcar tarefas ou compras como concluídas por voz.
- Não há login, nem perfis por utilizador.

## Ideias para o futuro

- Palavra de ativação e microfone fixo na sala (openWakeWord).
- Respostas faladas com voz local (Piper).
- Variáveis de ambiente (`.env`) para segredos e URLs.
- Autenticação e perfis.
- Mais comandos: concluir tarefas, consultar compras, apagar eventos.



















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