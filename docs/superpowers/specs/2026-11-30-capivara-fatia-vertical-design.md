# Capivara — Fatia vertical (Fase 0) — Design

Data: 2026-11-30
Fonte de requisitos: Notion, "🦫 Capivara — Agente de Análise de Documentos e Contratos (RH/Jurídico)"
Status: implementado em 2026-12-19. Aprovado em 2026-12-18, com as correções de D21

---

## 1. Intenção e o porquê

Capivara analisa contratos (começando por NDA) e devolve: partes identificadas,
prazos, valores, cláusulas críticas, validação cadastral contra fontes públicas
brasileiras e um score de risco auditável.

O porquê, conforme a página: **projeto de portfólio/estudo**, com recorte
brasileiro deliberado (CNPJ/CEP/CPF e APIs públicas nacionais) como diferencial
contra ferramentas genéricas de CLM.

Esta fatia vertical existe para responder, com código rodando, a pergunta mais
caras do projeto: **dá para extrair prazos, valores e cláusulas de um NDA com
confiabilidade suficiente para alguém agir em cima?** Todo o resto do roadmap
(agenda, dashboard, módulo RH, enterprise) depende dessa resposta.

## 2. Objetivos

1. Um NDA em PDF entra; sai um registro persistido com partes, vigência,
   valores, cláusulas analisadas, validação cadastral e score com breakdown.
2. Toda informação extraída pelo LLM carrega **trecho de origem verificável** no
   texto do documento. Trecho que não casa com o PDF é marcado como não
   ancorado e força revisão humana.
3. Score reproduzível: dado o mesmo input e as mesmas respostas de API, o score
   e o breakdown são idênticos. Pesos e penalidades vêm de configuração versionada,
   não de código espalhado.
4. Suíte de testes que roda sem gastar token e sem internet (respostas de LLM e
   de BrasilAPI gravadas como fixtures), mais um teste ao vivo opcional.
5. Nenhum dado sensível legível em repouso: documento em blob storage cifrado
   pela aplicação, campos sensíveis cifrados em coluna, CPF só mascarado e
   com hash, e um caminho de expurgo que funciona destruindo a chave (D15/D16).

## 3. Não-objetivos (ficam para fases seguintes)

- Frontend de qualquer tipo. Decisão do usuário: **só API + testes**. Revisto depois da
  fatia pronta: há uma tela de revisão (D34).
- Envio real de e-mail/alerta. As linhas de alerta são calculadas e persistidas;
  nada é despachado.
- Celery/RabbitMQ. Processamento assíncrono usa `BackgroundTasks` do FastAPI.
- OCR de documento escaneado. Revisto depois: OCR local e opcional (D44).
- Módulo avançado de due diligence (CNJ Datajud, Portal da Transparência) e todo
  o fluxo de consentimento. O schema nasce preparado; o código não existe.
  Revisto depois: CEIS e CNEP são consultados por CNPJ, sem consentimento (D40).
- Multiusuário, autenticação, permissões. Uma organização e um usuário
  semeados, sem login.
- KMS/Key Vault de verdade. A KEK vem de variável de ambiente, atrás de um
  Protocol — ver a dívida declarada em D15.
- Tipos de contrato além de NDA.

## 4. Anti-objetivos (fracasso mesmo que funcione tecnicamente)

- **Score caixa-preta.** Um número sem breakdown por dimensão, com os fatores
  exatos e a fonte de cada penalidade, é fracasso — contraria o art. 20 da LGPD
  e o posicionamento do produto.
- **Extração que o usuário tem de conferir inteira à mão.** Se não há como saber
  de onde veio um valor, o produto não economizou trabalho.
- **Dado sensível legível em repouso.** CPF em coluna própria, PDF em texto
  claro no storage, camada de texto ou trecho de origem sem cifra. O produto
  trata dado de terceiro por natureza; vazar isso num projeto de portfólio é o
  pior resultado possível. Ver D15.
- **Parecer consultoria jurídica.** Toda saída carrega disclaimer de triagem.

## 5. Restrições

| Restrição | Origem | Consequência |
|---|---|---|
| Python 3.14.4 é o interpretador do sistema | ambiente local | Projeto fixa **3.12** via `uv`; wheels de PDF/cripto ainda não cobrem 3.14 de forma confiável |
| Credencial Anthropic a configurar | `ANTHROPIC_API_KEY` vazia, `ant` ausente, sem profile em `~/.config/anthropic`; o usuário vai configurar | A chave entra antes da etapa de prompt; fixtures são **gravadas de corrida real** (ver D17) |
| BrasilAPI sem SLA, mantida pela comunidade | página do Notion | Timeout curto, cache local por CNPJ/CEP, falha de rede vira dimensão cadastral "indeterminada", nunca score otimista |
| **BrasilAPI não tem endpoint de CPF** | verificação do catálogo da API | Ver §9, decisão D3 — a página do Notion afirma validação de CPF via BrasilAPI; isso não existe |
| Conta GitHub do projeto: `RanierDalton` | usuário | Token ativo no `gh` já tem escopo `workflow` (verificado em 2026-12-18); CI via Actions não tem impedimento |

## 6. Abordagens consideradas

### 6.1 Escopo do jumpstart (decidido pelo usuário)

| Abordagem | Troca |
|---|---|
| **Fatia vertical** ← escolhida | Pouca infra, responde a pergunta de risco (alucinação do LLM) na primeira semana. Deixa a base menos arrumada. |
| Scaffold completo | Base pronta (Celery, Docker, CI, 13 entidades migradas) e nenhuma pergunta de produto respondida. |

Dentro da fatia, o usuário escolheu **só API + testes** sobre "API + tela mínima"
e "CLI + API": frontend não entra agora. A tela veio depois, em D34.

### 6.2 Como o PDF chega ao modelo

| Abordagem | Troca |
|---|---|
| **PDF nativo como `document` block + camada de texto extraída localmente** ← escolhida | O modelo vê o layout (tabelas, assinaturas, numeração de cláusula); a camada de texto local serve de gabarito para verificar os trechos citados. Duas leituras do mesmo arquivo, custo um pouco maior. |
| Só texto extraído com `pypdf`, prompt de texto | Mais barato e simples, mas perde layout — e layout é justamente onde vigência e multa costumam estar (tabelas, anexos). |
| Pipeline de OCR (Tesseract/Textract) antes do LLM | Necessário para escaneado, irrelevante para NDA digital. Custo de setup alto agora, ganho zero nesta fatia. |

### 6.3 Como garantir que o valor extraído está no documento

| Abordagem | Troca |
|---|---|
| **Campo `trecho_fonte` no schema + verificação por casamento de string na camada de texto** ← escolhida | Determinístico, barato, sem beta de API, e o trecho fica persistido para a tela de revisão futura. O modelo pode parafrasear e furar a verificação — isso é tratado como sinal, não como erro. |
| API de Citations (`citations: {enabled: true}`) | Provenance com índice de caractere e página, vindo do servidor. Mas é **incompatível com `output_config.format`** (retorna 400), o que custaria a saída estruturada — a espinha do pipeline. |
| Segunda chamada ao LLM como verificador | Mais cobertura semântica, dobra custo e latência, e um LLM validando outro não é evidência auditável. |

### 6.4 Assincronia

| Abordagem | Troca |
|---|---|
| **`BackgroundTasks` + coluna `status` no contrato** ← escolhida | Zero infra extra, suficiente para um worker. Perde a tarefa se o processo cair. |
| Celery + RabbitMQ | Retry e durabilidade de verdade; dois serviços a mais para provar nada nesta fatia. |

## 7. Arquitetura

```
POST /contratos (multipart: arquivo PDF, tipo=NDA)
   │  cifra o arquivo (DEK do contrato), sobe ao blob store, cria contrato
   │  status=recebido
   │  agenda BackgroundTask
   └─> 202 {id, status}

BackgroundTask: pipeline
   1. extrair camada de texto (pypdf)           -> texto_gabarito
   2. extração estruturada (LlmProvider escolhido em D23, PDF inteiro)
                                                -> ExtracaoNDA (Pydantic)
   3. verificar ancoragem de cada trecho_fonte contra texto_gabarito
                                                -> ancorado | nao_ancorado
   4. validação cadastral (BrasilAPI CNPJ/CEP, dígito verificador de CPF)
                                                -> validacoes_cadastrais
   5. análise de cláusulas vs. checklist de NDA  -> analises_clausulas
   6. score (cadastral + contratual, pesos renormalizados)
                                                -> scores_risco + breakdown
   7. derivar alertas de vigência/renovação      -> alertas (não despachados)
   8. status = aguardando_revisao | concluido | erro

GET /contratos/{id}        -> contrato + extração + validações + score + alertas
GET /contratos/{id}/score  -> score com breakdown completo
POST /contratos/{id}/revisao -> confirma ou corrige campos/cláusulas (D14)
POST /contratos/{id}/consultas -> refaz cadastro e sanções e recalcula o score (D46)
DELETE /contratos/{id}      -> expurga: apaga blob, destrói DEK (D15)
GET /contratos              -> lista, sem decifrar nada (D34)
GET /contratos/{id}/arquivo -> PDF original, decifrado em memória (D34)
GET /                       -> tela de revisão (D34)
GET  /healthz
```

Camadas: `api/` (rotas, schemas de request/response) → `services/` (pipeline,
score, validação) → `adapters/` (LLM, BrasilAPI, storage) → `db/`
(modelos SQLAlchemy, migrações Alembic). Adapters atrás de Protocol, para que o
teste injete fake sem monkeypatch.

## 8. Stack

| Peça | Escolha | Nota |
|---|---|---|
| Runtime | Python 3.12, gerenciado por `uv` | `uv` não está instalado; a instalação entra no plano |
| Web | FastAPI + Uvicorn | conforme a página |
| Validação | Pydantic v2 | mesmos modelos servem de schema de saída estruturada |
| ORM / migração | SQLAlchemy 2.0 + Alembic | |
| Banco | Postgres 16 em `docker-compose` | Docker 29 presente; `jsonb` e `uuid` são usados de fato |
| LLM | Strategy `LlmProvider` (D23): Anthropic, `claude-opus-5-5` (padrão), ou Gemini, `gemini-helium` | JSON Schema gerado do modelo Pydantic; no Opus, `fallbacks: "default"` + beta `server-side-fallback-2026-07-01` para o caso de recusa |
| PDF | `pypdf` para camada de texto | PDF vai inteiro ao modelo como `document` base64 |
| Blob storage | MinIO em `docker-compose`, atrás de Protocol `BlobStore` | fala S3; troca por S3/Azure sem tocar no pipeline (D16) |
| Criptografia | `cryptography` (AES-256-GCM), envelope com DEK por contrato | KEK via Protocol `KeyProvider`; em dev, variável de ambiente (D15) |
| HTTP | `httpx` | BrasilAPI, timeout 5s, 1 retry |
| Teste | `pytest`, `pytest-asyncio`, `respx` | fixtures gravadas; `@pytest.mark.live` para o teste pago |
| PDF sintético | `reportlab` | gera os NDAs de teste, sem documento real no repositório |

Custo estimado por NDA de 8 páginas: ~12k tokens de entrada, ~2k de saída →
cerca de US$ 0,09 em `claude-opus-5-5`. `claude-haiku-5-5` fica como opção para
volume, depois de medido contra a mesma suíte.

## 9. Decisões que fecham lacunas da especificação

As três primeiras são correções: a página do Notion, como está, não fecha.

**D1 — Direção do score (bug na especificação).** A página define cada dimensão
"partindo de 100 pontos e sofrendo penalidades", e ao mesmo tempo faixas em que
`< 30` é risco baixo e `> 85` é crítico. As duas coisas não convivem: um
contrato impecável somaria 100 e cairia em "crítico".

Decisão: **cada dimensão é pontuação de risco, começando em 0 e acumulando as
penalidades descritas, com teto em 100.** As faixas da página passam a valer
sem alteração. Em código: `risco_cadastral`, `risco_judicial`, `risco_sancoes`,
`risco_contratual`. Os nomes de coluna da página (`score_cadastral` etc.) são
mantidos no banco para não divergir do modelo documentado, com comentário
explicitando a semântica.

**D2 — Pesos na Fase 0.** Sem Datajud e sem Portal da Transparência, só existem
duas das quatro dimensões. Renormalizar sobre os pesos da página
(0,15 cadastral + 0,30 contratual = 0,45):

```
risco_composto_fase0 = (0,15 × risco_cadastral + 0,30 × risco_contratual) / 0,45
                     = 0,333 × risco_cadastral + 0,667 × risco_contratual
```

`risco_judicial` e `risco_sancoes` ficam nulos, e o breakdown registra
explicitamente `dimensoes_ausentes: ["judicial", "sancoes"]` e os pesos usados.
Um score da Fase 0 nunca é comparável a um da Fase 1; o breakdown carrega
`versao_modelo_score: "fase0.1"` para que isso seja detectável depois.

**D3 — CPF.** BrasilAPI não tem endpoint de CPF (o catálogo cobre CNPJ, CEP,
bancos, feriados, IBGE, FIPE, DDD, entre outros; CPF não está lá), e a consulta
oficial da Receita exige captcha. A página afirma validação de CPF via
BrasilAPI — não é possível.

Decisão: CPF recebe **validação de dígito verificador offline** (formato +
algoritmo), nada mais. A resposta da API marca `fonte: "algoritmo_local"` e
`situacao_cadastral: null`, para não sugerir confirmação oficial. Na dimensão
cadastral, CPF com dígito inválido penaliza; CPF válido não dá crédito.

**D4 — CPF em repouso.** Não se guarda CPF em texto claro. Grava-se
`cpf_mascarado` (`***.***.789-00`) para exibição e `cpf_hash`
(HMAC-SHA256 com pepper de ambiente) para reconhecer a mesma parte entre
contratos. O CNPJ, por ser dado público de pessoa jurídica, fica em claro.

**D5 — Trecho não ancorado.** Campo cujo `trecho_fonte` não é encontrado na
camada de texto (comparação normalizada: minúsculas, espaços colapsados,
acentos removidos) não é descartado nem aceito: vai para o banco com
`ancoragem: "nao_ancorado"`, entra na lista de revisão obrigatória, e o contrato
termina em `status = aguardando_revisao`. PDF sem camada de texto (escaneado)
sai como `erro` com motivo explícito — OCR é fase seguinte.

**D6 — Cláusulas críticas sempre revisadas.** Conforme a página, vigência,
renovação e multa exigem revisão humana no MVP. Independente da ancoragem,
esses três campos nascem `revisado_por_humano = false`, e o contrato só chega a
`concluido` depois de `POST /contratos/{id}/revisao`.

**D7 — Checklist de NDA.** Cláusulas verificadas: definição de informação
confidencial, exceções à confidencialidade, prazo de vigência, rescisão, prazo de sigilo
pós-término, obrigação de devolução/destruição, penalidade por descumprimento,
foro/lei aplicável, cessão e sucessão. Cada uma: presente/ausente/ambígua, com
trecho. O checklist e as penalidades vivem em `config/score_nda.yaml`,
versionado.

**D8 — Entidades nesta fatia.** `organizacoes` (uma, semeada), `contratos`,
`partes`, `validacoes_cadastrais`, `analises_clausulas`, `scores_risco`,
`alertas`. As seis restantes do modelo da página (`usuarios`,
`consentimentos`, `processos_judiciais`, `sancoes` e o que o módulo avançado
pedir) não são criadas agora. Chaves e nomes seguem o modelo documentado, para
que as migrações seguintes sejam aditivas.

**D9 — Falha de validação externa não melhora o score.** BrasilAPI fora do ar
não é "cadastro válido". A validação fica `situacao: "indeterminada"`, a
dimensão cadastral assume a penalidade de dado não confirmado, e o breakdown
registra o erro e o horário. Cache local de 24h por CNPJ/CEP reduz a exposição.

**D10 — Disclaimer na resposta.** Todo payload com score carrega um campo
`aviso` fixo, dizendo que a análise é triagem automatizada e não substitui
avaliação jurídica.

**D11 — Tabela de penalidades.** A página do Notion dá quatro penalidades
nominais; o checklist de nove cláusulas de D7 precisa de valor para cada uma.
Abaixo, a tabela completa. `[N]` = valor que vem da página; `[d]` = derivado por
mim a partir da criticidade da cláusula no contexto de NDA. Tudo vive em
`config/score_nda.yaml`, e cada linha do breakdown cita a regra que aplicou.

Dimensão **cadastral** (risco 0–100, teto 100):

| Condição | Risco | Origem |
|---|---|---|
| CNPJ com situação cadastral ≠ ATIVA | 100 (satura) | `[N]` "zera a dimensão" |
| CNPJ ou CPF com dígito verificador inválido | 100 (satura) | `[N]` |
| Razão social do contrato divergente da Receita | +20 | `[N]` faixa −15 a −20, topo por ser identidade da parte |
| CEP do contrato divergente do endereço do CNPJ | +15 | `[N]` faixa −15 a −20, base por ser dado acessório |
| Dado não confirmado (BrasilAPI indisponível, ver D9) | +25 | `[d]` |

Dimensão **contratual** (risco 0–100, teto 100):

| Cláusula ausente | Risco | Origem |
|---|---|---|
| Definição de informação confidencial | +20 | `[d]` define o objeto; sem ela o NDA não tem o que proteger |
| Prazo de vigência | +20 | `[d]` crítica por D6 |
| Rescisão | +15 | `[N]` |
| Penalidade por descumprimento | +15 | `[d]` |
| Prazo de sigilo pós-término | +15 | `[d]` sem ela o sigilo morre com o contrato |
| Obrigação de devolução/destruição | +10 | `[d]` |
| Exceções à confidencialidade | +10 | `[d]` |
| Foro / lei aplicável | +10 | `[d]` |
| Cessão e sucessão | +5 | `[d]` |

| Outros fatores contratuais | Risco | Origem |
|---|---|---|
| Multa desproporcional ou sem teto | +20 | `[N]` |
| Cláusula ambígua em ponto crítico | metade do valor de ausente, teto agregado 30 | `[N]` (−10 cada, teto −30) |

**D12 — Faixas.** Da página, com os limites fechados explicitados:
baixo `< 30`; médio `30 ≤ x ≤ 60`; alto `60 < x ≤ 85`; crítico `> 85`.
Comportamento por faixa conforme a página: alto aciona revisão humana
obrigatória, crítico bloqueia. Nesta fatia não há assinatura a bloquear, então
"bloqueia" se traduz em `status = aguardando_revisao` com
`bloqueio_critico: true` no payload.

**D13 — Quatro correções no modelo de dados da página.**

1. **`scores_risco` precisa de `contrato_id`.** A página amarra o score à parte,
   para reaproveitar histórico entre contratos — correto para cadastral,
   judicial e sanções. Mas `score_contratual` e o composto são propriedades do
   *contrato*: a mesma empresa em dois contratos tem risco contratual diferente.
   A tabela ganha `contrato_id` ao lado de `parte_id`; as dimensões reaproveitáveis
   continuam consultáveis por parte.
2. **`usuarios` entra na fatia.** `analises_clausulas.revisor_id` referencia
   `usuarios` no modelo da página, e D14 exige trilha de auditoria com autor.
   Sem autenticação nesta fatia, cria-se um usuário semeado ("revisor padrão"),
   para que a FK e a trilha sejam honestas em vez de decorativas.
3. **Falta tabela para os campos extraídos.** O modelo da página não tem onde
   guardar vigência, valores, multa, trecho de origem e estado de ancoragem —
   `contratos` não tem essas colunas e `analises_clausulas` é só o checklist.
   Entra `campos_extraidos` (extensão minha ao modelo documentado).
4. **A página diz "13 entidades" nos próximos passos, mas o diagrama tem 11.**
   Trato 11 como a verdade.

**D14 — Revisão corrige, não só atesta.** Decisão do usuário.
`POST /contratos/{id}/revisao` aceita, por campo ou cláusula, um veredito
(`confirmado` | `corrigido`) e, quando corrigido, o valor novo.
Consequências: `campos_extraidos` tem `valor_extraido` e `valor_corrigido`
separados (o que o modelo disse nunca é sobrescrito); toda alteração gera linha
em `revisoes` (autor, objeto, valor antes, valor depois, timestamp); e
`scores_risco` é **append-only** — correção gera novo cálculo, nunca `UPDATE`.
Cada linha de score grava `versao_modelo_score` e `hash_config_score`
(hash do `score_nda.yaml` usado), para que "mesmo input ⇒ mesmo score" continue
verificável depois de o config mudar. O score corrente é a linha mais recente.

**D15 — Criptografia e anonimização.** Instrução do usuário, e substitui a
resposta anterior de postergar retenção. Dado sensível não fica legível em
repouso em lugar nenhum:

- **Envelope encryption.** Uma DEK AES-256-GCM por contrato, embrulhada por uma
  KEK. Em desenvolvimento a KEK vem de variável de ambiente
  (`CAPIVARA_KEK`); o acesso à KEK fica atrás de um Protocol `KeyProvider`, para
  que KMS/Key Vault entre sem mexer no resto. **Dívida declarada:** KEK em
  variável de ambiente não é equivalente a HSM — está registrado aqui como
  consciente, não como pronto para produção.
- **Cifrado em repouso:** o PDF original, a `texto_gabarito`, os
  `trecho_fonte`, os valores extraídos e corrigidos, e o payload bruto de
  resposta do LLM.
- **Nome de pessoa física é cifrado** (`partes.nome_cifrado`); a coluna em claro
  `nome_razao_social` só aceita pessoa jurídica, por `CHECK` no banco.
- **Em claro:** CNPJ e razão social (dado público de pessoa jurídica), datas,
  score, breakdown e nomes de cláusula — é o que o breakdown precisa expor para
  ser auditável.
- **CPF nunca existe em coluna própria**, nem cifrado: só `cpf_mascarado` para
  exibição e `cpf_hash` (HMAC-SHA256 com pepper de ambiente) para reconhecer a
  mesma parte entre contratos, mantendo D4.
- **Pseudonimização.** Cada parte recebe `parte_ref` estável e derivada
  (HMAC), que é a chave usada em histórico e em qualquer agregação de risco.
  Consultar risco por parte não exige ler identidade.
- **Mascaramento na saída.** As respostas da API devolvem CPF mascarado sempre,
  sem exceção nesta fatia (não há autenticação para autorizar o contrário).
  Trecho de origem que contenha padrão de CPF sai com os dígitos mascarados.
- **Retenção.** `contratos` ganha `retencao_ate` e existe
  `DELETE /contratos/{id}`, que apaga o blob, destrói a DEK e mantém o registro
  com `status = expurgado` (sem conteúdo). Destruir a DEK torna o restante
  ilegível, o que é o mecanismo de expurgo.

**D16 — Documento vai para blob storage.** Instrução do usuário; `./storage`
local sai. Adapter `BlobStore` (Protocol) com `put`/`get`/`delete` por chave
opaca. Nesta fatia, **MinIO no `docker-compose`**, por falar S3 e rodar offline
no teste; S3 ou Azure Blob entram trocando a implementação, sem tocar no
pipeline. O arquivo é **cifrado pela aplicação antes do upload** (D15), de modo
que o bucket nunca vê texto claro — criptografia do provedor, quando houver,
é camada adicional, não a principal. `contratos.arquivo_url` guarda a chave do
blob, não URL assinada.

**D17 — Chave de API e fixtures.** O usuário vai configurar a chave. Logo as
fixtures de LLM são **gravadas de uma corrida real** (provam o shape real da
resposta), `pytest -m live` fica no pronto-quando, e o trabalho de prompt — a
parte mais arriscada da fatia — começa dentro desta fatia. Guarda de custo:
`pytest -m live` roda no máximo 3 NDAs por execução, e o adapter registra tokens
e custo por análise, somando no fim da suíte.

**D18 — Contrato sem dado cadastral.** NDA entre duas pessoas físicas, ou sem
CNPJ identificado, não tem dimensão cadastral. `risco_cadastral` fica nulo,
`dimensoes_ausentes` passa a `["cadastral", "judicial", "sancoes"]` e a
renormalização de D2 roda de novo sobre contratual sozinho — o composto vira
100% contratual. Isso é registrado no breakdown, porque um score assim não é
comparável ao de um contrato com empresa. Parte com só CPF carrega pouco sinal
cadastral por força de D3, e isso é intencional e visível no payload.

**D19 — Regras de alerta.** Dois tipos nesta fatia:
`vigencia_fim` (gatilhos em 90, 60 e 30 dias antes do fim) e
`janela_denuncia` (prazo para denunciar antes da renovação automática; usa o
prazo de aviso do próprio contrato quando extraído, e 30 dias como padrão
quando o contrato é omisso — registrando qual dos dois foi usado). Alerta
derivado de data ainda não revisada nasce `status = provisorio` e passa a
`ativo` quando a revisão de D14 confirma a data. Nada é despachado (§3);
`canal` é persistido como `nenhum`.

**D20 — Uma chamada ao LLM.** Extração e checklist de cláusulas saem da mesma
chamada, num só modelo `ExtracaoNDA` — a rejeição de "segunda chamada" em §6.3
era sobre verificação, mas vale aqui pelo mesmo motivo de custo e latência. A
estimativa de custo de §8 pressupõe isso.

**D21 — Correções da aprovação (2026-12-18).** Lacunas achadas ao reler o
design antes de implementar:

1. `contratos` ganha `texto_gabarito` e `payload_llm`, cifrados: D15 mandava
   cifrá-los, mas nenhuma tabela os guardava. Ganha também `erro_motivo`, em
   claro, que nunca deve conter conteúdo do documento.
2. Nome de pessoa física vai cifrado em `partes.nome_cifrado` (D15).
3. `partes` e `analises_clausulas` ganham `trecho_fonte`, `pagina` e
   `ancoragem`: o objetivo 2 exige trecho verificável em toda informação
   extraída, não só nos campos.
4. `analises_clausulas` ganha `presente_corrigido` e `revisado_em`: D14 proíbe
   sobrescrever a saída do modelo, e isso vale para cláusula também.
   `risco_detectado` é texto livre do modelo sobre o contrato, logo é cifrado.
5. O expurgo é provado pela impossibilidade de recuperar a DEK a partir do
   banco e da KEK. Quem tivesse guardado a DEK em claro ainda decifraria;
   por isso ela nunca é persistida nem registrada em log.
6. O MinIO saiu do Docker Hub e o quay.io passou a exigir login. O compose usa a
   imagem mantida pela Chainguard, fixada por digest.

**D22 — Correções da Tarefa 5 (2026-12-18).**

1. **Conferência de valor.** A ancoragem prova que o trecho existe, não que o valor
   foi lido corretamente dele. Datas, prazos e multa são conferidos por código contra
   o próprio trecho; o resultado fica em `campos_extraidos.conferencia`
   (`confere`, `diverge`, `nao_verificavel`), e `diverge` obriga revisão como
   `nao_ancorado`.
2. **`renovacao_automatica` vira campo extraído.** D6 a trata como crítica e D19
   depende dela, mas ela não estava na lista de campos. Sem renovação automática
   não há alerta de `janela_denuncia`.
3. **Limite do PDF é 23 MB, não 32 MB.** Os 32 MB da API valem para a requisição,
   e o PDF viaja em base64, um terço maior.
4. **`messages.create` no lugar de `messages.parse`.** O `parse` valida o JSON antes
   de expor o `stop_reason`: recusa ou corte virariam erro de validação, com trechos
   do contrato na mensagem. O esquema Pydantic é o mesmo.
5. **Custo soma todas as tentativas.** Com fallback, cada uma é cobrada no preço do
   modelo que a executou.

**D23 — Provedor de LLM trocável (2026-12-18).** Pedido do usuário: usar o Gemini,
cuja camada gratuita dispensa comprar crédito para desenvolver.

1. **Strategy `LlmProvider`**, escolhida por `LLM_PROVIDER`; `LLM_MODELO` troca o
   modelo. Prompt, esquema, validação e checagem de limites são comuns. O provedor
   só traduz a própria API e declara os seus limites de PDF.
2. **Não há troca automática entre provedores.** Um contrato iria, sem ninguém
   decidir, para uma segunda empresa. O `fallbacks` da Anthropic fica dentro dela.
3. **A camada gratuita do Gemini só recebe NDA fictício.** Nela, o Google pode usar
   o conteúdo para melhorar produtos, com revisão humana, e os termos pedem para não
   enviar dado pessoal ou confidencial. A API não informa a camada da chave, então
   isso é regra de operação, e não trava no código.
4. **Custo é sempre a preço de tabela**, mesmo na camada gratuita, para a guarda de
   custo e a comparação entre modelos continuarem valendo.
5. **Falha do provedor vira `ProvedorIndisponivel`**, com motivo legível (chave,
   crédito, limite de uso, rede) e sem a mensagem original da API.

**D24 — Correções da Tarefa 6 (2026-12-18).** Achados ao consultar a BrasilAPI real:

1. **Dados de sócios são descartados na entrada.** A resposta de CNPJ traz nome, faixa
   etária e CPF parcial de cada sócio, mais e-mail e telefone. `resultado_bruto`, que
   fica em claro, guarda só situação, razão social, CEP, município e UF. O CPF que a
   Receita põe no fim do nome de empresário individual é retirado, e não entra na
   comparação.
2. **404 é `indeterminada`.** Para CEP, a API responde 404 também quando os serviços de
   origem falham; para CNPJ, a base é uma cópia que pode não ter empresa recente.
3. **CPF com dígito válido é `indeterminada` com fonte `algoritmo_local`**, nunca
   `ativa`, que sugeriria confirmação oficial (D3). No score, os +25 de dado não
   confirmado valem só para a fonte `brasilapi`; CPF válido não soma pontos nem conta
   como dimensão cadastral presente (D18).
4. **A consulta de CEP só ocorre na divergência**, para mostrar ao revisor a cidade do
   CEP do contrato. A divergência vem do endereço que acompanha o CNPJ.

**D25 — Correções da Tarefa 7 (2026-12-18).**

1. **Várias partes: vale a pior.** D11 não dizia como juntar. Somar faria o número de
   partes virar risco. `scores_risco.parte_id` guarda a parte que determinou o valor.
2. **Só "multa sem teto" é cobrada.** NDA não tem valor de contrato com que comparar, então
   "desproporcional" não é calculável na Fase 0 e fica para o revisor.
3. **Tetos aparecem no breakdown** como linha negativa: a soma das linhas é o risco.
4. **`risco_detectado` não entra no score.** Com o modelo real, o texto variou entre
   contratos com a mesma cláusula.
5. **O composto é arredondado a duas casas antes da faixa**, e o hash ignora CRLF.
6. **Limitação conhecida: a média dilui fator grave.** CNPJ baixado com cláusulas
   perfeitas dá 33,3, médio; todas as cláusulas ausentes com CNPJ ativo dá 66,7, alto.
   Só chega a crítico quem vai mal nas duas dimensões. D26 trata o primeiro caso.

**D26 — Faixa mínima para fator grave (2026-12-18).** Decisão do usuário. CNPJ irregular ou
documento inválido, em qualquer parte, leva a faixa a pelo menos `alto`. A nota não muda,
e `faixa_minima_por` diz qual regra elevou a faixa. As regras ficam no YAML.

**D27 — Correções da Tarefa 8 (2026-12-18).**

1. **`data_alvo` é quando avisar; `data_limite`, o que vence.** Com uma data só, o alerta
   de denúncia cairia no último dia do prazo. Ele passa a sair 30 dias antes.
2. **Contrato enviado em cima da hora alerta no mesmo dia**, se todos os gatilhos já
   passaram e o prazo ainda não.
3. **`origem_prazo_aviso` ganha coluna**: D19 mandava registrar, e a tabela não tinha onde.
4. **Fim calculado é a véspera** do mesmo dia, N meses depois. Para dia inexistente, conta
   do dia 1º seguinte (Código Civil, art. 132, §3º).
5. **Limitação conhecida:** vigência já vencida com renovação automática não gera alerta,
   porque o fim do novo período não é extraído.

**D28 — Decisões da Tarefa 9 (2026-12-18).**

1. **O upload não passa pelo disco.** O Starlette grava em claro, em arquivo temporário, o
   que passa de 1 MB, e isso contrariava D15. O PDF fica na memória, e a requisição acima
   do limite é recusada antes de ser lida (413; sem `Content-Length`, 411).
2. **Análise interrompida vira `erro`** quando a API sobe. Não recomeça sozinha, para não
   pagar o modelo em laço. Supõe um único processo.
3. **O tamanho do documento decide onde ele é gravado**, não o tipo que o modelo informou:
   CPF numa parte marcada como PJ iria em claro. Nome só fica em claro com CNPJ válido.
4. **Parte só fica `ancorado` se o documento dela também estiver no PDF.** Sem isso, um CNPJ
   trocado pelo modelo validaria a empresa errada sem aviso.
5. **`partes.ordem` ganha coluna:** o breakdown aponta para a parte pela posição.
6. **Divergências cadastrais ficam em `resultado_bruto`**, para a revisão recalcular o score.
7. **Só hosts locais são aceitos**, porque a API não tem login (§3).
8. **Limitação conhecida:** o mesmo PDF enviado duas vezes gera dois contratos e duas
   cobranças do modelo. Resolvida em D42.

**D29 — Decisões da Tarefa 10 (2026-12-18).**

1. **Revisão obrigatória:** os seis campos de vigência, renovação e multa, incluídos
   `renovacao_automatica` e `multa_tem_teto`, que o código não sabe conferir; e todo campo ou
   cláusula `nao_ancorado` ou `diverge`. A API marca cada um com `pendencia`.
2. **Tudo ou nada:** faltando um item obrigatório, nada é gravado (422 com a lista).
3. **Confirmar também gera linha em `revisoes`**, com antes igual a depois: a trilha mostra
   quem atestou, e não só quem mudou.
4. **`valor_novo: null` é "não consta no contrato"**, e vira vazio cifrado em
   `valor_corrigido`. Coluna nula continua sendo "nunca corrigido".
5. **Contrato `concluido` aceita nova correção**, com outra linha de auditoria e outro score.
6. **O recálculo usa a consulta cadastral já gravada**, sem ir à BrasilAPI: entre dois scores
   só mudam a revisão e, se o arquivo foi editado, as regras, identificadas pelo hash.
7. **Valor corrigido passa por conferência de formato.** Uma data mal escrita apagaria os
   alertas em silêncio.
8. **Partes também são revisadas** (decisão do usuário, 2026-12-19). Parte `nao_ancorado` é
   obrigatória. Corrigir troca o documento, que precisa ter dígito verificador certo, e consulta
   a BrasilAPI de novo, antes de abrir a transação. A linha de `partes` é atualizada: o documento
   antigo fica em `revisoes`, e a leitura do modelo, em `payload_llm`. CPF entra na trilha só
   mascarado. `validacoes_cadastrais` ganha `criado_em`, e vale a linha mais recente.
9. **Limitação conhecida:** só o documento da parte pode ser corrigido; nome e papel, não.
   Resolvida em D45.

**D30 — Decisões da Tarefa 11 (2026-12-19).**

1. **O expurgo limpa tudo que está em claro sobre as partes:** nome, CNPJ, `cpf_mascarado`,
   `cpf_hash`, `parte_ref`, papel e a resposta da BrasilAPI. O pseudônimo também sai, porque
   com o pepper ele ainda aponta para a pessoa. Os alertas são apagados.
2. **Ficam** as linhas cifradas, sem chave, a trilha de revisão e os scores.
3. **Banco primeiro, arquivo depois.** Falha no storage responde 503, com a chave já
   destruída, e repetir o pedido apaga o arquivo. O expurgo é idempotente.
4. **Expurgar vale em qualquer estado**, e uma análise em andamento não grava mais nada.
5. **A consulta de um contrato expurgado devolve listas vazias** e o último score.
6. **Limitações conhecidas:** cópias antigas da DEK sobrevivem em backup, no WAL e em linhas
   mortas do Postgres até o `VACUUM`, e só servem junto com a KEK; `retencao_ate` não dispara
   nada (revisto em D43); o que foi enviado ao provedor de LLM segue a retenção dele.

**D31 — Decisões da Tarefa 12 (2026-12-19).**

1. **O teste ao vivo exige acerto total contra um gabarito**, e não 80% de ancoragem: com
   contratos sintéticos, qualquer erro é achado.
2. **Teste pago só com `-m live` explícito**, com no máximo 3 chamadas e US$ 1 por execução,
   somando o gravador, conferidos antes de cada chamada.
3. **Só se grava resposta que bate com o gabarito.** Cada gravação guarda modelo, data e hash
   do prompt e do esquema; hash diferente gera aviso na suíte.
4. **Resultado:** 12 chamadas ao `gemini-helium`, seis NDAs duas vezes, acerto total, cerca de
   US$ 0,40 a preço de tabela. A Anthropic segue sem teste com chave real.

**D32 — Medição em NDAs difíceis (2026-12-19).** A avaliação de D31 acertou tudo em contratos
curtos e limpos, e por isso não mostrava onde o sistema erra.

1. **Seis NDAs fictícios, uma dificuldade cada:** longo com anexos e números-isca, o mesmo texto
   em duas colunas, quadro-resumo, quadro que contradiz o corpo, redação só por extenso, e
   digitalização com OCR ruim. Contrato real continua fora: exigiria camada paga e autorização.
2. **A métrica principal é o erro silencioso.** Cada item é certo, alarme falso, erro avisado,
   erro que só a revisão obrigatória pega, ou erro que ninguém seria chamado a olhar. A regra é
   a própria `pendencia` da revisão, e não uma cópia.
3. **Primeiro, o código sozinho.** Uma resposta perfeita, escrita à mão, passa pela ancoragem e
   pela conferência. O que for acusado é alarme falso do código. Roda na suíte, de graça.
4. **A medição paga só roda com o número de chamadas escrito no comando**, até 18 por execução,
   e para ao passar de US$ 1,50. As respostas são gravadas, e refazer a conta não custa nada.
   O limite de 3 chamadas de D17 continua valendo para os testes.
5. **Linha de base do código:** nos cinco NDAs com texto confiável, 4 alarmes falsos em 95
   itens (quebra de página, e data e percentual por extenso). No OCR ruim, 12 em 19: o código
   desconfia, como deve.
6. **Resultado com o `gemini-helium`:** 11 respostas (US$ 0,49 a preço de tabela), 209 itens,
   nenhum valor errado e 21 alarmes falsos, 19 deles no OCR ruim. As contradições foram
   apontadas e as iscas, ignoradas. Das 12 respostas previstas, faltou a segunda da redação
   confusa, por erro 503 do provedor; foi o único caso medido uma vez só.
7. **O gabarito mudou depois da medição.** Na primeira conta havia 3 erros silenciosos: o modelo
   chamou de ambígua a arbitragem "da câmara escolhida", que o texto não identifica. O modelo
   tinha razão, e as duas leituras passaram a ser aceitas. Na segunda leitura do mesmo contrato
   longo, ele disse "presente": cláusula discutível varia entre execuções, e o score varia junto.
8. **O que isto não prova:** os textos são fictícios e têm o mesmo autor do prompt e do gabarito.
   O risco que resta é o contrato real e o provedor fora do ar, que falhou em 3 de 14 pedidos.

**D33 — Correções vindas da medição (2026-12-19).** Completa D22 e D29.

1. **Cláusula `ambigua` exige revisão**, com motivo `ambigua` em `pendencia`. Ela pesa no score, e
   o modelo oscilou entre "ambígua" e "presente" no mesmo contrato. Confirmar que é ambígua
   também conclui. Vale também para contrato já concluído: a próxima correção pedirá esse item.
2. **O inverso continua descoberto:** se o modelo disser "presente" para uma cláusula duvidosa,
   nada avisa. Exigir revisão de todas as cláusulas cobriria isso, ao custo de mais trabalho.
3. **A conferência lê data e percentual por extenso**, de 1 a 100% e de 2000 a 2099. O número só
   vale se for lido inteiro: "dez vírgula cinco por cento" não confere com 5%, e diverge.
4. **Sequência de numerais tem tamanho máximo.** Sem ele, uma citação hostil, só com números,
   prendia a conferência por mais de um minuto.
5. **Efeito nas respostas gravadas:** alarmes falsos de 21 para 19, todos no OCR ruim. A linha de
   base do código caiu de 4 para 2, ambos por quebra de página. Contrato já analisado mantém a
   conferência antiga.

**D34 — Tela de revisão (2026-12-19).** Revê o não-objetivo "frontend" da seção 3.

1. **HTML, CSS e JavaScript puros, servidos pela própria API.** São duas telas e um formulário.
   Um framework traria outra cadeia de dependências e um passo de build. Se a tela crescer, com
   login e vários revisores, a escolha deve ser refeita.
2. **O PDF fica ao lado dos itens**, e cada item abre a página citada. Revisar sem ver o
   original seria só concordar com o modelo. O trecho não é destacado dentro do PDF: o leitor é
   o do navegador, que só aceita o número da página.
3. **Não existe "confirmar tudo".** O botão de concluir só libera depois de uma decisão por item
   obrigatório. Isso não impede confirmar sem ler, mas não convida a isso.
4. **Texto do contrato é hostil.** Ele entra na página só como texto, nunca como HTML, e a
   política de conteúdo bloqueia script embutido e qualquer endereço de fora.
5. **Nada fica salvo no navegador.** As respostas vão com `no-store`, para o navegador não guardar
   em claro o que o banco guarda cifrado. O custo: decisão não enviada se perde ao fechar a
   página, que avisa antes.
6. **O PDF mostra o CPF inteiro**, que o resto da API mascara, e o leitor permite baixar o
   arquivo em claro. É o preço de conferir com o original. Sem login, quem alcança a porta vê tudo.
7. **A lista não decifra nada.** Pessoa física aparece como "Pessoa física". Traz os 100
   contratos mais novos, sem paginação.
8. **Valor digitado em formato duvidoso é recusado.** "50.000" é cinquenta mil; "50.00" pode ser
   cinquenta ou um erro, e a tela pede de novo.
9. **Verificação:** rotas, cabeçalhos e a ausência de `innerHTML` têm teste automático. O
   comportamento da tela foi testado à mão no navegador, e nada na CI o repete. Mudou em D38.

**D35 — Medição em textos de outras pessoas (2026-12-20).** Responde ao item 8 de D32: até aqui,
prompt, contrato e gabarito tinham o mesmo autor.

1. **Cinco modelos públicos, de cinco autores:** UFG, PGE-SP, Unicamp, USP e Município de
   Joinville. Um sexto, da Secretaria de Agricultura de SP, repete o da PGE-SP e ficou de fora.
2. **O texto deles não entra no repositório.** Só o da PGE-SP traz licença, que pede crédito e uso
   não comercial. Nos outros não encontramos nenhuma. Aqui ficam o endereço, a impressão digital
   do texto, o que preenchemos e citações curtas no gabarito.
3. **Instituições, pessoas, CNPJs e a patente citada foram trocados** por nomes fictícios. Sobra a
   redação do autor, que é o que interessa medir. A diagramação é nossa, e não a original.
4. **O gabarito foi escrito antes de qualquer resposta do modelo.** Estes textos são vagos, e onde
   cabem duas leituras as duas valem, com o motivo no código. Isso torna o teste mais brando
   nesses itens: um acerto ali prova pouco.
5. **Custo da escolha:** sem os arquivos, os testes que leem esses contratos são pulados, e a CI
   está nesse caso. Se a instituição mudar o texto, o download é recusado até reler o gabarito.
6. **O que estes textos já mostraram, sem chamar o modelo:** sigilo "por tempo indeterminado"
   aparece em dois dos cinco, e o formato da extração só aceita meses. O valor sai nulo, e a tela
   mostra "Não consta no contrato", o que é falso. Fica como pendência.
7. **O que continua descoberto:** nenhum dos cinco tem multa em dinheiro, e todos vêm do setor
   público. NDA entre empresas, com multa e negociação, segue sem medição.

**D36 — Resultado nos textos de outras pessoas (2026-12-20).** Cinco chamadas ao `gemini-helium`,
uma por contrato. Quatro responderam, por US$ 0,20 a preço de tabela.

1. **76 itens, nenhum errado.** O gabarito não mudou depois de ver as respostas. Em 5 dos 76, o
   acerto depende da segunda leitura que D35 já aceitava; nos outros 71, é a leitura principal.
2. **Um aviso do código, e procedente:** o modelo trocou "e que esta perdurará" por "e esta
   perdurará" ao citar o contrato da UFG. O valor estava certo, e a citação não era literal.
3. **O contrato da Unicamp foi recusado pelo Gemini, com motivo `RECITATION`:** a resposta repetia
   texto que ele reconhece como publicado. Pedimos citação literal, e NDA costuma ser feito de
   texto padrão, então isso pode atingir contrato real. Há relatos do mesmo bloqueio em documentos
   jurídicos de quem os enviou. **Repetir o mesmo pedido não resolve:** mais três tentativas no
   mesmo dia, três recusas (4 de 4), sem nenhum texto de volta. Que a causa seja a citação
   literal é hipótese, ainda sem teste.
4. **Hoje, essa recusa encerra a análise em `erro`**, com um motivo que o usuário não entende. E a
   medição não soma o custo de um pedido recusado: pela entrada, US$ 0,006 cada, a preço de tabela.
5. **O que isto não prova:** uma resposta por contrato não mede variação, e quatro contratos são
   poucos. Continuam sem medição os itens de D35.7.

**D37 — Segunda tentativa quando a resposta é bloqueada por cópia (2026-12-20).** Muda D20 e
resolve o item 4 de D36.

1. **Só no bloqueio por cópia, e uma vez só**, o extrator repete o pedido com uma instrução a mais:
   citações de 4 a 8 palavras. As outras recusas seguem sem repetição. O primeiro pedido não
   mudou, então as medições anteriores continuam valendo.
2. **Funcionou no contrato da Unicamp:** a primeira tentativa foi bloqueada, pela quinta vez em
   cinco, e a segunda respondeu. Custou US$ 0,053, somadas as duas. Isso apoia a hipótese da
   citação literal, mas é um contrato e uma resposta.
3. **Resultado: 17 de 19 itens certos.** Nos outros dois, vigência e cessão, o modelo respondeu
   "ambígua" e o gabarito dizia "presente". O motivo dele tem base no texto: a cláusula 7.1 só dá
   prazo ao sigilo, e a 8.2 proíbe a cessão que a 8.3 admite com aprovação. O gabarito não mudou,
   porque a resposta já tinha sido vista. Os dois contam como erro.
4. **A medição tinha um defeito:** não aplicava a regra de D33.1, e dizia que ninguém olharia uma
   cláusula ambígua. No sistema, ela vai para revisão. Corrigido, e as contas antigas não mudaram.
5. **O que se perde:** citação curta mostra menos contexto a quem revisa. A da vigência ancorou sem
   trazer o prazo. Se a segunda tentativa também for bloqueada, a análise termina em erro, agora
   com uma mensagem que explica o motivo.
6. **O custo de uma falha vem no próprio erro** e entra no teto da medição. No sistema, ele
   continua só no log.
7. **As respostas gravadas dos contratos públicos têm as citações cortadas** em até 8 palavras,
   porque o texto é de terceiros. O corte mantém o veredito do código sobre cada citação, e a
   conta saiu igual. Se nenhum pedaço de 8 palavras mantiver o veredito, a citação é omitida e
   o item fica como não ancorado. A citação inteira se perde. Para não misturar as pastas, casos
   públicos e fictícios são medidos em separado.

**D38 — Teste da tela num navegador de verdade (2026-12-20).** Muda o item 9 de D34.

1. **Playwright com o Chrome já instalado**, na máquina e no executor do GitHub. Nenhum navegador é
   baixado. O custo: a versão do Chrome não é fixa, e uma atualização dele pode quebrar um teste.
2. **A aplicação é a verdadeira**, com Postgres, numa porta livre. Só o modelo, a BrasilAPI e o
   storage são simulados. Os testes conferem o que ficou gravado, e não só o que a tela diz.
3. **O que está coberto:** envio do PDF até a revisão concluída, correção de cada tipo de valor,
   desfazer, texto hostil no contrato, página citada do PDF, saída com decisão não enviada, falha
   de rede ao enviar, arquivo recusado, contrato com erro e contrato expurgado. Erro de script na
   página reprova qualquer um deles.
4. **Os testes foram testados:** 16 defeitos postos de propósito em `app.js`, um por vez, e cada um
   reprovou pelo menos um teste.
5. **Sem Chrome, os testes falham em vez de ser pulados.** Um teste pulado em silêncio passaria por
   cobertura que não existe.
6. **O que fica de fora:** a aparência, outros navegadores, celular, leitor de tela e o desenho do
   PDF na página certa, que é do leitor do Chrome. O teste confere só o endereço pedido.

**D39 — Prazo indeterminado é um valor (2026-12-20).** Resolve a pendência de D35.6.

1. **`vigencia_meses` e `prazo_sigilo_meses` aceitam a palavra `indeterminado`**, além do número.
   Nulo volta a ter um sentido só: o documento não diz. A vigência entrou junto porque tinha o
   mesmo defeito, e mudar o pedido duas vezes custaria duas medições.
2. **Nenhuma coluna nova.** O valor já é texto cifrado, e o nome do campo continua o mesmo, para
   não quebrar contratos e respostas já gravados. O custo: um campo "em meses" traz uma palavra.
3. **O código confere a palavra na citação:** prazo ou tempo indeterminado, perpétuo, vitalício,
   sem prazo determinado. "Perpétuo" e "vitalício" precisam estar ligados ao sigilo ou ao prazo:
   "licença perpétua" não serve. Uma forma não prevista vira "diverge" e vai para uma pessoa.
   Continuam passando a negação ("não por prazo indeterminado") e o prazo indeterminado de outra
   coisa, como já acontece com números.
4. **Prazo misto:** se só parte das informações tem sigilo sem fim, como segredos de negócio, vale
   o número das demais. A parte sem fim não aparece no campo.
5. **Não muda score nem alertas.** Sigilo sem fim pode ser bom ou ruim, conforme o lado de quem lê.
   Sem data de fim, não há alerta de vigência.
6. **O gabarito de dois contratos públicos mudou** (PGE-SP e Joinville), porque o formato mudou. As
   respostas do pedido antigo contam três erros nesse gabarito. Elas ficam gravadas como registro,
   e o teste usa a mais nova de cada contrato. Os números de D36 valem para o formato daquela data.
7. **Medido no `gemini-helium`:** três chamadas, US$ 0,145, 57 de 57 itens certos. Ele respondeu
   "indeterminado" na PGE-SP e em Joinville, e manteve 120 meses no contrato longo, que mistura dez
   anos com prazo indeterminado.
8. **O que isto não prova:** uma resposta por contrato não mede variação. Os outros oito contratos
   das medições e as seis respostas usadas na suíte comum são do pedido anterior.

**D40 — Sanções no CEIS e no CNEP (2026-12-20).** Decisão do usuário, depois de comparar fontes.

1. **Fonte: a API do Portal da Transparência**, com chave gratuita pedida pelo usuário. Sem a chave,
   nada é consultado e a dimensão continua ausente, como antes. A lista para baixar, sem chave,
   evitaria a dependência, mas traria para o banco dados de pessoas que não são partes.
2. **Só CNPJ com dígito válido é consultado.** CPF nunca sai do sistema. A página previa
   consentimento antes da consulta; para empresa ele é dispensado, porque o dado é público e a
   consulta é sobre a parte do contrato, não sobre qualquer pessoa citada nele.
3. **Pontos da página:** CEIS 60, CNEP 80, peso 0,25. Cada cadastro conta uma vez, pela sanção mais
   grave, porque o mesmo fato costuma gerar vários registros. Encerrada há mais de 5 anos vale
   metade. Sem data de fim, a sanção conta como em vigor.
4. **A referência é o dia da consulta, no horário de Brasília**, e não o dia do cálculo. Refazer a
   conta na revisão dá o mesmo resultado.
5. **Sanção em vigor leva a faixa a pelo menos "alto"** (D26). Sem isso, uma empresa no CEIS com o
   resto limpo teria nota 21, faixa baixa.
6. **Sanções só entram na média se aumentarem a nota.** Pela média simples, a terceira dimensão
   presente diluiria as outras: um contrato sem nenhuma cláusula cairia de 67 para 43. Não estar
   numa lista de punidos não compensa cláusula que falta. `pesos_usados` diz se ela entrou.
7. **Falha é "não confirmado", com 25 pontos, e não apaga o que foi achado.** O CEIS com sanção e o
   CNEP fora do ar trazem os dois. Objeto vazio, página HTML com 200 e registro de outro CNPJ são
   falha, nunca "nada consta". Mais de 5 páginas por cadastro também é falha.
8. **Registro de filial da mesma empresa conta.** Os 8 primeiros caracteres do CNPJ são a pessoa
   jurídica. Se a busca pela matriz traz as filiais, só a chave de verdade vai dizer.
9. **Tabela `sancoes`, uma linha por consulta**, e não por sanção, como na página: "nada encontrado"
   também precisa ficar gravado. Guarda o CNPJ consultado; se o revisor corrige o documento, a
   consulta antiga fica, mas não vale mais para a parte. O texto da publicação, que pode citar
   pessoas, é descartado na entrada, e o expurgo limpa CNPJ e registros.
10. **A tela mostra cada sanção com o órgão, o período e o link**, avisa que ela trata de contratos
    com o poder público e que "nada encontrado" não é certidão negativa.
11. **O que não foi verificado:** o formato do CNPJ que a API aceita, a filial e o limite de uso.
    Os testes simulam a API pelo contrato publicado por ela. `tests/verificar_sancoes.py` faz a
    conferência com a chave, de graça, e deve rodar antes do primeiro uso.
12. **A regra mudou de versão:** `fase0.2`. Scores antigos continuam com `fase0.1`.

**D41 — Fontes pesquisadas e não integradas (2026-12-20).** Decisão do usuário: documentar, sem
código de conexão.

1. **Serasa, Boa Vista e SPC ficam fora.** Não publicam a API para quem não é cliente, e a Lei
   12.414 restringe o uso do score a risco de crédito ou financeiro (art. 7º) e a quem tem
   relação comercial com o consultado (art. 15). Um NDA, em geral, não preenche nenhum dos dois.
2. **Serpro, para CPF, fica fora por custo e contratação:** só empresa ou órgão público, com
   e-CNPJ, pagando por consulta. CPF continua só com o dígito verificador (D3).
3. **Nenhum adaptador sem acesso.** Escrito agora, ele passaria nos testes simulados e pareceria
   uma integração que existe. O padrão de porta e adaptador já permite ligar uma fonte nova quando
   houver acesso, sem preparação.
4. **A PGFN é a próxima candidata, se houver uma:** dívida ativa da União, dados abertos e grátis.
   O custo é manter arquivos trimestrais com dados de pessoas que não são partes.
5. **O README tem a tabela, com os links oficiais e os preços vistos na pesquisa.** Preço e regra de
   contratação mudam; os valores valem para dezembro de 2026.

**D42 — O mesmo PDF devolve a análise que já existe (2026-12-20).**

1. **O envio repetido responde 200, com o id da análise e `ja_existia: true`.** Nada é gravado e o
   modelo não é chamado. Uma segunda análise do mesmo texto daria, no máximo, outra opinião do
   modelo, pelo mesmo preço. Recusar com 409 obrigaria quem envia a procurar a análise sozinho.
2. **Igual quer dizer os mesmos bytes.** O mesmo contrato salvo de novo, ou digitalizado de novo, é
   outro arquivo e tem outra análise. Comparar o texto exigiria extrair antes de aceitar o envio.
3. **A marca é um HMAC do SHA-256 do arquivo, com o pepper**, e não o SHA-256 puro. Quem tivesse o
   banco e uma cópia de um contrato conhecido poderia confirmar que ele passou por aqui.
4. **Análise em erro não conta.** A mensagem de erro manda reenviar, e o reenvio precisa funcionar.
   Contrato expurgado perde a marca, porque com o pepper ela ainda reconheceria o arquivo.
5. **Dois envios ao mesmo tempo:** um índice único parcial no banco decide. O que perde apaga o
   arquivo que já tinha gravado no blob e recebe a análise do outro.
6. **Contratos antigos ficam sem marca.** Para marcá-los seria preciso decifrar cada PDF; o primeiro
   reenvio de um deles ainda gera uma análise nova.

**D43 — Prazo de retenção com expurgo confirmado (2026-12-23).** Até aqui, `retencao_ate` existia no
banco e nenhum código a preenchia.

1. **O prazo é opcional, em `RETENCAO_DIAS`, contado do envio.** Não há padrão: por quanto tempo
   guardar depende da finalidade, e quem opera decide. Vazio, o contrato fica sem prazo.
2. **A data é gravada em cada contrato.** Mudar a configuração não encurta nem estende o prazo de
   quem já foi enviado. Contratos anteriores a esta decisão ficam sem prazo.
3. **`retencao_ate` é o último dia de guarda.** O contrato vence no dia seguinte, no horário de
   Brasília.
4. **Vencer não apaga nada sozinho.** `python -m capivara.retencao` lista os vencidos, em qualquer
   estado, e só expurga depois que alguém digita "apagar". Sem terminal, não apaga. O expurgo não
   tem volta, e um prazo digitado errado não deve destruir contratos de madrugada.
5. **O custo:** se ninguém rodar o comando, o contrato vencido continua guardado.
6. **Se um arquivo não puder ser apagado, os outros seguem.** O contrato já está ilegível e sai da
   lista; o comando mostra o id para repetir pelo `DELETE`.

**D44 — OCR local com o Tesseract, só nas páginas digitalizadas (2026-12-23).** Decisão do usuário,
depois de um teste.

1. **O modelo já lê a imagem; o que faltava era o texto para conferir as citações.** Pedir esse texto
   ao próprio modelo faria dele o conferente de si mesmo. Serviço de nuvem foi descartado porque
   mais uma empresa receberia o contrato inteiro.
2. **Tesseract, e não RapidOCR.** Foram 169 citações reais do modelo, em 10 NDAs fictícios
   transformados em imagem. Citações corretas ainda encontradas:

   | Digitalização simulada | Tesseract | RapidOCR padrão | RapidOCR latino |
   |---|---|---|---|
   | Boa, 300 dpi | 169 | 142 | 141 |
   | Inclinada 1,5°, 200 dpi | 146 | 119 | 108 |
   | Ruim, 150 dpi | 128 | 105 | 113 |

   A maior parte da diferença veio do contrato em duas colunas. O Tesseract levou cerca de 1,3 s por
   página, e o RapidOCR, 7,3 s.
3. **A página é endireitada antes.** Nas inclinadas, 146 viraram 154. Nas ruins não ajudou (125).
4. **A decisão é por página:** menos de 200 caracteres e pelo menos uma imagem. Antes, o limite valia
   para o arquivo inteiro, e um PDF com parte das páginas digitalizada passava sem aviso. O pouco
   texto que a página tiver fica, porque costuma ser o carimbo da assinatura eletrônica.
5. **A conferência continua exata.** Citação que o OCR leu diferente vai para uma pessoa. Aceitar
   semelhança deixaria passar "3.200.009" por "3.200.000".
6. **`paginas_ocr` guarda quais páginas foram lidas assim**, e a tela avisa para conferir os valores.
7. **O OCR é opcional.** Sem o Tesseract, o PDF digitalizado termina em erro, com o motivo, e o misto
   segue: `paginas_nao_lidas` guarda as páginas sem leitura, e a tela avisa que as citações delas não
   puderam ser conferidas (2026-12-24). `TESSERACT_CMD` errado falha na subida.
   Página em que o OCR leu menos de 20 caracteres também entra em `paginas_nao_lidas`: antes, ela
   aparecia como "lida por OCR". No teste, folha ilegível, em branco ou só com assinatura deu 0, e a
   última página do NDA, que só tem a data, deu 35. Não pega lixo volumoso: página invertida deu 1.778.
8. **Imagem e texto passam por pipe**, sem arquivo temporário: em disco, o contrato ficaria legível
   fora da cifra. O PDFium não aceita duas threads, então há uma trava em volta dele.
9. **O modelo leu bem as imagens (2026-12-23).** Foram 3 chamadas ao `gemini-helium`, US$ 0,106 no
   total, com o `nda_completo` nas três qualidades do item 2. Nenhum valor, parte ou cláusula errado,
   e as 19 citações de cada resposta estavam no original. O OCR confirmou 19, 19 e 18: na ruim, leu
   "sigiloso," por "sigiloso.". É um NDA curto, chamado uma vez por qualidade, e não uma taxa de acerto.
10. **O que não foi verificado:** papel de verdade, com carimbo, dobra ou foto de celular, e a leitura
    pelo modelo de quadros e colunas digitalizados. Página deitada ou de cabeça para baixo não é
    corrigida, e quadros perdem linhas no OCR.

**D45 — Nome e papel da parte também podem ser corrigidos (2026-12-24).** Resolve D29.9.

1. **O item de revisão da parte ganha `nome` e `papel`**, opcionais. O que não vier fica como está, e
   nenhum dos dois pode ficar vazio.
2. **Corrigir o nome não consulta a Receita de novo.** A razão social já consultada é comparada com o
   nome novo, e a divergência some ou aparece no score. Vale D29.6: só o documento volta à rede.
3. **`revisoes.atributo`** diz qual dado a linha registra: `nome`, `papel` ou, se nulo, o valor
   principal, que na parte é o documento. Toda revisão de parte deixa a linha do documento; nome e
   papel só deixam linha quando mudam.
4. **Nome de pessoa física continua cifrado**, e CPF digitado no nome entra na trilha mascarado.
5. **Trocar o documento depois mantém o nome corrigido.** Antes, o nome voltaria ao da extração.

**D46 — Cadastro e sanções podem ser consultados de novo (2026-12-24).** Se a BrasilAPI estivesse fora
do ar na hora da análise, a penalidade de D9 ficava para sempre. A única saída era redigitar o mesmo CNPJ.

1. **`POST /contratos/{id}/consultas`** refaz as consultas de todas as partes com CNPJ válido e grava um
   score novo. Não chama o modelo, e não muda status, valores, alertas nem pendências da revisão.
2. **É uma pessoa que pede.** A revisão continua sem voltar à rede (D29.6): assim, cada score novo tem
   uma só causa, a correção de alguém ou uma mudança na fonte.
3. **Falha não apaga resposta.** Uma falha só é gravada se não havia nada antes, ou se o que havia
   também era falha sem nenhum registro. A API diz em `sem_resposta` quais fontes falharam.
4. **Vale o cache de 24h.** Se a resposta é a mesma já gravada, nada é escrito, nem score.
5. **Uma correção feita durante a consulta prevalece:** a resposta do CNPJ antigo é descartada.

## 10. Modelo de dados da fatia

Onze tabelas. Nomes de coluna seguem o diagrama da página onde ele existe, com as
correções de D13 e as adições de D14/D15 marcadas.

| Tabela | Colunas além de `id` |
|---|---|
| `organizacoes` | `nome`, `cnpj` |
| `usuarios` | `organizacao_id`, `nome`, `email`, `papel` |
| `contratos` | `organizacao_id`, `tipo`, `arquivo_url` (chave do blob), `data_upload`, `status`, `retencao_ate`+, `dek_embrulhada`+, `texto_gabarito`+🔒, `paginas_ocr`+ e `paginas_nao_lidas`+ (D44), `payload_llm`+🔒, `erro_motivo`+, `marca_arquivo`+ (D42) |
| `partes` | `contrato_id`, `tipo_pessoa`, `nome_razao_social` (só PJ), `nome_cifrado`+🔒 (só PF), `papel_contrato`, `cnpj`, `cpf_mascarado`+, `cpf_hash`+, `parte_ref`+, `trecho_fonte`+🔒, `pagina`+, `ancoragem`+ |
| `campos_extraidos`+ | `contrato_id`, `campo`, `valor_extraido`🔒, `valor_corrigido`🔒, `trecho_fonte`🔒, `pagina`, `ancoragem`, `conferencia`+, `revisado_por_humano`, `revisor_id`, `revisado_em` |
| `validacoes_cadastrais` | `parte_id`, `fonte`, `situacao`, `data_consulta`, `resultado_bruto` (jsonb) |
| `analises_clausulas` | `contrato_id`, `clausula_tipo`, `presente`, `presente_corrigido`+, `risco_detectado`🔒, `trecho_fonte`+🔒, `pagina`+, `ancoragem`+, `revisado_por_humano`, `revisor_id`, `revisado_em`+ |
| `scores_risco` | `parte_id`, `contrato_id`+, `score_cadastral`, `score_judicial`, `score_sancoes`, `score_contratual`, `score_composto`, `faixa`, `breakdown` (jsonb), `data_calculo`, `valido_ate`, `versao_modelo_score`+, `hash_config_score`+ |
| `alertas` | `contrato_id`, `tipo`, `data_alvo`, `data_limite`+, `origem_prazo_aviso`+, `status`, `canal` |
| `sancoes` | `parte_id`, `cnpj`+, `data_consulta`, `registros` (jsonb)+, `falha`+, `criado_em`+ (D40) |
| `revisoes`+ | `contrato_id`, `usuario_id`, `objeto_tipo`, `objeto_id`, `atributo` (D45), `valor_antes`🔒, `valor_depois`🔒, `criado_em` |

`+` = não está no diagrama da página. `🔒` = cifrado em repouso por D15.
As colunas `score_*` guardam **risco** (D1), não saúde. Não criadas nesta fatia:
`consentimentos`, `processos_judiciais`.

## 11. O que fica a cargo de quem implementa

- Organização interna de pacotes e nomes de módulo.
- Formato exato do `breakdown` em `jsonb`, desde que cada penalidade registre
  fator, valor, fonte e dimensão.
- Estratégia de normalização de texto na verificação de ancoragem, desde que
  tolere diferença de espaço e quebra de linha e não tolere paráfrase.
- Como as fixtures de LLM são gravadas e regravadas.
- Mensagens de erro e códigos HTTP além dos já citados.

## 12. Pronto quando

1. `docker compose up` sobe Postgres e MinIO; `alembic upgrade head` cria o schema.
2. `POST /contratos` com um NDA sintético retorna 202; segundos depois
   `GET /contratos/{id}` traz partes com CNPJ validado, vigência com trecho de
   origem, cláusulas do checklist e score com breakdown.
3. `pytest` passa sem rede e sem chave de API.
4. `pytest -m live` passa com chave real contra três NDAs sintéticos distintos.
5. Um NDA adulterado (valor de multa trocado no PDF depois da extração, ou
   trecho inventado na fixture) resulta em `nao_ancorado` e
   `aguardando_revisao` — o teste prova isso.
6. Um teste lê o objeto direto do MinIO e a linha direto do Postgres e prova
   que não há PDF em texto claro, nem `texto_gabarito` ou `trecho_fonte`
   legíveis, nem CPF em dígito nenhum fora de `cpf_mascarado`.
7. `POST /contratos/{id}/revisao` corrigindo a multa gera: linha nova em
   `revisoes`, score novo em `scores_risco` (a linha antiga intacta), e
   `concluido`. Um teste compara os dois scores e o breakdown de cada um.
8. `DELETE /contratos/{id}` deixa o contrato em `expurgado`, o blob ausente, e
   a DEK irrecuperável a partir do banco e da KEK.
9. `README.md` explica como rodar, e `docs/` guarda esta decisão.
