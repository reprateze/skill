#!/usr/bin/env python3
"""
gerar_habilidades.py — gera as 5 habilidades (skills, padrão SKILL.md) do Gemini a partir das skills originais (skill-*.txt).

As skills originais continuam sendo a fonte única: edite o skill-*.txt e rode este script de novo.
O que muda na versão Gemini:
  - o Gemini NÃO executa código: as instruções "rode python scripts/..." viram "o usuário roda no computador dele";
  - as evidências são SEMPRE escritas como trecho literal ({{...}} / {"trecho": ...}): o resolvedor roda localmente;
  - entra um bloco "Como você trabalha nesta habilidade" (anexos, ciclo de correção, formato da resposta);
  - a Skill 1 processa uma parte por mensagem (o passo.py junta as partes).

Se um trecho que o script precisa adaptar não existir mais na skill, ele para com erro (não gera habilidade quebrada).

Uso:  python gemini/gerar_habilidades.py
      grava gemini/habilidades/<nome>/SKILL.md; envie cada pasta em Gemini > Habilidades > Criar > Enviar.
      O mesmo SKILL.md também serve como skill do Claude.
"""

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = Path(__file__).resolve().parent

# arquivo da skill -> (nome da habilidade em kebab-case, rótulo, entradas a anexar, arquivos da resposta)
GEMS = [
    ("skill-preparacao.txt", "requisitos-1-preparacao", "Requisitos 1 · Preparação",
     "`parte-NN.md` (uma parte por mensagem; opcional: roteiro e glossário)",
     ["transcricao-preparada-parte-NN.md", "relatorio-preparacao-parte-NN.md"]),
    ("skill-extracao.txt", "requisitos-2-extracao", "Requisitos 2 · Extração",
     "`transcricao-preparada-parte-NN.md`, `relatorio-preparacao.md`, `participantes.md` e o roteiro",
     ["extracao-parte-NN.md"]),
    ("skill-reconciliacao.txt", "requisitos-2-5-reconciliacao", "Requisitos 2.5 · Reconciliação",
     "todas as `extracao-parte-NN.md`, `transcricao-preparada.md`, `relatorio-preparacao.md`, `participantes.md` e o roteiro",
     ["extracao-reconciliada.md"]),
    ("skill-consolidacao-criterios-de-aceite.txt", "requisitos-3-consolidacao", "Requisitos 3 · Consolidação",
     "`extracao-reconciliada.md`, `transcricao-preparada.md`, `relatorio-preparacao.md`, `participantes.md` e o roteiro",
     ["consolidacao.json"]),
    ("skill-estruturar-doc.txt", "requisitos-4-documento", "Requisitos 4 · Documento padrão",
     "`consolidacao.json`, `transcricao-preparada.md` e `participantes.md`",
     ["levantamento-requisitos.md"]),
]

# Gatilho da descrição: o Gemini escolhe a habilidade pela descrição, então cada uma diz
# QUANDO usar (pelo tipo de anexo e pelo pedido) e quando NÃO usar.
QUANDO = {
    "requisitos-1-preparacao": "Etapa 1 (Preparação) do fluxo de requisitos. Use quando o anexo for uma 'Transcrição base' "
        "(parte-NN.md, com blocos [T-XXX]) e o pedido for preparar/limpar a parte. NÃO use para extrair regras.",
    "requisitos-2-extracao": "Etapa 2 (Extração) do fluxo de requisitos. Use só quando o anexo for uma 'Transcrição preparada' "
        "(transcricao-preparada-parte-NN.md) e o pedido for extrair a parte. NÃO use com 'Transcrição base' nem para preparar.",
    "requisitos-2-5-reconciliacao": "Etapa 2.5 (Reconciliação) do fluxo de requisitos. Use só quando os anexos forem as "
        "extracao-parte-NN.md e o pedido for reconciliar/juntar as partes.",
    "requisitos-3-consolidacao": "Etapa 3 (Consolidação) do fluxo de requisitos. Use só quando o anexo for a "
        "extracao-reconciliada.md e o pedido for consolidar em requisitos e critérios de aceite (JSON).",
    "requisitos-4-documento": "Etapa 4 (Documento padrão) do fluxo de requisitos. Use só quando o anexo for o "
        "consolidacao.json e o pedido for gerar o documento de levantamento de requisitos.",
}


MODO_GEM = """
# Como você trabalha nesta habilidade ({nome})
- Você roda como habilidade do Gemini e **não executa código**. Os scripts do fluxo (`preparar_blocos.py`, `resolver_evidencias.py`, `validar_rastreabilidade.py`) são rodados pelo usuário no computador dele, entre as etapas, com o `passo.py`. Quando o texto abaixo citar um script, entenda que **o usuário** o roda.
- **Anexos desta etapa:** {entradas}. Use só o que foi anexado ou colado. Se faltar um arquivo obrigatório, diga qual e pare antes de começar.
- {evidencias}
- **Ciclo de correção:** se o usuário colar um relatório `Evidências não resolvidas` (do resolvedor) ou `Validação de rastreabilidade` (do validador), corrija **somente** os itens apontados, copiando os trechos literalmente da transcrição anexada, e devolva o **arquivo completo** de novo, no mesmo formato. Não resuma nem omita o que já estava certo.
- **Formato da resposta:** {formato} Nenhum texto antes dos blocos; depois deles, no máximo uma linha curta. Nunca abrevie linhas de tabela com `...` nem escreva "(demais itens iguais)".
- **Resposta longa demais:** se não couber numa resposta, pare ao fim de uma linha completa, feche o bloco de código e escreva `CONTINUA` fora dele. Quando o usuário disser "continue", abra um novo bloco (com a mesma linha `ARQUIVO:`) e siga exatamente da linha seguinte, sem repetir cabeçalho.
"""

EVID_SKILL1 = ("**IDs:** copie `[T-XXX]`, horário e falante exatamente como vieram na parte anexada. "
               "O validador do usuário compara cada bloco com a base.")
EVID_RESOLVEDOR = ("**Evidências novas:** escreva sempre como trecho literal (`{{trecho}}` no Markdown, "
                   "`{\"trecho\": \"...\"}` no JSON), nunca digite um `[T-XXX]` novo à mão: o resolvedor do usuário "
                   "põe o ID e o horário. Evidências que já vieram com `[T-XXX] [HH:MM:SS]` da etapa anterior "
                   "são copiadas como estão.")


def formato(arquivos):
    nomes = " e ".join(f"`{a}`" for a in arquivos)
    um = len(arquivos) == 1
    return (f"entregue {'o arquivo' if um else 'cada arquivo'} {nomes} em {'um bloco' if um else 'um bloco próprio'} "
            f"de código, com a linha `ARQUIVO: <nome>` logo antes do bloco (troque `NN` pelo número da parte).")


def trocar(texto, velho, novo, skill, regex=False):
    n = len(re.findall(velho, texto, re.M)) if regex else texto.count(velho)
    if n == 0:
        sys.exit(f"ERRO em {skill}: não achei o trecho a adaptar: {velho[:80]!r}. A skill mudou? Ajuste gerar_gems.py.")
    return re.sub(velho, novo, texto, flags=re.M) if regex else texto.replace(velho, novo)


def adaptar(texto, skill):
    linhas = texto.split("\n")
    out = []
    pular = False
    for i, l in enumerate(linhas):
        if pular:
            pular = False
            continue
        # "Se o ambiente executar código, rode ..." (com ou sem o comando na linha seguinte)
        if re.match(r"^- Se o ambiente executar código", l):
            if i + 1 < len(linhas) and re.match(r"^\s+`python", linhas[i + 1]):
                pular = True
            continue
        if l.startswith("- **Sem ambiente de código:**"):
            continue
        if re.match(r"^\s+`python scripts/", l):  # linha só com o comando
            if out and out[-1].endswith(":"):
                sufixo = "." if "rode o resolvedor" in out[-1] else " (o usuário roda o resolvedor no computador dele)."
                out[-1] = out[-1][:-1] + sufixo
            continue
        if l.startswith("  (o `--parte` limita"):
            continue
        out.append(l)
    t = "\n".join(out)
    t = t.replace("- Depois rode o resolvedor, que troca", "- Depois o usuário roda o resolvedor, que troca")
    t = re.sub(r"\s*e rode `python scripts/[^`]*`", " (o usuário roda o resolvedor no computador dele)", t)
    t = re.sub(r"Corrija o trecho e rode de novo\.|corrija e rode de novo\.",
               "O usuário cola o relatório na conversa: corrija só esses trechos e devolva o arquivo completo.", t)
    return t


def especificos(t, skill):
    if skill == "skill-preparacao.txt":
        t = trocar(t, r"^- \*\*Se receber a transcrição bruta\*\*.*$",
                   "- **Se receber a transcrição bruta** (sem IDs `[T-XXX]`): não processe. Peça ao usuário para rodar "
                   "`python gemini/passo.py 0 <arquivo>` e anexar o `parte-NN.md` gerado. **Nunca numere blocos manualmente.**",
                   skill, regex=True)
        t = trocar(t, r"^- Ao final, entregue \*\*um único\*\*.*$",
                   "- Nesta habilidade, processe **uma parte por mensagem** e entregue os dois arquivos **daquela parte**: "
                   "`transcricao-preparada-parte-NN.md` (com o cabeçalho copiado da parte) e `relatorio-preparacao-parte-NN.md`. "
                   "O `passo.py` do usuário junta as partes num único `transcricao-preparada.md` e num único `relatorio-preparacao.md`.",
                   skill, regex=True)
        t = trocar(t, "Entregue dois blocos em Markdown:",
                   "Entregue dois blocos em Markdown (nesta habilidade: `transcricao-preparada-parte-NN.md` e "
                   "`relatorio-preparacao-parte-NN.md`, cada um precedido da linha `ARQUIVO: <nome>`):", skill)
    if skill == "skill-extracao.txt":
        t = trocar(t, "- **Entrada principal:** `transcricao-preparada.md` (já revisada no checkpoint do analista)",
                   "- **Entrada principal:** `transcricao-preparada.md` (já revisada no checkpoint do analista; nesta "
                   "habilidade você recebe só o trecho da parte, `transcricao-preparada-parte-NN.md`)", skill)
    return t


def yaml_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main():
    pasta = SAIDA / "habilidades"
    for arq, nome_skill, rotulo, entradas, saidas in GEMS:
        txt = (RAIZ / arq).read_text(encoding="utf-8")
        descricao, resto = txt.split("\n", 1)
        resto = adaptar(especificos(resto, arq), arq)
        if "python scripts/" in resto or "ambiente executar código" in resto:
            sys.exit(f"ERRO em {arq}: sobrou instrução de rodar código: {re.findall(r'.*(?:python scripts/|ambiente executar).*', resto)[:2]}")
        etapa = rotulo.split(" · ")[0].replace("Requisitos ", "")
        desc = f"{QUANDO[nome_skill]} {descricao.strip()}"
        bloco = MODO_GEM.format(nome=rotulo, entradas=entradas, formato=formato(saidas),
                                evidencias=EVID_SKILL1 if arq == "skill-preparacao.txt" else EVID_RESOLVEDOR)
        final = f"---\nname: {nome_skill}\ndescription: {yaml_str(desc)}\n---\n{bloco}{resto}"
        (pasta / nome_skill).mkdir(parents=True, exist_ok=True)
        (pasta / nome_skill / "SKILL.md").write_text(final, encoding="utf-8")
        print(f"OK  habilidades/{nome_skill}/SKILL.md ({len(final):>6} caracteres; descrição {len(desc)})  <- {arq}")


if __name__ == "__main__":
    main()
