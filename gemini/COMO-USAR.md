# Fluxo de requisitos com habilidades do Gemini

O modelo roda no Gemini (5 habilidades, uma por etapa). Os scripts rodam no seu computador, entre uma etapa e outra, pelo `passo.py`.
(Os Gems saem do Gemini em 17/12/2026 nas contas pessoais; no Workspace, não antes de 01/03/2027. Por isso o fluxo usa habilidades.)

## 1. Criar as habilidades (uma vez)
Gemini → Habilidades → Criar → Enviar. Envie **uma pasta por vez** de `gemini/habilidades/`:

- `requisitos-1-preparacao/`
- `requisitos-2-extracao/`
- `requisitos-2-5-reconciliacao/`
- `requisitos-3-consolidacao/`
- `requisitos-4-documento/`

Cada pasta tem um `SKILL.md` (nome em kebab-case + descrição no cabeçalho), como o Gemini pede. O mesmo arquivo também serve como skill do Claude.

- Use o modelo mais forte disponível (Pro / com raciocínio). O modelo rápido tende a resumir e "consertar" fala.
- **Mudou uma skill?** Edite o `skill-*.txt` original na raiz, rode `python gemini/gerar_habilidades.py` e envie a pasta de novo.

## 2. Rodar uma reunião
Rode os comandos na pasta do projeto (`~/Documentos/Projetos-pessoais/Skills-Task`). No fish, para colar direto da área de transferência: `wl-paste | python gemini/passo.py ... -`

Em cada etapa: abra uma **conversa nova**, chame a habilidade **pelo nome com @** (ex.: `@requisitos-1-preparacao Prepare a parte 01`; sem o @ o Gemini pode escolher a habilidade errada), anexe os arquivos da pasta `enviar/` indicada pelo `passo.py` e copie a resposta inteira (botão copiar).

| Passo | Habilidade | O que fazer |
|---|---|---|
| 0 | (terminal) | `python gemini/passo.py 0 reuniao.txt --nome "Nome da reunião"` (se tiver roteiro, salve como `execucao-gemini/roteiro.md` **antes**) |
| 1 | requisitos-1-preparacao | **Uma parte por mensagem**: anexe `enviar/etapa-1/parte-01.md`, "Prepare a parte 01" → `wl-paste \| python gemini/passo.py 1 01 -` (repita por parte; na última ele junta tudo) |
| ✔ | (você) | Checkpoint: resolva os `[VERIFICAR]` em `transcricao-preparada.md`, preencha `participantes.md` → `python gemini/passo.py checkpoint` |
| 2 | requisitos-2-extracao | **Conversa nova por parte**: anexe `enviar/etapa-2-parte-01/`, "Extraia a parte 01" → `wl-paste \| python gemini/passo.py 2 01 -` |
| 2.5 | requisitos-2-5-reconciliacao | Anexe `enviar/etapa-2.5/` → `wl-paste \| python gemini/passo.py 2.5 -` |
| 3 | requisitos-3-consolidacao | Anexe `enviar/etapa-3/` → `wl-paste \| python gemini/passo.py 3 -` |
| 4 | requisitos-4-documento | Anexe `enviar/etapa-4/` → `wl-paste \| python gemini/passo.py 4 -` → `levantamento-requisitos.md` |

## Quando der erro
O `passo.py` grava `correcao.txt` e já copia o texto para a área de transferência. **Cole na mesma conversa**, pegue a nova resposta e rode o mesmo comando de novo. Esse ciclo é normal: é o resolvedor e o validador fazendo o papel de trava.

## Resposta cortada
Se o Gemini escrever `CONTINUA`, diga "continue", salve cada resposta num arquivo e passe todos: `python gemini/passo.py 3 r1.txt r2.txt`.

`python gemini/passo.py status` mostra em que etapa você está.
