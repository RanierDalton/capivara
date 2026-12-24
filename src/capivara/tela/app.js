"use strict";

// Todo texto entra por `el`, que usa nós de texto: o contrato vem de terceiros e nunca vira HTML.
// Nada é salvo no navegador. Decisões não enviadas se perdem ao fechar, e a página avisa antes.

const CAMPOS = {
  vigencia_inicio: ["Início da vigência", "data"],
  vigencia_fim: ["Fim da vigência", "data"],
  vigencia_meses: ["Duração", "meses"],
  renovacao_automatica: ["Renovação automática", "sim_nao"],
  prazo_sigilo_meses: ["Sigilo depois do término", "meses"],
  prazo_aviso_denuncia_dias: ["Aviso para encerrar", "dias"],
  valor_multa: ["Multa", "multa"],
  multa_tem_teto: ["Multa tem limite", "sim_nao"],
};
const CLAUSULAS = {
  definicao_confidencial: "Definição de informação confidencial",
  excecoes: "Exceções ao sigilo",
  vigencia: "Vigência",
  rescisao: "Rescisão",
  sigilo_pos_termino: "Sigilo depois do término",
  devolucao: "Devolução ou destruição",
  penalidade: "Penalidade",
  foro: "Foro ou lei aplicável",
  cessao: "Cessão e sucessão",
};
const MOTIVOS = {
  critico: "Vigência, renovação e multa sempre passam por uma pessoa.",
  nao_ancorado: "O trecho citado não foi encontrado no texto do PDF. O modelo pode ter inventado, ou o texto do arquivo está ruim.",
  diverge: "O código não encontrou este valor dentro do trecho citado.",
  ambigua: "O modelo não conseguiu dizer qual é a obrigação. Isso pesa no score.",
};
const PRESENCA = { presente: "Presente", ausente: "Ausente", ambigua: "Ambígua" };
const ESTADOS = {
  recebido: "Na fila", processando: "Em análise", aguardando_revisao: "Aguardando revisão",
  concluido: "Revisado", erro: "Erro na análise", expurgado: "Expurgado",
};
const FAIXAS = { baixo: "baixo", medio: "médio", alto: "alto", critico: "crítico" };
const DIMENSOES = {
  cadastral: "cadastral", contratual: "contratual", judicial: "processos judiciais",
  sancoes: "sanções",
};
const SITUACOES = {
  ativa: "Ativa na Receita", irregular: "Irregular na Receita", invalida: "Documento inválido",
  indeterminada: "Situação não confirmada",
};
const ALERTAS = { vigencia_fim: "Fim da vigência", janela_denuncia: "Último dia para encerrar" };

const FONTES = { cadastro: "cadastro da Receita", sancoes: "sanções" };

const INDETERMINADO = "indeterminado"; // como a API escreve; é diferente de null, "não consta"
const SEM_FIM = "Por tempo indeterminado";

const tela = document.getElementById("tela");
let decisoes = new Map(); // id do item -> o que será enviado
let visita = 0; // muda a cada navegação: resposta de uma tela antiga é descartada

function el(nome, atributos = {}, ...filhos) {
  const no = document.createElement(nome);
  for (const [chave, valor] of Object.entries(atributos)) {
    if (chave.startsWith("on")) no[chave] = valor;
    else if (valor === true) no.setAttribute(chave, "");
    else if (valor !== false && valor != null) no.setAttribute(chave, valor);
  }
  no.append(...filhos.flat().filter((f) => f != null && f !== false));
  return no;
}

async function pedir(caminho, opcoes) {
  let resposta;
  try {
    resposta = await fetch(caminho, opcoes);
  } catch {
    throw new Error("Sem resposta do servidor. Confira se a API está rodando.");
  }
  const corpo = await resposta.json().catch(() => null);
  if (resposta.ok) return corpo;
  const detalhe = corpo && corpo.detail;
  if (typeof detalhe === "string") throw new Error(`Não deu certo: ${detalhe}.`);
  if (detalhe && detalhe.pendentes) {
    throw new Error(`Faltam itens: ${detalhe.pendentes.map((p) => rotulo(p.nome)).join(", ")}.`);
  }
  throw new Error(`O servidor respondeu com erro ${resposta.status}.`);
}

let relogioDoAviso;
function avisar(texto) {
  const aviso = document.getElementById("aviso");
  aviso.textContent = texto;
  clearTimeout(relogioDoAviso);
  relogioDoAviso = setTimeout(() => { aviso.textContent = ""; }, 8000);
}

// --- formatos ---

const numero = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
const reais = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const quando = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });

const rotulo = (nome) => (CAMPOS[nome] ? CAMPOS[nome][0] : CLAUSULAS[nome] || nome);
const dia = (iso) => iso.split("-").reverse().join("/");

function mostrar(tipo, valor) {
  if (valor == null) return "Não consta no contrato";
  if (tipo === "data" && /^\d{4}-\d\d-\d\d$/.test(valor)) return dia(valor);
  if (tipo === "meses" && valor === INDETERMINADO) return SEM_FIM;
  if (tipo === "meses") return valor === "1" ? "1 mês" : `${valor} meses`;
  if (tipo === "dias") return valor === "1" ? "1 dia" : `${valor} dias`;
  if (tipo === "sim_nao") return { true: "Sim", false: "Não" }[valor] || valor;
  if (tipo === "multa" && /^\d+(\.\d+)?$/.test(valor)) return reais.format(Number(valor));
  if (tipo === "multa") return valor.replace(".", ",");
  if (tipo === "clausula") return PRESENCA[valor] || valor;
  if (tipo === "documento") return valor.replace(/^(\w\w)(\w{3})(\w{3})(\w{4})(\d\d)$/, "$1.$2.$3/$4-$5");
  return valor;
}

const DICAS = {
  data: "Escolha a data", meses: "Número de meses", dias: "Número de dias",
  multa: "Como 50.000,00 ou 10%", documento: "CNPJ ou CPF completo",
};

/** O que a pessoa digitou, no formato da API. Devolve undefined se não der para entender. */
function ler(tipo, texto) {
  const t = texto.trim();
  if (tipo === "data") return /^\d{4}-\d\d-\d\d$/.test(t) ? t : undefined;
  if (tipo === "meses" || tipo === "dias") return /^\d{1,5}$/.test(t) ? t : undefined;
  if (tipo === "documento") {
    const limpo = t.replace(/[.\-/\s]/g, "").toUpperCase();
    return /^(\d{11}|[0-9A-Z]{12}\d\d)$/.test(limpo) ? limpo : undefined;
  }
  const pct = t.match(/^(\d+)(?:[.,](\d+))?\s*%$/);
  if (pct) return `${pct[1]}${pct[2] ? `.${pct[2]}` : ""}%`;
  // Só o formato brasileiro: "50.000" é cinquenta mil, e "50.00" seria um palpite.
  const br = t.replace(/^R\$\s*/i, "").match(/^(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{2}))?$/);
  return br ? `${br[1].replaceAll(".", "")}.${br[2] || "00"}` : undefined;
}

// --- lista ---

async function telaDaLista(minha) {
  const contratos = await pedir("/contratos");
  if (minha !== visita) return;
  const arquivo = el("input", {
    type: "file", id: "arquivo", accept: "application/pdf,.pdf", required: true,
  });
  const enviar = el("button", { class: "forte" }, "Analisar");
  const formulario = el("form", {
    class: "envio",
    onsubmit: async (evento) => {
      evento.preventDefault();
      enviar.disabled = true;
      enviar.textContent = "Enviando…";
      const dados = new FormData();
      dados.append("arquivo", arquivo.files[0]);
      dados.append("tipo", "NDA");
      try {
        const { id, ja_existia: jaExistia } = await pedir("/contratos", { method: "POST", body: dados });
        if (minha !== visita) return;
        if (jaExistia) avisar("Este arquivo já tinha sido enviado. Abrindo a análise que já existe.");
        location.hash = `#/contratos/${id}`;
      } catch (erro) {
        avisar(erro.message);
        enviar.disabled = false;
        enviar.textContent = "Analisar";
      }
    },
  },
  el("label", { for: "arquivo" }, "Enviar um NDA em PDF"),
  el("div", {}, arquivo, enviar),
  el("p", { class: "fraca" }, "O arquivo vai para o provedor de LLM configurado no servidor. "
    + "Na camada gratuita do Gemini, use só contratos fictícios."));

  const linhas = contratos.map((c) => el("li", {}, el("a", { href: `#/contratos/${c.id}` },
    el("strong", {}, c.partes.join(" e ") || "Contrato sem partes identificadas"),
    el("span", {}, c.risco_composto == null ? ""
      : `Risco ${numero.format(c.risco_composto)}, ${FAIXAS[c.faixa]}`),
    el("span", { class: "fraca" }, `Enviado em ${quando.format(new Date(c.data_upload))}`),
    el("span", { class: c.status === "erro" ? "ruim" : "fraca" }, ESTADOS[c.status]))));
  const espera = contratos.filter((c) => c.status === "aguardando_revisao").length;
  tela.replaceChildren(el("div", { class: "lista" },
    el("h1", {}, espera === 0 ? "Nenhum contrato espera revisão"
      : espera === 1 ? "1 contrato espera revisão" : `${espera} contratos esperam revisão`),
    formulario,
    linhas.length ? el("ul", { class: "contratos" }, linhas)
      : el("p", { class: "vazio" }, "Os contratos enviados aparecem aqui.")));
}

// --- revisão ---

function itensDe(c) {
  const comuns = (x) => ({
    id: x.id, trecho: x.trecho_fonte, pagina: x.pagina, motivo: x.pendencia,
    revisado: x.revisado_por_humano,
  });
  const naOrdem = (nomes, lista, chave) =>
    Object.keys(nomes).flatMap((nome) => lista.filter((x) => x[chave] === nome));
  return [
    ...naOrdem(CAMPOS, c.campos, "campo").map((x) => ({
      ...comuns(x), objeto: "campo", titulo: rotulo(x.campo), tipo: CAMPOS[x.campo][1],
      valor: x.valor, original: x.valor_extraido,
    })),
    ...naOrdem(CLAUSULAS, c.clausulas, "clausula_tipo").map((x) => ({
      ...comuns(x), objeto: "clausula", titulo: `Cláusula: ${CLAUSULAS[x.clausula_tipo]}`,
      tipo: "clausula", valor: x.presente, original: x.presente_extraido,
      comentario: x.comentario_do_modelo,
    })),
    ...c.partes.map((x) => ({
      ...comuns(x), objeto: "parte", tipo: "documento", valor: x.documento, original: x.documento,
      nome: x.nome || "", papel: x.papel || "",
      titulo: `${x.nome || "Parte sem nome"}${x.papel ? ` (${x.papel})` : ""}`,
      validacao: x.validacao, sancoes: x.sancoes,
      semConsulta: !x.sancoes && c.score.risco_sancoes != null,
    })),
  ];
}

function mensagem(titulo, texto) {
  tela.replaceChildren(el("div", { class: "vazio" },
    el("h1", {}, titulo), el("p", {}, texto), el("a", { href: "#/" }, "Voltar à lista")));
}

async function telaDoContrato(id, minha, riscoAntes) {
  const c = await pedir(`/contratos/${id}`);
  if (minha !== visita) return;
  if (c.status === "recebido" || c.status === "processando") {
    mensagem("Analisando o contrato",
      "Costuma levar de 15 a 60 segundos. Esta página se atualiza sozinha.");
    setTimeout(() => { if (minha === visita) abrir(telaDoContrato(id, minha)); }, 2000);
    return;
  }
  if (c.status === "erro") {
    mensagem("A análise não terminou",
      `Motivo: ${c.erro_motivo}. Para tentar de novo, envie o arquivo outra vez.`);
    return;
  }
  if (c.status === "expurgado") {
    mensagem("Contrato expurgado",
      "A chave deste contrato foi destruída. O conteúdo não pode mais ser lido.");
    return;
  }

  const itens = itensDe(c);
  const obrigatorios = itens.filter((i) => i.motivo);
  const papel = el("div", { class: "papel" });
  let abertura = 0;
  const irPara = (pagina) => {
    // Trocar só o #page de um PDF aberto não move o leitor; um endereço novo, sim.
    abertura += 1;
    papel.replaceChildren(el("iframe", {
      title: "PDF original do contrato",
      src: `/contratos/${c.id}/arquivo?v=${abertura}#page=${pagina}&navpanes=0&view=FitH`,
    }));
  };

  const contador = el("p", {});
  const barra = el("progress", {
    max: Math.max(obrigatorios.length, 1), "aria-label": "Itens obrigatórios decididos",
  });
  const concluir = el("button", { class: "forte" }, "Concluir revisão");
  concluir.onclick = () => enviarRevisao(c, concluir, minha);
  const atualizar = () => {
    const feitos = obrigatorios.filter((i) => decisoes.has(i.id)).length;
    const extras = decisoes.size - feitos;
    if (obrigatorios.length) {
      contador.textContent = `${feitos} de ${obrigatorios.length} obrigatórios decididos`
        + (extras ? `, mais ${extras}` : "");
    } else {
      contador.textContent = extras === 0 ? "Nada pendente"
        : extras === 1 ? "1 decisão para enviar" : `${extras} decisões para enviar`;
    }
    barra.value = feitos;
    concluir.disabled = feitos < obrigatorios.length || decisoes.size === 0;
  };

  const cartoes = (lista) => lista.map((i) => cartao(i, irPara, atualizar));
  const sobra = (titulo, objeto) => {
    const lista = itens.filter((i) => i.objeto === objeto && !i.motivo);
    return lista.length > 0 && el("details", {},
      el("summary", {}, `${titulo} (${lista.length})`),
      el("div", { class: "grupo" }, cartoes(lista)));
  };
  tela.replaceChildren(el("div", { class: "revisao" }, papel,
    el("section", { class: "lado", "aria-label": "Revisão" },
      el("div", { class: "rolagem" },
        resumo(c, riscoAntes, minha),
        obrigatorios.length > 0 && el("div", { class: "grupo" },
          el("h2", {}, "Precisa da sua decisão"), cartoes(obrigatorios)),
        el("div", { class: "grupo" },
          el("h2", {}, obrigatorios.length ? "Sem pendência" : "Itens do contrato"),
          sobra("Prazos e valores", "campo"), sobra("Cláusulas", "clausula"),
          sobra("Partes", "parte"))),
      el("div", { class: "rodape" }, contador, concluir, obrigatorios.length > 0 && barra))));
  irPara(1);
  atualizar();
}

function resumo(c, riscoAntes, minha) {
  const s = c.score;
  const fator = (p) => {
    // O score guarda o nome interno da cláusula: "foro ambígua".
    const [tipo, ...fim] = p.fator.split(" ");
    const texto = CLAUSULAS[tipo] ? `${CLAUSULAS[tipo]}: ${fim.join(" ")}` : p.fator;
    const parte = p.parte == null ? null : c.partes[p.parte];
    return parte && parte.nome ? `${texto} (${parte.nome})` : texto;
  };
  const pesos = Object.entries(s.pesos_usados)
    .map(([d, peso]) => `${DIMENSOES[d]} ${numero.format(peso * 100)}%`).join(", ");
  const fora = s.dimensoes_ausentes.map((d) => DIMENSOES[d]).join(", ");
  return el("div", { class: "resumo" },
    el("p", {}, el("a", { href: "#/" }, "Todos os contratos")),
    el("h1", {}, c.partes.map((p) => p.nome).filter(Boolean).join(" e ") || "Contrato"),
    el("p", { class: "fraca" },
      `${ESTADOS[c.status]}. Enviado em ${quando.format(new Date(c.data_upload))}.`),
    riscoAntes != null && el("p", { class: "faixa" }, riscoAntes === s.risco_composto
      ? "Revisão registrada. O risco não mudou."
      : `Revisão registrada. O risco foi de ${numero.format(riscoAntes)} para ${
        numero.format(s.risco_composto)}.`),
    el("div", { class: "nota" }, el("b", {}, numero.format(s.risco_composto)),
      el("span", {}, `de 100. Risco ${FAIXAS[s.faixa]}${
        c.status === "concluido" ? "" : ", antes da revisão"}`)),
    s.faixa_minima_por && el("p", { class: "ruim" },
      "Um fator grave elevou a faixa acima do que a nota daria."),
    c.paginas_ocr.length > 0 && el("p", { class: "ruim" },
      `Páginas digitalizadas, lidas por OCR: ${c.paginas_ocr.join(", ")}. O OCR pode errar letras e `
      + "números: confira os valores no PDF."),
    c.paginas_nao_lidas.length > 0 && el("p", { class: "ruim" },
      `Páginas digitalizadas, sem leitura: ${c.paginas_nao_lidas.join(", ")}. O OCR não está instalado `
      + "ou leu pouco ou nada nelas. As citações dessas páginas não puderam ser conferidas: compare com o PDF."),
    c.partes.filter(emVigor).map((p) => el("p", { class: "ruim" },
      `${p.nome || "Uma das partes"} tem sanção em vigor no CEIS ou no CNEP. Veja em Partes.`)),
    c.partes.some((p) => p.documento && p.documento.length === 14) && el("p", {},
      el("button", { onclick: (evento) => consultarDeNovo(c, evento.target, minha) },
        "Consultar cadastro e sanções de novo")),
    el("details", {}, el("summary", {}, "Como a nota foi calculada"),
      s.penalidades.length
        ? el("ul", { class: "pontos" }, s.penalidades.map((p) => el("li", {},
          el("b", {}, `${p.pontos > 0 ? "+" : ""}${numero.format(p.pontos)}`),
          el("span", {}, `${fator(p)} `, el("span", { class: "fraca" }, DIMENSOES[p.dimensao])))))
        : el("p", {}, "Nenhuma penalidade."),
      el("p", { class: "fraca" }, `A nota é a média ponderada das dimensões: ${pesos}.`),
      s.risco_sancoes != null && s.pesos_usados.sancoes == null && el("p", { class: "fraca" },
        "Sanções foram avaliadas, mas ficaram fora da média para não reduzir a nota."),
      fora && el("p", { class: "fraca" }, `Não avaliado: ${fora}.`)),
    c.alertas.length > 0 && el("details", {},
      el("summary", {}, `Alertas de prazo (${c.alertas.length})`),
      el("ul", {}, c.alertas.map((a) => el("li", {},
        `${ALERTAS[a.tipo] || a.tipo}: ${dia(a.data_limite)}. Avisar em ${dia(a.data_alvo)}${
          a.status === "provisorio" ? ", provisório até a revisão" : ""}.`)))));
}

const emVigor = (parte) => Boolean(parte.sancoes && parte.sancoes.registros.some((r) => r.vigente));

function listaDeSancoes(s) {
  const dataDaConsulta = quando.format(new Date(s.data_consulta));
  const periodo = (r) => `${r.vigente ? "Em vigor" : "Encerrada"}. Início: ${
    r.inicio ? dia(r.inicio) : "não informado"}. Fim: ${r.fim ? dia(r.fim) : "não informado"}.`;
  return el("div", { class: "sancoes" },
    s.falha && el("p", { class: "ruim" }, `Consulta de sanções incompleta. ${s.falha}.`),
    !s.falha && s.registros.length === 0 && el("p", { class: "fraca" },
      `Nenhuma sanção encontrada no CEIS e no CNEP em ${dataDaConsulta}. `
      + "Isto não é uma certidão negativa."),
    s.registros.length > 0 && [
      el("ul", {}, s.registros.map((r) => el("li", {},
        el("strong", { class: r.vigente ? "ruim" : null }, `${r.cadastro.toUpperCase()}: ${r.tipo}`),
        el("span", {}, ` ${r.orgao}. ${periodo(r)} CNPJ ${mostrar("documento", r.cnpj)}. `),
        r.link && el("a", { href: r.link, target: "_blank", rel: "noopener noreferrer" },
          "Ver publicação")))),
      el("p", { class: "fraca" }, `Consulta ao Portal da Transparência em ${dataDaConsulta}. `
        + "Essas sanções tratam de contratos com o poder público, não de contratos entre empresas."),
    ]);
}

function cartao(item, irPara, atualizar) {
  const caixa = el("article", { class: "item", "aria-label": item.titulo });

  function decidir(decisao) {
    if (decisao) {
      decisoes.set(item.id, { objeto_tipo: item.objeto, objeto_id: item.id, ...decisao });
    } else decisoes.delete(item.id);
    desenhar(false);
    atualizar();
    caixa.querySelector("[data-foco]")?.focus();
  }

  function acoes(d) {
    if (d) {
      return el("div", { class: "acoes" },
        el("strong", { class: "bom" }, d.veredito === "corrigido" ? "Corrigido" : "Confirmado"),
        el("button", { class: "leve", "data-foco": true, onclick: () => decidir(null) }, "Desfazer"));
    }
    return el("div", { class: "acoes" },
      !item.revisado && el("button", {
        "data-foco": true, onclick: () => decidir({ veredito: "confirmado" }),
      }, "Confirmar"),
      el("button", { class: item.motivo ? null : "leve", onclick: () => desenhar(true) }, "Corrigir"),
      item.revisado && el("span", { class: "fraca" }, "Já revisado por uma pessoa"));
  }

  function desenhar(editando) {
    const d = decisoes.get(item.id);
    const novo = d && "valor_novo" in d;
    caixa.classList.toggle("decidido", Boolean(d));
    const partes = [
      el("div", { class: "cabeca" }, el("h3", {}, item.titulo),
        item.pagina && el("button", { class: "leve", onclick: () => irPara(item.pagina) },
          `Ver página ${item.pagina}`)),
      el("p", { class: "valor" }, mostrar(item.tipo, novo ? d.valor_novo : item.valor)),
      novo && el("p", { class: "fraca" }, `Antes: ${mostrar(item.tipo, item.valor)}`),
      d && d.nome && el("p", {}, `Nome: ${d.nome}`),
      d && d.papel && el("p", {}, `Papel: ${d.papel}`),
      !novo && item.valor !== item.original
        && el("p", { class: "fraca" }, `O modelo disse: ${mostrar(item.tipo, item.original)}`),
      item.motivo
        && el("p", { class: item.motivo === "critico" ? "fraca" : "ruim" }, MOTIVOS[item.motivo]),
      item.trecho ? el("blockquote", {}, el("mark", {}, item.trecho))
        : el("p", { class: "fraca" }, "O modelo não citou nenhum trecho. Confira no PDF."),
      item.comentario && el("p", { class: "fraca" },
        `Comentário do modelo, sem efeito no score: ${item.comentario}`),
      item.validacao && el("p", { class: item.validacao.situacao === "ativa" ? "bom" : "ruim" },
        SITUACOES[item.validacao.situacao]),
      item.sancoes && listaDeSancoes(item.sancoes),
      item.semConsulta && el("p", { class: "fraca" },
        "Sanções não consultadas para esta parte. Só CNPJ válido é consultado."),
      editando ? formulario() : acoes(d),
    ];
    caixa.replaceChildren(...partes.filter(Boolean));
    if (editando) caixa.querySelector("input, select").focus();
  }

  function formulario() {
    const id = `novo-${item.id}`;
    const opcoes = { clausula: PRESENCA, sim_nao: { true: "Sim", false: "Não" } }[item.tipo];
    const entrada = opcoes
      ? el("select", { id }, Object.entries(opcoes).map(([valor, texto]) =>
        el("option", { value: valor, selected: valor === item.valor }, texto)))
      : el("input", {
        id, type: item.tipo === "data" ? "date" : "text", autocomplete: "off",
        "aria-describedby": `${id}-erro`,
      });
    const erro = el("p", { class: "ruim", id: `${id}-erro`, role: "alert" });
    const marcas = []; // respostas prontas, que se excluem e dispensam a digitação
    const marca = () => {
      const caixinha = el("input", {
        type: "checkbox",
        onchange: () => {
          for (const outra of marcas) if (outra !== caixinha) outra.checked = false;
          entrada.disabled = caixinha.checked;
          erro.textContent = "";
        },
      });
      marcas.push(caixinha);
      return caixinha;
    };
    const semFim = item.tipo === "meses" && marca();
    // Cláusula que não consta é "ausente"; nos demais, "não consta" é uma resposta própria.
    const nada = item.tipo !== "clausula" && marca();
    const daParte = item.objeto === "parte" && {
      nome: el("input", { id: `${id}-nome`, value: item.nome, maxlength: 300, autocomplete: "off" }),
      papel: el("input", { id: `${id}-papel`, value: item.papel, maxlength: 300, autocomplete: "off" }),
    };
    const usarParte = () => {
      const decisao = {};
      for (const [chave, campo] of Object.entries(daParte)) {
        const texto = campo.value.trim();
        if (texto === item[chave]) continue;
        if (!texto) {
          erro.textContent = `Preencha o ${chave}.`;
          campo.focus();
          return;
        }
        decisao[chave] = texto;
      }
      if (nada.checked) decisao.valor_novo = null;
      else if (entrada.value.trim()) decisao.valor_novo = ler(item.tipo, entrada.value);
      if ("valor_novo" in decisao && decisao.valor_novo === undefined) {
        erro.textContent = `Não entendi o valor. ${DICAS[item.tipo]}.`;
        entrada.focus();
        return;
      }
      if (decisao.valor_novo === item.valor) delete decisao.valor_novo;
      if (Object.keys(decisao).length) decidir({ veredito: "corrigido", ...decisao });
      else {
        decidir({ veredito: "confirmado" });
        avisar("Nada mudou, então a parte foi confirmada.");
      }
    };
    const usar = (evento) => {
      evento.preventDefault();
      if (daParte) {
        usarParte();
        return;
      }
      const valor = nada && nada.checked ? null
        : semFim && semFim.checked ? INDETERMINADO
        : opcoes ? entrada.value : ler(item.tipo, entrada.value);
      if (valor === undefined) {
        erro.textContent = `Não entendi o valor. ${DICAS[item.tipo]}.`;
        entrada.focus();
      } else if (valor === item.valor) {
        decidir({ veredito: "confirmado" });
        avisar("O valor é o mesmo, então o item foi confirmado.");
      } else decidir({ veredito: "corrigido", valor_novo: valor });
    };
    return el("form", { class: "edicao", novalidate: true, onsubmit: usar },
      daParte && [
        el("label", { for: `${id}-nome` }, "Nome"), daParte.nome,
        el("label", { for: `${id}-papel` }, "Papel no contrato"), daParte.papel,
      ],
      el("label", { for: id }, daParte ? `${DICAS.documento}. Em branco, fica como está`
        : opcoes ? "Valor correto" : `Valor correto. ${DICAS[item.tipo]}`),
      entrada,
      semFim && el("label", { class: "opcao" }, semFim, SEM_FIM),
      nada && el("label", { class: "opcao" }, nada,
        daParte ? "O documento não consta no contrato" : "Não consta no contrato"), erro,
      el("div", { class: "acoes" }, el("button", { class: "forte" }, daParte ? "Usar estes dados" : "Usar este valor"),
        el("button", { type: "button", class: "leve", onclick: () => desenhar(false) }, "Cancelar")));
  }

  desenhar(false);
  return caixa;
}

async function consultarDeNovo(c, botao, minha) {
  botao.disabled = true;
  botao.textContent = "Consultando…";
  try {
    const { sem_resposta: semResposta, contrato } = await pedir(`/contratos/${c.id}/consultas`,
      { method: "POST" });
    if (minha !== visita) return;
    const [antes, depois] = [c.score.risco_composto, contrato.score.risco_composto];
    const risco = antes === depois ? "O risco não mudou."
      : `O risco foi de ${numero.format(antes)} para ${numero.format(depois)}.`;
    avisar(semResposta.length
      ? `Sem resposta completa de: ${semResposta.map((f) => FONTES[f]).join(" e ")}. ${risco}`
      : `Consulta refeita. ${risco}`);
    abrir(telaDoContrato(c.id, minha)); // as decisões ainda não enviadas continuam na tela
  } catch (erro) {
    avisar(erro.message);
    botao.disabled = false;
    botao.textContent = "Consultar cadastro e sanções de novo";
  }
}

async function enviarRevisao(c, botao, minha) {
  botao.disabled = true;
  botao.textContent = "Enviando…";
  try {
    await pedir(`/contratos/${c.id}/revisao`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ itens: [...decisoes.values()] }),
    });
  } catch (erro) {
    avisar(erro.message);
    botao.disabled = false;
    botao.textContent = "Concluir revisão";
    return;
  }
  if (minha !== visita) return;
  decisoes = new Map();
  abrir(telaDoContrato(c.id, minha, c.score.risco_composto));
}

// --- navegação ---

function abrir(promessa) {
  const minha = visita;
  promessa.catch((erro) => {
    if (minha !== visita) return;
    tela.replaceChildren(el("div", { class: "vazio" }, el("h1", {}, "Não deu para abrir"),
      el("p", {}, erro.message), el("button", { onclick: navegar }, "Tentar de novo")));
  });
}

let endereco = location.hash;
function navegar() {
  if (decisoes.size && location.hash !== endereco
      && !confirm("As decisões que você ainda não enviou serão perdidas. Sair mesmo assim?")) {
    history.replaceState(null, "", endereco || "#/");
    return;
  }
  endereco = location.hash;
  decisoes = new Map();
  visita += 1;
  const contrato = endereco.match(/^#\/contratos\/([0-9a-f-]{36})$/);
  abrir(contrato ? telaDoContrato(contrato[1], visita) : telaDaLista(visita));
}

addEventListener("hashchange", navegar);
addEventListener("beforeunload", (evento) => { if (decisoes.size) evento.preventDefault(); });
navegar();
