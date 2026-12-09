#!/usr/bin/env python3
"""
preparar_blocos.py — Etapa 0 (determinística) do fluxo de Requisitos e QA.

Converte a transcrição bruta da reunião (VTT do Teams, DOCX do Teams ou texto)
em blocos de fala com IDs fixos [T-XXX] e horário de início [HH:MM:SS].
Os IDs gerados aqui são a referência oficial de rastreabilidade: as skills
seguintes NUNCA renumeram, apenas citam.

Saídas (na pasta --saida):
  transcricao-base.md   -> entrada da Skill 1 (um bloco por linha)
  blocos.json           -> base para o validador (validar_rastreabilidade.py)
  participantes.md      -> tabela para o analista confirmar papel/área de cada pessoa
  partes/parte-NN.md    -> recortes de ~20 min (entre blocos) para Skills 1 e 2

Uso:
  python preparar_blocos.py reuniao.vtt --saida saida/
  python preparar_blocos.py reuniao.docx --saida saida/ --partes-min 15 --max-bloco-seg 120

Sem dependências externas (somente biblioteca padrão do Python 3.8+).
"""

import argparse
import html
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SEM_NOME = "Participante não identificado"

# ---------------------------------------------------------------- utilidades


def para_segundos(t: str) -> float:
    """Aceita HH:MM:SS(.mmm), H:MM:SS, MM:SS(.mmm), M:SS e vírgula decimal."""
    t = t.strip().replace(",", ".")
    partes = t.split(":")
    try:
        nums = [float(p) for p in partes]
    except ValueError:
        raise ValueError(f"horário inválido: {t!r}")
    if len(nums) == 3:
        h, m, s = nums
    elif len(nums) == 2:
        h, (m, s) = 0, nums
    else:
        raise ValueError(f"horário inválido: {t!r}")
    return h * 3600 + m * 60 + s


def para_hhmmss(seg) -> str:
    if seg is None:
        return ""
    seg = int(seg)  # descarta milissegundos
    return f"{seg // 3600:02d}:{seg % 3600 // 60:02d}:{seg % 60:02d}"


def limpar_espacos(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- leitores

RE_CUE = re.compile(
    r"^\s*(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3}|\d{1,2}:\d{2}:\d{2})\s*-->\s*"
    r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3}|\d{1,2}:\d{2}:\d{2})"
)
RE_VOZ = re.compile(r"<v(?:\.[^\s>]+)?\s+((?:<[A-Z][A-Z0-9_]*>|[^<>])+)>(.*?)(?:</v>|$)", re.S)
RE_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
# Preserva marcadores do Presidio (<PERSON>, <EMAIL> ...) ao remover tags de estilo
RE_MARCADOR = re.compile(r"<([A-Z][A-Z0-9_]*)>")


def remover_tags_preservando_marcadores(s: str) -> str:
    s = RE_MARCADOR.sub(lambda m: f"\x00{m.group(1)}\x01", s)
    s = RE_TAG.sub("", s)
    s = s.replace("\x00", "<").replace("\x01", ">")
    return html.unescape(s)


def ler_vtt(texto: str):
    """Lê WEBVTT (Teams). Retorna lista de (inicio_seg, fim_seg, falante, fala)."""
    eventos = []
    linhas = texto.splitlines()
    i = 0
    while i < len(linhas):
        m = RE_CUE.match(linhas[i])
        if not m:
            i += 1
            continue
        ini, fim = para_segundos(m.group(1)), para_segundos(m.group(2))
        i += 1
        corpo = []
        while i < len(linhas) and linhas[i].strip() != "" and not RE_CUE.match(linhas[i]):
            corpo.append(linhas[i])
            i += 1
        bruto = "\n".join(corpo)
        vozes = RE_VOZ.findall(bruto)
        if vozes:
            for nome, fala in vozes:
                fala = limpar_espacos(remover_tags_preservando_marcadores(fala))
                if fala:
                    eventos.append((ini, fim, limpar_espacos(nome), fala))
        else:
            fala = limpar_espacos(remover_tags_preservando_marcadores(bruto))
            nome, fala = separar_nome_dois_pontos(fala)
            if fala:
                eventos.append((ini, fim, nome or SEM_NOME, fala))
    return eventos


# Nome do falante: começa com letra, marcador (<PERSON>, [REDACTED]) ou "+" (participante por telefone: "+55 11 3456-7812")
RE_NOME_DP = re.compile(r"^([A-ZÀ-ÚÇ<\[+][\wÀ-ÿ<>\[\]\.\-'+ ]{0,60}?)\s*(?:\(([^)]{1,40})\))?\s*:\s+(.+)$")


def separar_nome_dois_pontos(linha: str):
    """'Nome: fala' -> (Nome, fala). Evita confundir horário com nome."""
    m = RE_NOME_DP.match(linha)
    if m and not re.match(r"^\d", m.group(1)):
        nome = m.group(1).strip()
        if m.group(2):
            nome = f"{nome} ({m.group(2).strip()})"
        return nome, m.group(3).strip()
    return None, linha


T = r"\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?"
# [00:01:02] Nome: fala  |  00:01:02 Nome: fala  |  00:01:02 - Nome: fala
RE_LINHA_T_NOME = re.compile(rf"^\s*\[?({T})\]?\s*[-–—]?\s*(.+?)\s*:\s+(.+)$")
# Nome (00:01:02): fala  |  Nome [00:01:02]: fala
RE_LINHA_NOME_T = re.compile(rf"^\s*(.+?)\s*[\(\[]({T})[\)\]]\s*:\s*(.+)$")
# Cabeçalho do DOCX do Teams: "Nome Sobrenome   0:03" (fala na(s) linha(s) seguinte(s))
RE_CAB_NOME_T = re.compile(rf"^\s*(.+?)\s{{1,}}({T})\s*$")
RE_CAB_T_NOME = re.compile(rf"^\s*\[?({T})\]?\s+(.+?)\s*$")
# Google Meet: horário sozinho numa linha a cada ~5 min; as falas seguintes vêm como "Nome: fala"
RE_SO_HORARIO = re.compile(rf"^\s*\[?({T})\]?\s*$")
# Linhas de sistema do Meet que não são fala (fim da reunião, rodapé)
RE_SISTEMA = re.compile(
    r"^(a reunião terminou após|meeting ended after|esta transcrição editável foi gerada|"
    r"this editable transcript was computer generated)", re.I)


def ler_linhas(linhas, avisos):
    """Lê texto simples / parágrafos de DOCX. Retorna eventos (ini, fim, falante, fala)."""
    # DOCX antigo do Stream: blocos no estilo VTT dentro do documento
    if any(RE_CUE.match(l) for l in linhas[:200]):
        return ler_vtt("\n".join(linhas))

    eventos = []
    atual = None  # [ini, falante, [falas]]
    preambulo = []

    def fechar():
        nonlocal atual
        if atual and atual[2]:
            eventos.append((atual[0], None, atual[1], limpar_espacos(" ".join(atual[2]))))
        atual = None

    tem_horario = any(RE_LINHA_T_NOME.match(x.strip()) or RE_LINHA_NOME_T.match(x.strip())
                      or RE_CAB_NOME_T.match(x.strip()) for x in linhas)
    # Formato Google Meet: só marcas de horário soltas, falas sem horário
    marcas_meet = not tem_horario and any(RE_SO_HORARIO.match(x) for x in linhas)
    hora_marca = None  # última marca de horário vista (Meet)
    for bruta in linhas:
        l = bruta.strip()
        if not l:
            continue
        # Eventos de sistema do Teams ("Fulano parou a transcrição") e do Meet (rodapé): não são falas
        if re.search(r"\b(parou|iniciou|interrompeu|retomou) a (transcri|grava)", l, re.I) or RE_SISTEMA.match(l):
            avisos.append(f"Evento de sistema ignorado (não é fala): {l[:100]}")
            continue
        if marcas_meet:
            m = RE_SO_HORARIO.match(l)
            if m:
                hora_marca = para_segundos(m.group(1))
                continue
        m = RE_LINHA_T_NOME.match(l)
        if m and not re.match(rf"^{T}$", m.group(2)):
            fechar()
            eventos.append((para_segundos(m.group(1)), None, m.group(2).strip(), m.group(3).strip()))
            continue
        m = RE_LINHA_NOME_T.match(l)
        if m:
            fechar()
            eventos.append((para_segundos(m.group(2)), None, m.group(1).strip(), m.group(3).strip()))
            continue
        m = RE_CAB_NOME_T.match(l)
        if m and len(m.group(1)) <= 60 and ":" not in m.group(1) and not m.group(1)[0].isdigit():
            fechar()
            atual = [para_segundos(m.group(2)), m.group(1).strip(), []]
            continue
        m = RE_CAB_T_NOME.match(l)
        if m and len(m.group(2)) <= 60 and ":" not in m.group(2) and len(m.group(2).split()) <= 6:
            fechar()
            atual = [para_segundos(m.group(1)), m.group(2).strip(), []]
            continue
        if atual is not None:
            atual[2].append(l)
            continue
        nome, fala = separar_nome_dois_pontos(l)
        if nome and tem_horario and not eventos:
            preambulo.append(l)  # ex.: "Duração: 1h 52m", "Participantes: ..." antes da 1ª fala
        elif nome and not tem_horario:
            eventos.append((hora_marca, None, nome, fala))
        elif nome and eventos:
            ini, fim, n, f = eventos[-1]
            eventos[-1] = (ini, fim, n, f + " " + l)  # linha sem horário no meio: continuação
        elif nome:
            eventos.append((None, None, nome, fala))
        elif eventos:
            # continuação da fala anterior (texto quebrado em várias linhas)
            ini, fim, n, f = eventos[-1]
            eventos[-1] = (ini, fim, n, f + " " + l)
        else:
            preambulo.append(l)
    fechar()
    if marcas_meet:
        avisos.append(
            "Formato Google Meet: a origem só marca o horário a cada ~5 min. Cada bloco recebe a última marca "
            "antes dele, ou seja, o horário indica 'a partir de' (a fala real pode ser até ~5 min depois)."
        )
    if preambulo:
        avisos.append(
            f"{len(preambulo)} linha(s) antes da primeira fala foram tratadas como cabeçalho "
            f"do arquivo e não entraram nos blocos: {' | '.join(preambulo[:5])}"
            + (" ..." if len(preambulo) > 5 else "")
        )
    return eventos


def paragrafos_docx(caminho: Path):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(caminho) as z:
        xml = z.read("word/document.xml")
    raiz = ET.fromstring(xml)
    pars = []
    for p in raiz.iter(f"{ns}p"):
        partes = []
        for n in p.iter():
            if n.tag == f"{ns}t" and n.text:
                partes.append(n.text)
            elif n.tag in (f"{ns}tab",):
                partes.append("   ")
            elif n.tag in (f"{ns}br", f"{ns}cr"):
                partes.append("\n")
        texto = "".join(partes)
        pars.extend(texto.split("\n"))
    return pars


# ---------------------------------------------------------------- montagem


RE_SALA = re.compile(r"\b(sala|room|reuni[aã]o|audit[oó]rio|meeting)\b", re.I)
FALANTES_COMPARTILHADOS = set()


def eh_compartilhado(nome: str) -> bool:
    return nome in FALANTES_COMPARTILHADOS or bool(RE_SALA.search(nome or ""))


def eh_marcador(nome: str) -> bool:
    return bool(re.fullmatch(r"\s*(<[A-Z][A-Z0-9_]*>|\[REDACTED\])\s*", nome or ""))


def juntar_em_blocos(eventos, max_seg, avisos):
    blocos = []
    ultimo_ini = None
    for ini, fim, falante, fala in eventos:
        if ini is not None and ultimo_ini is not None and ini < ultimo_ini:
            avisos.append(
                f"Horário fora de ordem na origem ({para_hhmmss(ini)} após {para_hhmmss(ultimo_ini)}); "
                f"mantida a ordem original do arquivo."
            )
        if ini is not None:
            ultimo_ini = ini
        b = blocos[-1] if blocos else None
        # Falante anonimizado (<PERSON>, [REDACTED]...) pode ser outra pessoa: nunca juntar.
        # Microfone de sala (várias pessoas no mesmo nome): também nunca juntar.
        mesmo = (b is not None and b["falante"] == falante
                 and not eh_marcador(falante) and not eh_compartilhado(falante))
        dentro_limite = (
            b is not None
            and (b["inicio_seg"] is None or ini is None or ini - b["inicio_seg"] < max_seg)
        )
        if mesmo and dentro_limite:
            b["texto"] = b["texto"] + " " + fala
            if fim is not None:
                b["fim_seg"] = fim
        else:
            blocos.append({"falante": falante, "inicio_seg": ini, "fim_seg": fim, "texto": fala})
    largura = 3 if len(blocos) <= 999 else 4
    for n, b in enumerate(blocos, 1):
        b["id"] = f"T-{n:0{largura}d}"
        b["inicio"] = para_hhmmss(b["inicio_seg"])
        b["fim"] = para_hhmmss(b["fim_seg"])
        b["texto"] = limpar_espacos(b["texto"])
    return blocos


def linha_bloco(b):
    h = f" [{b['inicio']}]" if b["inicio"] else ""
    return f"[{b['id']}]{h} {b['falante']}: {b['texto']}"


def cabecalho(nome_reuniao, blocos, titulo, extra=""):
    participantes = list(dict.fromkeys(b["falante"] for b in blocos))
    com_h = [b for b in blocos if b["inicio"]]
    dur = f"{com_h[0]['inicio']} a {com_h[-1]['inicio']}" if com_h else "sem horários na origem"
    return (
        f"# {titulo}\n"
        f"Reunião: {nome_reuniao}\n"
        f"Participantes: {', '.join(participantes)}\n"
        f"Duração: {dur}\n"
        f"Blocos: {len(blocos)} ({blocos[0]['id']} a {blocos[-1]['id']})\n"
        f"{extra}"
        f"<!-- IDs [T-XXX] gerados por script. Não renumerar, não juntar nem dividir blocos. -->\n\n"
    )


def gravar(saida: Path, nome_reuniao, blocos, avisos, partes_min):
    saida.mkdir(parents=True, exist_ok=True)

    corpo = "\n\n".join(linha_bloco(b) for b in blocos) + "\n"
    (saida / "transcricao-base.md").write_text(
        cabecalho(nome_reuniao, blocos, "Transcrição base") + corpo, encoding="utf-8"
    )

    dados = {
        "reuniao": nome_reuniao,
        "total_blocos": len(blocos),
        "avisos": avisos,
        "blocos": [
            {k: b[k] for k in ("id", "inicio", "fim", "falante", "texto")} for b in blocos
        ],
    }
    (saida / "blocos.json").write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")

    participantes = list(dict.fromkeys(b["falante"] for b in blocos))
    linhas = [
        "# Participantes — confirmar papel/área antes da Skill 2",
        f"Reunião: {nome_reuniao}",
        "",
        "| Nome (como na transcrição) | Nº de blocos | Papel / Área (preencher) |",
        "|---|---|---|",
    ]
    for p in participantes:
        n = sum(1 for b in blocos if b["falante"] == p)
        linhas.append(f"| {p} | {n} | A confirmar |")
    (saida / "participantes.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")

    # partes de ~N minutos, sempre cortando entre blocos
    pasta_partes = saida / "partes"
    pasta_partes.mkdir(exist_ok=True)
    for antigo in pasta_partes.glob("parte-*.md"):
        antigo.unlink()
    partes, atual, ini_parte = [], [], None
    limite = partes_min * 60
    max_blocos_sem_h = 150
    for b in blocos:
        s = b["inicio_seg"]
        if atual and (
            (s is not None and ini_parte is not None and s - ini_parte >= limite)
            or (s is None and len(atual) >= max_blocos_sem_h)
        ):
            partes.append(atual)
            atual, ini_parte = [], None
        if ini_parte is None:
            ini_parte = s
        atual.append(b)
    if atual:
        # sobra pequena no final (ex.: falas depois do encerramento) vai para a parte anterior
        if partes and len(atual) < 10:
            partes[-1].extend(atual)
        else:
            partes.append(atual)
    for n, p in enumerate(partes, 1):
        extra = f"Parte: {n} de {len(partes)}\n"
        (pasta_partes / f"parte-{n:02d}.md").write_text(
            cabecalho(nome_reuniao, p, "Transcrição base — parte", extra)
            + "\n\n".join(linha_bloco(b) for b in p) + "\n",
            encoding="utf-8",
        )
    return len(partes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entrada", help="arquivo .vtt, .docx, .txt ou .md")
    ap.add_argument("--saida", default="saida", help="pasta de saída (padrão: saida/)")
    ap.add_argument("--nome-reuniao", help="nome da reunião (padrão: nome do arquivo)")
    ap.add_argument("--max-bloco-seg", type=int, default=120,
                    help="tempo máximo de um bloco ao juntar falas seguidas da mesma pessoa (padrão: 120)")
    ap.add_argument("--partes-min", type=int, default=20, help="tamanho de cada parte em minutos (padrão: 20)")
    ap.add_argument("--falante-compartilhado", action="append", default=[], metavar="NOME",
                    help="nome de falante usado por várias pessoas (microfone de sala); nunca juntar suas falas. "
                         "Nomes com 'Sala', 'Room' ou 'Reunião' já são tratados assim.")
    a = ap.parse_args()

    FALANTES_COMPARTILHADOS.update(a.falante_compartilhado)
    entrada = Path(a.entrada)
    if not entrada.exists():
        sys.exit(f"Arquivo não encontrado: {entrada}")
    avisos = []
    ext = entrada.suffix.lower()
    if ext == ".docx":
        eventos = ler_linhas(paragrafos_docx(entrada), avisos)
    else:
        texto = entrada.read_text(encoding="utf-8-sig", errors="replace")
        if ext == ".vtt" or texto.lstrip().startswith("WEBVTT"):
            eventos = ler_vtt(texto)
        else:
            eventos = ler_linhas(texto.splitlines(), avisos)

    if not eventos:
        sys.exit("Nenhuma fala reconhecida. Confira o formato do arquivo.")
    if all(e[0] is None for e in eventos):
        avisos.append("A origem não tem horários: os blocos saem sem [HH:MM:SS] (não inventar horários).")
    anon = sorted({e[2] for e in eventos if eh_marcador(e[2])})
    if anon:
        avisos.append(
            f"Nome de falante anonimizado na origem ({', '.join(anon)}): não dá para saber se é a mesma pessoa, "
            "então essas falas não foram juntadas. Prefira pseudônimos consistentes no Presidio "
            "(ex.: PESSOA_01) ou anonimize depois deste script."
        )
    comp = sorted({e[2] for e in eventos if eh_compartilhado(e[2])})
    if comp:
        avisos.append(
            f"Falante compartilhado (microfone de sala): {', '.join(comp)}. Várias pessoas falam com esse nome, "
            "então as falas não foram juntadas. Confirme quem é quem no participantes.md."
        )
    sem_nome = sum(1 for e in eventos if e[2] == SEM_NOME)
    if sem_nome:
        avisos.append(f"{sem_nome} fala(s) sem nome de falante na origem: marcadas como '{SEM_NOME}'.")

    blocos = juntar_em_blocos(eventos, a.max_bloco_seg, avisos)
    n_partes = gravar(Path(a.saida), a.nome_reuniao or entrada.name, blocos, avisos, a.partes_min)

    print(f"OK: {len(eventos)} falas -> {len(blocos)} blocos ({blocos[0]['id']} a {blocos[-1]['id']}), "
          f"{n_partes} parte(s). Saída em {a.saida}/")
    for av in avisos:
        print(f"AVISO: {av}")


if __name__ == "__main__":
    main()
