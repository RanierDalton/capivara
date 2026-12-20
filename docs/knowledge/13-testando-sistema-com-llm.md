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

**As fixtures são respostas reais.** A primeira foi escrita à mão, e descrevia o que se esperava do modelo. As seis atuais, em `tests/fixtures/gravadas/`, vieram de chamadas pagas. A diferença apareceu: o modelo cita trechos mais longos e repete a mesma frase em dois campos. Nenhum código precisou mudar, mas só agora isso está provado.

**O eval compara com um gabarito** (`tests/avaliacao.py`, função `problemas`). Cada NDA tem os valores certos anotados. Onde duas leituras são defensáveis, o gabarito aceita as duas, em vez de premiar um palpite.

**O avaliador também é testado.** `test_gabarito_percebe_resposta_errada` estraga uma resposta de cinco formas e exige que todas sejam notadas. Um avaliador que nunca reclama daria nota máxima a qualquer modelo.

**Gastar exige intenção.** O teste pago é pulado sem `-m live`, inclusive com `-m "not integracao"`, que o selecionaria por descuido. Há limite de três chamadas e de US$ 1 por execução, conferido antes de cada chamada.

**Gravação velha avisa.** Cada arquivo guarda um hash do prompt e do esquema. Se eles mudarem, a suíte emite um aviso, e não uma falha, porque regravar custa dinheiro.

**O resultado.** Seis NDAs, duas vezes cada, com acerto total em 2026-12-19. Os valores não variaram; as citações e os comentários, sim.

**O próximo eval procura o erro.** Acerto total em contratos limpos diz pouco. `tests/medicao.py` usa seis NDAs difíceis e pergunta outra coisa: quando o modelo erra, alguém fica sabendo? O pior resultado é o `erro_silencioso`. Um exemplo: o prazo de não contratação citado como prazo de sigilo. A citação existe, o número confere com ela, e mesmo assim está errado.

**Medir o código separado do modelo.** `resposta_perfeita` (`tests/medicao.py:181`) simula um modelo que não erra. Tudo que o código acusa ali é alarme falso dele. Assim dá para saber de quem é cada problema.

**O resultado surpreendeu pelo lado errado do teste.** Em 11 respostas, nenhum valor saiu errado. A primeira conta acusou 3 erros, todos na mesma cláusula: o modelo disse que a arbitragem era ambígua, porque o contrato não nomeava a câmara. Era verdade, e o descuido estava no contrato fictício. O gabarito foi corrigido, e os dois números ficaram registrados (D32). Corrigir gabarito depois de ver a resposta é legítimo só com motivo verificável no documento; do contrário, é ajustar a régua ao resultado.

**A medição virou correção.** As respostas gravadas serviram de teste para duas mudanças (D33), sem nova chamada paga: cláusula ambígua exige revisão, e o código lê data e percentual por extenso. Os alarmes falsos caíram de 21 para 19, e os que restam são do OCR ruim.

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
- Seis contratos é uma amostra pequena. Serve de alarme, não de medida de precisão.
- **100% de acerto é um sinal sobre o teste.** Os NDAs foram escritos por quem escreveu o prompt, são curtos e limpos. O próximo passo de um eval assim é procurar casos que ele erre.
- **Exemplo do prompt repetido no teste.** O prompt ensina o caso "12 meses a contar da assinatura", e um dos NDAs dizia quase isso. Por isso existe outro, com prazo contado do primeiro envio de informações num contrato datado.
- Sem teto de gasto, um laço com erro em teste ao vivo custa dinheiro de verdade.

## Para ir além

- Documentação da Anthropic, *Define success criteria and build evaluations*: como escolher métricas.
- *Your AI Product Needs Evals*, Hamel Husain: os níveis de avaliação na prática.
- Documentação do `pytest`, *Working with custom markers*: como separar os testes pagos dos demais.
