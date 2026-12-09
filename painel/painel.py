#!/usr/bin/env python3
"""
Painel local do fluxo de requisitos (Gemini + scripts), no navegador.

Rode:  python painel/painel.py      (no Windows: dois cliques em Iniciar-Painel.bat)
Abre http://127.0.0.1:8765 . Só escuta na própria máquina: nada sai do PC além do que
você mesmo anexar no Gemini. Sem dependências: só a biblioteca padrão do Python.

O painel não tem lógica própria das etapas: ele chama o gemini/passo.py e mostra o resultado.
As análises ficam em execucoes/<nome>/ (a mesma estrutura que o passo.py usa).
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
PASSO = RAIZ / "gemini" / "passo.py"
EXECUCOES = RAIZ / "execucoes"
DEMO = AQUI / "demo"
RE_LINHA_T = re.compile(r"^\[(T-\d{3,4})\]")
RE_VERIF = re.compile(r"\[VERIFICAR\s*:\s*([^\]]*)\]")

ETAPAS = [  # (chave, rótulo curto)
    ("0", "Transcrição"), ("1", "1 · Preparação"), ("checkpoint", "Checkpoint"), ("2", "2 · Extração"),
    ("2.5", "2.5 · Reconciliação"), ("3", "3 · Consolidação"), ("4", "4 · Documento"), ("fim", "Pronto"),
]
GEMINI = {  # etapa -> (habilidade, pedido, pasta de envio; {nn} = parte)
    "1": ("requisitos-1-preparacao", "Prepare a parte {nn}", "etapa-1-parte-{nn}"),
    "2": ("requisitos-2-extracao", "Extraia a parte {nn}", "etapa-2-parte-{nn}"),
    "2.5": ("requisitos-2-5-reconciliacao", "Reconcilie as partes", "etapa-2.5"),
    "3": ("requisitos-3-consolidacao", "Consolide em JSON", "etapa-3"),
    "4": ("requisitos-4-documento", "Gere o documento de requisitos", "etapa-4"),
}


# ------------------------------------------------------------------ estado de uma análise

def slug(nome: str) -> str:
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    s = re.sub(r"[^\w\-]+", "-", s).strip("-").lower()
    return s[:60] or "analise"


def pasta_de(nome: str) -> Path:
    p = (EXECUCOES / slug(nome)).resolve()
    if p.parent != EXECUCOES.resolve():
        raise ValueError("nome inválido")
    return p


def partes(p: Path):
    return sorted(x.stem.split("-")[1] for x in (p / "saida" / "partes").glob("parte-*.md"))


def etapa_atual(p: Path):
    """Deduz a etapa pelos arquivos que existem (o passo.py só deixa na pasta o que passou na validação)."""
    if not (p / "saida" / "blocos.json").exists():
        return "0", None
    nns = partes(p)
    for nn in nns:
        if not (p / "skill1" / f"preparada-parte-{nn}.md").exists():
            return "1", nn
    if not (p / "fatias").exists():
        return "checkpoint", None
    for nn in nns:
        if not (p / f"extracao-parte-{nn}.md").exists():
            return "2", nn
    if not (p / "extracao-reconciliada.md").exists():
        return "2.5", None
    if not (p / "consolidacao.json").exists():
        return "3", None
    if not (p / "levantamento-requisitos.md").exists():
        return "4", None
    return "fim", None


def preparar_envio_etapa1(p: Path):
    """O passo.py põe todas as partes em enviar/etapa-1; aqui cada parte ganha a própria pasta."""
    for parte in sorted((p / "saida" / "partes").glob("parte-*.md")):
        nn = parte.stem.split("-")[1]
        d = p / "enviar" / f"etapa-1-parte-{nn}"
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(parte, d / parte.name)
        for r in sorted(p.glob("roteiro.*")) + sorted(p.glob("glossario.*")):
            shutil.copy(r, d / r.name)


def ler_participantes(p: Path):
    linhas = (p / "participantes.md").read_text(encoding="utf-8").splitlines()
    out = []
    for l in linhas:
        cels = [c.strip() for c in l.strip().strip("|").split("|")]
        if l.startswith("|") and len(cels) >= 3 and cels[1].isdigit():
            out.append({"nome": cels[0], "blocos": int(cels[1]), "papel": cels[2]})
    return out


def gravar_participantes(p: Path, papeis: dict):
    arq = p / "participantes.md"
    novas = []
    for l in arq.read_text(encoding="utf-8").splitlines():
        cels = [c.strip() for c in l.strip().strip("|").split("|")]
        if l.startswith("|") and len(cels) >= 3 and cels[1].isdigit() and cels[0] in papeis:
            papel = papeis[cels[0]].replace("|", "/").strip() or "A confirmar"
            l = f"| {cels[0]} | {cels[1]} | {papel} |"
        novas.append(l)
    arq.write_text("\n".join(novas) + "\n", encoding="utf-8")


def marcas_verificar(p: Path):
    out = []
    for l in (p / "transcricao-preparada.md").read_text(encoding="utf-8").splitlines():
        m_id = RE_LINHA_T.match(l)
        for m in RE_VERIF.finditer(l):
            antes = l[max(0, m.start() - 90):m.start()]
            depois = l[m.end():m.end() + 50]
            out.append({"bloco": m_id.group(1) if m_id else "", "marca": m.group(1).strip(),
                        "antes": antes, "depois": depois, "sugestao": m.group(1).strip().rstrip("?").strip()})
    return out


def aplicar_verificar(p: Path, respostas: list):
    """respostas[i] = termo confirmado da i-ésima marca (vazio = deixa [VERIFICAR] como está)."""
    arq = p / "transcricao-preparada.md"
    texto = arq.read_text(encoding="utf-8")
    cont = iter(range(10 ** 6))

    def troca(m):
        i = next(cont)
        termo = (respostas[i] if i < len(respostas) else "").strip()
        return f"[CONFIRMADO: {termo}]" if termo else m.group(0)
    arq.write_text(RE_VERIF.sub(troca, texto), encoding="utf-8")


def resumo_final(p: Path):
    try:
        d = json.loads((p / "consolidacao.json").read_text(encoding="utf-8"))
        req = d.get("requisitos", [])
        return {"rf": sum(1 for r in req if str(r.get("tipo")).upper() == "RF"),
                "rnf": sum(1 for r in req if str(r.get("tipo")).upper() == "RNF"),
                "criterios": len(d.get("criterios_aceite", [])), "pendencias": len(d.get("pendencias", []))}
    except Exception:
        return {}


def estado(nome: str):
    p = pasta_de(nome)
    if not p.exists():
        return {"erro": "análise não encontrada"}
    etapa, nn = etapa_atual(p)
    e = {"nome": p.name, "pasta": str(p), "etapa": etapa, "parte": nn, "partes": partes(p),
         "demo": (p / ".demo").exists(), "etapas": ETAPAS}
    ult = p / "painel-ultimo.json"
    e["ultimo"] = json.loads(ult.read_text(encoding="utf-8")) if ult.exists() else None
    if etapa in GEMINI:
        hab, pedido, envio = GEMINI[etapa]
        destino = p / "enviar" / envio.format(nn=nn)
        e.update(habilidade=hab, pedido=f"@{hab} {pedido.format(nn=nn)}", envio=str(destino),
                 envio_rel=str(destino.relative_to(p)).replace("\\", "/"),
                 arquivos=sorted(x.name for x in destino.iterdir()) if destino.exists() else [])
    if etapa == "checkpoint":
        part = ler_participantes(p)
        if e["demo"] and (DEMO / "participantes.md").exists():
            modelo = {x["nome"]: x["papel"] for x in ler_participantes(DEMO)}
            for x in part:
                if not x["papel"] or x["papel"].lower().startswith("a confirmar"):
                    x["papel"] = modelo.get(x["nome"], x["papel"])
        e["checkpoint"] = {"verificar": marcas_verificar(p), "participantes": part}
    if etapa == "fim":
        e["final"] = {k: (p / v).exists() for k, v in
                      {"docx": "levantamento-requisitos.docx", "md": "levantamento-requisitos.md",
                       "validacao": "validacao.md"}.items()}
        e["resumo"] = resumo_final(p)
    return e


def listar():
    if not EXECUCOES.exists():
        return []
    itens = []
    for p in sorted(EXECUCOES.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_dir():
            itens.append({"nome": p.name, "etapa": etapa_atual(p)[0], "demo": (p / ".demo").exists()})
    return itens


# ------------------------------------------------------------------ execução do passo.py

def rodar_passo(p: Path, *args):
    cmd = [sys.executable, "-X", "utf8", str(PASSO), *map(str, args), "--pasta", str(p)]
    r = subprocess.run(cmd, cwd=RAIZ, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()


def limpar_saida(txt: str) -> str:
    # as instruções de linha de comando do passo.py não fazem sentido no painel
    fora = ("python gemini/passo.py", "Depois: python", "Para cada resposta: python", "Depois rode este mesmo comando")
    return "\n".join(l for l in txt.splitlines() if not any(f in l for f in fora)).strip()


def registrar(p: Path, ok: bool, saida: str, correcao: str = ""):
    dados = {"ok": ok, "saida": limpar_saida(saida), "correcao": correcao, "quando": time.strftime("%d/%m %H:%M")}
    (p / "painel-ultimo.json").write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return dados


def nova_analise(dados):
    nome = dados.get("nome", "").strip() or "Reunião"
    p = pasta_de(nome)
    if p.exists() and any(p.iterdir()):
        return {"erro": f"Já existe uma análise chamada '{p.name}'. Escolha outro nome."}
    (p / "entrada").mkdir(parents=True, exist_ok=True)
    if dados.get("demo"):
        transcricao = p / "entrada" / "reuniao-exemplo.txt"
        shutil.copy(DEMO / "reuniao-exemplo.txt", transcricao)
        (p / ".demo").write_text("1", encoding="utf-8")
    else:
        arq = dados.get("transcricao")
        if not arq:
            return {"erro": "Anexe a transcrição."}
        transcricao = p / "entrada" / Path(arq["nome"]).name
        transcricao.write_bytes(base64.b64decode(arq["base64"]))
    rot = dados.get("roteiro")
    if rot:
        (p / f"roteiro{Path(rot['nome']).suffix.lower() or '.txt'}").write_bytes(base64.b64decode(rot["base64"]))
    cod, out = rodar_passo(p, "0", transcricao, "--nome", nome)
    if cod != 0:
        registrar(p, False, out)
        return {"erro": "A Etapa 0 falhou:\n" + out, "nome": p.name}
    preparar_envio_etapa1(p)
    registrar(p, True, out)
    return {"nome": p.name}


def responder(dados):
    p = pasta_de(dados["nome"])
    etapa, nn = etapa_atual(p)
    if etapa not in GEMINI:
        return {"erro": f"A etapa atual ({etapa}) não recebe resposta do Gemini."}
    entrada = p / "entrada" / "respostas"
    if entrada.exists():
        shutil.rmtree(entrada)
    entrada.mkdir(parents=True)
    arquivos = []
    if dados.get("demo"):
        chave = f"{etapa}-{nn}" if nn else etapa
        origens = sorted(DEMO.glob(f"{chave}.txt")) + sorted(DEMO.glob(f"{chave}_*.txt"))
        if not origens:
            return {"erro": "Não há resposta gravada para esta etapa."}
        arquivos += [Path(shutil.copy(o, entrada / o.name)) for o in origens]
    for i, a in enumerate(dados.get("arquivos") or []):
        destino = entrada / f"{i:02d}-{Path(a['nome']).name}"
        destino.write_bytes(base64.b64decode(a["base64"]))
        arquivos.append(destino)
    if (dados.get("texto") or "").strip():
        destino = entrada / "colado.txt"
        destino.write_text(dados["texto"], encoding="utf-8")
        arquivos.append(destino)
    if not arquivos:
        return {"erro": "Anexe o(s) arquivo(s) que o Gemini devolveu ou cole o texto da resposta."}
    corr = p / "correcao.txt"
    antes = corr.stat().st_mtime if corr.exists() else 0
    args = [etapa] + ([nn] if nn else []) + arquivos
    inicio = time.time()
    cod, out = rodar_passo(p, *args)
    houve_correcao = corr.exists() and corr.stat().st_mtime > antes and corr.stat().st_mtime >= inicio - 1
    avancou = etapa_atual(p) != (etapa, nn)
    ok = cod == 0 and not houve_correcao and avancou
    correcao = corr.read_text(encoding="utf-8") if houve_correcao else ""
    return registrar(p, ok, out, correcao)


def confirmar_checkpoint(dados):
    p = pasta_de(dados["nome"])
    if etapa_atual(p)[0] != "checkpoint":
        return {"erro": "Esta análise não está no checkpoint."}
    aplicar_verificar(p, dados.get("verificar") or [])
    gravar_participantes(p, dados.get("papeis") or {})
    cod, out = rodar_passo(p, "checkpoint")
    return registrar(p, cod == 0 and (p / "fatias").exists(), out)


def abrir_pasta(caminho: Path):
    caminho.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(caminho))  # noqa: abre o Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(caminho)])
    else:
        subprocess.Popen(["xdg-open", str(caminho)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------------------------ servidor

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silencioso no terminal
        pass

    def enviar(self, codigo, corpo: bytes, tipo="application/json; charset=utf-8", extra=None):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def json(self, obj, codigo=200):
        self.enviar(codigo, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self.enviar(200, (AQUI / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/analises":
                return self.json(listar())
            if u.path == "/api/estado":
                return self.json(estado(q["nome"]))
            if u.path == "/arquivo":
                p = pasta_de(q["nome"])
                alvo = (p / q["p"]).resolve()
                if p not in alvo.parents or not alvo.is_file():
                    return self.enviar(404, b"nao encontrado", "text/plain")
                tipo = {".md": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8",
                        ".json": "application/json; charset=utf-8"}.get(alvo.suffix, "application/octet-stream")
                disp = "inline" if q.get("ver") else f"attachment; filename*=UTF-8''{quote(alvo.name)}"
                return self.enviar(200, alvo.read_bytes(), tipo, {"Content-Disposition": disp})
            self.enviar(404, b"", "text/plain")
        except Exception as ex:
            self.json({"erro": f"{type(ex).__name__}: {ex}"}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            dados = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if u.path == "/api/nova":
                return self.json(nova_analise(dados))
            if u.path == "/api/responder":
                return self.json(responder(dados))
            if u.path == "/api/checkpoint":
                return self.json(confirmar_checkpoint(dados))
            if u.path == "/api/abrir":
                p = pasta_de(dados["nome"])
                alvo = (p / dados.get("sub", "")).resolve()
                if alvo != p and p not in alvo.parents:
                    return self.json({"erro": "caminho inválido"}, 400)
                abrir_pasta(alvo)
                return self.json({"ok": True})
            self.json({"erro": "rota desconhecida"}, 404)
        except Exception as ex:
            self.json({"erro": f"{type(ex).__name__}: {ex}"}, 500)


def main():
    EXECUCOES.mkdir(exist_ok=True)
    porta = 8765
    while True:
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", porta), Handler)
            break
        except OSError:
            porta += 1
    url = f"http://127.0.0.1:{porta}"
    print(f"Painel rodando em {url}  (feche esta janela para parar)")
    if "--sem-navegador" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
