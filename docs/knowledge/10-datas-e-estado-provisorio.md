# 10 — Datas e estado provisório

**Em uma frase:** um alerta calculado sobre uma data que ninguém confirmou precisa dizer isso, e uma data que não existe não pode ser inventada.

## O problema concreto

O NDA vence em 30 de junho e renova sozinho, a menos que alguém avise com 60 dias de antecedência. Quem perde o dia 1º de maio fica preso por mais um período. O sistema precisa avisar a tempo, e a data veio de um LLM que pode ter errado.

## O conceito

- **Dado derivado:** é calculado a partir de outro. Se a origem muda, ele precisa ser refeito.
- **Estado provisório:** o resultado existe e pode ser mostrado, mas traz a marca de que sua origem não foi confirmada.
- **Aritmética de datas:** dias são regulares, meses não. "Um mês depois de 31 de janeiro" não tem resposta única.
- **Relógio como parâmetro:** uma função que pergunta "que dia é hoje?" por dentro dá resultado diferente a cada dia, e não dá para testar direito.

## Como foi aplicado aqui

**Três datas, três significados** (`src/capivara/servicos/alertas.py:19`). `data_limite` é o que vence. `data_alvo` é quando avisar. `hoje` é de quando se olha. Misturar as duas primeiras faria o aviso de denúncia sair no último dia do prazo.

**`hoje` é recebido, não consultado** (`src/capivara/servicos/alertas.py:28`). O mesmo teste passa hoje e daqui a dez anos.

**Provisório até a revisão.** Com `revisados=False`, o alerta nasce `provisorio`. Ele já aparece para a pessoa, e só vira `ativo` depois que ela confirma a data.

**Em cima da hora ainda avisa** (`src/capivara/servicos/alertas.py:87`). Um contrato enviado a 15 dias do fim já passou dos gatilhos de 90, 60 e 30 dias. Descartar os três em silêncio deixaria sem aviso justamente o caso mais urgente.

**Sem data, sem alerta.** "12 meses a contar da assinatura", sem data de assinatura, não gera nada (`src/capivara/servicos/alertas.py:69`). Um alerta com data inventada é pior que nenhum, porque parece confiável.

**O fim de um prazo em meses** (`src/capivara/servicos/alertas.py:52`). Vinte e quatro meses a partir de 1º de dezembro de 2026 terminam em 30 de novembro de 2028. O cálculo usa a véspera, que é como os contratos costumam escrever. A contagem legal pode dar um dia a mais, e errar para cedo custa menos.

**A origem do prazo é guardada.** Se o contrato não diz o prazo de denúncia, o padrão é de 30 dias, e `origem_prazo_aviso` registra `padrao`. Quem revisa sabe que aquele número não está no contrato.

## Alternativas e por que não

- **Esperar a revisão para calcular:** mais simples, mas um contrato parado na fila perderia prazos sem ninguém saber.
- **Calcular os alertas só na consulta:** evitaria dado derivado desatualizado. Guardados, eles podem ser buscados por data por um serviço de envio.
- **`dateutil.relativedelta`:** resolve meses com cuidado, mas 31 de janeiro mais um mês dá 28 de fevereiro, e a regra aqui precisava ser explícita.
- **Somar 30 dias por mês:** em 24 meses, o erro passa de uma semana.

## O que o mercado pergunta

**Como testar código que depende da data atual?** Passando a data como argumento, ou injetando um relógio. Trocar o relógio global do sistema nos testes funciona, mas esconde a dependência.

**O que fazer com dado derivado quando a origem muda?** Recalcular a partir da origem, em vez de ajustar o derivado. Aqui, a revisão gera os alertas de novo.

**Por que guardar o estado e não só esconder o dado duvidoso?** Porque a pessoa decide melhor sabendo que existe um prazo provável e que ele falta confirmar.

## Armadilhas do dia a dia

- **Fuso horário.** Às 22h no Brasil já é o dia seguinte em UTC. Quem chama a função precisa passar o dia no fuso do usuário.
- **Contrato já renovado.** Se a data de fim passou e havia renovação automática, o sistema não calcula o novo fim, e não há alerta. É uma limitação conhecida.
- **Dia útil.** Um prazo que termina no domingo pode ter efeito na sexta ou na segunda. O cálculo aqui usa dias corridos.
- **Ano bissexto.** 29 de fevereiro mais um ano não existe. Teste sempre esse caso.

## Para ir além

- Código Civil, art. 132: como a lei conta prazos em dias, meses e anos.
- Documentação do Python, módulo `datetime`: a diferença entre `date`, `datetime` e horário com fuso.
- Martin Fowler, *Temporal Patterns*: modelar dados que mudam com o tempo.
