# Capivara

[![CI](https://github.com/RanierDalton/capivara/actions/workflows/ci.yml/badge.svg)](https://github.com/RanierDalton/capivara/actions/workflows/ci.yml)

Análise auditável de acordos de confidencialidade (NDA) brasileiros. Você envia um PDF e recebe as partes, os prazos, os valores, as cláusulas, a situação cadastral dos CNPJs e um score de risco explicado ponto a ponto.

> **É uma triagem, não um parecer.** O resultado aponta pontos de atenção e não substitui avaliação jurídica.

Projeto de estudo e portfólio, na Fase 0: API, uma tela de revisão e testes. Sem login.

## A ideia

Um LLM lê contratos bem, mas pode inventar. Aqui, nada do que ele diz é aceito sem verificação:

1. **Toda informação vem com uma citação**, e código procura esse trecho no PDF. Se não achar, o item é marcado como `nao_ancorado`.
2. **O valor é conferido contra a citação.** "Multa de R$ 50.000,00" lida como 5000 vira `diverge`.
3. **O score segue regras fixas**, em [config/score_nda.yaml](config/score_nda.yaml). O LLM não dá nota.
4. **Uma pessoa confirma o que é crítico.** A correção fica ao lado do que o modelo disse, e gera um score novo sem apagar o antigo.
5. **O conteúdo fica cifrado**, com uma chave por contrato. Apagar o contrato destrói a chave.

```
PDF → texto → LLM → citação e valor conferidos → CNPJ na BrasilAPI e no CEIS/CNEP → score → revisão humana
```

## Como rodar

Você precisa de Docker, [uv](https://docs.astral.sh/uv/) e uma chave do Gemini ou da Anthropic.

```powershell
docker compose up -d --wait
```

```powershell
uv sync
```

```powershell
Copy-Item .env.example .env
```

Gere duas chaves, uma para `CAPIVARA_KEK` e outra para `CPF_PEPPER`, rodando este comando duas vezes:

```powershell
uv run python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

No `.env`, preencha as duas, escolha `LLM_PROVIDER` (`gemini` ou `anthropic`) e coloque a chave do provedor escolhido. Depois crie as tabelas e suba a API:

```powershell
uv run alembic upgrade head
```

```powershell
uv run uvicorn capivara.main:app --port 8765
```

Abra `http://127.0.0.1:8765` para enviar e revisar contratos. A documentação da API fica em `/docs`.

> **Camada gratuita do Gemini:** o Google pode usar e revisar o que for enviado. Use só NDAs fictícios. Contrato real exige a camada paga.

### Sanções no CEIS e no CNEP (opcional)

Sem chave, o score diz que sanções não foram avaliadas. Para consultá-las, peça a chave gratuita no [cadastro da API do Portal da Transparência](https://portaldatransparencia.gov.br/api-de-dados/cadastrar-email) e coloque-a em `PORTAL_TRANSPARENCIA_API_KEY`, no `.env`. Antes do primeiro uso, confira se a API responde como os testes supõem. É grátis e leva poucos segundos:

```powershell
uv run python -m tests.verificar_sancoes
```

Só CNPJ é consultado. Sanção em vigor leva a faixa a pelo menos "alto", e uma consulta limpa nunca baixa a nota. "Nada encontrado" não é certidão negativa, e essas sanções tratam de contratos com o poder público, não de contratos entre empresas.

### PDF digitalizado (opcional)

Páginas que são só imagem precisam do [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) com o idioma português. Ele roda na sua máquina, e o contrato não vai para mais ninguém. No Windows:

```powershell
winget install --interactive UB-Mannheim.TesseractOCR
```

Durante a instalação, marque "Portuguese" em "Additional language data". Depois, ponha o caminho em `TESSERACT_CMD`, no `.env`, e reinicie a API. No Ubuntu, instale `tesseract-ocr` e `tesseract-ocr-por`.

A tela avisa quais páginas foram lidas por OCR e em quais ele leu pouco ou nada. Ele erra letras e números, e cada diferença vira um item para conferir: em digitalizações simuladas, todas as citações corretas foram reconhecidas nas páginas boas, e cerca de três em quatro nas ruins.

### Prazo de retenção (opcional)

Com `RETENCAO_DIAS` no `.env`, cada contrato novo guarda a data até quando deve ficar. Vencer não apaga nada sozinho. Este comando lista os vencidos e só apaga se você digitar "apagar":

```powershell
uv run python -m capivara.retencao
```

### Ver a tela sem chave de API

Abre quatro NDAs fictícios já analisados, com respostas reais gravadas. Não chama o modelo, e só precisa do Docker, do `uv sync` e do `.env` copiado:

```powershell
uv run python -m tests.demonstracao
```

A tela fica em `http://127.0.0.1:8766`. Ctrl+C encerra e apaga o banco temporário.

### Um NDA de exemplo

```powershell
uv run python -c "from tests.fixtures.gerar_ndas import nda_ambiguo; open('nda.pdf','wb').write(nda_ambiguo())"
```

```powershell
curl.exe -F "arquivo=@nda.pdf;type=application/pdf" -F "tipo=NDA" http://127.0.0.1:8765/contratos
```

A resposta traz o `id` na hora, e a análise leva de 15 a 60 segundos.

## API

| Rota | O que faz |
|---|---|
| `POST /contratos` | recebe o PDF e analisa em segundo plano (202); o mesmo arquivo de novo devolve a análise que já existe (200) |
| `GET /` | tela para enviar e revisar |
| `GET /contratos` | lista os 100 mais novos |
| `GET /contratos/{id}/arquivo` | PDF original, com o CPF inteiro se houver |
| `GET /contratos/{id}` | extração, validações, score e alertas |
| `GET /contratos/{id}/score` | só o score, com cada penalidade |
| `POST /contratos/{id}/revisao` | confirma ou corrige; exige todo item com `pendencia`, como vigência, multa e cláusula ambígua |
| `POST /contratos/{id}/consultas` | consulta de novo cadastro e sanções e recalcula o score, sem chamar o modelo |
| `DELETE /contratos/{id}` | torna o contrato ilegível de forma definitiva |
| `GET /healthz` | verifica a API e o banco |

## Testes

```powershell
uv run pytest
```

Precisa do Docker de pé e do Chrome instalado, mas não de chave de API nem de internet. Catorze testes abrem a tela de revisão no Chrome, sem mostrar janela, e percorrem o caminho de quem revisa. Para rodar só eles, use `-m navegador`. Sem o Docker:

```powershell
uv run pytest -m "not integracao"
```

O GitHub Actions roda a suíte gratuita a cada pull request e a cada envio para a `main`.

**O teste pago** chama o modelo de verdade com três NDAs fictícios, por cerca de US$ 0,10 a preço de tabela. Ele só roda quando pedido e para em três chamadas ou US$ 1 por execução:

```powershell
uv run pytest -m live
```

As respostas usadas na suíte comum são reais, gravadas em `tests/fixtures/gravadas/`. Para regravar depois de mudar o prompt, também pagando:

```powershell
uv run python -m tests.gravar_fixtures nda_completo nda_sem_multa nda_ambiguo
```

**A medição em NDAs difíceis** usa seis contratos fictícios: longo com anexos, duas colunas, quadro-resumo, quadro que contradiz o corpo, números só por extenso e digitalização com OCR ruim. Ela conta, sobretudo, os erros que ninguém seria chamado a conferir. Também é paga, e o número de chamadas é obrigatório:

```powershell
uv run python -m tests.medicao --chamadas 6
```

As respostas ficam em `tests/fixtures/medicoes/`. Com `--recalcular` e o arquivo, a conta é refeita de graça.

**Há também cinco NDAs com texto de outras pessoas:** modelos públicos da UFG, PGE-SP, Unicamp, USP e Município de Joinville, preenchidos com dados fictícios. O texto é de terceiros e não fica no repositório. Este comando baixa os arquivos de graça; sem eles, os testes que os leem são pulados:

```powershell
uv run python -m tests.fixtures.modelos_publicos
```

A medição com eles é paga, como a outra:

```powershell
uv run python -m tests.medicao --chamadas 5 --casos publico_ufg publico_pge_sp publico_unicamp publico_usp publico_joinville
```

### O que as respostas reais mostraram

Em 2026-12-19, o `gemini-helium` acertou tudo em 12 chamadas: seis NDAs, duas vezes cada.

- Valores e presença de cláusulas não mudaram entre as repetições. As citações e o comentário de risco mudaram, e por isso o score ignora esse comentário.
- O modelo cita trechos maiores que os imaginados na fixture escrita à mão, e às vezes usa a mesma frase para dois campos. O código não precisou de ajuste.
- **Não leia isso como precisão.** São contratos curtos, limpos e escritos para este projeto. Contratos reais são maiores, mal digitalizados e ambíguos de formas que não previ.

**Nos NDAs difíceis**, no mesmo dia, 11 respostas e 209 itens:

| Resultado | Itens |
|---|---|
| Certo | 188 |
| Certo, mas o código pediu conferência | 21, sendo 19 na digitalização com OCR ruim |
| Errado | 0 |

Depois dessa medição, duas correções: cláusula ambígua passou a exigir revisão, e o código aprendeu a ler data e percentual por extenso. Com as mesmas respostas, os pedidos de conferência caíram de 21 para 19, todos do OCR ruim.

O modelo apontou as contradições entre o quadro e o corpo e não caiu nos números enganosos. Os textos continuam fictícios, e o gabarito foi ajustado uma vez, com o motivo em D32 no design. Em 3 de 14 pedidos, o provedor estava indisponível ou no limite de uso.

**Nos NDAs escritos por outras pessoas**, em 2026-12-20, quatro dos cinco contratos tiveram resposta na primeira tentativa: 76 itens, nenhum errado. Em 5 deles o texto permite duas leituras, e as duas valiam. O código desconfiou de uma citação, e com razão: o modelo tinha pulado uma palavra. O quinto foi sempre bloqueado pelo Gemini, que recusa respostas parecidas demais com texto já publicado.

Para esse caso, o sistema agora tenta uma segunda vez, pedindo citações curtas. Com isso, o quinto contrato teve resposta: 17 de 19 itens certos. Nos outros dois, o modelo chamou de ambígua uma cláusula que o gabarito dava como presente, e os dois iriam para revisão humana.

Depois, o sistema passou a distinguir "por tempo indeterminado" de "não consta". Os dois contratos públicos com esse prazo e o fictício mais longo foram medidos de novo com o pedido atual: 57 de 57 itens certos.

## O que a Fase 0 não faz

- Não consulta processos judiciais. O score declara essa dimensão como ausente.
- Sanções no CEIS e no CNEP só são consultadas com a chave do Portal da Transparência, e só para CNPJ.
- CPF tem só o dígito verificador conferido, porque não há fonte pública que o confirme.
- PDF digitalizado só é lido com o Tesseract instalado. Sem ele, termina em erro, antes de gastar com o modelo. Se só parte das páginas for digitalizada, a análise segue e a tela avisa quais não puderam ser conferidas.
- Só NDA, e nenhum alerta é enviado: eles ficam gravados.

## Fontes que o Capivara não consulta, e por quê

Pesquisadas em dezembro de 2026. Elas existem, e algumas acrescentariam informação útil. Em cada uma, o obstáculo é legal, contratual ou de custo, e não técnico. Nenhuma tem código no projeto: sem acesso, um adaptador seria um palpite que só passaria em teste simulado.

| Fonte | O que traz | O que exige | Custo |
|---|---|---|---|
| [Serasa Experian](https://www.serasaexperian.com.br/solucoes/consulta-de-cnpj-serasa-experian) | Score, dívidas e protestos | Contrato comercial; o [formato da integração](https://www.serasaexperian.com.br/portal-integracao/) vem do representante | De R$ 15,99 a R$ 59,99 por consulta, no site |
| [Boa Vista (Equifax)](https://developer.equifax.com/node/127747) | Score e pendências | Cadastro; a documentação da API exige login | Não publicado; um revendedor cobra R$ 14,03 por CNPJ |
| SPC Brasil | Score e pendências | Não há documentação pública da API | Não publicado |
| [Serpro, Consulta CPF](https://www.gov.br/pt-br/servicos/obter-solucao-de-consulta-de-dados-de-cadastro-de-pessoa-fisica-cpf) | Situação do CPF na Receita | Só empresa ou órgão público, com certificado e-CNPJ | Cerca de R$ 0,66 por consulta na primeira faixa (tabela de 06/2024) |
| [PGFN, dívida ativa](https://www.gov.br/pgfn/pt-br/assuntos/divida-ativa-da-uniao/transparencia-fiscal-1/dados-abertos) | Débitos inscritos na dívida ativa da União | Nada: são dados abertos, em arquivos | Grátis, atualizado a cada trimestre |

**Score de crédito tem limite na lei, não só no contrato.** A [Lei 12.414](https://www.planalto.gov.br/ccivil_03/_Ato2011-2014/2011/lei/L12414.htm) permite usar esses dados só para analisar risco de crédito ou de transação com risco financeiro (art. 7º), e só por quem tem ou pretende ter relação comercial ou de crédito com o consultado (art. 15). Um NDA, em geral, não envolve risco financeiro. Essa é a minha leitura da lei, não um parecer jurídico.

**Duas outras ficam de fora por outros motivos.** A situação cadastral no site da Receita exige captcha, e usar robô ali viola os termos do site. Antecedente criminal só sai a pedido da própria pessoa, com a conta gov.br dela.

**Se uma delas entrar,** a PGFN é a candidata mais realista: grátis e sem contrato. O custo é baixar e manter os arquivos atualizados, com dados de muita gente que não é parte de contrato nenhum.

## Dívidas conhecidas

- **O Gemini pode recusar um contrato feito de texto padrão** (`RECITATION`). Uma segunda tentativa com citações curtas resolveu o único caso visto. Se ela também falhar, a análise termina em erro.
- **Sigilo sem fim só para parte das informações não aparece no campo.** Se o contrato dá dez anos e abre exceção para segredos de negócio, a tela mostra só os dez anos.
- **O OCR não foi testado em papel de verdade.** As digitalizações são simuladas. Nelas, o `gemini-helium` acertou tudo em 3 chamadas, com o mesmo NDA curto em qualidade boa, inclinada e ruim; na ruim, o OCR mandou uma citação correta para conferência. Quadros perdem linhas no OCR. Página deitada ou de cabeça para baixo não é corrigida e aparece como lida, embora o texto saia embaralhado.
- **Só o mesmo arquivo é reconhecido.** O mesmo contrato salvo ou digitalizado de novo é analisado e pago outra vez.
- **A chave mestra fica em variável de ambiente.** Não equivale a um KMS. Quem lê o `.env` e o banco lê os contratos. Perder a chave é perder todos eles.
- **A consulta de sanções foi testada só com respostas simuladas.** Falta confirmar com a chave o formato do CNPJ que a API aceita, se a busca pela matriz traz as filiais e o limite de uso.
- **Cadastro e sanções só são consultados de novo a pedido,** pelo botão da tela. Nada avisa se uma empresa ficar irregular ou for sancionada depois.
- **Sem login.** Mantenha em `127.0.0.1`. Toda revisão sai em nome de um usuário fixo.
- **A tela só é testada no Chrome.** Firefox, Safari e celular não têm teste, nem a aparência da página.
- **Um processo só.** A análise roda dentro da API: se ela cair no meio, o contrato vira `erro` e precisa ser reenviado.
- **O prazo de retenção depende de alguém rodar o comando.** Contratos enviados sem `RETENCAO_DIAS` não têm prazo.
- **O expurgo não alcança cópias:** backups e o log do Postgres podem guardar a chave antiga por um tempo, e o provedor de LLM segue a retenção dele.

## Documentação

- [Design e decisões](docs/superpowers/specs/2026-11-30-capivara-fatia-vertical-design.md), numeradas de D1 em diante.
- [Notas didáticas](docs/knowledge/): um conceito por arquivo, com o porquê, as alternativas e o código correspondente.
