# Notas didáticas

Cada nota explica um conceito a partir de um problema real deste projeto: o que é, como foi aplicado, o que foi descartado e o que costumam perguntar em entrevista.

As notas citam o código por arquivo e linha. `tests/test_knowledge.py` confere essas referências, para que elas não envelheçam em silêncio.

## Por onde começar

Leia a [00](00-por-que-fatia-vertical.md) primeiro: ela explica por que o projeto tem esta forma. Depois, escolha uma trilha.

**Engenharia de IA** é a pergunta central do projeto: dá para confiar no que o modelo extrai?

1. [06 — Grounding e alucinação](06-grounding-e-alucinacao.md)
2. [07 — Extração estruturada](07-extracao-estruturada.md)
3. [13 — Testando um sistema com LLM](13-testando-sistema-com-llm.md)
4. [12 — Humano no circuito e auditoria](12-human-in-the-loop-e-auditoria.md), que fecha o assunto: o que fazer quando a verificação falha

**Segurança e privacidade** mostra como guardar contratos de terceiros e como apagá-los de verdade.

1. [03 — Criptografia em envelope](03-criptografia-envelope.md)
2. [04 — Dados pessoais, hash e LGPD](04-pii-hash-e-lgpd.md)

**Sistema** segue a ordem em que o código foi construído.

1. [01 — Configuração e os doze fatores](01-configuracao-e-doze-fatores.md)
2. [02 — Modelagem e migração](02-modelagem-e-migracao.md)
3. [05 — Portas e adaptadores](05-portas-e-adaptadores.md)
4. [08 — Integração com API externa](08-integracao-com-api-externa.md)
5. [09 — Scoring auditável](09-scoring-auditavel.md)
6. [10 — Datas e estado provisório](10-datas-e-estado-provisorio.md)
7. [11 — Assincronia e máquina de estados](11-assincronia-e-maquina-de-estados.md)
8. [12 — Humano no circuito e auditoria](12-human-in-the-loop-e-auditoria.md)

**Com pouco tempo?** Leia 06, 09 e 12. Juntas, elas explicam por que o score pode ser contestado.

## Da nota ao código

| Nota | Pergunta que ela responde | Código |
|---|---|---|
| [00](00-por-que-fatia-vertical.md) | Por que não começar pela base completa? | `src/capivara/db/models.py` |
| [01](01-configuracao-e-doze-fatores.md) | Onde ficam os segredos? | `src/capivara/settings.py` |
| [02](02-modelagem-e-migracao.md) | Como o banco recusa um estado errado? | `src/capivara/db/models.py`, `migrations/versions` |
| [03](03-criptografia-envelope.md) | Por que uma chave por contrato? | `src/capivara/crypto/envelope.py`, `src/capivara/crypto/keys.py`, `src/capivara/servicos/expurgo.py` |
| [04](04-pii-hash-e-lgpd.md) | Como reconhecer um CPF sem guardá-lo? | `src/capivara/crypto/pii.py`, `tests/test_privacidade.py` |
| [05](05-portas-e-adaptadores.md) | Como trocar de LLM ou de storage sem mexer no resto? | `src/capivara/adapters/blob.py`, `src/capivara/adapters/extrator.py`, `src/capivara/llm/provedor.py` |
| [06](06-grounding-e-alucinacao.md) | Como saber se o modelo inventou? | `src/capivara/servicos/ancoragem.py`, `src/capivara/servicos/texto.py` |
| [07](07-extracao-estruturada.md) | Como obter dados, e não texto? | `src/capivara/llm/esquema.py`, `src/capivara/llm/prompt.py`, `src/capivara/servicos/conferencia.py` |
| [08](08-integracao-com-api-externa.md) | O que "não sei" significa quando a API cai? | `src/capivara/adapters/brasilapi.py`, `src/capivara/servicos/validacao.py` |
| [09](09-scoring-auditavel.md) | Como explicar uma nota de risco? | `src/capivara/servicos/score.py`, `config/score_nda.yaml` |
| [10](10-datas-e-estado-provisorio.md) | O que fazer com uma data que ninguém confirmou? | `src/capivara/servicos/alertas.py` |
| [11](11-assincronia-e-maquina-de-estados.md) | O que responder quando a análise demora? | `src/capivara/servicos/pipeline.py`, `src/capivara/api/rotas.py`, `src/capivara/main.py` |
| [12](12-human-in-the-loop-e-auditoria.md) | Quando chamar uma pessoa, e o que registrar? | `src/capivara/servicos/revisao.py` |
| [13](13-testando-sistema-com-llm.md) | Como testar o que muda a cada resposta? | `tests/avaliacao.py`, `tests/medicao.py`, `tests/test_live.py`, `tests/test_fixtures_gravadas.py` |

O porquê de cada decisão, com data e número, está no [documento de design](../superpowers/specs/2026-11-30-capivara-fatia-vertical-design.md).
