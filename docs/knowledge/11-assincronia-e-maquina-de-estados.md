# 11 — Assincronia e máquina de estados

**Em uma frase:** quando o trabalho demora, a API responde "recebi" na hora, trabalha depois e guarda no banco em que ponto está.

## O problema concreto

No teste real, o upload respondeu em 0,07 segundo e a análise levou 44. Se a resposta esperasse a análise, um navegador ou proxy poderia desistir no meio, e o usuário enviaria o arquivo de novo, pagando o modelo duas vezes.

## O conceito

- **202 Accepted:** "aceitei o pedido, mas ainda não terminei". O cabeçalho `Location` diz onde acompanhar.
- **Máquina de estados:** o contrato está sempre em um estado conhecido, e só algumas passagens são permitidas.
- **Idempotência:** repetir a operação não repete o efeito.
- **Validação na borda:** conferir a entrada antes de fazer qualquer coisa cara ou permanente.

```
recebido → processando → aguardando_revisao
    │           │                  │
    └───────────┴──→ erro          └→ concluido
```

Qualquer estado pode passar para `expurgado`, e de lá não se volta.

## Como foi aplicado aqui

**Conferir antes de gravar** (`src/capivara/api/rotas.py:55`). Assinatura `%PDF-`, tamanho e número de páginas são checados antes de gerar chave, gravar linha ou subir arquivo. Arquivo recusado não deixa rastro.

**Texto antes do modelo** (`src/capivara/servicos/pipeline.py:201`). Um PDF que nem o OCR consegue ler falha na leitura local, de graça. Se o modelo viesse antes, cada um custaria alguns centavos de dólar para terminar no mesmo erro.

**Pegar o trabalho num só comando** (`src/capivara/servicos/pipeline.py:154`). O `UPDATE ... WHERE status = 'recebido'` confere e muda o estado de uma vez. Se duas execuções chegarem juntas, só uma altera a linha, e a outra sai.

**Conferir de novo antes de gravar** (`src/capivara/servicos/pipeline.py:184`). O modelo leva dezenas de segundos, e nesse tempo o contrato pode ter sido apagado. O resultado só é gravado se o contrato ainda estiver em `processando`.

**Sem transação aberta durante a espera.** O pipeline grava, fecha, chama o modelo e abre outra transação. Segurar uma conexão por 44 segundos esgotaria o pool com poucos contratos.

**Resposta paga é guardada logo** (`src/capivara/servicos/pipeline.py:208`). O payload do modelo tem gravação própria. O resto vai numa transação só: ou entra tudo, ou nada.

**Blob antes do banco** (`src/capivara/servicos/pipeline.py:127`). Os dois não compartilham transação, então é preciso escolher qual sobra numa queda. Um arquivo sem linha no banco é ilegível, porque a chave não foi gravada. Uma linha sem arquivo seria um contrato quebrado.

**O que ficou pela metade vira erro** (`src/capivara/servicos/pipeline.py:171`). Na subida, o que estava em `recebido` ou `processando` passa para `erro`, e a pessoa envia de novo.

**Erro sem conteúdo** (`src/capivara/servicos/pipeline.py:166`). Falhas previstas têm mensagem segura. Das outras, o log guarda o tipo e o caminho no código, e nunca a mensagem, que pode citar o contrato.

**O PDF não toca o disco** (`src/capivara/main.py:38`). O Starlette grava uploads acima de 1 MB em arquivo temporário, em claro. Cifrar no banco e no blob não adiantaria nada. O limite foi elevado para manter o arquivo na memória, e a requisição grande demais é recusada antes de ser lida.

## Alternativas e por que não

- **Celery ou RabbitMQ:** a tarefa sobrevive a uma queda e há nova tentativa automática. São dois serviços a mais, e a Fase 0 tem um usuário.
- **Fila no próprio Postgres (`FOR UPDATE SKIP LOCKED`):** é o próximo passo natural, porque o `status` já está no banco.
- **Responder só no fim:** mais simples, mas depende de ninguém desistir por 44 segundos.
- **Retomar sozinho depois de uma queda:** se for o próprio arquivo que derruba o processo, ele cairia para sempre, pagando o modelo a cada vez.

## O que o mercado pergunta

**`BackgroundTasks` ou fila?** `BackgroundTasks` roda no mesmo processo da API: se ele cai, a tarefa se perde. Serve quando perder é tolerável e visível. Para volume, nova tentativa ou vários servidores, use fila.

**Como garantir que uma tarefa rode uma vez só?** Não se garante a entrega única. Garante-se que repetir não causa dano, com uma mudança de estado condicional.

**Como manter banco e storage consistentes?** Escolhendo a ordem em que a falha é inofensiva e limpando o que sobra. Transação distribuída raramente compensa.

## Armadilhas do dia a dia

- **Dois processos da API.** `encerrar_interrompidos` supõe um só. Com `--workers 2`, um processo que reinicia encerraria as análises do outro.
- **Verificar antes de gravar não basta para evitar o envio duplicado.** Dois envios do mesmo PDF ao mesmo tempo passam os dois pela consulta. Quem decide é o índice único no banco, e o perdedor apaga o arquivo que já tinha posto no blob (D42, `src/capivara/servicos/pipeline.py:135`).
- **`async def` com código bloqueante** trava o servidor inteiro. As rotas são `def` comuns, e o FastAPI as executa em threads.
- **Confiar no nome ou no tipo do arquivo.** Quem envia escolhe os dois. O conteúdo é que decide.
- **API sem login.** Ela só deve escutar em `127.0.0.1`. Mesmo assim, um site aberto no navegador poderia tentar alcançá-la, e por isso só nomes de host locais são aceitos (`src/capivara/main.py:71`).

## Para ir além

- RFC 9110, seção 15.3.3: o significado do status 202.
- Documentação do FastAPI, *Background Tasks*: traz o aviso sobre quando trocar por Celery.
- Documentação do Postgres, `SELECT ... FOR UPDATE SKIP LOCKED`: a base de filas no banco.
- Chris Richardson, *Transactional Outbox*: como publicar mensagens sem divergir do banco.
