#!/usr/bin/env python3
"""
passo.py — faz a ponte entre as habilidades do Gemini e os scripts locais do fluxo de requisitos.

Você roda cada etapa na habilidade do Gemini e cola a resposta aqui. O passo.py:
  1. salva a resposta (o texto bruto fica em respostas/ para histórico);
  2. tira os arquivos dos blocos de código (linha "ARQUIVO: nome" + bloco);
  3. roda o resolvedor (troca {{trecho}} por [T-XXX] [HH:MM:SS]) e o validador;
  4. se der erro: grava correcao.txt (e copia para a área de transferência, se houver wl-copy/xclip)
     com a mensagem pronta para colar de volta na mesma conversa;
  5. se der certo: monta enviar/<etapa>/ com os arquivos para anexar na próxima habilidade.

Comandos (a resposta pode ser um arquivo ou "-" para ler da entrada padrão, ex.: wl-paste | python passo.py 2 01 -):
  python gemini/passo.py 0 TRANSCRICAO [--nome "Nome da reunião"]   Etapa 0 (script): gera blocos e partes
  python gemini/passo.py 1 NN RESPOSTA...                           Skill 1, uma parte por vez
  python gemini/passo.py checkpoint                                  depois de o analista revisar (VERIFICAR, papéis)
  python gemini/passo.py 2 NN RESPOSTA...                           Skill 2, uma parte por vez
  python gemini/passo.py 2.5 RESPOSTA...                            Skill 2.5
  python gemini/passo.py 3 RESPOSTA...                              Skill 3
  python gemini/passo.py 4 RESPOSTA...                              Skill 4 + validação final da cadeia
  python gemini/passo.py status                                      o que já foi feito e o que falta

Se a resposta veio em pedaços (o Gemini escreveu CONTINUA), passe todos: python passo.py 3 r1.txt r2.txt
Opção --pasta (padrão: ./execucao-gemini). Coloque o roteiro como roteiro.md (ou .txt/.docx/.pdf) dentro da pasta.
Sem dependências externas.
"""

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PREPARAR = RAIZ / "preparar_blocos.py"
RESOLVER = RAIZ / "resolver_evidencias.py"
VALIDAR = RAIZ / "validar_rastreabilidade.py"

RE_FENCE = re.compile(r"^(`{3,})[^\n]*\n(.*?)^\1[ \t]*$", re.M | re.S)
RE_ARQUIVO = re.compile(r"ARQUIVO:\s*\**`?([\w.\-]+)`?\**", re.I)
RE_LINHA_T = re.compile(r"^\[(T-\d{3,4})\]")

MSG_CORRECAO = (
    "O script local apontou problemas no arquivo que você entregou. Corrija SOMENTE os itens abaixo, "
    "copiando os trechos literalmente da transcrição anexada, e devolva o ARQUIVO COMPLETO no mesmo formato "
    "(linha ARQUIVO: + bloco de código). Não resuma nem omita o que já estava certo.\n\n"
)


# ------------------------------------------------------------------ utilidades


class Fluxo:
    def __init__(self, pasta: Path):
        self.p = pasta
        self.saida = pasta / "saida"
        self.partes = self.saida / "partes"

    def n_partes(self):
        return len(list(self.partes.glob("parte-*.md")))

    def intervalo(self, nn):
        txt = (self.partes / f"parte-{nn}.md").read_text(encoding="utf-8")
        m = re.search(r"Blocos:\s*\d+\s*\((T-\d+)\s*a\s*(T-\d+)\)", txt)
        return m.group(1), m.group(2)

    def roteiro(self):
        return sorted(self.p.glob("roteiro.*")) + sorted(self.p.glob("glossario.*"))

    def enviar(self, nome, arquivos, nota=""):
        destino = self.p / "enviar" / nome
        if destino.exists():
            shutil.rmtree(destino)
        destino.mkdir(parents=True)
        for a in arquivos:
            shutil.copy(a, destino / a.name)
        habilidade = (nota or nome).split(" (")[0]
        print(f"\n>>> PRÓXIMO: conversa nova no Gemini, chamando @{habilidade} no pedido, e anexe os arquivos de:\n    {destino}")
        for a in sorted(destino.iterdir()):
            print(f"      - {a.name}")
        if not self.roteiro() and nome.startswith("etapa-2"):
            print("    (sem roteiro.* na pasta: a cobertura P1–P10 fica por eixos temáticos)")


def num(nn: str) -> str:
    return f"{int(nn):02d}"


def ler_respostas(caminhos, f: Fluxo, etapa):
    textos = []
    for c in caminhos:
        textos.append(sys.stdin.read() if c == "-" else Path(c).read_text(encoding="utf-8"))
    pasta = f.p / "respostas"
    pasta.mkdir(parents=True, exist_ok=True)
    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    (pasta / f"etapa-{etapa}-{marca}.txt").write_text("\n\n=====\n\n".join(textos), encoding="utf-8")
    return textos


def extrair_arquivos(textos):
    """Devolve lista [(nome ou None, conteúdo)] juntando continuações (CONTINUA) do mesmo arquivo."""
    arquivos = []
    for texto in textos:
        blocos = list(RE_FENCE.finditer(texto))
        if not blocos:  # copiou sem as cercas ```: usa o texto inteiro
            limpo = "\n".join(l for l in texto.splitlines()
                              if not RE_ARQUIVO.search(l) and l.strip() != "CONTINUA")
            arquivos.append((None, limpo.strip()))
            continue
        fim_anterior = 0
        for m in blocos:
            antes = texto[fim_anterior:m.start()]
            nomes = RE_ARQUIVO.findall(antes)
            arquivos.append((nomes[-1] if nomes else None, m.group(2).rstrip()))
            fim_anterior = m.end()
    # junta continuação (CONTINUA): o Gemini repete a mesma linha ARQUIVO no bloco seguinte
    juntos = []
    for nome, cont in arquivos:
        if juntos and nome is not None and nome == juntos[-1][0]:
            juntos[-1] = (nome, juntos[-1][1] + "\n" + cont)
        else:
            juntos.append((nome, cont))
    return juntos


def unico(arquivos):
    """Etapas com um arquivo só: junta tudo o que veio (inclusive continuações)."""
    return "\n".join(c for _, c in arquivos).strip() + "\n"


def rodar(cmd, cwd):
    r = subprocess.run([sys.executable, "-I", "-X", "utf8"] + [str(c) for c in cmd], cwd=cwd,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout + r.stderr).strip()


def correcao(f: Fluxo, relatorio: str):
    texto = MSG_CORRECAO + relatorio.strip() + "\n"
    (f.p / "correcao.txt").write_text(texto, encoding="utf-8")
    copiou = ""
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=texto, text=True, check=True, timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # wl-copy fica em segundo plano: não pode herdar a saída
                copiou = " (já copiada para a área de transferência)"
                break
            except Exception:
                pass
    print(f"\n!!! Deu erro. Cole na MESMA conversa do Gemini a mensagem de {f.p / 'correcao.txt'}{copiou}.")
    print("    Depois rode este mesmo comando de novo com a nova resposta.")


def descartar(f: Fluxo, *arquivos):
    """Tira da pasta um arquivo reprovado na validação: senão ele conta como etapa pronta."""
    d = f.p / "rascunhos" / "com-erro"
    d.mkdir(parents=True, exist_ok=True)
    for a in arquivos:
        if a.exists():
            shutil.move(str(a), str(d / a.name))


def so_erros(relatorio_validador: str):
    linhas = [l for l in relatorio_validador.splitlines() if l.startswith("| ERRO")]
    return "# Validação de rastreabilidade (só os erros)\n| Nível | Arquivo | Linha | Problema |\n|---|---|---|---|\n" + "\n".join(linhas)


def validar(f: Fluxo, args, rotulo):
    # com a preparada, passa também o relatório: assim os blocos removidos na Etapa 1 são conferidos, não viram aviso
    if "--preparada" in args and "--relatorio-preparacao" not in args and (f.p / "relatorio-preparacao.md").exists():
        args = ["--relatorio-preparacao", "relatorio-preparacao.md"] + args
    cod, out = rodar([VALIDAR, "--base", "saida/blocos.json"] + args, f.p)
    resumo = re.search(r"Resultado: .*", out)
    print(f"Validador ({rotulo}): {resumo.group(0) if resumo else out[-300:]}")
    avisos = [l for l in out.splitlines() if l.startswith("| AVISO")]
    if avisos:
        print(f"  {len(avisos)} aviso(s), ex.: {avisos[0][:160]}")
    return cod, out


def resolver(f: Fluxo, rascunho: Path, final: Path, extra=()):
    rel = f.p / "correcao-resolvedor.md"
    cod, out = rodar([RESOLVER, rascunho, "--base", "transcricao-preparada.md", "--saida", final,
                      "--saida-relatorio", rel] + list(extra), f.p)
    print(f"Resolvedor: {out.splitlines()[0] if out else ''}")
    if cod != 0:
        correcao(f, out)
        return False
    return True


# ------------------------------------------------------------------ etapas


def etapa0(f: Fluxo, a):
    cmd = [PREPARAR, Path(a.args[0]).resolve(), "--saida", f.saida]
    if a.nome:
        cmd += ["--nome-reuniao", a.nome]
    f.p.mkdir(parents=True, exist_ok=True)
    cod, out = rodar(cmd, f.p)
    print(out)
    if cod != 0:
        sys.exit(1)
    shutil.copy(f.saida / "participantes.md", f.p / "participantes.md")
    f.enviar("etapa-1", sorted(f.partes.glob("parte-*.md")) + f.roteiro(), "requisitos-1-preparacao")
    print("    Mande UMA parte por mensagem. Para cada resposta: python gemini/passo.py 1 NN resposta.txt")


def etapa1(f: Fluxo, a):
    nn = num(a.args[0])
    arqs = extrair_arquivos(ler_respostas(a.args[1:], f, f"1-parte{nn}"))
    prep = rel = None
    for nome, cont in arqs:
        e_rel = (nome and "relatorio" in nome.lower()) or "Relatório de preparação" in cont[:300] \
            or "## Trechos removidos" in cont
        if e_rel:
            rel = (rel + "\n" + cont) if rel else cont
        elif sum(1 for l in cont.splitlines() if RE_LINHA_T.match(l)):
            prep = (prep + "\n" + cont) if prep else cont
    if not prep or not rel:
        sys.exit("Não achei os dois arquivos (preparada e relatório) na resposta. Confira se colou a resposta inteira.")
    d = f.p / "skill1"
    d.mkdir(exist_ok=True)
    (d / f"preparada-parte-{nn}.md").write_text(prep + "\n", encoding="utf-8")
    (d / f"relatorio-parte-{nn}.md").write_text(rel + "\n", encoding="utf-8")
    cod, out = rodar([VALIDAR, "--base", f"saida/partes/parte-{nn}.md", "--preparada", f"skill1/preparada-parte-{nn}.md",
                      "--relatorio-preparacao", f"skill1/relatorio-parte-{nn}.md"], f.p)
    # A base aqui é só a parte; o relatório pode citar com razão um bloco de outra parte
    # (ex.: "papel informado em T-012"). Isso não é erro se o ID existe na reunião inteira.
    import json
    todos = {b["id"] for b in json.loads((f.saida / "blocos.json").read_text(encoding="utf-8"))["blocos"]}
    erros = [l for l in out.splitlines() if l.startswith("| ERRO")]
    falsos = [l for l in erros if (m := re.search(r"(T-\d+) citado não existe na transcrição base", l))
              and f"relatorio-parte-{nn}" in l and m.group(1) in todos]
    reais = [l for l in erros if l not in falsos]
    print(f"Validador (parte {nn}): {len(reais)} erro(s)"
          + (f" ({len(falsos)} citação(ões) a blocos de outras partes, que existem: ok)" if falsos else "")
          + f", {sum(1 for l in out.splitlines() if l.startswith('| AVISO'))} aviso(s)")
    # negação ou número a menos não é erro (pode ser gaguejo), mas o analista precisa ver
    for l in out.splitlines():
        if l.startswith("| AVISO") and ("negação" in l or "número" in l):
            print("  ATENÇÃO: " + l.split("|")[-2].strip())
    if reais:
        correcao(f, "\n".join(so_erros(out).splitlines()[:3] + reais))
        descartar(f, d / f"preparada-parte-{nn}.md", d / f"relatorio-parte-{nn}.md")
        return
    feitas = sorted(d.glob("preparada-parte-*.md"))
    print(f"Parte {nn} OK. Partes prontas: {len(feitas)} de {f.n_partes()}.")
    if len(feitas) < f.n_partes():
        return
    # junta as partes
    corpo, cab = [], None
    for p in feitas:
        linhas = p.read_text(encoding="utf-8").splitlines()
        if cab is None:
            cab = [l for l in linhas[:8] if not RE_LINHA_T.match(l) and l.strip() and not l.startswith("Parte:")]
        corpo += [l for l in linhas if RE_LINHA_T.match(l)]
    cab = [("# Transcrição preparada" if l.startswith("# ") else l) for l in cab]
    (f.p / "transcricao-preparada.md").write_text("\n".join(cab) + "\n\n" + "\n\n".join(corpo) + "\n", encoding="utf-8")
    rels = [r.read_text(encoding="utf-8") for r in sorted(d.glob("relatorio-parte-*.md"))]
    (f.p / "relatorio-preparacao.md").write_text(
        "\n\n".join(f"<!-- parte {i:02d} -->\n{r}" for i, r in enumerate(rels, 1)), encoding="utf-8")
    cod, out = validar(f, ["--preparada", "transcricao-preparada.md", "--relatorio-preparacao", "relatorio-preparacao.md",
                           "--saida-relatorio", "validacao-skill1.md"], "Skill 1 completa")
    verif = len(re.findall(r"\[VERIFICAR", (f.p / "transcricao-preparada.md").read_text(encoding="utf-8")))
    print(f"\n>>> CHECKPOINT DO ANALISTA (~5 min), na pasta {f.p}:")
    print(f"    1. transcricao-preparada.md: {verif} marca(s) [VERIFICAR: ...] -> troque por [CONFIRMADO: termo]")
    print("    2. participantes.md: preencha o papel/área de cada pessoa")
    print("    3. relatorio-preparacao.md: veja se algum bloco removido tinha conteúdo de negócio")
    print("    Depois: python gemini/passo.py checkpoint")


def checkpoint(f: Fluxo, a):
    cod, out = validar(f, ["--preparada", "transcricao-preparada.md", "--relatorio-preparacao", "relatorio-preparacao.md"],
                       "preparada após checkpoint")
    if cod != 0:
        print(so_erros(out))
        sys.exit("Corrija a transcricao-preparada.md (a edição do checkpoint quebrou algo) e rode de novo.")
    pend = "A confirmar" in (f.p / "participantes.md").read_text(encoding="utf-8")
    if pend:
        print("ATENÇÃO: participantes.md ainda tem 'A confirmar'. Os responsáveis sairão como 'A definir'.")
    prep = (f.p / "transcricao-preparada.md").read_text(encoding="utf-8").splitlines()
    cab = [l for l in prep[:6] if l.strip() and not RE_LINHA_T.match(l)]
    fatias = f.p / "fatias"
    fatias.mkdir(exist_ok=True)
    for parte in sorted(f.partes.glob("parte-*.md")):
        nn = parte.stem.split("-")[1]
        de, ate = f.intervalo(nn)
        n = lambda b: int(b.split("-")[1])
        linhas = [l for l in prep if RE_LINHA_T.match(l) and n(de) <= n(RE_LINHA_T.match(l).group(1)) <= n(ate)]
        arq = fatias / f"transcricao-preparada-parte-{nn}.md"
        arq.write_text("\n".join(cab).replace("# Transcrição preparada", f"# Transcrição preparada — parte {nn}")
                       + f"\nIntervalo: [{de}] a [{ate}]\n\n" + "\n\n".join(linhas) + "\n", encoding="utf-8")
        f.enviar(f"etapa-2-parte-{nn}", [arq, f.p / "relatorio-preparacao.md", f.p / "participantes.md"] + f.roteiro(),
                 f"requisitos-2-extracao (parte {nn})")
    print("\n    Uma conversa nova por parte. Para cada resposta: python gemini/passo.py 2 NN resposta.txt")


def etapa2(f: Fluxo, a):
    nn = num(a.args[0])
    texto = unico(extrair_arquivos(ler_respostas(a.args[1:], f, f"2-parte{nn}")))
    (f.p / "rascunhos").mkdir(exist_ok=True)
    rasc = f.p / "rascunhos" / f"extracao-parte-{nn}.md"
    rasc.write_text(texto, encoding="utf-8")
    if not resolver(f, rasc.relative_to(f.p), Path(f"extracao-parte-{nn}.md"), ["--parte", f"saida/partes/parte-{nn}.md"]):
        return
    cod, out = validar(f, ["--preparada", "transcricao-preparada.md", f"extracao-parte-{nn}.md"], f"extração parte {nn}")
    if cod != 0:
        correcao(f, so_erros(out))
        descartar(f, f.p / f"extracao-parte-{nn}.md")
        return
    feitas = sorted(f.p.glob("extracao-parte-*.md"))
    print(f"Parte {nn} OK. Extrações prontas: {len(feitas)} de {f.n_partes()}.")
    if len(feitas) == f.n_partes():
        f.enviar("etapa-2.5", feitas + [f.p / "transcricao-preparada.md", f.p / "relatorio-preparacao.md",
                                      f.p / "participantes.md"] + f.roteiro(), "requisitos-2-5-reconciliacao")
        print("    Depois: python gemini/passo.py 2.5 resposta.txt")


def etapa25(f: Fluxo, a):
    texto = unico(extrair_arquivos(ler_respostas(a.args, f, "2.5")))
    (f.p / "rascunhos").mkdir(exist_ok=True)
    rasc = f.p / "rascunhos" / "extracao-reconciliada.md"
    rasc.write_text(texto, encoding="utf-8")
    if not resolver(f, rasc.relative_to(f.p), Path("extracao-reconciliada.md")):
        return
    cod, out = validar(f, ["--preparada", "transcricao-preparada.md",
                           "--sem-perda", "extracao-parte-*.md=>extracao-reconciliada.md", "extracao-reconciliada.md"],
                       "reconciliação + sem perda")
    if cod != 0:
        correcao(f, so_erros(out))
        descartar(f, f.p / "extracao-reconciliada.md")
        return
    f.enviar("etapa-3", [f.p / "extracao-reconciliada.md", f.p / "transcricao-preparada.md",
                       f.p / "relatorio-preparacao.md", f.p / "participantes.md"] + f.roteiro(),
             "requisitos-3-consolidacao")
    print("    Depois: python gemini/passo.py 3 resposta.txt")


def etapa3(f: Fluxo, a):
    texto = unico(extrair_arquivos(ler_respostas(a.args, f, "3")))
    (f.p / "rascunhos").mkdir(exist_ok=True)
    rasc = f.p / "rascunhos" / "consolidacao.json"
    rasc.write_text(texto, encoding="utf-8")
    try:
        import json
        json.loads(texto)
    except Exception as e:
        correcao(f, f"O JSON entregue é inválido ({e}). Verifique se a resposta foi cortada; "
                    "se foi, devolva o JSON completo e válido.")
        return
    if not resolver(f, rasc.relative_to(f.p), Path("consolidacao.json")):
        return
    cod, out = validar(f, ["--preparada", "transcricao-preparada.md", "consolidacao.json"], "consolidação")
    if cod != 0:
        correcao(f, so_erros(out))
        descartar(f, f.p / "consolidacao.json")
        return
    f.enviar("etapa-4", [f.p / "consolidacao.json", f.p / "transcricao-preparada.md", f.p / "participantes.md"],
             "requisitos-4-documento")
    print("    Depois: python gemini/passo.py 4 resposta.txt")


def etapa4(f: Fluxo, a):
    texto = unico(extrair_arquivos(ler_respostas(a.args, f, "4")))
    (f.p / "rascunhos").mkdir(exist_ok=True)
    rasc = f.p / "rascunhos" / "levantamento-requisitos.md"
    rasc.write_text(texto, encoding="utf-8")
    if not resolver(f, rasc.relative_to(f.p), Path("levantamento-requisitos.md")):
        return
    cod, out = validar(f, ["--preparada", "transcricao-preparada.md",
                           "--sem-perda", "extracao-parte-*.md=>extracao-reconciliada.md",
                           "extracao-reconciliada.md", "consolidacao.json", "levantamento-requisitos.md",
                           "--saida-relatorio", "validacao.md"], "cadeia completa")
    if cod != 0:
        correcao(f, so_erros(out))
        descartar(f, f.p / "levantamento-requisitos.md")
        return
    print(f"\n>>> PRONTO: {f.p / 'levantamento-requisitos.md'}  (validação em validacao.md)")
    r = subprocess.run([sys.executable, "-X", "utf8", str(RAIZ / "exportar_docx.py"), "levantamento-requisitos.md"],
                       cwd=f.p, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("    " + (r.stdout.strip() if r.returncode == 0 else "Word (.docx) não gerado: " + (r.stderr or r.stdout).strip()))
    print("    Revise começando pelo Anexo A.")


def status(f: Fluxo, a):
    itens = [("Etapa 0", f.saida / "blocos.json"), ("Skill 1 (junta)", f.p / "transcricao-preparada.md"),
             ("Checkpoint (fatias)", f.p / "fatias"), ("Skill 2.5", f.p / "extracao-reconciliada.md"),
             ("Skill 3", f.p / "consolidacao.json"), ("Skill 4", f.p / "levantamento-requisitos.md")]
    for rot, c in itens:
        print(f"[{'x' if c.exists() else ' '}] {rot}")
    if f.partes.exists():
        print(f"    Skill 1: {len(list((f.p / 'skill1').glob('preparada-parte-*.md')))} de {f.n_partes()} partes; "
              f"Skill 2: {len(list(f.p.glob('extracao-parte-*.md')))} de {f.n_partes()} partes")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("etapa", choices=["0", "1", "checkpoint", "2", "2.5", "3", "4", "status"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--pasta", default="execucao-gemini", help="pasta de trabalho (padrão: ./execucao-gemini)")
    ap.add_argument("--nome", help="nome da reunião (etapa 0)")
    a = ap.parse_args()
    minimo = {"0": 1, "1": 2, "2": 2, "2.5": 1, "3": 1, "4": 1}.get(a.etapa, 0)
    if len(a.args) < minimo:
        ap.error(f"a etapa {a.etapa} precisa de {minimo} argumento(s); veja o uso no topo do arquivo")
    f = Fluxo(Path(a.pasta).resolve())
    {"0": etapa0, "1": etapa1, "checkpoint": checkpoint, "2": etapa2, "2.5": etapa25,
     "3": etapa3, "4": etapa4, "status": status}[a.etapa](f, a)


if __name__ == "__main__":
    main()
