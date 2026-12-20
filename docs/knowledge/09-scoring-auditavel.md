# 09 — Scoring auditável

**Em uma frase:** a nota de risco é uma soma de regras escritas em um arquivo, e qualquer pessoa consegue refazer a conta.

## O problema concreto

"Este contrato tem risco 40." A primeira pergunta de quem recebe isso é "por quê?". Se a resposta for "o modelo achou", ninguém pode contestar, corrigir nem confiar.

## O conceito

- **Score por regras:** cada condição vale pontos definidos por alguém. É transparente, e tão bom quanto as regras.
- **Score estatístico:** um modelo aprende os pesos a partir de casos passados com desfecho conhecido. Pode acertar mais, mas precisa desses dados e é mais difícil de explicar.
- **Explicabilidade:** poder dizer quais fatores levaram ao resultado, e quanto cada um pesou.
- **Reprodutibilidade:** a mesma entrada com as mesmas regras dá o mesmo resultado, hoje e daqui a um ano.
- **Calibração:** verificar se "risco alto" corresponde de fato a mais problemas. Regra explicável não é regra calibrada.

## Como foi aplicado aqui

**O LLM extrai, a regra pontua.** O modelo diz se a cláusula existe. Quanto custa a falta dela está em `config/score_nda.yaml`.

**O texto livre do modelo fica de fora** (`src/capivara/servicos/score.py:281`). No teste real, a mesma cláusula de rescisão recebeu alerta em dois de cinco contratos. Se isso pontuasse, contratos iguais teriam notas diferentes.

**O breakdown sempre fecha a conta.** Quando um teto corta a soma, entra uma linha negativa (`src/capivara/servicos/score.py:216`). Somar as linhas da dimensão dá exatamente o risco mostrado, e há um teste para isso.

**Vale a pior parte, não a soma** (`src/capivara/servicos/score.py:162`). Com soma, um contrato de cinco empresas pareceria mais arriscado só por ter cinco empresas.

**Pesos renormalizados.** Faltam as dimensões judicial e de sanções. Contá-las como zero diria "sem processos", quando a verdade é "não verificado". Os pesos são divididos só entre as dimensões presentes, e as ausentes são listadas.

**Uma dimensão limpa não pode baixar a nota** (`src/capivara/servicos/score.py:174`). Quando as sanções entraram, a média simples passou a diluir as outras: um contrato sem nenhuma cláusula cairia de 67 para 43 só por a empresa não estar numa lista de punidos. A consulta de sanções só entra na média se aumentar a nota, e `pesos_usados` mostra se ela entrou.

**Um fato, uma linha** (`src/capivara/servicos/score.py:253`). O mesmo processo costuma gerar vários registros no CEIS. Cada cadastro cobra uma vez, pela sanção mais grave, e o fator diz quantos registros havia.

**Cada score leva a versão e o hash das regras** (`src/capivara/servicos/score.py:130`). Mudou o arquivo, mudou o hash. Assim dá para saber com quais regras um score antigo foi calculado.

**Erro no arquivo impede o cálculo.** Uma chave digitada errada ou uma cláusula sem pontos falha ao carregar (`src/capivara/servicos/score.py:29`). Ignorar em silêncio tiraria uma regra do ar sem ninguém notar.

## Alternativas e por que não

- **Pedir a nota ao LLM:** simples, mas varia entre execuções e a justificativa vem depois da nota.
- **Treinar um modelo:** exigiria milhares de contratos com desfecho conhecido, que não existem aqui.
- **Pontos no código Python:** funcionaria, mas quem entende de contrato não conseguiria revisar nem mudar.
- **Motor de regras pronto:** útil com centenas de regras. Aqui são dezesseis.

## O que o mercado pergunta

**Como explicar o score a quem foi avaliado?** Pelo breakdown: regra, fator, pontos e fonte. O art. 20 da LGPD dá direito a pedir revisão de decisão automatizada e informação sobre os critérios.

**Como garantir reprodutibilidade?** Regras versionadas com hash, nenhuma chamada a LLM no cálculo e ordem fixa das linhas.

**O que a média ponderada esconde?** Um fator gravíssimo. Uma empresa baixada na Receita põe a dimensão cadastral em 100, mas, se as cláusulas estiverem perfeitas, o composto fica em 33, que seria faixa média. Por isso há uma `faixa_minima` no YAML: esse fator leva a faixa a pelo menos "alto", sem mexer na nota, e o resultado diz qual regra agiu.

**Como saber se o score é bom?** Comparando com decisões de especialistas em contratos reais. Os pontos daqui foram estimados e não passaram por isso.

## Armadilhas do dia a dia

- **Ponto flutuante na fronteira.** Com as duas dimensões em 60, a média pode dar 60,00000000000001 e cair em "alto". O valor é arredondado antes de classificar (`src/capivara/servicos/score.py:209`).
- **O hash muda sem a regra mudar.** O Git no Windows pode trocar as quebras de linha do arquivo. Por isso elas são igualadas antes do hash.
- **Dado ausente que melhora a nota.** "Não consegui verificar" precisa custar algo, senão a falha vira vantagem.
- **Comparar scores de versões diferentes.** O número parece o mesmo tipo de coisa, e não é. O mesmo vale entre um contrato com empresa e outro só com pessoas físicas.

## Para ir além

- Cynthia Rudin, *Stop Explaining Black Box Machine Learning Models for High Stakes Decisions*: o argumento a favor de modelos interpretáveis.
- LGPD, art. 20: revisão de decisões automatizadas.
- *What Every Programmer Should Know About Floating-Point Arithmetic* (floating-point-gui.de): a origem do 60,00000000000001.
