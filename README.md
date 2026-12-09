# Skills-Task

Gera o documento de levantamento de requisitos a partir da transcrição de uma reunião (Google Meet ou Teams).
Quem extrai as regras é um modelo de linguagem (hoje o Gemini, com habilidades). Quem confere são scripts Python locais.

O ponto central é a rastreabilidade. O modelo nunca escreve o ID de uma fala: ele copia o trecho literal entre `{{ }}`.
O `resolver_evidencias.py` procura esse trecho na transcrição e troca por `[T-034] [00:05:00]`. Se o trecho não existe, a etapa
é reprovada e sai uma mensagem de correção para devolver ao modelo. Assim, toda regra do documento final aponta para uma fala real.

## Etapas

| # | Quem faz | O que faz |
|---|---|---|
| 0 | script | `preparar_blocos.py` numera as falas (`[T-001]`, horário, falante) e divide a reunião em partes de ~20 min |
| 1 | Gemini | Preparação: tira ruído sem mudar o sentido, marca termos duvidosos com `[VERIFICAR]` |
| ✓ | analista | Checkpoint: confirma os termos e o papel de cada participante |
| 2 | Gemini | Extração de regras, dúvidas e cenários de teste, uma parte por vez |
| 2.5 | Gemini | Reconciliação: liga correções e complementos entre partes |
| 3 | Gemini | Consolidação em JSON: requisitos funcionais e não funcionais, critérios de aceite, pendências |
| 4 | Gemini | Documento padrão em Markdown, convertido para Word |

Depois de cada etapa do Gemini rodam o resolvedor e o `validar_rastreabilidade.py`, que confere IDs, horários, números,
negações, citações literais e se alguma evidência se perdeu entre uma etapa e a seguinte.

As instruções de cada etapa estão nos arquivos `skill-*.txt` (fonte única). O `gemini/gerar_habilidades.py` gera a partir
deles as habilidades do Gemini em `gemini/habilidades/`.

## Os scripts

O fluxo depende de três scripts. Os outros são a forma de usá-los com o Gemini.

| Script | Papel | Sem ele |
|---|---|---|
| `preparar_blocos.py` | Numera as falas e divide a reunião em partes | não existe `[T-034]`, então as evidências não têm onde se apoiar |
| `resolver_evidencias.py` | Troca `{{trecho}}` por ID e horário | o documento sai com `{{...}}` no lugar das referências e o fluxo não fecha |
| `validar_rastreabilidade.py` | Confere a cadeia inteira | o fluxo roda, mas não há como saber se algo foi inventado ou perdido sem reler a reunião |

Os dois primeiros são necessários para o fluxo funcionar; o validador é necessário para confiar no resultado.

Os de apoio:

- `gemini/passo.py` chama os três na ordem certa entre as etapas do Gemini e monta as pastas com o que anexar;
- `painel/painel.py` é a interface no navegador por cima do `passo.py`;
- `exportar_docx.py` converte o documento final para Word;
- `gemini/gerar_habilidades.py` regera as habilidades do Gemini quando um `skill-*.txt` muda.

Se o fluxo passar a rodar em outro modelo, ou automatizado por API, os três principais continuam iguais e só a camada de apoio muda.

### Por que scripts, e não só a IA

O modelo é bom em interpretar: perceber que uma fala é uma regra, que duas pessoas discordam, que algo dito 20 minutos depois
corrige o que veio antes. Numerar, procurar texto exato, contar e comparar listas longas sem esquecer nada é trabalho para código.

Pedir à IA o número da fala é pedir que ela invente um número plausível; copiar a frase é fácil para ela, e achar essa frase
no texto é trivial para o script. Pedir que ela revise o próprio trabalho repete os pontos cegos de quem escreveu, enquanto o
validador confere as 156 evidências da reunião de teste em um segundo, sempre do mesmo jeito. Nos testes ele pegou 7 de 7 erros
plantados na preparação e 13 de 13 nas etapas seguintes, inclusive um "não" apagado de uma regra.

O limite: os scripts conferem forma e literalidade, não sentido. Se o modelo resumir uma regra com o sentido trocado mas citar a
fala certa, a citação passa. Por isso existem o checkpoint do analista e o Anexo A do documento.

## Como usar

Precisa de Python 3.10 ou mais novo. Não há dependências externas.

### Painel no navegador (recomendado)

No Windows, dois cliques em `Iniciar-Painel.bat`; no Linux, `./iniciar-painel.sh`.
O painel abre em `http://127.0.0.1:8765` e só escuta na própria máquina. Em cada etapa ele mostra qual habilidade chamar,
quais arquivos anexar no Gemini e o pedido para colar; depois recebe a resposta e mostra se passou na conferência.
O passo a passo está em [`painel/LEIA-ME.md`](painel/LEIA-ME.md).

Para ver o fluxo sem usar o Gemini, crie uma análise com a reunião de exemplo: cada etapa ganha um botão que usa respostas
reais gravadas do Gemini, e o fluxo completo roda em cerca de 2 minutos.

### Linha de comando

O painel chama o `gemini/passo.py`, que também pode ser usado direto:

```bash
python gemini/passo.py 0 reuniao.txt --nome "Nome da reunião" --pasta execucoes/minha-reuniao
python gemini/passo.py 1 01 resposta-do-gemini.md --pasta execucoes/minha-reuniao
python gemini/passo.py checkpoint --pasta execucoes/minha-reuniao
# ... etapas 2, 2.5, 3 e 4; detalhes em gemini/COMO-USAR.md
```

O `.docx` final é gerado pelo `exportar_docx.py` com o LibreOffice ou, no Windows sem LibreOffice, pelo próprio Word.

## Resultado do teste

A reunião de teste está em `testes/reuniao-ruptura/`: fictícia, 37 minutos, 122 falas, 7 pessoas (duas dividindo o microfone
da sala) e armadilhas plantadas, como uma correção feita 20 minutos depois, um resumo final com o número errado, uma decisão
sem consenso e uma fala cortada por queda de conexão. O `GABARITO.md` foi escrito antes da execução e lista 46 itens esperados
e o que conta como invenção.

Rodando as etapas 0 a 4 no Gemini (dezembro de 2026):

- 46 de 46 itens do gabarito chegaram ao documento final;
- nenhuma invenção: nenhuma regra em aberto foi dada como decidida e nenhum número desconhecido foi preenchido;
- 156 evidências ligadas a falas, nenhuma perdida entre etapas, sem nenhuma volta de correção.

Ficou um desvio: uma regra com duas posições opostas saiu como "Em aberto" em vez de "Divergente".

## Limites conhecidos

- O teste usou uma reunião fictícia, com gabarito escrito por mim. Ainda falta medir com reunião real e longa, comparando
  com um documento feito à mão.
- O uso do Gemini é manual: uma conversa por etapa (7 para uma reunião de duas partes).
- O painel ainda não foi testado no Windows; a conversão para Word pelo Word via PowerShell nunca rodou.

## Estrutura

```
preparar_blocos.py          etapa 0
resolver_evidencias.py      troca {{trecho}} por [T-XXX] [horário]
validar_rastreabilidade.py  confere a cadeia inteira
exportar_docx.py            Markdown -> Word
skill-*.txt                 instruções de cada etapa (fonte única)
gemini/                     habilidades geradas, passo.py e guia
painel/                     painel local e dados da demonstração
testes/reuniao-ruptura/     reunião de teste, gerador e gabarito
```

Transcrições e execuções (`execucao*/`, `execucoes/`) ficam fora do repositório, pelo `.gitignore`.
