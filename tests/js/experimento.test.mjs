// Unit tests for the pure helpers of the experiment section (run with: node --test tests/js/).
import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  METRICAS_COMPARACAO,
  formatarDuracao,
  formatarEstatistica,
  linhasComparacao,
  mensagemErro,
  validarParticipante,
} from "../../pc_agv/web/static/js/experimento.js";

describe("validarParticipante", () => {
  it("accepts short anonymous codes", () => {
    for (const codigo of ["P01", "piloto-2", "grupo_b", " P03 "]) assert.ok(validarParticipante(codigo), codigo);
  });

  it("rejects names, empty values and long strings (same rule as the server)", () => {
    for (const codigo of ["", "Maria Silva", "P01!", "a".repeat(21), null, undefined]) {
      assert.equal(validarParticipante(codigo), false, String(codigo));
    }
  });
});

describe("formatarDuracao", () => {
  it("formats minutes and hours", () => {
    assert.equal(formatarDuracao(0), "0:00");
    assert.equal(formatarDuracao(75.9), "1:15");
    assert.equal(formatarDuracao(3725), "1:02:05");
  });

  it("shows a placeholder for invalid values", () => {
    for (const valor of [NaN, -1, Infinity, null, "10"]) assert.equal(formatarDuracao(valor), "--");
  });
});

describe("formatarEstatistica", () => {
  it("shows mean ± standard deviation and the sample size", () => {
    assert.equal(formatarEstatistica({ n: 3, media: 2, desvio: 1.4142 }, 1), "2.0 ± 1.4 (n=3)");
    assert.equal(formatarEstatistica({ n: 2, media: 0.351, desvio: 0.07 }, 2, " m"), "0.35 ± 0.07 m (n=2)");
  });

  it("omits the deviation for a single session and handles missing metrics", () => {
    assert.equal(formatarEstatistica({ n: 1, media: 4, desvio: null }, 0), "4 (n=1)");
    assert.equal(formatarEstatistica(null), "--");
  });
});

describe("linhasComparacao", () => {
  const condicoes = {
    sem_ra: { sessoes: 2, metricas: { quase_colisoes: { n: 2, media: 5, desvio: 1, min: 4, max: 6 } } },
    com_ra: { sessoes: 1, metricas: { quase_colisoes: { n: 1, media: 2, desvio: null, min: 2, max: 2 } } },
    treino: { sessoes: 1, metricas: {} },
  };

  it("uses the first two conditions in alphabetical order, one row per metric", () => {
    const { nomes, linhas } = linhasComparacao(condicoes);

    assert.deepEqual(nomes, ["com_ra", "sem_ra"]);
    assert.equal(linhas.length, METRICAS_COMPARACAO.length);
    const quase = linhas.find((l) => l.rotulo === "Quase-colisões");
    assert.deepEqual(quase.valores, ["2.0 (n=1)", "5.0 ± 1.0 (n=2)"]);
    assert.ok(linhas.find((l) => l.rotulo === "Duração").valores.every((v) => v === "--"));
  });

  it("returns no column when there is no finished session", () => {
    assert.deepEqual(linhasComparacao({}).nomes, []);
    assert.deepEqual(linhasComparacao(null).nomes, []);
  });
});

describe("mensagemErro", () => {
  it("translates the server error codes", () => {
    assert.match(mensagemErro("sessao_em_andamento"), /encerre/);
    assert.equal(mensagemErro("outro"), "Erro: outro");
    assert.equal(mensagemErro(undefined), "Erro: desconhecido");
  });
});
