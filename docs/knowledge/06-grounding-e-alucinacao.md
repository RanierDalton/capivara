# 06 — Grounding e alucinação

**Em uma frase:** o modelo precisa citar de onde tirou cada informação, e um código simples confere se a citação existe no documento.

## O problema concreto

O modelo lê um NDA e responde "multa de R$ 90.000,00". O contrato diz R$ 50.000,00, ou não diz nada. A resposta errada tem a mesma aparência da certa. Se o revisor precisa reler o contrato inteiro para descobrir, o produto não economizou trabalho.

## O conceito

**Alucinação** é uma saída plausível sem apoio na fonte. Um LLM gera texto provável, e "provável" não é "presente neste documento". Campos ausentes são o caso mais perigoso: o modelo sabe como um NDA costuma ser e tende a completar.

**Grounding** (ancoragem) é ligar cada afirmação a uma evidência. Há dois níveis:

1. **Pedir a citação.** Ajuda, mas a citação também pode ser inventada.
2. **Verificar a citação** por um meio que não seja o próprio modelo.

**Verificação determinística** dá sempre a mesma resposta para a mesma entrada, e é possível explicar por quê. Aqui ela é uma busca de texto.

**Human-in-the-loop:** a verificação não decide o que é verdade. Ela decide onde a atenção humana é obrigatória.

## Como foi aplicado aqui

Cada item extraído traz um `trecho_fonte`. O `pypdf` lê o mesmo PDF por um caminho independente do modelo, e `verificar_ancoragem` (`src/capivara/servicos/ancoragem.py:16`) procura o trecho nesse texto.

**Normalizar a forma, nunca o conteúdo.** O texto de um PDF vem com quebras de linha, hifenização e aspas curvas. `normalizar` (`src/capivara/servicos/texto.py:72`) desfaz isso dos dois lados. Números e palavras ficam intactos.

**Bordas protegidas.** Uma busca simples diria que "R$ 5.000" está em "R$ 5.000.000,00". Está mesmo, como sequência de caracteres, e é o erro que mais custaria. O trecho não pode começar nem terminar no meio de uma palavra ou número:

```python
if alvo[-1].isdigit():
    padrao += r"(?![.,]\d)"
```

**Trecho curto não prova nada.** "12" aparece em qualquer contrato. Abaixo de 8 caracteres, o limite em `TAMANHO_MINIMO` (`src/capivara/servicos/ancoragem.py:13`), o resultado é `nao_ancorado`.

**PDF digitalizado precisa de um segundo leitor.** O modelo enxerga a foto da página, mas sem texto não há gabarito. O Tesseract lê essas páginas por outro caminho (`src/capivara/adapters/ocr.py`), e a comparação continua exata: onde os dois leem diferente, uma pessoa decide. Pedir o texto ao próprio modelo faria um erro de leitura aparecer igual nos dois lados. Sem OCR instalado, `SemCamadaDeTexto` interrompe o processo em vez de seguir sem verificação (D44).

## Alternativas e por que não

- **Semelhança aproximada (Levenshtein, embeddings) com limiar:** aceitaria paráfrase. Também acharia "multa de R$ 50.000" e "multa de R$ 90.000" quase idênticos, justamente onde a diferença importa.
- **Outro LLM como verificador:** entende paráfrase, mas dobra o custo e pode errar junto com o primeiro. "Outro modelo concordou" não é evidência auditável.
- **API de Citations da Anthropic:** devolve a posição exata da citação. Não funciona junto com a saída estruturada, de que o pipeline depende (spec §6.3).

## O que o mercado pergunta

**Como você reduz alucinação?** Em camadas: permitir `null` no schema, pedir citação literal, verificar a citação por código e mandar para revisão o que falhar.

**Por que não usar similaridade semântica?** Porque ela mede assunto parecido, e aqui o requisito é valor idêntico.

**Falso positivo ou falso negativo, qual é pior?** Ancorar algo inventado é pior, porque passa despercebido. Deixar de ancorar algo verdadeiro custa um minuto de revisão. Por isso, na dúvida, o código não ancora.

**RAG resolve alucinação?** Não sozinho. Ele coloca a fonte no contexto, mas o modelo ainda pode ignorá-la ou distorcê-la.

## Armadilhas do dia a dia

- **Citação verdadeira, valor errado.** A ancoragem prova que o trecho existe, não que o valor foi lido corretamente dele. O modelo pode citar "multa de R$ 50.000,00" e preencher 5000. A conferência de valor, em `src/capivara/servicos/conferencia.py:154`, cobre datas, prazos e quantias; campos interpretativos continuam com a revisão humana.
- **Citação verdadeira, contexto errado.** O trecho "não se aplica multa de..." ancora mesmo se o modelo omitir o "não".
- **Cláusula que atravessa a página.** O rodapé entra no meio do texto extraído e o trecho não ancora. Cai em revisão, o que é seguro, mas em contratos longos pode gerar trabalho demais.
- **PDF com texto embaralhado.** Duas colunas e tabelas podem sair fora de ordem no `pypdf`, enquanto o modelo lê a página corretamente.

## Para ir além

- Documentação da Anthropic, *Reduce hallucinations*: as técnicas de prompt que complementam esta verificação.
- *Survey of Hallucination in Natural Language Generation*, Ji et al.: o vocabulário da área, incluindo alucinação intrínseca e extrínseca.
- Unicode UAX #15: o que é a normalização NFKD usada em `normalizar`.
