# 03 — Criptografia em envelope

**Em uma frase:** cada contrato é cifrado com uma chave própria, e essa chave é guardada cifrada por uma chave mestra.

## O problema concreto

O Capivara guarda contratos de terceiros. Se alguém copiar o banco ou o bucket, não pode ler nada. E quando um contrato é expurgado, ele precisa ficar ilegível em todo lugar, inclusive em cópias que o sistema não alcança.

Uma chave única para tudo resolve só a primeira parte: para tornar um contrato ilegível, seria preciso destruir a chave de todos.

## O conceito

**Duas chaves, dois papéis:**

- **DEK** (*data encryption key*): cifra os dados. Há uma por contrato.
- **KEK** (*key encryption key*): cifra apenas as DEKs. Há uma, e ela nunca fica no banco.

A DEK cifrada pela KEK fica ao lado dos dados. Para ler é preciso ter o banco e a KEK.

**AES-256-GCM.** AES é a cifra; 256 é o tamanho da chave em bits; GCM é o modo de operação. GCM é um modo **AEAD** (*authenticated encryption with associated data*): além de esconder o conteúdo, produz uma **tag** que denuncia alteração. Trocar um bit do conteúdo cifrado faz a leitura falhar, em vez de devolver dado corrompido.

**Nonce.** Número usado uma única vez por chave. Não é segredo e viaja junto com o conteúdo. Repetir um nonce com a mesma chave é a falha mais grave em GCM: revela relações entre os textos e permite forjar tags.

**Crypto-shredding.** Apagar dados destruindo a chave. Se a única cópia da DEK some, o conteúdo cifrado vira ruído.

## Como foi aplicado aqui

Todo blob tem o mesmo formato: nonce de 12 bytes, conteúdo e tag de 16 bytes. O nonce é sorteado a cada operação (`src/capivara/crypto/envelope.py:31`):

```python
nonce = os.urandom(TAMANHO_NONCE)
return nonce + AESGCM(dek).encrypt(nonce, dados, None)
```

Por isso cifrar o mesmo texto duas vezes dá resultados diferentes, o que `test_cifra_nao_e_deterministica` verifica.

- **Embrulhar uma DEK é cifrar bytes com a KEK.** `embrulhar` (`src/capivara/crypto/envelope.py:58`) reaproveita `cifrar`.
- **Um único erro de leitura.** Chave errada, adulteração e DEK destruída viram `FalhaDeDecifracao`. A biblioteca não distingue chave errada de adulteração, e a mensagem não finge que distingue.
- **Chave de 16 bytes é recusada.** O AES aceitaria em silêncio e o sistema rodaria com AES-128.
- **KEK verificada ao construir o provedor** (`src/capivara/crypto/keys.py:37`). Ausente, vazia ou com tamanho errado, falha antes de gravar qualquer coisa.

**O expurgo, na ordem certa** (`src/capivara/servicos/expurgo.py:30`). Primeiro o banco: a DEK some, e o conteúdo cifrado deixa de abrir. Depois o arquivo no bucket. Se o storage falhar nesse momento, o que sobra lá já é ruído, e repetir o pedido termina o trabalho. Na ordem inversa, uma falha no banco deixaria o contrato legível e sem o arquivo.

## Alternativas e por que não

- **Só a criptografia do provedor (disco ou bucket):** protege contra roubo do disco. Quem tem credencial de leitura do banco continua vendo tudo em claro.
- **ECB:** cifra blocos iguais de forma igual, então o padrão do documento aparece no resultado.
- **CBC:** esconde o padrão, mas não detecta alteração. Exige um HMAC separado, e errar essa combinação é comum.
- **Fernet:** pronto e seguro, mas usa AES-128 e saída em base64, cerca de um terço maior. Para PDF inteiro, pesa.
- **`pgcrypto`:** a chave passaria pelo SQL e poderia aparecer no log do banco.

## O que o mercado pergunta

**Por que duas chaves em vez de uma?** Para expurgar um contrato isolado e para trocar a chave mestra sem recifrar os documentos: basta reembrulhar as DEKs.

**O que um KMS acrescenta?** A KEK nunca sai dele. A aplicação pede para embrulhar ou desembrulhar, e cada pedido fica auditado. Aqui ela está na memória do processo, uma dívida declarada em D15.

**GCM protege contra tudo?** Não. Ele prova que o blob não mudou, mas não que está no lugar certo. Quem escreve no banco poderia trocar dois campos cifrados do mesmo contrato. A defesa é passar o nome do campo como dado associado (o terceiro argumento, hoje `None`).

## Armadilhas do dia a dia

- Destruir a DEK no banco não a destrói nos backups. Uma cópia antiga do banco junto com a KEK ainda lê o contrato até o backup expirar.
- O próprio Postgres guarda a versão antiga da linha por um tempo, no arquivo da tabela até o `VACUUM` e no log de transações (WAL). Quem tem o disco e a KEK poderia recuperá-la. Trocar a KEK periodicamente e descartar a anterior fecha essa janela.
- Perder a KEK equivale a perder todos os contratos. Ela precisa de cópia guardada longe do banco.
- Conteúdo cifrado não é pesquisável. Um `WHERE valor = ...` deixa de existir, e isso precisa entrar na modelagem.
- O tamanho do conteúdo continua visível, porque GCM não o altera.

## Para ir além

- *Serious Cryptography*, Jean-Philippe Aumasson: o capítulo sobre cifra autenticada.
- Documentação do AWS KMS, *Envelope encryption*: o mesmo desenho com um KMS real.
- NIST SP 800-38D: a especificação do GCM; leia a seção sobre unicidade do nonce.
