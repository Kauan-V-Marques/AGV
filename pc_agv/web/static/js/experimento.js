// Experimento: sessoes gravadas pelo gravador de operacao (pc_agv/registro) e comparacao entre
// condicoes (com RA x sem RA). As funcoes puras ficam exportadas para os testes (tests/js/).

import { getJson, postJson } from "./api.js";
import { $, aviso, definirTexto } from "./util.js";

export const PADRAO_PARTICIPANTE = /^[A-Za-z0-9_-]{1,20}$/;

const MENSAGENS = {
  participante_invalido: "Use um código anônimo de até 20 letras, números, - ou _ (ex.: P01).",
  condicao_invalida: "Condição inválida.",
  sessao_em_andamento: "Já existe uma sessão em andamento: encerre-a primeiro.",
  sessao_nao_esta_aberta: "Essa sessão já foi encerrada.",
  sessao_inexistente: "Sessão não encontrada.",
  banco_indisponivel: "Banco do registro indisponível: nada está sendo gravado.",
};

// Metricas da tabela de comparacao: [chave, rotulo, casas decimais, unidade]
export const METRICAS_COMPARACAO = [
  ["duracao_s", "Duração", 0, " s"],
  ["quase_colisoes", "Quase-colisões", 1, ""],
  ["folga_minima_m", "Folga mínima", 2, " m"],
  ["tempo_em_quase_colisao_s", "Tempo em quase-colisão", 1, " s"],
  ["paradas_emergencia", "Paradas de emergência", 1, ""],
  ["reversoes_direcao_por_min", "Reversões de direção/min", 1, ""],
  ["velocidade_media_pct", "Velocidade média", 0, " %"],
  ["tempo_parado_pct", "Tempo parado", 0, " %"],
];

export function mensagemErro(codigo) {
  return MENSAGENS[codigo] || `Erro: ${codigo || "desconhecido"}`;
}

export function validarParticipante(texto) {
  return PADRAO_PARTICIPANTE.test(String(texto ?? "").trim());
}

// 75 -> "1:15", 3725 -> "1:02:05"; valores invalidos viram "--".
export function formatarDuracao(segundos) {
  if (!Number.isFinite(segundos) || segundos < 0) return "--";
  const total = Math.floor(segundos);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

// {media, desvio} -> "2.0 ± 1.4"; sem desvio (uma sessao so) mostra so a media.
export function formatarEstatistica(estatistica, casas = 1, unidade = "") {
  if (!estatistica || !Number.isFinite(estatistica.media)) return "--";
  const media = estatistica.media.toFixed(casas);
  const desvio = Number.isFinite(estatistica.desvio) ? ` ± ${estatistica.desvio.toFixed(casas)}` : "";
  return `${media}${desvio}${unidade} (n=${estatistica.n})`;
}

// Linhas da tabela de comparacao para as duas primeiras condicoes (em ordem alfabetica).
export function linhasComparacao(condicoes) {
  const nomes = Object.keys(condicoes || {}).sort().slice(0, 2);
  const linhas = METRICAS_COMPARACAO.map(([chave, rotulo, casas, unidade]) => ({
    rotulo,
    valores: nomes.map((nome) => formatarEstatistica(condicoes[nome].metricas[chave], casas, unidade)),
  }));
  return { nomes, linhas };
}

const escapar = (texto) =>
  String(texto ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

let sessaoAtual = null;
let ultimaLista = "";

function aplicarStatus(registro) {
  $("exp-alerta").hidden = registro.banco_ok || !registro.habilitado;
  if (!registro.banco_ok && registro.erro_banco) definirTexto("exp-alerta-texto", mensagemErro("banco_indisponivel"));
  sessaoAtual = registro.sessao;
  $("menu-selo-sessao").hidden = !sessaoAtual;
  $("btn-exp-iniciar").disabled = Boolean(sessaoAtual) || !registro.banco_ok;
  $("btn-exp-encerrar").disabled = !sessaoAtual;
  if (sessaoAtual) {
    definirTexto("exp-sessao", `#${sessaoAtual.id} · ${sessaoAtual.participante}`);
    definirTexto("exp-sessao-detalhe", `condição ${sessaoAtual.condicao}`);
    definirTexto("exp-duracao", formatarDuracao(Date.now() / 1000 - sessaoAtual.inicio));
  } else {
    definirTexto("exp-sessao", "--");
    definirTexto("exp-sessao-detalhe", "nenhuma sessão em andamento");
    definirTexto("exp-duracao", "--");
  }
  const folga = registro.ultima_folga_m;
  definirTexto("exp-folga", Number.isFinite(folga) ? `${folga.toFixed(2)} m` : "--");
  definirTexto("exp-folga-detalhe", registro.em_quase_colisao
    ? `QUASE-COLISÃO (< ${registro.limiar_quase_colisao_m} m)`
    : "menor distância (Kinect + LIDAR)");
  definirTexto("exp-gravado", String(registro.amostras_gravadas));
  definirTexto("exp-gravado-detalhe", `amostras · ${registro.eventos_gravados} eventos · ${registro.hz} Hz`);
}

function desenharSessoes(sessoes) {
  const chave = JSON.stringify(sessoes.map((s) => [s.id, s.fim, s.metricas.amostras]));
  if (chave === ultimaLista) return;
  ultimaLista = chave;
  $("exp-sessoes-corpo").innerHTML = sessoes.length
    ? sessoes.map((s) => {
      const m = s.metricas;
      const folga = Number.isFinite(m.folga_minima_m) ? `${m.folga_minima_m.toFixed(2)} m` : "--";
      const reversoes = Number.isFinite(m.reversoes_direcao_por_min) ? m.reversoes_direcao_por_min.toFixed(1) : "--";
      return `<tr>
        <td>${s.id}${s.fim ? "" : " ●"}</td><td>${escapar(s.participante)}</td><td>${escapar(s.condicao)}</td>
        <td>${formatarDuracao(m.duracao_s)}</td><td>${m.quase_colisoes}</td><td>${folga}</td>
        <td>${m.paradas_emergencia}</td><td>${reversoes}</td>
        <td class="acoes-linha">
          <a class="botao" href="/api/registro/sessoes/${s.id}/amostras.csv" download>CSV</a>
          ${s.fim ? `<button class="botao" type="button" data-apagar="${s.id}">Apagar</button>` : ""}
        </td></tr>`;
    }).join("")
    : '<tr><td colspan="9" class="vazio">Nenhuma sessão gravada ainda.</td></tr>';
}

function desenharComparacao(condicoes) {
  const { nomes, linhas } = linhasComparacao(condicoes);
  definirTexto("exp-cond-a", nomes[0] || "--");
  definirTexto("exp-cond-b", nomes[1] || "--");
  $("exp-comparacao-corpo").innerHTML = nomes.length
    ? linhas.map((l) => `<tr><td>${l.rotulo}</td>${l.valores.map((v) => `<td>${v}</td>`).join("")}${nomes.length < 2 ? "<td>--</td>" : ""}</tr>`).join("")
    : '<tr><td colspan="3" class="vazio">Encerre sessões em duas condições para comparar.</td></tr>';
}

async function lerStatus() {
  try {
    const resposta = await getJson("/api/registro/status");
    if (resposta.ok) aplicarStatus(resposta.registro);
  } catch (erro) {
    /* sem resposta: o indicador de rede do topo ja avisa */
  }
}

async function carregarListas() {
  try {
    const [sessoes, comparacao] = await Promise.all([
      getJson("/api/registro/sessoes"),
      getJson("/api/registro/comparacao"),
    ]);
    if (sessoes.ok) desenharSessoes(sessoes.sessoes);
    if (comparacao.ok) desenharComparacao(comparacao.condicoes);
  } catch (erro) {
    /* tenta de novo no proximo ciclo */
  }
}

async function comando(url, corpo, sucesso) {
  try {
    const resposta = await postJson(url, corpo);
    if (!resposta.ok) {
      aviso(mensagemErro(resposta.error), "erro", 5000);
      return false;
    }
    if (sucesso) aviso(sucesso, "ok");
    await lerStatus();
    await carregarListas();
    return true;
  } catch (erro) {
    aviso("Sem resposta do AGV.", "erro");
    return false;
  }
}

export function iniciarExperimento() {
  $("btn-exp-iniciar").addEventListener("click", () => {
    const participante = $("exp-participante").value.trim();
    if (!validarParticipante(participante)) {
      aviso(mensagemErro("participante_invalido"), "erro", 5000);
      return;
    }
    comando("/api/registro/sessoes", {
      participante,
      condicao: $("exp-condicao").value,
      observacao: $("exp-observacao").value,
    }, `Sessão de ${participante} iniciada: gravando.`);
  });
  $("btn-exp-encerrar").addEventListener("click", () => {
    if (sessaoAtual) comando(`/api/registro/sessoes/${sessaoAtual.id}/encerrar`, {}, "Sessão encerrada.");
  });
  $("exp-sessoes-corpo").addEventListener("click", (evento) => {
    const botao = evento.target.closest("[data-apagar]");
    if (!botao || !window.confirm(`Apagar a sessão ${botao.dataset.apagar} e todas as amostras dela?`)) return;
    comando(`/api/registro/sessoes/${botao.dataset.apagar}/apagar`, {}, "Sessão apagada.");
  });
  lerStatus();
  carregarListas();
  setInterval(lerStatus, 1000);
  setInterval(carregarListas, 5000);
}
