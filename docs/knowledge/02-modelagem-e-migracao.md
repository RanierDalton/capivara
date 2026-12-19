# 02 — Modelagem e migração

**Em uma frase:** o schema deve tornar difícil gravar um estado errado, e toda mudança nele deve ser um passo versionado e reversível.

## O problema concreto

O modelo original ligava o score de risco apenas à parte (a empresa). Só que a mesma empresa pode assinar dois contratos, um bem redigido e outro sem cláusula de rescisão. Com o score preso à parte, o segundo cálculo se misturaria ao primeiro, e não haveria como dizer de qual contrato veio o número.

## O conceito

- **Normalização:** cada fato mora em um lugar só. A pergunta útil é "este valor é propriedade de quê?". Risco contratual é propriedade do contrato; situação cadastral é propriedade da parte.
- **Chave estrangeira (FK):** o banco garante que a referência existe.
- **Enum e `CHECK`:** o banco recusa valores fora do conjunto, mesmo que a aplicação tenha bug.
- **`jsonb`:** para dado de formato variável que se lê inteiro. Não substitui coluna para o que se filtra ou se valida.
- **Mutável ou append-only:** `status` muda no lugar, porque só o valor atual interessa. O histórico de score só recebe linhas novas, porque o passado é evidência.
- **Migração aditiva:** acrescentar tabela ou coluna nula não quebra o código em execução. Renomear ou remover quebra.

## Como foi aplicado aqui

**Score com dono certo.** `ScoreRisco` (`src/capivara/db/models.py:156`) tem `contrato_id` obrigatório e `parte_id` opcional.

**Regra de privacidade no banco.** Nome de empresa é público; nome de pessoa física é cifrado. A regra é um `CHECK` (`src/capivara/db/models.py:84`):

```python
"tipo_pessoa = 'PJ' OR nome_razao_social IS NULL"
```

Um bug no pipeline gera erro, em vez de um nome em claro gravado em silêncio.

**Append-only com ordem confiável.** O score corrente é a linha mais recente. No Postgres, `now()` devolve a hora de início da transação, então dois scores gravados juntos empatariam. A coluna usa `clock_timestamp()` (`src/capivara/db/models.py:173`), e `test_scores_da_mesma_transacao_tem_ordem` prova a diferença.

**Saída do modelo preservada.** `CampoExtraido` (`src/capivara/db/models.py:108`) separa `valor_extraido` de `valor_corrigido`. Corrigir não apaga o que o LLM disse.

**Downgrade que limpa tudo.** O Alembic gera a migração comparando modelos e banco, mas não remove os tipos enum no downgrade. O teste `test_downgrade_limpa_tudo` reprovou a versão gerada, e o `DROP TYPE` foi acrescentado à mão em `migrations/versions/0001_inicial.py:199`.

## Alternativas e por que não

- **Guardar a extração inteira em um `jsonb`:** menos tabelas, mas a revisão humana precisa apontar para um campo específico, e os trechos são cifrados individualmente.
- **Texto com `CHECK` no lugar de enum nativo:** mais fácil de alterar depois. O enum nativo aparece como tipo no banco; em troca, remover um valor exige recriar o tipo, como faz o downgrade de `migrations/versions/0006_revisao_das_partes.py`.
- **`Base.metadata.create_all()`:** dispensa o Alembic, mas não sabe alterar um banco que já tem dados.
- **SQLite nos testes:** dispensaria o Docker, mas não tem `jsonb`, enum nativo nem `clock_timestamp()`. Os testes validariam outro banco.

## O que o mercado pergunta

**Quando usar `jsonb`?** Quando o formato varia e o dado é lido inteiro, como o `breakdown` do score e a resposta bruta da BrasilAPI. Se virar filtro frequente, vira coluna.

**Como remover uma coluna sem derrubar o sistema?** Em etapas: o código para de ler, para de escrever, e só então a migração remove. É o padrão *expand and contract*.

**FK cria índice?** No Postgres, não. O helper `fk` (`src/capivara/db/models.py:42`) cria o índice junto, porque quase toda consulta busca por contrato.

## Armadilhas do dia a dia

- Confiar no autogenerate sem ler. Ele não detecta renomeação: gera remoção e criação, o que perde os dados.
- Modelo e migração divergirem em silêncio. `test_migracao_e_modelos_nao_divergem` compara os dois a cada execução.
- Constraint sem nome, que nenhuma migração futura consegue citar. Daí a `naming_convention` em `src/capivara/db/base.py:12`.
- Append-only só por convenção. Hoje nada no banco impede um `UPDATE` em `scores_risco`; a garantia é do código e dos testes.

## Para ir além

- Documentação do Alembic, *Auto Generating Migrations*: a lista do que ele detecta e do que não detecta.
- Documentação do PostgreSQL, *Date/Time Functions*: a diferença entre `now()`, `statement_timestamp()` e `clock_timestamp()`.
- *Designing Data-Intensive Applications*, Martin Kleppmann: os capítulos 2 (modelos de dados) e 4 (evolução de schema).
