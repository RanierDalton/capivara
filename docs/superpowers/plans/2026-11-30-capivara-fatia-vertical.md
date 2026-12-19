# Capivara — Fatia vertical (Fase 0) — Plano de implementação

> **Concluído em 2026-12-19.** As 13 tarefas foram feitas. Onde o código difere deste plano, vale o design, em D21 a D31.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Um NDA em PDF entra pela API e sai um registro persistido com partes, campos extraídos ancorados no documento, validação cadastral, score de risco auditável e alertas de prazo — sem dado sensível legível em repouso.

**Architecture:** FastAPI recebe o upload, cifra o PDF com uma DEK por contrato e o manda ao blob store; um `BackgroundTask` roda o pipeline de oito passos (texto → extração via Claude → ancoragem → validação cadastral → cláusulas → score → alertas → status). Adapters (`BlobStore`, `KeyProvider`, extrator LLM, BrasilAPI) ficam atrás de Protocols, para que os testes injetem fakes e a suíte rode sem rede nem token.

**Tech Stack:** Python 3.12 (uv), FastAPI, Pydantic v2, SQLAlchemy 2.0 + Alembic, Postgres 16, MinIO (S3 via boto3), Anthropic SDK (`claude-opus-5-5`), pypdf, cryptography (AES-256-GCM), httpx, pytest + respx + reportlab.

**Spec:** [`docs/superpowers/specs/2026-11-30-capivara-fatia-vertical-design.md`](../specs/2026-11-30-capivara-fatia-vertical-design.md)

## Global Constraints

- Python **3.12** fixado no `pyproject.toml` (`requires-python = ">=3.12,<3.13"`). O interpretador do sistema é 3.14.4 e não deve ser usado.
- Modelo LLM: exatamente `claude-opus-5-5`. Chamadas usam `client.beta.messages.create()` (D22) com `fallbacks="default"` e `betas=["server-side-fallback-2026-07-01"]`.
- As colunas `score_*` guardam **risco** (0 = limpo, 100 = pior), não saúde — D1 do spec.
- Pesos da Fase 0: `risco_composto = 0.333 × risco_cadastral + 0.667 × risco_contratual`, renormalizados de 0,15/0,30 sobre 0,45 (D2). `risco_judicial` e `risco_sancoes` ficam `NULL`.
- Faixas: baixo `< 30`; médio `30 ≤ x ≤ 60`; alto `60 < x ≤ 85`; crítico `> 85` (D12).
- Toda penalidade vem de `config/score_nda.yaml`. Nenhum número de score hard-coded em código Python.
- Cifrado em repouso (D15): PDF, `texto_gabarito`, `trecho_fonte`, `valor_extraido`, `valor_corrigido`, payload bruto do LLM, `valor_antes`/`valor_depois`, `risco_detectado`, nome de pessoa física. CPF nunca tem coluna própria — só `cpf_mascarado` e `cpf_hash`.
- Em claro: CNPJ, razão social, datas, score, breakdown, nomes de cláusula.
- `scores_risco` é append-only. Correção gera linha nova; `UPDATE` nessa tabela é bug.
- Todo payload com score carrega `aviso` fixo de triagem automatizada (D10).
- Commits em português, prefixo convencional (`feat:`, `test:`, `chore:`).
- **Este é um projeto de portfólio e de estudo de fundamentos de AI Engineer.** Cada tarefa entrega, junto com o código, a nota didática correspondente em `docs/knowledge/` — ver a seção "Documentação didática". Tarefa sem a nota não está concluída.

## Review Focus

Classes de entrada que o spec implica e nenhuma tarefa exercita por si. Cada linha ganhou teste na tarefa indicada.

1. **Arquivo que não é PDF** (`.exe` renomeado, PDF truncado) → `400` com motivo, nada persistido, nenhum blob órfão. → Tarefa 9.
2. **PDF acima do limite do provedor de LLM** (Anthropic: 23 MB de PDF, que viram 32 MB em base64, ou 600 páginas; Gemini: 50 MB ou 1.000 páginas) → rejeitado na entrada com motivo explícito, não estourando no meio do pipeline depois de gastar token. → Tarefa 9.
3. **CNPJ em formatos variados e CNPJ alfanumérico** (formato vigente desde 2026, com letras nas doze primeiras posições) → normalizado e validado; CNPJ alfanumérico não pode ser tratado como inválido. → Tarefa 6.
4. **Vigência sem data base calculável** ("12 (doze) meses a contar da assinatura", sem data de assinatura no documento) → campo fica sem `data_alvo`, marcado para revisão; o sistema não inventa data nem gera alerta a partir de data imaginada. → Tarefas 5 e 8.
5. **KEK ausente, vazia ou trocada** → falha explícita na subida ou na leitura, nunca gravação em claro silenciosa nem exceção genérica de biblioteca. → Tarefa 2.

---

## Documentação didática (`docs/knowledge/`)

O projeto é de estudo. As notas em `docs/knowledge/` são o material de consulta: explicam o conceito, mostram onde ele aparece no código deste repositório, e registram a decisão de design — inclusive as alternativas recusadas, que é o que entrevista costuma cobrar.

**Regra de execução:** cada tarefa ganha, imediatamente antes do seu step de commit, um step a mais — *"Escrever a(s) nota(s) didática(s) desta tarefa, conforme a tabela, usando o template"* — e o `git add` do commit passa a incluir `docs/knowledge/`.

**Template obrigatório de cada nota:**

```markdown
# <NN> — <Título>

**Em uma frase:** <o que é, sem jargão>

## O problema concreto
<o problema do Capivara que puxou esse conceito; sem o problema, o conceito não cola>

## O conceito
<explicação dos fundamentos, do zero, com o vocabulário correto>

## Como foi aplicado aqui
<arquivo:linha, trecho curto de código, e o porquê daquela forma>

## Alternativas e por que não
<as opções descartadas, com o trade-off real — não "era pior">

## O que o mercado pergunta
<2 a 4 perguntas de entrevista sobre isso, com resposta curta ancorada neste código>

## Armadilhas do dia a dia
<o que quebra em produção e não aparece em tutorial>

## Para ir além
<2 ou 3 referências, com uma linha dizendo o que ler em cada uma>
```

**Mapa nota → tarefa:**

| Nota | Tema central | Tarefa |
|---|---|---|
| `00-por-que-fatia-vertical.md` | fatia vertical vs scaffold, YAGNI, atacar o risco primeiro, o que é um spike | 1 |
| `01-configuracao-e-doze-fatores.md` | 12-factor, segredo fora do código, por que travar Python 3.12 e não usar o 3.14 do sistema | 1 |
| `02-modelagem-e-migracao.md` | normalização, FK, enum, `jsonb`, migração aditiva, append-only vs mutável, e por que amarrar score à parte era bug | 1 |
| `03-criptografia-envelope.md` | DEK/KEK, AES-256-GCM, AEAD, nonce, por que não ECB/CBC, crypto-shredding, papel de um KMS | 2 |
| `04-pii-hash-e-lgpd.md` | hash vs HMAC, pepper vs salt, anonimização vs pseudonimização, minimização, art. 20 e direito à explicação, retenção | 2, 11 |
| `05-portas-e-adaptadores.md` | Protocol, inversão de dependência, testabilidade, por que MinIO local, blob storage vs BLOB no banco | 3 |
| `06-grounding-e-alucinacao.md` | o que é alucinação, grounding, citação verbatim, verificação determinística, por que paráfrase precisa falhar, human-in-the-loop | 4 |
| `07-extracao-estruturada.md` | structured output vs prompt-e-parseia vs function calling, schema como contrato, custo por token, por que uma chamada só | 5 |
| `08-integracao-com-api-externa.md` | timeout, retry, cache, fail-closed vs fail-open, e por que API fora do ar nunca melhora o score | 6 |
| `09-scoring-auditavel.md` | regra vs modelo estatístico, explicabilidade, config versionada, reprodutibilidade por hash, risco vs saúde | 7 |
| `10-datas-e-estado-provisorio.md` | aritmética de datas, dado derivado de dado não confirmado, estado provisório | 8 |
| `11-assincronia-e-maquina-de-estados.md` | `BackgroundTasks` vs fila, idempotência, validação na borda, por que validar antes de gastar token | 9 |
| `12-human-in-the-loop-e-auditoria.md` | trilha de auditoria, nunca sobrescrever saída do modelo, recálculo versionado | 10 |
| `13-testando-sistema-com-llm.md` | não-determinismo, fixture vs chamada real, o que é eval, guarda de custo, o que o teste de verdade prova | 5, 12 |
| `README.md` (índice) | trilha de leitura sugerida e mapa nota → arquivo do código | 13 |

---

## Estrutura de arquivos

| Arquivo | Responsabilidade |
|---|---|
| `pyproject.toml`, `.env.example`, `docker-compose.yml`, `alembic.ini` | projeto, serviços, migração |
| `config/score_nda.yaml` | checklist de cláusulas, penalidades, faixas |
| `src/capivara/settings.py` | configuração via `pydantic-settings` |
| `src/capivara/db/base.py`, `db/models.py` | engine/session; as 10 tabelas |
| `src/capivara/crypto/keys.py` | Protocol `KeyProvider`, `EnvKeyProvider` |
| `src/capivara/crypto/envelope.py` | DEK, wrap/unwrap, cifra/decifra de bytes e texto |
| `src/capivara/crypto/pii.py` | máscara de CPF, `cpf_hash`, `parte_ref`, máscara em texto livre |
| `src/capivara/adapters/blob.py` | Protocol `BlobStore`, `S3BlobStore` (MinIO) |
| `src/capivara/adapters/extrator.py` | Protocol `Extrator`, `ExtratorLlm`, `criar_provedor` |
| `src/capivara/adapters/llm_anthropic.py`, `adapters/llm_gemini.py` | estratégias de `LlmProvider` (D23) |
| `src/capivara/llm/provedor.py` | Protocol `LlmProvider`, `RespostaLlm`, `Limites`, erros de extração |
| `src/capivara/adapters/brasilapi.py` | consulta CNPJ e CEP |
| `src/capivara/llm/esquema.py` | `ExtracaoNDA` e submodelos Pydantic |
| `src/capivara/servicos/texto.py` | camada de texto do PDF, normalização |
| `src/capivara/servicos/ancoragem.py` | verificação de trecho contra o gabarito |
| `src/capivara/servicos/validacao.py` | cadastral: CNPJ, CEP, dígito de CPF |
| `src/capivara/servicos/score.py` | penalidades, renormalização, faixa, breakdown |
| `src/capivara/servicos/alertas.py` | derivação de alertas |
| `src/capivara/servicos/revisao.py` | confirma/corrige, auditoria, recálculo |
| `src/capivara/servicos/pipeline.py` | orquestra os oito passos |
| `src/capivara/api/rotas.py`, `api/esquemas.py` | rotas e contratos HTTP |
| `src/capivara/main.py` | app FastAPI |
| `tests/` | um módulo por tarefa + `fixtures/` |
| `docs/knowledge/` | 14 notas didáticas + índice — ver a seção acima |

---

## Task 1: Projeto, serviços e schema

**Files:**
- Create: `pyproject.toml`, `.env.example`, `docker-compose.yml`, `alembic.ini`, `src/capivara/settings.py`, `src/capivara/db/base.py`, `src/capivara/db/models.py`, `migrations/env.py`, `migrations/versions/0001_inicial.py`
- Test: `tests/test_schema.py`, `tests/conftest.py`

**Interfaces:**
- Consumes: nada.
- Produces: `Settings` (campos `database_url`, `blob_endpoint`, `blob_bucket`, `blob_access_key`, `blob_secret_key`, `capivara_kek`, `cpf_pepper`, `anthropic_api_key`, `score_config_path`); `get_session() -> Session`; os 10 modelos SQLAlchemy `Organizacao`, `Usuario`, `Contrato`, `Parte`, `CampoExtraido`, `ValidacaoCadastral`, `AnaliseClausula`, `ScoreRisco`, `Alerta`, `Revisao` — colunas exatas na tabela §10 do spec.

- [ ] **Step 1: Escrever o teste que falha**

```python
# tests/test_schema.py
TABELAS = {"organizacoes","usuarios","contratos","partes","campos_extraidos",
           "validacoes_cadastrais","analises_clausulas","scores_risco",
           "alertas","revisoes"}

def test_migracao_cria_as_dez_tabelas(engine_migrado):
    nomes = set(sa.inspect(engine_migrado).get_table_names()) - {"alembic_version"}
    assert nomes == TABELAS

def test_tabelas_diferidas_nao_existem(engine_migrado):
    nomes = set(sa.inspect(engine_migrado).get_table_names())
    assert not nomes & {"consentimentos","processos_judiciais","sancoes"}

def test_scores_risco_tem_contrato_id_e_versionamento(engine_migrado):
    cols = {c["name"] for c in sa.inspect(engine_migrado).get_columns("scores_risco")}
    assert {"parte_id","contrato_id","versao_modelo_score","hash_config_score"} <= cols

def test_partes_nao_tem_coluna_de_cpf_em_claro(engine_migrado):
    cols = {c["name"] for c in sa.inspect(engine_migrado).get_columns("partes")}
    assert "cpf" not in cols and {"cpf_mascarado","cpf_hash","parte_ref"} <= cols

def test_downgrade_limpa_tudo(engine_migrado): ...
```

`conftest.py` expõe `engine_migrado`: sobe o schema num banco de teste via `alembic upgrade head`, derruba no teardown.

- [ ] **Step 2: Rodar e verificar que falha**

Run: `uv run pytest tests/test_schema.py -v`
Expected: FAIL — `alembic.ini` / modelos inexistentes.

- [ ] **Step 3: Escrever `pyproject.toml`, `docker-compose.yml` e `.env.example`**

`pyproject.toml`: `requires-python = ">=3.12,<3.13"`; deps `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `sqlalchemy>=2`, `alembic`, `psycopg[binary]`, `httpx`, `anthropic`, `pypdf`, `cryptography`, `boto3`, `pyyaml`, `python-multipart`; grupo dev `pytest`, `pytest-asyncio`, `respx`, `reportlab`.
`docker-compose.yml`: `postgres:16` e `minio/minio` (console + API), ambos com healthcheck e volume nomeado.
`.env.example`: toda variável de `Settings`, com `CAPIVARA_KEK` e `CPF_PEPPER` vazios e um comentário de como gerar.

- [ ] **Step 4: Implementar `settings.py`, `db/base.py` e os 10 modelos em `db/models.py`**

Chaves `uuid` com default no banco. Colunas cifradas (`🔒` no spec) são `LargeBinary`. `breakdown` e `resultado_bruto` são `JSONB`. `status` de contrato é enum: `recebido`, `processando`, `aguardando_revisao`, `concluido`, `erro`, `expurgado`.

- [ ] **Step 5: Gerar e revisar a migração inicial**

Run: `uv run alembic revision --autogenerate -m "inicial"` e conferir que o arquivo cobre as 10 tabelas e nenhuma outra.

- [ ] **Step 6: Rodar os testes**

Run: `uv run pytest tests/test_schema.py -v` → PASS.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml docker-compose.yml .env.example alembic.ini migrations src tests
git commit -m "feat: projeto, servicos e schema inicial das dez tabelas"
```

---

## Task 2: Criptografia e PII

**Files:**
- Create: `src/capivara/crypto/keys.py`, `src/capivara/crypto/envelope.py`, `src/capivara/crypto/pii.py`
- Test: `tests/test_crypto.py`

**Interfaces:**
- Consumes: `Settings` da Tarefa 1.
- Produces:
  - `class KeyProvider(Protocol)`: `kek() -> bytes`
  - `EnvKeyProvider(settings) -> KeyProvider`
  - `gerar_dek() -> bytes`; `embrulhar(dek: bytes, kp: KeyProvider) -> bytes`; `desembrulhar(dek_embrulhada: bytes, kp: KeyProvider) -> bytes`
  - `cifrar(dados: bytes, dek: bytes) -> bytes`; `decifrar(blob: bytes, dek: bytes) -> bytes`
  - `cifrar_texto(texto: str, dek: bytes) -> bytes`; `decifrar_texto(blob: bytes, dek: bytes) -> str`
  - `mascarar_cpf(cpf: str) -> str`; `hash_cpf(cpf: str, pepper: bytes) -> str`; `parte_ref(documento: str, pepper: bytes) -> str`; `mascarar_cpf_em_texto(texto: str) -> str`
  - `KekAusente(Exception)`, `FalhaDeDecifracao(Exception)`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_round_trip_de_bytes():
    dek = gerar_dek()
    assert decifrar(cifrar(b"contrato", dek), dek) == b"contrato"

def test_cifra_e_nao_deterministica():   # nonce por operacao
    dek = gerar_dek()
    assert cifrar(b"x", dek) != cifrar(b"x", dek)

def test_dek_embrulhada_volta_igual():
    kp = EnvKeyProvider(settings_com_kek)
    dek = gerar_dek()
    assert desembrulhar(embrulhar(dek, kp), kp) == dek

def test_kek_trocada_falha_explicitamente():
    # embrulha com kek A, desembrulha com kek B
    with pytest.raises(FalhaDeDecifracao): ...

def test_kek_ausente_ou_vazia_falha_na_construcao():
    with pytest.raises(KekAusente): EnvKeyProvider(settings_sem_kek)

def test_blob_adulterado_falha():        # GCM detecta
    with pytest.raises(FalhaDeDecifracao): ...

def test_mascara_de_cpf_preserva_so_os_tres_ultimos():
    assert mascarar_cpf("123.456.789-00") == "***.***.789-00"

def test_hash_de_cpf_e_estavel_e_depende_do_pepper():
    assert hash_cpf("12345678900", b"p1") == hash_cpf("123.456.789-00", b"p1")
    assert hash_cpf("12345678900", b"p1") != hash_cpf("12345678900", b"p2")

def test_mascara_cpf_dentro_de_texto_livre():
    t = "O CONTRATANTE, CPF 123.456.789-00, declara"
    assert "123.456.789" not in mascarar_cpf_em_texto(t)
```

- [ ] **Step 2: Rodar e verificar que falha**

Run: `uv run pytest tests/test_crypto.py -v` → FAIL, módulos inexistentes.

- [ ] **Step 3: Implementar os três módulos**

AES-256-GCM com nonce de 12 bytes gerado por operação e prefixado ao ciphertext. `hash_cpf` e `parte_ref` são HMAC-SHA256 com o pepper, sobre os dígitos normalizados. `EnvKeyProvider` valida no construtor que a KEK existe e tem 32 bytes depois do decode base64. Toda exceção de `cryptography` é convertida em `FalhaDeDecifracao` — nunca propagada crua.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara/crypto tests/test_crypto.py
git commit -m "feat: envelope encryption e mascaramento de PII"
```

---

## Task 3: Blob store cifrado

**Files:**
- Create: `src/capivara/adapters/blob.py`
- Test: `tests/test_blob.py`

**Interfaces:**
- Consumes: `cifrar`/`decifrar` da Tarefa 2, `Settings` da Tarefa 1.
- Produces: `class BlobStore(Protocol)` com `put(chave: str, dados: bytes) -> None`, `get(chave: str) -> bytes`, `delete(chave: str) -> None`, `existe(chave: str) -> bool`; `S3BlobStore(settings) -> BlobStore`; `BlobNaoEncontrado(Exception)`; `FakeBlobStore` em `tests/fakes.py`.

**Nota:** `BlobStore` guarda bytes opacos. Quem cifra é o pipeline (Tarefa 9), antes de chamar `put` — o store nunca vê a DEK.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_put_get_delete(blob_store): ...
def test_get_de_chave_inexistente(blob_store):
    with pytest.raises(BlobNaoEncontrado): blob_store.get("nao-existe")
def test_delete_idempotente(blob_store): ...
def test_objeto_no_bucket_nao_contem_texto_claro(blob_store_real, dek):
    blob_store_real.put("k", cifrar(b"INFORMACAO CONFIDENCIAL", dek))
    assert b"CONFIDENCIAL" not in bytes_crus_do_bucket("k")
```

O último teste é marcado `@pytest.mark.integracao` e usa o MinIO do compose; os demais rodam contra `FakeBlobStore`.

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar `S3BlobStore` com boto3**

Cliente S3 com `endpoint_url` das settings (compatível com MinIO e S3 real). Cria o bucket se ausente na inicialização. `ClientError` com `NoSuchKey` vira `BlobNaoEncontrado`.

- [ ] **Step 4: Rodar os testes** → PASS (`-m "not integracao"` sem compose; completo com compose de pé).

- [ ] **Step 5: Commit**

```bash
git add src/capivara/adapters/blob.py tests/test_blob.py tests/fakes.py
git commit -m "feat: blob store S3/MinIO atras de Protocol"
```

---

## Task 4: Camada de texto e ancoragem

**Files:**
- Create: `src/capivara/servicos/texto.py`, `src/capivara/servicos/ancoragem.py`, `tests/fixtures/gerar_ndas.py`
- Test: `tests/test_texto_ancoragem.py`

**Interfaces:**
- Consumes: nada além de pypdf.
- Produces: `extrair_texto(pdf: bytes) -> str`; `normalizar(texto: str) -> str`; `SemCamadaDeTexto(Exception)`; `verificar_ancoragem(trecho: str, gabarito: str) -> Literal["ancorado","nao_ancorado"]`; e `tests/fixtures/gerar_ndas.py` com `nda_completo()`, `nda_sem_multa()`, `nda_ambiguo()`, `nda_pessoa_fisica()`, `nda_vigencia_sem_data_base()`, `pdf_escaneado_sem_texto()` — cada um devolve `bytes` de PDF gerado com reportlab.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_trecho_literal_ancora():
    g = "O prazo de vigência é de 12 (doze) meses."
    assert verificar_ancoragem("prazo de vigência é de 12 (doze) meses", g) == "ancorado"

def test_tolera_quebra_de_linha_e_espaco_duplo():
    g = "O prazo  de\nvigência é de 12 meses."
    assert verificar_ancoragem("prazo de vigência é de 12 meses", g) == "ancorado"

def test_parafrase_nao_ancora():
    g = "O prazo de vigência é de 12 (doze) meses."
    assert verificar_ancoragem("o contrato dura um ano", g) == "nao_ancorado"

def test_trecho_inventado_nao_ancora(): ...

def test_acento_e_caixa_nao_impedem_ancoragem():
    assert verificar_ancoragem("VIGENCIA", "vigência") == "ancorado"

def test_pdf_sem_camada_de_texto_levanta():
    with pytest.raises(SemCamadaDeTexto): extrair_texto(pdf_escaneado_sem_texto())

def test_texto_extraido_do_nda_sintetico_contem_as_clausulas(): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar `texto.py`, `ancoragem.py` e os geradores de NDA**

`normalizar`: minúsculas, remoção de acento, colapso de espaço/quebra de linha, remoção de hífen de fim de linha. `verificar_ancoragem` é contenção de substring sobre as duas pontas normalizadas — não há limiar difuso, por decisão de D5 (paráfrase deve falhar). `extrair_texto` levanta `SemCamadaDeTexto` quando o texto extraído tem menos de 200 caracteres não-brancos.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara/servicos/texto.py src/capivara/servicos/ancoragem.py tests/fixtures tests/test_texto_ancoragem.py
git commit -m "feat: camada de texto, normalizacao e verificacao de ancoragem"
```

---

## Task 5: Esquema de extração e adapter Anthropic

**Files:**
- Create: `src/capivara/llm/esquema.py`, `src/capivara/adapters/extrator.py`, `src/capivara/llm/prompt.py`
- Test: `tests/test_extrator.py`

**Interfaces:**
- Consumes: nada das anteriores.
- Produces:
  - `ExtracaoNDA` (Pydantic): `partes: list[ParteExtraida]`, `campos: list[CampoExtraidoLLM]`, `clausulas: list[ClausulaAvaliada]`
  - `ParteExtraida`: `tipo_pessoa` (`PJ`|`PF`), `nome_razao_social`, `documento` (CNPJ ou CPF, só dígitos/alfanumérico), `papel_contrato`, `cep`, `trecho_fonte`, `pagina`
  - `CampoExtraidoLLM`: `campo` (enum: `vigencia_inicio`, `vigencia_fim`, `vigencia_meses`, `renovacao_automatica`, `prazo_sigilo_meses`, `prazo_aviso_denuncia_dias`, `valor_multa`, `multa_tem_teto`), `valor: str | None`, `trecho_fonte`, `pagina`
  - `ClausulaAvaliada`: `clausula_tipo` (as 9 de D7), `presente: Literal["presente","ausente","ambigua"]`, `risco_detectado: str | None`, `trecho_fonte`, `pagina`
  - `class Extrator(Protocol)`: `extrair(pdf: bytes) -> ResultadoExtracao`
  - `ResultadoExtracao`: `extracao: ExtracaoNDA`, `tokens_entrada: int`, `tokens_saida: int`, `custo_usd: Decimal`, `payload_bruto: str`
  - `criar_provedor(settings) -> LlmProvider` e `ExtratorLlm(provedor) -> Extrator` (D23); `ExtratorFake(resultado) -> Extrator` em `tests/fakes.py`
  - `PdfGrandeDemais(Exception)`; `verificar_limites(pdf, provedor.limites)`, reutilizável na entrada da API
  - `conferir_valor(campo, valor, trecho) -> Literal["confere","diverge","nao_verificavel"]` em `servicos/conferencia.py` (D22)

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_fixture_gravada_valida_contra_o_esquema(payload_gravado):
    ExtracaoNDA.model_validate_json(payload_gravado)   # as 9 clausulas presentes

def test_campo_sem_valor_e_aceito_como_nulo():
    # "12 meses a contar da assinatura", sem data base -> vigencia_inicio.valor is None
    # Review Focus 4: o esquema PERMITE nulo; nao inventa data
    ...

def test_clausula_tipo_fora_do_checklist_e_rejeitada():
    with pytest.raises(ValidationError): ClausulaAvaliada(clausula_tipo="inventada", ...)

def test_extrator_anthropic_monta_a_chamada_certa(anthropic_mockado):
    # document base64 antes do bloco de texto; model=claude-opus-5-5;
    # fallbacks="default"; beta server-side-fallback-2026-07-01
    ...

def test_extrator_recusa_pdf_acima_dos_limites():
    with pytest.raises(PdfGrandeDemais): ExtratorLlm(criar_provedor(s)).extrair(pdf_de_700_paginas())

def test_custo_e_calculado_dos_tokens_reportados():
    # 12_000 entrada / 2_000 saida a 4/20 USD por MTok -> 0.088
    assert resultado.custo_usd == Decimal("0.088")
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar esquema, prompt e adapter**

`ExtratorLlm.extrair` conta páginas com pypdf e o tamanho em bytes antes de qualquer chamada. O `AnthropicProvider` manda o PDF como bloco `document` base64 **antes** do bloco de texto; usa `client.beta.messages.create(output_config com o schema de ExtracaoNDA, model="claude-opus-5-5", max_tokens=16000, fallbacks="default", betas=["server-side-fallback-2026-07-01"])`; checa `stop_reason == "refusal"` antes de ler o conteúdo. O prompt instrui, literalmente, que `trecho_fonte` é citação verbatim do documento, nunca paráfrase, e que campo não encontrado vem como `null` em vez de inferência.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara/llm src/capivara/adapters/extrator.py tests/test_extrator.py
git commit -m "feat: esquema de extracao de NDA e adapter Anthropic"
```

---

## Task 6: Validação cadastral

**Files:**
- Create: `src/capivara/adapters/brasilapi.py`, `src/capivara/servicos/validacao.py`
- Test: `tests/test_validacao.py`

**Interfaces:**
- Consumes: `ParteExtraida` da Tarefa 5.
- Produces:
  - `normalizar_documento(doc: str) -> str`; `cnpj_valido(cnpj: str) -> bool` (aceita numérico e alfanumérico); `cpf_valido(cpf: str) -> bool`
  - `class ClienteCadastral(Protocol)`: `cnpj(cnpj: str) -> RespostaCnpj`, `cep(cep: str) -> RespostaCep`; ambos levantam `CadastroIndisponivel`
  - `BrasilApi() -> ClienteCadastral`; `FakeCadastral` em `tests/fakes.py`
  - `validar_parte(parte: ParteExtraida, cliente: ClienteCadastral) -> ResultadoValidacao | None` (None: parte sem documento, D18)
  - `ResultadoValidacao`: `fonte` (`brasilapi` | `algoritmo_local`), `situacao` (`ativa` | `irregular` | `invalida` | `indeterminada`), `divergencias: list[str]` (`razao_social`, `cep`), `resultado_bruto: dict`, `data_consulta`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_cnpj_numerico_valido_e_invalido(): ...

def test_cnpj_alfanumerico_e_aceito():
    # Review Focus 3: formato vigente desde 2026, letras nas 12 primeiras posicoes
    assert cnpj_valido("12ABC34501DE35") is True

def test_normaliza_pontuacao():
    assert normalizar_documento("12.345.678/0001-95") == "12345678000195"

def test_cpf_com_digito_invalido(): assert cpf_valido("123.456.789-01") is False

def test_cpf_so_tem_fonte_local(parte_pf):
    r = validar_parte(parte_pf, FakeCadastral())
    assert r.fonte == "algoritmo_local" and r.situacao in {"indeterminada","invalida"}  # D24
    assert r.resultado_bruto.get("situacao_cadastral") is None

def test_cnpj_baixado_fica_irregular(): ...
def test_razao_social_divergente_entra_em_divergencias(): ...
def test_cep_divergente_do_endereco_do_cnpj_entra_em_divergencias(): ...

def test_timeout_da_brasilapi_vira_indeterminada(respx_mock):
    respx_mock.get(...).mock(side_effect=httpx.TimeoutException)
    assert validar_parte(parte_pj, BrasilApi(s)).situacao == "indeterminada"

def test_resposta_500_vira_indeterminada(): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar cliente e serviço**

`BrasilApi` usa `httpx` com timeout de 5s e 1 retry; endpoints `/api/cnpj/v1/{cnpj}` e `/api/cep/v2/{cep}`; cache em memória de 24h por documento. Dígito verificador de CNPJ alfanumérico: cada caractere entra no cálculo como `ord(c) - 48`, conforme a regra vigente — o algoritmo numérico é o caso particular disso. Comparação de razão social é sobre texto normalizado (mesma função da Tarefa 4).

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara/adapters/brasilapi.py src/capivara/servicos/validacao.py tests/test_validacao.py
git commit -m "feat: validacao cadastral de CNPJ, CEP e digito de CPF"
```

---

## Task 7: Score

**Files:**
- Create: `config/score_nda.yaml`, `src/capivara/servicos/score.py`
- Test: `tests/test_score.py`

**Interfaces:**
- Consumes: `ResultadoValidacao` (Tarefa 6), `ClausulaAvaliada` e `CampoExtraidoLLM` (Tarefa 5).
- Produces: `carregar_config(caminho) -> ConfigScore` (com `hash: str`); `calcular(validacoes, clausulas, campos, config) -> Score`; `Score`: `risco_cadastral: float | None`, `risco_contratual: float`, `risco_judicial: None`, `risco_sancoes: None`, `risco_composto: float`, `faixa: str`, `bloqueio_critico: bool`, `dimensoes_ausentes: list[str]`, `pesos_usados: dict`, `breakdown: list[Penalidade]`, `versao_modelo_score: str`, `hash_config_score: str`. `Penalidade`: `dimensao`, `regra`, `fator`, `pontos`, `fonte`, `parte`. `Score` traz também `parte_determinante` (posição da parte, vira `scores_risco.parte_id`). `validacoes` segue a ordem das partes e aceita None (D25).

`config/score_nda.yaml` carrega exatamente as tabelas de D11, as faixas de D12 e `versao_modelo_score: "fase0.1"`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_contrato_limpo_tem_risco_zero_e_faixa_baixo():
    s = calcular(val_ativa, clausulas_todas_presentes, campos_ok, cfg)
    assert s.risco_composto == 0 and s.faixa == "baixo"   # D1: risco, nao saude

def test_cnpj_irregular_satura_a_dimensao_cadastral():
    assert calcular(val_irregular, ...).risco_cadastral == 100

def test_cada_clausula_ausente_cobra_o_valor_da_tabela():
    # definicao_confidencial +20, vigencia +20, rescisao +15, penalidade +15,
    # sigilo_pos_termino +15, devolucao +10, excecoes +10, foro +10, cessao +5
    ...

def test_clausula_ambigua_custa_metade_com_teto_agregado_de_30(): ...
def test_multa_sem_teto_cobra_20(): ...
def test_dimensao_satura_em_100(): ...

def test_dado_nao_confirmado_cobra_25():
    assert calcular(val_indeterminada, ...).risco_cadastral == 25

def test_cpf_valido_nao_cobra_dado_nao_confirmado():
    # D24: indeterminada com fonte algoritmo_local nao soma pontos nem cria a dimensao
    ...

def test_risco_detectado_nao_muda_o_score():
    # texto livre do modelo varia entre execucoes; contratos iguais tem de ter nota igual
    ...

def test_renormalizacao_dos_pesos():
    # cadastral 30, contratual 60 -> 0.333*30 + 0.667*60 = 50.0
    assert calcular(...).risco_composto == pytest.approx(50.0, abs=0.05)

def test_sem_dimensao_cadastral_o_composto_e_so_contratual(nda_pessoa_fisica):
    s = calcular([], clausulas, campos, cfg)
    assert s.risco_cadastral is None
    assert s.dimensoes_ausentes == ["cadastral","judicial","sancoes"]
    assert s.risco_composto == s.risco_contratual

@pytest.mark.parametrize("v,faixa,bloqueio", [
    (29.9,"baixo",False),(30,"medio",False),(60,"medio",False),
    (60.1,"alto",False),(85,"alto",False),(85.1,"critico",True)])
def test_fronteiras_das_faixas(v, faixa, bloqueio): ...

def test_breakdown_cita_regra_fator_pontos_e_fonte(): ...
def test_hash_do_config_muda_quando_o_yaml_muda(): ...
def test_mesmo_input_mesmo_score(): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Escrever o YAML e implementar `score.py`**

`calcular` acumula penalidades por dimensão, aplica teto 100 por dimensão (o excesso vira linha negativa no breakdown, D25), renormaliza os pesos sobre as dimensões presentes e classifica pela faixa. `hash` do config é SHA-256 do arquivo lido.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add config/score_nda.yaml src/capivara/servicos/score.py tests/test_score.py
git commit -m "feat: score de risco auditavel com breakdown e pesos renormalizados"
```

---

## Task 8: Alertas

**Files:**
- Create: `src/capivara/servicos/alertas.py`
- Test: `tests/test_alertas.py`

**Interfaces:**
- Consumes: `CampoExtraidoLLM` (Tarefa 5).
- Produces: `derivar_alertas(campos, revisados: bool, hoje: date) -> list[AlertaDerivado]`; `AlertaDerivado`: `tipo` (`vigencia_fim` | `janela_denuncia`), `data_alvo: date` (quando avisar), `data_limite: date` (o que vence, D27), `status` (`provisorio` | `ativo`), `canal: Literal["nenhum"]`, `origem_prazo_aviso` (`contrato` | `padrao`).

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_vigencia_fim_gera_tres_gatilhos():
    a = derivar_alertas(campos_com_fim("2027-06-30"), revisados=True, hoje=date(2026,11,30))
    assert sorted(x.data_alvo for x in a if x.tipo=="vigencia_fim") == [
        date(2027,4,1), date(2027,5,1), date(2027,5,31)]   # 90, 60, 30 dias

def test_gatilho_no_passado_nao_e_criado(): ...

def test_janela_de_denuncia_usa_o_prazo_do_contrato():
    a = derivar_alertas(campos_com_aviso_de_60_dias(...), revisados=True, hoje=...)
    assert um_alerta(a,"janela_denuncia").origem_prazo_aviso == "contrato"

def test_janela_de_denuncia_cai_no_padrao_de_30_dias_quando_omisso():
    assert um_alerta(a,"janela_denuncia").origem_prazo_aviso == "padrao"

def test_data_nao_revisada_nasce_provisoria():
    assert all(x.status=="provisorio" for x in derivar_alertas(campos, revisados=False, hoje=...))

def test_vigencia_sem_data_base_nao_gera_alerta(campos_sem_data_base):
    # Review Focus 4: nao inventa data de assinatura
    assert derivar_alertas(campos_sem_data_base, revisados=True, hoje=...) == []

def test_sem_renovacao_automatica_nao_ha_janela_de_denuncia(): ...   # D22

def test_canal_e_sempre_nenhum(): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar `alertas.py`**

Quando `vigencia_fim` não existe e só há `vigencia_meses`, a data de fim sai de `vigencia_inicio + meses`; sem `vigencia_inicio`, nada é derivado.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara/servicos/alertas.py tests/test_alertas.py
git commit -m "feat: derivacao de alertas de vigencia e janela de denuncia"
```

---

## Task 9: Pipeline e API de ingestão

**Files:**
- Create: `src/capivara/servicos/pipeline.py`, `src/capivara/api/rotas.py`, `src/capivara/api/esquemas.py`, `src/capivara/main.py`, `src/capivara/db/semente.py`, migrações `0004` (organização e revisor) e `0005` (`partes.ordem`)
- Test: `tests/test_pipeline.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: todas as tarefas anteriores pelos Protocols (`BlobStore`, `Extrator`, `ClienteCadastral`, `KeyProvider`).
- Produces: `processar(contrato_id, deps) -> None` (os oito passos do spec §7); rotas `POST /contratos` → `202 {id, status}`, `GET /contratos/{id}`, `GET /contratos/{id}/score`, `GET /healthz`; limites importados de `adapters/extrator.py`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_upload_responde_202_e_cria_contrato(cliente): ...

def test_pipeline_completo_popula_tudo(sessao, deps_fake):
    processar(contrato_id, deps_fake)
    # partes com cpf_mascarado e parte_ref; campos_extraidos com ancoragem;
    # validacoes_cadastrais; analises_clausulas (9); scores_risco (1); alertas
    assert contrato.status == "aguardando_revisao"   # D6: criticas sempre revisadas

def test_trecho_nao_ancorado_forca_revisao(deps_com_trecho_inventado):
    assert campo.ancoragem == "nao_ancorado"
    assert contrato.status == "aguardando_revisao"

def test_valor_que_diverge_do_trecho_forca_revisao(): ...   # D22

def test_pdf_sem_camada_de_texto_termina_em_erro_com_motivo(): ...

def test_arquivo_que_nao_e_pdf_responde_400_sem_persistir(cliente):
    # Review Focus 1
    r = cliente.post("/contratos", files={"arquivo": ("x.pdf", b"MZ\x90\x00", "application/pdf")})
    assert r.status_code == 400 and sessao.query(Contrato).count() == 0
    assert blob_store.vazio()

def test_pdf_acima_do_limite_responde_413_sem_chamar_o_llm(cliente, extrator_espiao):
    # Review Focus 2
    assert r.status_code == 413 and extrator_espiao.chamadas == 0

def test_get_contrato_traz_score_com_breakdown_e_aviso(cliente): ...
def test_get_de_id_inexistente_responde_404(cliente): ...
def test_cpf_sai_mascarado_na_resposta(cliente): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar rotas, `main.py` e `processar`**

`POST /contratos` valida o magic number `%PDF-`, o tamanho e a contagem de páginas **antes** de gerar DEK ou gravar linha; só então cifra, sobe ao blob, cria o contrato em `recebido` e agenda o `BackgroundTask`. `processar` percorre os oito passos do spec; exceção em qualquer passo grava `status = erro` com motivo. Dependências entram por injeção, para que o teste passe fakes. Uma migração de dados semeia a organização e o usuário "revisor padrão" (spec §3 e D13).

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara migrations tests docs pyproject.toml uv.lock
git commit -m "feat: pipeline de analise e API de ingestao de contrato"
```

---

## Task 10: Revisão humana com auditoria e recálculo

**Files:**
- Create: `src/capivara/servicos/revisao.py`
- Modify: `src/capivara/api/rotas.py`, `src/capivara/api/esquemas.py`
- Test: `tests/test_revisao.py`

**Interfaces:**
- Consumes: `calcular` (Tarefa 7), `derivar_alertas` (Tarefa 8), modelos (Tarefa 1).
- Produces: `revisar(contrato_id, itens: list[ItemRevisao], usuario_id, deps) -> Score`; `ItemRevisao`: `objeto_tipo` (`campo` | `clausula`), `objeto_id`, `veredito` (`confirmado` | `corrigido`), `valor_novo: str | None`; rota `POST /contratos/{id}/revisao`; `RevisaoIncompleta(Exception)`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_correcao_grava_valor_novo_sem_perder_o_extraido():
    revisar(cid, [ItemRevisao("campo", campo.id, "corrigido", "25000.00")], u, s)
    assert campo.valor_extraido_decifrado == "50000.00"   # intacto
    assert campo.valor_corrigido_decifrado == "25000.00"

def test_correcao_gera_linha_em_revisoes_com_antes_e_depois(): ...

def test_correcao_gera_score_novo_e_mantem_o_antigo():
    antes = scores_do_contrato(cid)
    revisar(...)
    assert len(scores_do_contrato(cid)) == len(antes) + 1
    assert scores_do_contrato(cid)[0].risco_composto == antes[0].risco_composto

def test_score_corrente_e_a_linha_mais_recente(): ...

def test_revisao_completa_leva_a_concluido():
    assert contrato.status == "concluido"

def test_revisao_parcial_mantem_aguardando_revisao():
    with pytest.raises(RevisaoIncompleta): revisar(cid, [so_um_campo_critico], u, s)

def test_alertas_provisorios_viram_ativos_apos_revisao(): ...
def test_score_novo_grava_o_hash_do_config_usado(): ...
def test_nenhum_update_em_scores_risco(sessao_que_espiona_sql): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar `revisao.py` e a rota**

`revisar` exige veredito para os seis campos críticos (vigência, renovação, multa, incluídos `renovacao_automatica` e `multa_tem_teto` — D6 e D29), para todo campo `nao_ancorado` ou com conferência `diverge`, e para toda cláusula `nao_ancorado` (uma cláusula "presente" inventada baixaria o score); recalcula o score a partir dos valores corrigidos quando houver, insere linha nova em `scores_risco`, promove os alertas e só então move o status.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara tests/test_revisao.py docs
git commit -m "feat: revisao humana com correcao, auditoria e recalculo de score"
```

---

## Task 11: Expurgo e prova de privacidade

**Files:**
- Modify: `src/capivara/servicos/pipeline.py`, `src/capivara/api/rotas.py`
- Create: `src/capivara/servicos/expurgo.py`
- Test: `tests/test_expurgo.py`, `tests/test_privacidade.py`

**Interfaces:**
- Consumes: `BlobStore` (Tarefa 3), crypto (Tarefa 2), modelos (Tarefa 1).
- Produces: `expurgar(contrato_id, deps) -> None`; rota `DELETE /contratos/{id}` → `204`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_expurgo_apaga_blob_destroi_dek_e_marca_status():
    expurgar(cid, s, blob)
    assert contrato.status == "expurgado" and contrato.dek_embrulhada is None
    assert not blob.existe(contrato.arquivo_url)

def test_apos_expurgo_a_dek_nao_e_recuperavel_do_banco():
    # Quem guardasse a DEK em claro ainda decifraria: a prova e que ela nao sobra em lugar nenhum.
    embrulhada = contrato.dek_embrulhada
    expurgar(cid, s, blob)
    assert embrulhada not in dump_binario_do_banco(s)
    with pytest.raises(FalhaDeDecifracao): decifrar_texto(campo.valor_extraido, gerar_dek())

def test_delete_de_id_inexistente_responde_404(cliente): ...
def test_expurgo_e_idempotente(): ...

# tests/test_privacidade.py  — pronto-quando #6 do spec
def test_nenhum_texto_claro_nas_colunas_cifradas(sessao_crua):
    for valor in valores_binarios_de(sessao_crua, COLUNAS_CIFRADAS):
        assert b"CONFIDENCIAL" not in valor and b"%PDF" not in valor

def test_nenhum_cpf_em_digito_no_banco(sessao_crua):
    assert not regex_cpf.search(dump_textual_do_banco(sessao_crua))

def test_objeto_no_blob_nao_e_pdf_legivel(blob_store_real):
    assert not blob_store_real.get(chave).startswith(b"%PDF")

def test_trecho_com_cpf_sai_mascarado_na_api(cliente): ...
```

- [ ] **Step 2: Rodar e verificar que falha** → FAIL.

- [ ] **Step 3: Implementar `expurgo.py` e a rota `DELETE`**

`expurgar` zera `dek_embrulhada`, limpa tudo que está em claro sobre as partes (nome, CNPJ, `cpf_mascarado`, `cpf_hash`, `parte_ref`, papel, resposta da BrasilAPI), apaga os alertas, grava `status = expurgado` e só então apaga o objeto (D30). As linhas cifradas ficam, ilegíveis, para a trilha. A máscara de CPF na saída é aplicada em `api/esquemas.py`, não no banco.

- [ ] **Step 4: Rodar os testes** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/capivara/servicos/expurgo.py src/capivara/api tests/test_expurgo.py tests/test_privacidade.py
git commit -m "feat: expurgo por destruicao de chave e prova de privacidade em repouso"
```

---

## Task 12: Fixtures reais, teste ao vivo e README

**Files:**
- Create: `tests/test_live.py`, `tests/gravar_fixtures.py`, `README.md`
- Modify: `pyproject.toml` (marcadores pytest), `tests/fixtures/` (payloads gravados)
- Test: `tests/test_live.py`

**Interfaces:**
- Consumes: `ExtratorLlm` e `criar_provedor` (Tarefa 5, D23), geradores de NDA (Tarefa 4).
- Produces: `tests/gravar_fixtures.py` como script (`uv run python -m tests.gravar_fixtures`), que roda o extrator real contra os NDAs sintéticos e grava os payloads em `tests/fixtures/`; marcador `live` registrado em `pyproject.toml`.

- [ ] **Step 1: Escrever o teste ao vivo**

```python
@pytest.mark.live
@pytest.mark.parametrize("gerador", [nda_completo, nda_sem_multa, nda_ambiguo])
def test_extracao_real_valida_e_ancorada(gerador):
    r = ExtratorLlm(criar_provedor(settings)).extrair(gerador())
    # Versão final: compara com o gabarito de tests/avaliacao.py e exige acerto total (D31).
    assert len(r.extracao.clausulas) == 9
    gabarito = extrair_texto(gerador())
    ancorados = [c for c in r.extracao.campos
                 if c.valor and verificar_ancoragem(c.trecho_fonte, gabarito) == "ancorado"]
    assert len(ancorados) >= len([c for c in r.extracao.campos if c.valor]) * 0.8

@pytest.mark.live
def test_guarda_de_custo(custo_acumulado):
    assert custo_acumulado < Decimal("1.00")
```

- [ ] **Step 2: Rodar e verificar que falha**

Run: `uv run pytest -m live -v`
Expected: FAIL — script de gravação e marcador inexistentes.

- [ ] **Step 3: Gravar as fixtures reais e substituir as escritas à mão**

Run: `uv run python -m tests.gravar_fixtures`. Rodar a suíte inteira depois: os payloads reais têm de passar pelos testes das Tarefas 5, 7 e 9 sem ajuste no código de produção. Divergência entre o que foi escrito à mão e a resposta real é achado — anotar no README.

- [ ] **Step 4: Rodar a suíte completa**

Run: `uv run pytest -v` (sem rede, sem token) → PASS.
Run: `uv run pytest -m live -v` (com chave) → PASS, custo abaixo do teto.

- [ ] **Step 5: Escrever o `README.md`**

Como subir (`docker compose up`, `alembic upgrade head`), como gerar KEK e pepper, como rodar a suíte com e sem `live`, o disclaimer de triagem, a dívida da KEK em variável de ambiente e o que a Fase 0 **não** faz (sem judicial, sem sanções, CPF só com dígito verificador).

- [ ] **Step 6: Commit**

```bash
git add tests README.md pyproject.toml docs/knowledge
git commit -m "feat: fixtures gravadas de corrida real, teste ao vivo e README"
```

---

## Task 13: Índice do material didático e fechamento

**Files:**
- Create: `docs/knowledge/README.md`
- Modify: as 14 notas, onde a conferência abaixo achar problema
- Test: `tests/test_knowledge.py`

**Interfaces:**
- Consumes: as 14 notas escritas nas tarefas 1 a 12.
- Produces: índice com trilha de leitura e mapa nota → arquivo de código.

Esta tarefa é a única cujo valor é o conjunto: uma nota escrita na Tarefa 2 pode ter envelhecido quando a Tarefa 11 mudou o expurgo, e referência a `arquivo:linha` apodrece com o tempo.

- [ ] **Step 1: Escrever o teste que falha**

```python
# tests/test_knowledge.py
NOTAS_ESPERADAS = {...}   # os 14 nomes da tabela do plano

def test_todas_as_notas_existem():
    assert nomes_em("docs/knowledge") - {"README.md"} == NOTAS_ESPERADAS

def test_toda_nota_tem_as_secoes_do_template():
    for nota in notas():
        assert SECOES <= secoes_de(nota)   # as 7 secoes obrigatorias

def test_toda_referencia_a_arquivo_do_codigo_existe():
    # "src/capivara/crypto/envelope.py:42" -> arquivo existe e tem >= 42 linhas
    for ref in referencias_de_codigo(notas()): assert ref.resolve()

def test_indice_lista_todas_as_notas():
    assert NOTAS_ESPERADAS <= links_de("docs/knowledge/README.md")
```

- [ ] **Step 2: Rodar e verificar que falha**

Run: `uv run pytest tests/test_knowledge.py -v`
Expected: FAIL — índice inexistente, e provavelmente referências quebradas nas notas antigas.

- [ ] **Step 3: Corrigir as notas que o teste reprovou**

Referência de código quebrada, seção faltando no template, nota que descreve comportamento que mudou depois.

- [ ] **Step 4: Escrever `docs/knowledge/README.md`**

Trilha de leitura em três frentes, para quem chega sem contexto: **fundamentos de AI Engineer** (06 → 07 → 13 → 12), **segurança e privacidade** (03 → 04), **sistema** (00 → 01 → 02 → 05 → 08 → 09 → 10 → 11 → 12). Mais uma tabela nota → arquivos do código que ela explica.

- [ ] **Step 5: Rodar a suíte completa**

Run: `uv run pytest -v` → PASS.

- [ ] **Step 6: Commit**

```bash
git add docs/knowledge tests/test_knowledge.py
git commit -m "docs: indice do material didatico e conferencia das notas"
```
