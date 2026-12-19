# 13 — Testando um sistema com LLM

**Em uma frase:** o código em volta do modelo se testa como qualquer código, e a qualidade do modelo se mede à parte, com outro tipo de teste.

## O problema concreto

O extrator depende de uma API paga, que precisa de rede e pode responder de forma diferente a cada chamada. Um teste comum chamando essa API seria lento, caro e falharia sem que nada tivesse quebrado.

## O conceito

**Não-determinismo.** A mesma entrada pode gerar saídas diferentes. Comparar texto exato de um LLM com um valor esperado não funciona.

Convém separar duas perguntas:

| Pergunta | Ferramenta | Quando roda |
|---|---|---|
| Meu código trata bem qualquer resposta do modelo? | Teste com resposta gravada (**fixture**) | a cada mudança |
| O modelo responde bem? | **Eval** com chamada real | ao mudar prompt, esquema ou modelo |

Um **eval** é um conjunto de entradas com critério de acerto, e seu resultado é uma taxa, não um passou ou falhou. "80% dos campos ancorados em três contratos" é um eval.

## Como foi aplicado aqui

**O corte fica abaixo do SDK.** `ApiSimulada` (`tests/apis_simuladas.py:20`) substitui o transporte HTTP, e não o cliente do provedor. O SDK roda de verdade, e o teste examina o corpo que iria pela rede. Se um parâmetro mudar de nome numa atualização, o teste percebe.

**Um contrato, dois provedores.** Os testes comuns rodam contra a Anthropic e o Gemini simulados. Se um deles tratar recusa ou falta de rede de outro jeito, o teste aponta qual.

**Os caminhos ruins são testados de propósito.** Recusa, resposta cortada e saída fora do esquema são difíceis de provocar com o modelo real e simples de simular.

**Ausência de vazamento também é teste.** `test_erro_de_esquema_nao_vaza_conteudo_do_contrato` confirma que a mensagem de erro cita o campo, e não o valor.

**Limites da API verificados sem chamá-la.** `test_anthropic_schema_respeita_os_limites_da_api` conta as uniões do esquema, porque ultrapassar 16 só apareceria como erro 400 em execução.

**A fixture atual foi escrita à mão.** `tests/fixtures/extracoes.py` descreve o que se espera do modelo, não o que ele de fato devolve. Ela prova que o código funciona com uma resposta ideal. A Tarefa 12 vai gravar respostas reais, e as diferenças serão achados.

## Alternativas e por que não

- **`Mock()` no cliente da Anthropic:** aceitaria qualquer parâmetro, inclusive um que não existe.
- **Chamar a API em toda execução:** custo, lentidão e falhas sem relação com a mudança.
- **Outro LLM avaliando as respostas:** útil para texto livre. Aqui há gabarito, e comparar por código é mais barato e mais confiável.

## O que o mercado pergunta

**Como você testa algo não-determinístico?** Verifico propriedades, não texto: o formato é válido, o trecho existe no documento, o valor confere com o trecho.

**Quando rodar o eval?** Ao mudar prompt, esquema, modelo ou nível de esforço. Um ajuste no prompt que melhora um caso pode piorar outros.

**Teste verde garante que a extração é boa?** Não. Garante que o código trata as respostas previstas. A qualidade do modelo só aparece no eval.

## Armadilhas do dia a dia

- Fixture ideal demais esconde problemas. Respostas reais trazem espaços, variações e campos nulos inesperados.
- Fixture gravada envelhece quando o prompt ou o modelo muda.
- Três contratos é uma amostra pequena. Serve de alarme, não de medida de precisão.
- Sem teto de gasto, um laço com erro em teste ao vivo custa dinheiro de verdade.

## Para ir além

- Documentação da Anthropic, *Define success criteria and build evaluations*: como escolher métricas.
- *Your AI Product Needs Evals*, Hamel Husain: os níveis de avaliação na prática.
- Documentação do `pytest`, *Working with custom markers*: como separar os testes pagos dos demais.
