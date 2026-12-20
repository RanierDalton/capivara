# 00 — Por que começar por uma fatia vertical

**Em uma frase:** construir primeiro um caminho fino que atravessa o sistema inteiro, em vez de uma camada completa de cada vez.

## O problema concreto

O roadmap do Capivara tem agenda, dashboard, módulo de RH e due diligence. Tudo isso depende de uma pergunta sem resposta: dá para extrair prazos, valores e cláusulas de um NDA com confiabilidade suficiente para alguém agir em cima? Se a resposta for não, qualquer infraestrutura construída antes foi desperdício.

## O conceito

Um sistema pode ser cortado em dois sentidos:

- **Horizontal (scaffold):** primeiro todo o banco, depois toda a API, depois toda a fila. Cada camada fica completa, mas nada funciona de ponta a ponta até o fim.
- **Vertical:** um único caso de uso passa por todas as camadas. Cada camada fica mínima, mas o resultado já roda.

A fatia vertical serve para **atacar o risco primeiro**. Risco é o que pode invalidar o projeto, não o que dá mais trabalho. Aqui, criar tabelas é trabalhoso e previsível; a qualidade da extração é incerta.

Dois termos próximos que convém separar:

- **Spike:** experimento descartável para responder uma dúvida técnica. O código vai para o lixo, a resposta fica.
- **YAGNI** (*you aren't gonna need it*): não construir o que nenhum requisito atual pede.

A fatia vertical não é um spike: o código fica, com testes e migração.

## Como foi aplicado aqui

O corte aparece no schema. O modelo completo prevê `consentimentos` e `processos_judiciais`, e nenhuma delas existe. A `sancoes` veio depois, com a consulta ao CEIS e ao CNEP. O teste `test_tabelas_diferidas_nao_existem`, em `tests/test_schema.py`, torna essa ausência uma decisão verificada.

Ao mesmo tempo, `ScoreRisco` (`src/capivara/db/models.py:177`) já tinha as colunas `score_judicial` e `score_sancoes`, nulas na Fase 0. A de sanções passou a ser usada sem migração. É uma exceção consciente ao YAGNI: o breakdown precisa declarar quais dimensões faltaram, e a ausência faz parte do resultado.

**A resposta, até aqui.** Com a fatia pronta, o modelo acertou todos os campos em seis NDAs fictícios, duas vezes cada. O caminho técnico funciona. Se ele aguenta contratos reais, longos e mal digitalizados, ainda não foi medido.

## Alternativas e por que não

- **Scaffold completo (Celery, CI, todas as tabelas):** deixaria a base mais arrumada, mas terminaria sem responder nenhuma pergunta de produto.
- **Spike em notebook:** responderia mais rápido se a extração funciona. Não mostraria se funciona junto com criptografia, revisão humana e score, que é onde o produto se diferencia.

## O que o mercado pergunta

**Como você decide por onde começar um projeto novo?** Pelo risco que pode invalidá-lo. No Capivara era a extração pelo LLM, então a primeira entrega já passa por ela.

**Fatia vertical não gera retrabalho?** Gera algum. O custo é aceitável quando as mudanças são aditivas, e por isso os nomes de tabela já seguem o modelo completo.

**Qual a diferença para um MVP?** MVP valida valor com usuário. A fatia valida que o caminho técnico existe. Esta nem tem tela.

## Armadilhas do dia a dia

- Chamar de fatia vertical uma camada só. Se não vai da entrada à saída, não é.
- Cortar segurança por ser "só a primeira versão". Dados reais gravados em claro não se consertam com uma migração: continuam nos backups.
- Não escrever o que ficou de fora. Sem a lista de não-objetivos, a ausência parece esquecimento.

## Para ir além

- *The Pragmatic Programmer*, Hunt e Thomas: o capítulo sobre *tracer bullets*, a mesma ideia com outro nome.
- *User Story Mapping*, Jeff Patton: como escolher a fatia a partir do percurso do usuário.
- Spec deste projeto, §3 e §6.1: os não-objetivos e a comparação feita na decisão.
