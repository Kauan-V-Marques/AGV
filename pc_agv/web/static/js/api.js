// Chamadas a API do AGV.
//
// Both helpers always resolve to an object with an `ok` field when the server
// answers, even when it answers with an error page instead of JSON (a 500 from
// Flask, a 502 from a proxy, a 413 from nginx). Only a network failure or an
// abort rejects, so callers can keep telling "AGV did not answer" apart from
// "AGV refused the request".

// Le a resposta como JSON; sem JSON valido, devolve { ok: false, error: "http_<status>" }.
export async function lerResposta(response) {
  let corpo = null;
  try {
    corpo = await response.json();
  } catch (erro) {
    corpo = null;
  }
  if (corpo && typeof corpo === "object" && !Array.isArray(corpo)) {
    if (!response.ok && corpo.ok === undefined) return { ...corpo, ok: false, status: response.status };
    return corpo;
  }
  return { ok: false, error: `http_${response.status}`, status: response.status };
}

export async function postJson(url, payload, signal) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {}),
    signal: signal || null,
  });
  return lerResposta(response);
}

export async function getJson(url, signal) {
  const response = await fetch(url, { cache: "no-store", signal: signal || null });
  return lerResposta(response);
}
