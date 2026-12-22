// Unit tests for the dashboard helpers (run with: node --test tests/js/).
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  fmtMetros,
  gravarPreferencia,
  lerPreferencia,
  limitar,
  nivelDistancia,
} from "../../pc_agv/web/static/js/util.js";

describe("fmtMetros", () => {
  it("formats metres with two decimals", () => {
    assert.equal(fmtMetros(1.234), "1.23 m");
    assert.equal(fmtMetros(0), "0.00 m");
  });

  it("shows a placeholder for missing or invalid readings", () => {
    for (const valor of [null, undefined, "1.2", NaN, Infinity, -Infinity]) {
      assert.equal(fmtMetros(valor), "--", `valor=${String(valor)}`);
    }
  });
});

describe("nivelDistancia", () => {
  it("uses the same thresholds as the autonomous mode (controle.py)", () => {
    assert.equal(nivelDistancia(0.1), "perigo");
    assert.equal(nivelDistancia(0.349), "perigo");
    assert.equal(nivelDistancia(0.35), "alerta");
    assert.equal(nivelDistancia(0.59), "alerta");
    assert.equal(nivelDistancia(0.6), "atencao");
    assert.equal(nivelDistancia(0.94), "atencao");
    assert.equal(nivelDistancia(0.95), "livre");
    assert.equal(nivelDistancia(Infinity), "livre");
  });

  it("never reports an invalid reading as a free path", () => {
    for (const valor of [NaN, null, undefined, "0.2"]) {
      assert.equal(nivelDistancia(valor), "nenhum", `valor=${String(valor)}`);
    }
  });
});

describe("limitar", () => {
  it("clamps to the inclusive range", () => {
    assert.equal(limitar(5, 0, 10), 5);
    assert.equal(limitar(-1, 0, 10), 0);
    assert.equal(limitar(11, 0, 10), 10);
  });
});

describe("preferences", () => {
  afterEach(() => {
    delete globalThis.localStorage;
  });

  it("reads back what was stored", () => {
    const dados = new Map();
    globalThis.localStorage = {
      getItem: (k) => (dados.has(k) ? dados.get(k) : null),
      setItem: (k, v) => dados.set(k, String(v)),
    };
    assert.equal(lerPreferencia("agv_tema", "escuro"), "escuro");
    gravarPreferencia("agv_tema", "claro");
    assert.equal(lerPreferencia("agv_tema", "escuro"), "claro");
  });

  it("keeps working when storage is blocked (private tab)", () => {
    globalThis.localStorage = {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    };
    assert.equal(lerPreferencia("agv_som", "1"), "1");
    assert.doesNotThrow(() => gravarPreferencia("agv_som", "0"));
  });

  it("falls back to the default when storage does not exist at all", () => {
    assert.equal(lerPreferencia("agv_som", "1"), "1");
  });
});
