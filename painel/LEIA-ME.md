# Painel de Requisitos: como usar

O painel é uma página no navegador que guia o fluxo inteiro: transcrição → habilidades do Gemini → documento em Word.
Ele roda **só no seu computador** (endereço `127.0.0.1`). Nada é enviado para fora, a não ser o que você mesmo anexar no Gemini.

## Instalação (uma vez, no Windows)
1. Instale o Python: https://www.python.org/downloads/ . Na primeira tela do instalador, marque **"Add python.exe to PATH"**.
2. Descompacte a pasta do projeto onde quiser (ex.: `Documentos\Skills-Task`).
3. No Gemini, crie as 5 habilidades: **Habilidades → Criar → Enviar** e escolha cada pasta de `gemini\habilidades\`
   (`requisitos-1-preparacao`, `requisitos-2-extracao`, `requisitos-2-5-reconciliacao`, `requisitos-3-consolidacao`, `requisitos-4-documento`).
4. Para o documento sair em Word, o painel usa o LibreOffice, se estiver instalado. Se não estiver, usa o próprio Word do Windows.

## Uso
1. Dois cliques em **`Iniciar-Painel.bat`**. Uma janela preta abre (deixe aberta) e o navegador abre o painel.
2. **+ Nova análise**: dê um nome e arraste a transcrição (.txt, .vtt ou .docx). O roteiro de perguntas é opcional.
3. Em cada etapa, o painel mostra 4 passos:
   1. abrir uma conversa **nova** no Gemini;
   2. anexar os arquivos listados (o botão abre a pasta para você arrastar);
   3. copiar e colar o pedido, por exemplo `@requisitos-2-extracao Extraia a parte 01`;
   4. arrastar de volta o(s) arquivo(s) que o Gemini gerou e clicar em **Conferir e seguir**.
4. O resultado da conferência aparece de três jeitos:
   - **Verde**: tudo certo, siga.
   - **Amarelo**: passou, mas um número ou um "não" aparece menos vezes que na fala original. Confira se era só repetição.
   - **Vermelho**: o Gemini citou algo que não está na transcrição. Clique em **Copiar mensagem de correção**, cole na **mesma** conversa do Gemini e traga a nova resposta.
5. **Checkpoint** (depois da Etapa 1): confirme os termos duvidosos e o papel de cada pessoa. O documento final cita papéis, não nomes.
6. No fim, clique em **Baixar em Word**. Revise começando pelo **Anexo A**.

## Demonstração (para mostrar ao time)
**+ Nova análise → Usar reunião de exemplo**. Em cada etapa aparece o botão **Usar a resposta gravada do Gemini**, que usa as respostas
reais que o Gemini deu para essa reunião fictícia. O fluxo inteiro roda em 2 minutos, sem precisar do Gemini.
Para mostrar uma etapa ao vivo, faça ela de verdade no Gemini e use o botão da gravação nas outras.

## Onde ficam os arquivos
Cada análise fica em `execucoes\<nome>\`. O documento final é `levantamento-requisitos.docx`. As respostas do Gemini ficam guardadas em `respostas\`.
