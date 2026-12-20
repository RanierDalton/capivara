# 08 — Integração com API externa

**Em uma frase:** um serviço de terceiros vai falhar, e o sistema precisa decidir antes o que "não sei" significa.

## O problema concreto

O contrato diz que a ACME tem o CNPJ tal. Para saber se a empresa existe e está ativa, o Capivara consulta a BrasilAPI, mantida por voluntários e sem garantia de funcionamento. Se ela cair bem na hora da análise, o contrato não pode parecer mais seguro nem travar para sempre.

## O conceito

- **Timeout:** o tempo máximo de espera. Sem ele, uma API lenta prende o seu sistema junto.
- **Retry:** tentar de novo. Só ajuda em falha passageira (rede, erro 5xx). Um erro 4xx diz que o pedido é o problema, e repetir dá o mesmo resultado.
- **Cache:** guardar a resposta por um tempo. Reduz latência e dependência, e em troca aceita dado um pouco antigo.
- **Fail-open e fail-closed:** o que fazer quando a verificação falha. Fail-open deixa passar. Fail-closed trata como não verificado.
- **Idempotência:** repetir a operação não muda o resultado. Consultas são assim, e por isso repetir é seguro. Um pagamento exige mais cuidado.

## Como foi aplicado aqui

**Primeiro, o que não precisa de rede.** O dígito verificador é um cálculo (`src/capivara/servicos/validacao.py:28`). CNPJ com dígito errado nem é consultado. O mesmo código atende o CNPJ alfanumérico, porque cada letra vira um número com `ord(c) - 48`.

**Cinco segundos e duas tentativas** (`src/capivara/adapters/http.py:10`). Só rede e 5xx são repetidos. Um 429 significa "devagar", e insistir pioraria.

**Falha vira estado, não exceção.** `validar_parte` (`src/capivara/servicos/validacao.py:75`) devolve `indeterminada`, com o motivo. No score, isso custa 25 pontos. Se custasse zero, derrubar a BrasilAPI seria um jeito de melhorar a nota.

**"Não encontrado" também é "não sei"** (`src/capivara/adapters/brasilapi.py:94`). Testando a API real, um CEP inexistente devolveu 404 com a mensagem de que os serviços de origem falharam. Com CNPJ, a base é uma cópia da Receita, e uma empresa recém-aberta pode não estar nela.

**O cache guarda só sucesso, com a hora original** (`src/capivara/adapters/brasilapi.py:102`). Guardar uma falha faria um tropeço de segundos durar 24 horas. E a data gravada é a da consulta de verdade, porque ela é a evidência.

**Minimização na entrada.** A resposta de CNPJ traz nome, faixa etária e CPF parcial dos sócios. `RespostaCnpj` (`src/capivara/adapters/brasilapi.py:31`) só tem os campos que a validação usa. Dado pessoal que não entra não precisa ser protegido nem apagado.

**CPF válido não é CPF confirmado.** Não há consulta pública de CPF. O resultado é `indeterminada` com fonte `algoritmo_local`, para ninguém ler "ativa" e achar que a Receita confirmou.

**A segunda API, de sanções, tem a armadilha oposta.** No Portal da Transparência, "nada encontrado" é uma lista vazia, e é o resultado mais comum. Então tudo que não seja uma lista lida até o fim é falha: objeto de erro com status 200 (`src/capivara/adapters/transparencia.py:118`), registro de outra empresa, que denunciaria um filtro ignorado (`src/capivara/adapters/transparencia.py:127`), e mais páginas do que o limite. Um engano aqui não pareceria erro: pareceria uma empresa limpa.

**Falha parcial guarda o que achou** (`src/capivara/adapters/transparencia.py:83`). Se o CEIS traz uma sanção e o CNEP cai, o resultado leva as duas coisas. Descartar tudo trocaria uma sanção conhecida por "não sei", e a nota cairia.

## Alternativas e por que não

- **Salvar a resposta inteira "por garantia":** facilitaria auditoria e guardaria dados de pessoas que nem assinaram o contrato.
- **Parar a análise se a API cair:** mais rígido, mas deixaria o sistema refém de um serviço sem garantia.
- **Redis para o cache:** sobrevive a reinício e serve a vários processos. Com um processo só, um dicionário basta.
- **`tenacity` para o retry:** vale com espera crescente e várias regras. Para uma repetição, um laço é mais fácil de ler.
- **Baixar a lista de sanções:** dispensaria a chave, mas traria para o banco milhares de pessoas que não são partes de contrato nenhum.
- **Baixar a base da Receita:** elimina a dependência, mas são dezenas de gigabytes para atualizar todo mês.

## O que o mercado pergunta

**Fail-open ou fail-closed?** Depende do custo de cada erro. Em controle de acesso, fail-closed. Aqui é um meio-termo: a análise continua, a incerteza pesa no score e aparece para o revisor.

**Por que não repetir todo erro?** Porque só falha passageira melhora com repetição. Repetir em massa também pode derrubar um serviço que está voltando, e por isso sistemas maiores usam espera crescente com variação aleatória.

**Como testar sem depender da API?** O `respx` intercepta o HTTP e simula lentidão, erro 500 e resposta malformada. Uma consulta manual à API real mostrou o que a simulação não mostraria: os dados de sócios, o 404 ambíguo e o CPF parcial no nome de empresário individual.

## Armadilhas do dia a dia

- HTTP 200 não garante o formato. Um proxy pode devolver uma página HTML com 200. Por isso o corpo é lido campo a campo.
- Comparar razão social letra por letra acusa "S.A." contra "S/A". `razoes_equivalentes` (`src/capivara/servicos/validacao.py:70`) ignora a grafia, mas uma palavra a mais continua sendo diferença.
- Dado de exemplo pode ser de alguém. Os primeiros CNPJs dos NDAs fictícios tinham dígito válido e pertenciam a uma escola e a uma pessoa. Foram trocados por números sem registro.
- O tempo total é a soma: 5 segundos vezes duas tentativas, por consulta. Com muitas partes, isso aparece.
- Um dado de terceiros vira parte de uma URL. O formato é validado antes, senão `../` em um CEP apontaria para outro endereço.
- Cache em memória some ao reiniciar e não é compartilhado entre processos.

## Para ir além

- *Release It!*, Michael Nygard: os capítulos sobre timeout e circuit breaker.
- AWS Builders' Library, *Timeouts, retries, and backoff with jitter*: por que repetir sem cuidado derruba serviços.
- Receita Federal, documentação do CNPJ alfanumérico: o cálculo do dígito, passo a passo.
