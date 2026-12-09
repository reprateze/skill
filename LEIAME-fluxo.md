# Fluxo de Requisitos e QA: ordem de execução

| # | Etapa | Entrada | Saída |
|---|---|---|---|
| 0 | Script `preparar_blocos.py` | Transcrição bruta (VTT, DOCX ou TXT) | `transcricao-base.md`, `blocos.json`, `participantes.md`, `partes/parte-NN.md` |
| 1 | Skill 1: Preparação | `transcricao-base.md` (ou as partes) | `transcricao-preparada.md`, `relatorio-preparacao.md` |
| ✔ | Validador | base + preparada + relatório | `validacao.md` |
| 👤 | **Checkpoint do analista (~5 min)** | Checklist do relatório | `[VERIFICAR]` resolvidos como `[CONFIRMADO: ...]`; papéis preenchidos em `participantes.md` |
| 2 | Skill 2: Extração (uma vez por parte) | preparada (intervalo da parte), relatório, participantes, roteiro | rascunho com `{{trecho}}` → **resolvedor** → `extracao-parte-NN.md` |
| 2.5 | Skill 2.5: Reconciliação | todas as `extracao-parte-NN.md` + roteiro | rascunho → **resolvedor** → `extracao-reconciliada.md` |
| 3 | Skill 3: Consolidação | `extracao-reconciliada.md` | rascunho → **resolvedor** → `consolidacao.json` |
| 4 | Skill 4: Documento padrão (entrada da Spike e das OS) | `consolidacao.json` | `levantamento-requisitos.md` |
| ✔ | Validador | base + preparada + saídas 2 a 4 | `validacao.md` |
| 👤 | Revisão do analista | Anexo A do documento, depois o restante | Documento padrão aprovado, segue para Spike → OS Data Lake → OS Interact |

## Comandos

```bash
# Etapa 0
python scripts/preparar_blocos.py reuniao.vtt --saida saida/
#   opções: --partes-min 20 (tamanho das partes)  --max-bloco-seg 120 (junção de falas)
#           --falante-compartilhado "Nome" (microfone de sala; nomes com Sala/Room/Reunião já são detectados)

# Skills 2, 2.5 e 3: o modelo escreve as evidências como {{trecho literal}} e o resolvedor põe ID e horário
python scripts/resolver_evidencias.py rascunho-parte-02.md --base transcricao-preparada.md \
  --parte saida/partes/parte-02.md --saida extracao-parte-02.md
#   código 1 = trecho não encontrado/ambíguo: a saída não é gravada e o relatório diz o que corrigir
#   (no pipeline: devolver o relatório ao modelo, corrigir o rascunho e rodar de novo)

# Depois da Skill 1
python scripts/validar_rastreabilidade.py --base saida/blocos.json \
  --preparada transcricao-preparada.md --relatorio-preparacao relatorio-preparacao.md

# Depois das Skills 2 a 4 (pode rodar a cada etapa ou tudo no final)
python scripts/validar_rastreabilidade.py --base saida/blocos.json --preparada transcricao-preparada.md \
  --sem-perda 'extracao-parte-*.md=>extracao-reconciliada.md' \
  extracao-parte-*.md extracao-reconciliada.md consolidacao.json levantamento-requisitos.md \
  --saida-relatorio validacao.md
```

**Por que o resolvedor:** copiar ID é onde o modelo mais erra; copiar um trecho da fala ele faz bem. E como o trecho precisa existir na transcrição, citação inventada não passa.

O validador termina com código 1 quando encontra erro, então dá para usar como trava num pipeline. Ele aponta:
- **Erros:** ID inexistente, horário trocado, citação que não existe na fala, número, negação ou marcador que sumiu, bloco removido sem registro, valor fora das listas fechadas, item sem evidência no JSON e evidência perdida entre as partes e a reconciliação (`--sem-perda`).
- **Avisos:** possível reescrita, citação de bloco removido, linha sem evidência e requisito sem critério de aceite.

## Presidio
- Rode o Presidio **antes** do script ou configure-o para trocar o nome de cada falante por um pseudônimo fixo (`PESSOA_01`, `PESSOA_02`). Se todos os falantes virarem `<PERSON>`, o script não junta as falas deles, mas a autoria de cada fala se perde.
- Use o glossário do cliente como **lista de exceções** do Presidio, para que nomes de sistemas, produtos e códigos não sejam trocados por `<LOCATION>`, `<PERSON>` ou `<PHONE_NUMBER>`.

## Listas fechadas usadas de ponta a ponta
- **Status da regra:** Definida · Provisória · Divergente · Em aberto
- **Tipo de pendência:** Pendência · Dúvida · Divergência · Risco · Lacuna de fala · Termo a verificar · Recomendação
- **Cobertura do roteiro:** Respondida · Parcial · Não abordada
- **Escopo:** Escopo previsto · Fora do roteiro · Fase 2 · Fora do escopo · Já encaminhado/esclarecido
- **Categoria de RNF:** Origem e camadas · Campos e chaves · Qualidade e retenção · Governança e homologação · Disponibilidade · Desempenho · Volumetria · Auditoria · Integração · Segurança · Contingência · Usabilidade · Infraestrutura
- **Situação (Skill 4):** Definido · Disponível · Parcial · Indisponível · Pendente de validação · Não verificado

## Gabarito para medir a qualidade
Separe 2 ou 3 reuniões em que o analista já fez o documento à mão. A cada mudança nas skills, rode o fluxo nessas reuniões e compare três números:
1. **Requisitos do gabarito capturados**, que mede o quanto o fluxo encontrou;
2. **Itens sem base na reunião**, que mede o quanto ele inventou;
3. **Erros do validador.**
