# 04 — Dados pessoais, hash e LGPD

**Em uma frase:** guardar só o necessário para reconhecer uma pessoa, de um jeito que não revele quem ela é a quem copiar o banco.

## O problema concreto

O Capivara precisa saber que o mesmo CPF aparece em dois contratos e precisa mostrar algo que o revisor reconheça. Nenhuma das duas coisas exige guardar o CPF.

## O conceito

**Hash não basta.** Um hash é uma função de mão única, mas existem no máximo 1 bilhão de CPFs válidos. Um computador comum calcula o SHA-256 de todos em minutos e monta a tabela reversa.

**HMAC** é um hash que depende de uma chave. Sem a chave, a tabela não pode ser montada.

**Salt e pepper:**

| | Salt | Pepper |
|---|---|---|
| Valor | um por registro | um para o sistema |
| Segredo | não, fica ao lado do hash | sim, fica fora do banco |
| Mesmo CPF, mesmo resultado? | não | sim |

Reconhecer a mesma pessoa exige resultado estável, então aqui a escolha é pepper. Para senha seria o contrário: salt e um algoritmo lento.

**Anonimizar e pseudonimizar são coisas diferentes.** Dado anonimizado não volta à pessoa por meios razoáveis e sai do alcance da LGPD (art. 12). Dado pseudonimizado volta, para quem tem a informação guardada em separado (art. 13, §4º), e **continua sendo dado pessoal**. O que temos aqui é pseudonimização.

**Minimização** é o princípio da necessidade (art. 6º, III): tratar o mínimo para a finalidade.

**Direito à explicação.** O art. 20 permite pedir revisão de decisão automatizada e informações sobre os critérios usados. Por isso o score do Capivara carrega o breakdown.

## Como foi aplicado aqui

O CPF vira três valores, e o original não ganha coluna:

- `cpf_mascarado`: `***.***.789-00`, para o revisor (`src/capivara/crypto/pii.py:45`).
- `cpf_hash`: HMAC-SHA256 com pepper (`src/capivara/crypto/pii.py:50`).
- `parte_ref`: pseudônimo para histórico e agregação, que também vale para CNPJ (`src/capivara/crypto/pii.py:54`).

`cpf_hash` e `parte_ref` usam o mesmo pepper. Sem cuidado, seriam o mesmo código para o mesmo CPF, e um relatório com `parte_ref` entregaria o `cpf_hash`. A separação de domínio resolve (`src/capivara/crypto/pii.py:42`):

```python
return hmac.new(pepper, f"{dominio}:{valor}".encode(), hashlib.sha256).hexdigest()
```

Outras decisões:

- **Pepper vazio é erro.** O HMAC aceita chave vazia e produz um resultado com aparência normal, mas reversível por força bruta.
- **Erros não repetem o CPF recebido**, porque mensagem de exceção vai para log.
- **Em texto livre, na dúvida mascara.** `mascarar_cpf_em_texto` aceita CPF sem pontuação e partido por quebra de linha. Um telefone de 11 dígitos também é mascarado, e esse é o erro mais barato dos dois.

**O que sobra depois do expurgo.** Ficam as linhas de auditoria, ilegíveis, e os scores, que só têm números e nomes de regra. Saem nome, CNPJ, máscara, hash, a marca do arquivo, pseudônimo, papel no contrato, resposta da BrasilAPI, sanções encontradas e alertas. O pseudônimo sai porque, para quem tem o pepper, ele ainda aponta para a pessoa. O preço é perder o histórico daquela parte neste contrato.

**Provar, e não supor.** `tests/test_privacidade.py` despeja o banco inteiro e procura nomes, valores e CPFs. Também abre cada coluna binária com a chave do contrato: se algo tivesse sido gravado sem cifrar, a leitura falharia.

## Alternativas e por que não

- **SHA-256 puro:** reversível por enumeração, como visto acima.
- **bcrypt ou Argon2 com salt:** certo para senha. Aqui impediria buscar a mesma parte, porque cada registro teria um resultado.
- **CPF cifrado em coluna:** permitiria recuperar o número, mas nenhum requisito pede isso.
- **Detecção de dado pessoal por modelo (NER):** acharia nomes e endereços. É probabilística, enquanto o CPF tem formato fixo e uma expressão regular é verificável.

## O que o mercado pergunta

**Hash de CPF é dado anonimizado?** Não. Mesmo com pepper é pseudonimizado, porque quem tem a chave refaz a ligação. A LGPD continua valendo.

**Por que pepper e não salt?** Porque o requisito é reconhecer o mesmo CPF entre contratos, e o salt impede isso.

**E se o pepper vazar junto com o banco?** Os CPFs são recuperáveis por enumeração. A máscara ainda facilita, pois já mostra 5 dos 11 dígitos. Por isso o pepper fica fora do banco.

**Apagar a linha não é mais simples?** É, e some também a prova de que o contrato existiu, foi analisado e foi apagado. Manter o registro vazio permite responder a essa pergunta.

**Por quanto tempo guardar?** Enquanto houver finalidade (arts. 15 e 16). O prazo vem de `RETENCAO_DIAS` e é gravado em cada contrato no envio. Vencer não apaga sozinho: `src/capivara/retencao.py` lista os vencidos e pede confirmação, porque o expurgo não tem volta (D43).

## Armadilhas do dia a dia

- Trocar o pepper quebra o reconhecimento entre contratos antigos e novos, e não há como recalcular sem o CPF original.
- Máscara, hash e pseudônimo são em claro, e destruir a DEK não os apaga. O expurgo limpa cada um (`src/capivara/servicos/expurgo.py:33`). Uma coluna nova em claro precisa entrar nessa lista, e nada avisa quem esquecer.
- CPF escapa por onde ninguém olha: log, mensagem de erro, nome do arquivo enviado, resposta bruta de API externa.
- A expressão regular só vê texto. Um CPF dentro de uma imagem no PDF passa.

## Para ir além

- LGPD (Lei 13.709/2018): arts. 5º, 6º, 12, 13, 16 e 20.
- RFC 2104: a definição do HMAC, curta e legível.
- OWASP *Password Storage Cheat Sheet*: para ver por que senha pede a solução oposta.
