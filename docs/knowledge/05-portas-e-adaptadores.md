# 05 — Portas e adaptadores

**Em uma frase:** o pipeline conversa com uma interface pequena definida por ele, e cada serviço externo se adapta a ela.

## O problema concreto

O pipeline precisa guardar PDFs. Se ele chamasse o `boto3` diretamente, todo teste exigiria um servidor S3 ligado, e trocar de provedor significaria mexer na lógica de análise. O mesmo vale para o LLM, que além de tudo custa dinheiro por chamada.

## O conceito

- **Porta:** a interface que o núcleo do sistema precisa, descrita nos termos dele. "Guarde estes bytes com esta chave."
- **Adaptador:** o código que cumpre essa interface usando uma tecnologia. "Chame `put_object` no bucket tal."
- **Inversão de dependência:** o pipeline não depende do S3. O S3 e o pipeline dependem da mesma interface.
- **Injeção de dependência:** quem monta o sistema entrega o adaptador pronto. O pipeline nunca constrói um.

Em Python, a porta pode ser um **`Protocol`**. Ele usa tipagem estrutural: qualquer classe com os métodos certos serve, sem herdar de nada. É o "se anda como pato" do Python, agora verificável por ferramentas de tipo.

## Como foi aplicado aqui

A porta tem quatro métodos (`src/capivara/adapters/blob.py:20`):

```python
class BlobStore(Protocol):
    def put(self, chave: str, dados: bytes) -> None: ...
    def get(self, chave: str) -> bytes: ...
    def delete(self, chave: str) -> None: ...
    def existe(self, chave: str) -> bool: ...
```

`S3BlobStore` (`src/capivara/adapters/blob.py:36`) atende MinIO e S3. `FakeBlobStore`, em `tests/fakes.py`, usa um dicionário.

- **O erro também faz parte da porta.** O `NoSuchKey` do `boto3` vira `BlobNaoEncontrado` (`src/capivara/adapters/blob.py:16`). Sem isso, o pipeline teria de importar o `boto3` só para tratar erro.
- **Só 404 significa ausência** (`src/capivara/adapters/blob.py:57`). Falta de permissão continua sendo erro. Se virasse "não existe", o expurgo declararia apagado um arquivo que continua lá.
- **O store não conhece a chave de criptografia.** Ele recebe bytes já cifrados, então um defeito nele não expõe conteúdo.
- **Teste de contrato.** Os testes de comportamento em `tests/test_blob.py` rodam duas vezes, contra o fake e contra o MinIO. É o que autoriza o resto da suíte a confiar no fake.

**O mesmo padrão escolhe o LLM.** `LlmProvider` (`src/capivara/llm/provedor.py:61`) tem duas implementações, Anthropic e Gemini, e `criar_provedor` (`src/capivara/adapters/extrator.py:44`) escolhe uma pela variável `LLM_PROVIDER`. Trocar de algoritmo atrás de uma interface, por configuração, é o padrão **Strategy**.

- **O que varia fica na estratégia:** formato da chamada, limites de PDF, preços, como a recusa aparece.
- **O que não varia fica fora dela:** prompt, esquema e validação estão em `ExtratorLlm` (`src/capivara/adapters/extrator.py:55`). Copiados em cada provedor, eles divergiriam com o tempo.
- **Duas portas, dois níveis.** O pipeline conhece `Extrator`, que devolve um NDA. Só o extrator conhece `LlmProvider`, que devolve texto.

## Alternativas e por que não

- **PDF no banco (`bytea`):** daria transação única entre arquivo e registro, uma vantagem real. Em troca, cada backup carregaria todos os PDFs.
- **Disco local:** o mais simples, mas prende o sistema a uma máquina.
- **`unittest.mock` no `boto3`:** testa que chamamos o método esperado, não que o arquivo volta. Também quebra a cada mudança interna.
- **Classe abstrata (`ABC`):** funciona, mas obriga herança. Com `Protocol`, o fake nem precisa conhecer a porta.

## O que o mercado pergunta

**Quando não vale criar uma porta?** Quando há uma implementação só e nenhum motivo para trocá-la, nem em teste. O Postgres, aqui, é usado diretamente.

**Fake, mock ou stub?** Fake é uma implementação que funciona, simplificada. Stub devolve respostas prontas. Mock verifica quais chamadas foram feitas.

**Como garantir que o fake não mente?** Rodando os mesmos testes contra ele e contra o serviço real.

**Qual a diferença entre Strategy e Adapter?** A intenção. Adapter faz uma interface alheia caber na sua. Strategy permite escolher entre comportamentos equivalentes. `GeminiProvider` é os dois: adapta o SDK do Google e é uma das opções.

**Se um provedor cair, por que não usar o outro automaticamente?** Porque o contrato iria para uma segunda empresa sem ninguém decidir. Trocar de provedor aqui também é uma decisão de privacidade.

## Armadilhas do dia a dia

- Trocar de LLM por configuração não garante a mesma qualidade. A interface é igual; as respostas, não. Cada modelo precisa passar pela mesma avaliação.
- Banco e bucket não compartilham transação. Se o processo cai entre gravar um e outro, sobra um arquivo órfão ou um registro sem arquivo. Por isso a ordem das gravações é pensada (nota 11).
- Em um bucket S3 com versionamento, `delete` apenas esconde o objeto, e a versão antiga permanece. Para expurgo de verdade, é preciso apagar as versões. Aqui o conteúdo é cifrado, e destruir a chave cobre esse caso.
- Porta que vaza a tecnologia. Um parâmetro `ExtraArgs` do S3 na interface desfaz a separação.
- `get` carrega o arquivo inteiro em memória. Com limite por PDF (23 MB na Anthropic, 50 MB no Gemini) e um processo só, é aceitável; sem limite, não seria.

## Para ir além

- *Hexagonal Architecture*, Alistair Cockburn: o artigo original, curto.
- *Architecture Patterns with Python*, Percival e Gregory: o mesmo padrão aplicado em Python, do zero.
- PEP 544: a especificação de `Protocol` e da tipagem estrutural.
