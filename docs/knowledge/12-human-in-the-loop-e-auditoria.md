# 12 — Humano no circuito e auditoria

**Em uma frase:** a pessoa decide o que o código não consegue garantir, e o sistema guarda quem decidiu, o que havia antes e o que mudou por causa disso.

## O problema concreto

O modelo leu "multa de R$ 50.000,00", e o contrato tem um aditivo que baixou para R$ 25.000,00. Alguém corrige. Meses depois, perguntam: por que o score deste contrato mudou? Se o valor antigo foi sobrescrito, ninguém sabe responder, e também não há como medir quanto o modelo erra.

## O conceito

- **Human-in-the-loop:** a automação para em pontos escolhidos e espera uma pessoa.
- **Revisão por exceção:** pedir atenção só onde há risco. Se tudo pede revisão, a pessoa passa a clicar em "confirmar" sem ler.
- **Trilha de auditoria:** quem, quando, o que havia antes e o que ficou depois.
- **Append-only:** registros novos entram, e os antigos não mudam.

## Como foi aplicado aqui

**O que exige uma pessoa** (`src/capivara/servicos/revisao.py:108`). São quatro motivos:
- `critico`: vigência, renovação e multa, sempre (`src/capivara/servicos/revisao.py:37`).
- `nao_ancorado`: a citação não está no PDF.
- `diverge`: a citação existe, mas diz outro valor.
- `ambigua`: o modelo não soube dizer qual é a obrigação da cláusula.

O quarto motivo nasceu de uma medição. A mesma cláusula, no mesmo contrato, saiu "ambígua" numa leitura e "presente" na outra. Como isso muda o score, a dúvida passou a ser de uma pessoa.

O resto pode ser confirmado, mas não trava a conclusão. A consulta do contrato mostra o motivo em `pendencia`.

**O que o modelo disse nunca é apagado** (`src/capivara/servicos/revisao.py:322`). A correção vai para `valor_corrigido`, e `valor_extraido` fica intacto. Comparar os dois mostra onde o modelo erra.

**"Não consta" é diferente de "não corrigido".** Se o modelo inventou uma multa, a correção é dizer que ela não existe. Isso é gravado como texto vazio cifrado, e coluna nula significa que ninguém corrigiu.

**Confirmar também deixa registro** (`src/capivara/servicos/revisao.py:300`). Uma linha com antes igual a depois prova que alguém olhou.

**Score novo, e não score alterado** (`src/capivara/servicos/revisao.py:383`). Cada revisão insere uma linha, com a versão e o hash das regras. No teste real, o contrato ficou com dois: 0 antes da revisão e 20 depois de registrar que a multa não tinha teto.

**Os fatos de fora só mudam com o documento** (`src/capivara/servicos/revisao.py:423`). O score usa a consulta cadastral já gravada, e um nome corrigido é comparado com ela (D45). Consultar tudo de novo misturaria duas causas: a correção da pessoa e uma mudança na Receita. A exceção é a parte cujo CNPJ foi corrigido. Para atualizar os fatos, há um pedido separado (`src/capivara/servicos/revisao.py:157`), que não mexe na revisão (D46).

**Tudo ou nada** (`src/capivara/servicos/revisao.py:144`). Se falta um item obrigatório, nada é gravado, e a resposta lista o que falta.

**Uma revisão por vez** (`src/capivara/servicos/revisao.py:212`). O `SELECT ... FOR UPDATE` trava o contrato. Sem isso, duas pessoas corrigindo juntas registrariam o mesmo "antes".

**A pessoa também erra.** O valor corrigido passa por conferência de formato (`src/capivara/servicos/conferencia.py:113`). "30/11/2028" no lugar de "2028-11-30" apagaria os alertas em silêncio.

## Alternativas e por que não

- **Sobrescrever o valor:** tabela mais simples, sem histórico e sem como medir o modelo.
- **Event sourcing:** o estado inteiro seria reconstruído a partir dos eventos. Dá auditoria completa, com complexidade que um formulário de revisão não justifica.
- **Gatilho no banco para gerar a auditoria:** pega até mudança feita por fora da API. Não conhece o usuário da aplicação nem o veredito.
- **Salvar revisão parcial:** útil numa tela, para continuar depois. Exigiria um estado intermediário, e esta fase não tem tela.
- **Revisar só o que tem confiança baixa:** a nota de confiança que o modelo dá a si mesmo não é confiável. Aqui, o critério é verificável por código.

## O que o mercado pergunta

**Como escolher o que vai para revisão?** Pelo custo do erro e pelo que dá para verificar sozinho. Multa errada custa caro, então vai sempre. Cláusula com citação confirmada não vai.

**Como saber se a revisão humana funciona?** Medindo a taxa de correção. Se ninguém corrige nada, ou o modelo é ótimo ou ninguém está lendo. Alguns times inserem erros de propósito para descobrir.

**Como provar que a trilha não foi alterada?** Com permissões no banco que proíbam `UPDATE` e `DELETE`, ou encadeando hashes. Aqui, a garantia é do código e de um teste, o que basta para estudo.

**A LGPD exige isso?** O art. 20 dá direito a pedir revisão de decisões tomadas só por tratamento automatizado. Guardar critérios e histórico é o que permite responder.

## Armadilhas do dia a dia

- **Viés de automação.** Mostrar o valor do modelo já preenchido convida a aceitar. Mostrar o trecho do contrato ao lado ajuda.
- **Auditoria com dado pessoal.** `valor_antes` e `valor_depois` têm conteúdo do contrato, e por isso são cifrados com a mesma chave. O expurgo vale para eles também.
- **Recalcular com fuso diferente.** O horário da consulta aparece no breakdown. O banco devolve no fuso da conexão, e o mesmo score pareceria ter mudado.
- **Usuário fixo.** Sem login, toda revisão sai em nome do "revisor padrão". A estrutura está pronta, mas a autoria ainda não prova quem foi.
- **Corrigir a origem e esquecer o derivado.** Trocar o CNPJ de uma parte exige nova consulta, novo pseudônimo e novo score. Mudar só o número deixaria a situação cadastral da empresa errada ao lado da certa.
- **"Mais recente" por qual relógio?** A consulta de CNPJ tem cache, então a resposta da correção pode ter data anterior à da consulta errada. Vale a hora em que a linha foi gravada.

## Para ir além

- LGPD, art. 20: revisão de decisões automatizadas.
- Parasuraman e Manzey, *Complacency and Bias in Human Use of Automation*: por que pessoas deixam de conferir a máquina.
- Martin Fowler, *Audit Log* e *Event Sourcing*: dois níveis de histórico.
- Documentação do Postgres, *Explicit Locking*: o que `FOR UPDATE` trava.
