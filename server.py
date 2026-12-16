"""Servidor do painel da casa: dados partilhados, dispositivos e comandos de voz.
Arranque: uvicorn server:app --host 0.0.0.0 --port 8443 --ssl-keyfile key.pem --ssl-certfile cert.pem
"""
import asyncio, json, os, re, tempfile, unicodedata, uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import Body, FastAPI, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE = Path(__file__).parent
CHAVES = {"eventos", "compras", "pessoas", "tarefas", "luzes"}
PESSOAS = [{"id": "p1", "nome": "Pessoa 1"}, {"id": "p2", "nome": "Pessoa 2"}, {"id": "p3", "nome": "Pessoa 3"}]
ACOES = {"ligar": "luzes", "desligar": "luzes", "abrir": "estores", "fechar": "estores"}


def ler_json(nome, padrao):
    try:
        return json.loads((BASE / nome).read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


DADOS = ler_json("dados.json", {})
CONFIG = ler_json("config.json", {"luzes": [], "estores": []})
app = FastAPI()
FOTOS = BASE / "fotos"
FOTOS.mkdir(exist_ok=True)
app.mount("/fotos", StaticFiles(directory=FOTOS), name="fotos")
ligados: set[WebSocket] = set()


def gravar():
    (BASE / "dados.json").write_text(json.dumps(DADOS, ensure_ascii=False, indent=1), "utf-8")


async def avisar(chave, origem=""):
    for ws in list(ligados):
        try:
            await ws.send_text(f"{chave}|{origem}")
        except Exception:
            ligados.discard(ws)


async def definir(chave, valor, origem=""):
    DADOS[chave] = valor
    gravar()
    await avisar(chave, origem)


# ---------- Dispositivos ----------
async def executar(id_, acao, origem=""):
    """Chama o URL da ação. Devolve True se não houver URL (modo demonstração)."""
    tipo = ACOES.get(acao)
    disp = next((d for d in CONFIG.get(tipo, []) if d["id"] == id_), None) if tipo else None
    if not disp:
        raise LookupError("dispositivo desconhecido")
    url = disp.get(acao, "")
    if url:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                (await c.post(url)).raise_for_status()
        except httpx.HTTPError as e:
            raise ConnectionError(str(e)) from e
    if tipo == "luzes":
        await definir("luzes", {**DADOS.get("luzes", {}), id_: acao == "ligar"}, origem)
    return not url


# ---------- Interpretação de comandos (regras em português) ----------
def norm(t):
    """Minúsculas sem acentos, mantendo o mesmo comprimento (índices alinhados com o original)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in t).lower()


def achar(n, lista):
    if re.search(r"\btod[oa]s\b", n):
        return lista
    return [d for d in lista if re.search(rf"\b{re.escape(norm(d['nome']))}\b", n)]


MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
DIAS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]
LIGACOES = {"a", "as", "o", "os", "um", "uma", "de", "do", "da", "no", "na", "ao", "em", "para", "pelas", "e", "que", "dia"}
MARCAR = r"\b(?:marc(?:a|ar|ue)|agend(?:ar|e))\b"
CRIAR = r"\b(?:adicion(?:a|ar|e)|acrescent(?:a|ar|e)|cri(?:a|ar|e)|nov[oa])\b"
NOMES = r"\b(?:(?:no|na|ao|do|da)\s+)?(?:calendario|agenda|evento|compromisso)s?\b"


def proxima_data(dia, mes=None):
    hoje = date.today()
    ano, m = hoje.year, mes or hoje.month
    for _ in range(14):
        try:
            d = date(ano, m, dia)
            if d >= hoje:
                return d
        except ValueError:
            pass
        if mes:
            ano += 1
        else:
            m, ano = (1, ano + 1) if m == 12 else (m + 1, ano)
    return None


def achar_data(n):
    """(data, (inicio, fim)) ou None."""
    hoje = date.today()
    for padrao, dias in ((r"\bdepois de amanha\b", 2), (r"\bamanha\b", 1), (r"\bhoje\b", 0)):
        m = re.search(padrao, n)
        if m:
            return hoje + timedelta(days=dias), m.span()
    m = re.search(r"\bdia (\d{1,2})(?: de (" + "|".join(MESES) + r"))?\b", n)
    if m:
        d = proxima_data(int(m.group(1)), MESES.index(m.group(2)) + 1 if m.group(2) else None)
        return (d, m.span()) if d else None
    m = re.search(r"\b(?:(?:na|no|proxim[oa])\s+)?(" + "|".join(DIAS) + r")(?:[ -]feira)?\b", n)
    if m:
        return hoje + timedelta(days=(DIAS.index(m.group(1)) - hoje.weekday()) % 7 or 7), m.span()
    return None


def achar_hora(n):
    """(hora, minuto, (inicio, fim)) ou None."""
    m = re.search(r"\bmeio[ -]?dia\b", n)
    if m:
        return 12, 0, m.span()
    m = (re.search(r"\b(?:as\s+)?(\d{1,2})\s*(?:h(?![a-z])|:)\s*(\d{2})?(?!\d)", n)
         or re.search(r"\bas\s+(\d{1,2})(?:\s+horas?)?(?:\s+e\s+(meia|\d{2}))?(?!\d)", n)
         or re.search(r"\b(\d{1,2})\s+horas?(?:\s+e\s+(meia|\d{2}))?(?!\d)", n))
    if not m:
        return None
    hh, mn = int(m.group(1)), m.group(2)
    mm = 30 if mn == "meia" else int(mn) if mn else 0
    fim = m.end()
    p = re.match(r"\s+(?:da|de)\s+(manha|tarde|noite)\b", n[fim:])
    if p:
        fim += p.end()
        if p.group(1) != "manha" and hh < 12:
            hh += 12
    return (hh, mm, (m.start(), fim)) if hh < 24 and mm < 60 else None


async def interpretar(texto):
    t, n = texto.strip(), norm(texto.strip())
    limpar = " .,!?"

    # "adiciona leite à lista de compras" ou "adiciona à lista de compras leite"
    verbo = r"\b(?:adicion|acrescent|junt|coloc|met|poe)\w*"
    lista = r"(?:a|na|no|da|do|para|em|ao|as|nas)\s+(?:a\s+|as\s+)?(?:lista|compras)(?:\s+d[eoa]s?\s+compras)?"
    m = re.search(verbo + r"\s+(.+?)\s+" + lista, n) or re.search(verbo + r"\s+" + lista + r"\W*(.+)", n)
    if m:
        item = t[m.start(1):m.end(1)].strip(limpar)
        await definir("compras", DADOS.get("compras", []) + [{"id": uuid.uuid4().hex[:8], "nome": item, "feito": False}])
        return f"{item} adicionado à lista de compras."

    # "nova tarefa para a Ana tirar o lixo"
    m = re.search(r"\btarefa\s+para\s+(?:a\s+|o\s+)?(\w+)\W*(.+)", n)
    if m:
        p = next((p for p in DADOS.get("pessoas", PESSOAS) if norm(p["nome"]).split()[0] == m.group(1)), None)
        if not p:
            return f"Não encontrei ninguém chamado {t[m.start(1):m.end(1)]}."
        tarefa = t[m.start(2):m.end(2)].strip(limpar)
        await definir("tarefas", DADOS.get("tarefas", []) + [{"id": uuid.uuid4().hex[:8], "pessoa": p["id"], "texto": tarefa, "feito": False}])
        return f"Tarefa adicionada a {p['nome']}: {tarefa}."

    # "marca dentista amanhã às 15 horas"
    if re.search(MARCAR, n) or (re.search(CRIAR, n) and re.search(r"\b(?:evento|compromisso|calendario|agenda)s?\b", n)):
        data, hora = achar_data(n), achar_hora(n)
        if not data:
            return "Para que dia? Diga, por exemplo: amanhã às 15 horas."
        cortes = [data[1]] + ([hora[2]] if hora else [])
        cortes += [m.span() for m in re.finditer(f"{MARCAR}|{CRIAR}|{NOMES}", n)]
        resto = "".join(" " if any(a <= i < b for a, b in cortes) else c for i, c in enumerate(t))
        palavras = resto.split()
        while palavras and norm(palavras[0].strip(limpar)) in LIGACOES:
            palavras.pop(0)
        while palavras and norm(palavras[-1].strip(limpar)) in LIGACOES:
            palavras.pop()
        titulo = " ".join(palavras).strip(limpar)
        if not titulo:
            return "Qual é o título do evento?"
        titulo = titulo[0].upper() + titulo[1:]
        d = data[0]
        h = f"{hora[0]:02d}:{hora[1]:02d}" if hora else ""
        await definir("eventos", DADOS.get("eventos", []) + [{"id": uuid.uuid4().hex[:8], "titulo": titulo, "data": d.isoformat(), "hora": h}])
        hoje = date.today()
        quando = "hoje" if d == hoje else "amanhã" if d == hoje + timedelta(days=1) else d.strftime("%d/%m/%Y")
        return f"Evento «{titulo}» marcado para {quando}" + (f" às {h}" if h else "") + "."

    # "o que tenho na agenda amanhã?"
    dia = re.search(r"\b(hoje|amanha)\b", n)
    if dia and re.search(r"\b(agenda|calendario|eventos|compromissos)\b", n):
        d = date.today() + timedelta(days=1 if dia.group(1) == "amanha" else 0)
        quando = "hoje" if dia.group(1) == "hoje" else "amanhã"
        evs = sorted((e for e in DADOS.get("eventos", []) if e["data"] == d.isoformat()), key=lambda e: e.get("hora") or "")
        if not evs:
            return f"Não tem eventos {quando}."
        return f"{quando.capitalize()}: " + "; ".join((f"às {e['hora']} " if e.get("hora") else "") + e["titulo"] for e in evs) + "."

    # estores e luzes
    tipo = acao = None
    if re.search(r"\b(estores?|persianas?)\b", n):
        tipo = "estores"
        acao = "abrir" if re.search(r"\b(abr|sub)\w*", n) else "fechar" if re.search(r"\b(fech|desc)\w*", n) else None
    elif re.search(r"\b(luz|luzes|candeeiros?|lampadas?)\b", n):
        tipo = "luzes"
        acao = "desligar" if re.search(r"\b(desl|apag)\w*", n) else "ligar" if re.search(r"\b(lig|acend)\w*", n) else None
    if acao:
        alvos = achar(n, CONFIG.get(tipo, []))
        if not alvos:
            return "Qual deles? Diga o nome, por exemplo: sala."
        demo = False
        for d in alvos:
            try:
                demo = await executar(d["id"], acao) or demo
            except ConnectionError:
                return f"{d['nome'].capitalize()} não responde."
        part = {"ligar": "ligada", "desligar": "desligada", "abrir": "aberto", "fechar": "fechado"}[acao]
        if len(alvos) == 1:
            resp = f"{'Luz da' if tipo == 'luzes' else 'Estore do'} {alvos[0]['nome']} {part}."
        else:
            resp = "Feito: " + ", ".join(d["nome"] for d in alvos) + "."
        return resp + (" (modo demonstração)" if demo else "")

    return "Não percebi o comando."


# ---------- Voz para texto (faster-whisper, local) ----------
_modelo = None


def transcrever(caminho):
    global _modelo
    if _modelo is None:
        from faster_whisper import WhisperModel
        _modelo = WhisperModel(CONFIG.get("whisper_modelo", "small"), compute_type="int8")
    segs, _ = _modelo.transcribe(
        caminho, language="pt", vad_filter=True, beam_size=5,
        initial_prompt="Liga a luz da sala. Fecha o estore do quarto. Adiciona leite à lista de compras. Nova tarefa para a Ana. Marca dentista amanhã às 15 horas.")
    return " ".join(s.text.strip() for s in segs).strip()


# ---------- API ----------
@app.get("/api/dados")
def obter():
    return DADOS


@app.put("/api/dados/{chave}")
async def guardar(chave: str, valor: Any = Body(...), x_cliente: str = Header(default="")):
    if chave not in CHAVES:
        raise HTTPException(404, "Chave desconhecida")
    await definir(chave, valor, x_cliente)
    return {"ok": True}


@app.post("/api/dispositivo")
async def dispositivo(pedido: dict = Body(...), x_cliente: str = Header(default="")):
    try:
        demo = await executar(pedido.get("id"), pedido.get("acao"), x_cliente)
    except LookupError:
        raise HTTPException(404, "Dispositivo desconhecido")
    except ConnectionError:
        raise HTTPException(502, "Dispositivo sem resposta")
    return {"ok": True, "demo": demo}


@app.post("/api/voz")
async def voz(audio: UploadFile):
    suf = Path(audio.filename or "voz.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suf, delete=False) as f:
        f.write(await audio.read())
        caminho = f.name
    try:
        texto = await asyncio.to_thread(transcrever, caminho)
    finally:
        os.unlink(caminho)
    if not texto:
        return {"texto": "", "resposta": "Não percebi. Tente outra vez."}
    return {"texto": texto, "resposta": await interpretar(texto)}


@app.get("/api/fotos")
def fotos():
    return sorted(f.name for f in FOTOS.iterdir() if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"})


@app.websocket("/ws")
async def ws(w: WebSocket):
    await w.accept()
    ligados.add(w)
    try:
        while True:
            await w.receive_text()
    except WebSocketDisconnect:
        ligados.discard(w)


@app.get("/")
def painel():
    return FileResponse(BASE / "painel-casa.html")
