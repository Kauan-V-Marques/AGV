// Unit tests for the API client used by every dashboard module.
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";

import { getJson, lerResposta, postJson } from "../../pc_agv/web/static/js/api.js";

const fetchOriginal = globalThis.fetch;

function respostaJson(corpo, status = 200) {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

describe("lerResposta", () => {
  it("returns the JSON body of a successful response", async () => {
    assert.deepEqual(await lerResposta(respostaJson({ ok: true, valor: 3 })), { ok: true, valor: 3 });
  });

  it("keeps the error code the server sent", async () => {
    const corpo = await lerResposta(respostaJson({ ok: false, error: "sem_modelo" }, 409));
    assert.deepEqual(corpo, { ok: false, error: "sem_modelo" });
  });

  it("turns an HTML error page into a readable error instead of throwing", async () => {
    const html = new Response("<h1>Internal Server Error</h1>", { status: 500 });
    assert.deepEqual(await lerResposta(html), { ok: false, error: "http_500", status: 500 });
  });

  it("marks an error response without an ok field as failed", async () => {
    const corpo = await lerResposta(respostaJson({ message: "too large" }, 413));
    assert.deepEqual(corpo, { message: "too large", ok: false, status: 413 });
  });

  it("does not accept a bare array or number as a result", async () => {
    assert.equal((await lerResposta(respostaJson([1, 2]))).ok, false);
    assert.equal((await lerResposta(respostaJson(7))).ok, false);
  });
});

describe("postJson / getJson", () => {
  afterEach(() => {
    globalThis.fetch = fetchOriginal;
  });

  it("posts the payload as JSON", async () => {
    let pedido = null;
    globalThis.fetch = async (url, opcoes) => {
      pedido = { url, opcoes };
      return respostaJson({ ok: true });
    };
    assert.deepEqual(await postJson("/api/control", { speed: 40 }), { ok: true });
    assert.equal(pedido.url, "/api/control");
    assert.equal(pedido.opcoes.method, "POST");
    assert.equal(pedido.opcoes.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(pedido.opcoes.body), { speed: 40 });
  });

  it("sends an empty object when there is no payload", async () => {
    let corpo = null;
    globalThis.fetch = async (_url, opcoes) => {
      corpo = opcoes.body;
      return respostaJson({ ok: true });
    };
    await postJson("/api/stop");
    assert.equal(corpo, "{}");
  });

  it("asks for a fresh copy on GET", async () => {
    let opcoes = null;
    globalThis.fetch = async (_url, o) => {
      opcoes = o;
      return respostaJson({ ok: true, mapas: [] });
    };
    assert.deepEqual(await getJson("/api/mapa/lista"), { ok: true, mapas: [] });
    assert.equal(opcoes.cache, "no-store");
  });

  it("still rejects when the AGV does not answer at all", async () => {
    globalThis.fetch = async () => {
      throw new TypeError("Failed to fetch");
    };
    await assert.rejects(getJson("/api/status"), TypeError);
  });
});
