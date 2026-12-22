"""Session metrics for the AR teleoperation experiment (pure functions).

The research question is whether the AR overlays reduce collisions, time and workload. Each
session (one participant, one condition, e.g. ``com_ra`` / ``sem_ra``) is summarised with
objective measures taken from the recorded samples and events:

- ``duracao_s`` and the time spent in each mode (``tempo_por_modo_s``)
- ``quase_colisoes``: near-miss episodes (clearance below the threshold), ``folga_minima_m``
  and ``tempo_em_quase_colisao_s``
- ``paradas_emergencia``, ``correcoes_ia`` (operator took over the IA) and ``trocas_de_modo``
- ``reversoes_direcao_por_min``: steering reversals per minute, a classic objective proxy of
  control workload in teleoperation (each time the steering command crosses zero with a
  meaningful amplitude)
- ``velocidade_media_pct`` (mean |speed| while moving) and ``tempo_parado_pct``

``comparar_condicoes`` aggregates the sessions per condition (n, mean, standard deviation,
min, max), the table the experiment report needs.
"""

import math
import statistics
from collections import defaultdict
from typing import Iterable, Optional

# |steering| below this is "straight": tiny oscillations around zero are not reversals
AMPLITUDE_REVERSAO = 15

METRICAS_COMPARADAS = (
    "duracao_s",
    "quase_colisoes",
    "folga_minima_m",
    "tempo_em_quase_colisao_s",
    "paradas_emergencia",
    "correcoes_ia",
    "reversoes_direcao_por_min",
    "velocidade_media_pct",
    "tempo_parado_pct",
)


def contar_reversoes(direcoes: Iterable[float], amplitude: float = AMPLITUDE_REVERSAO) -> int:
    """Count sign changes of the steering command, ignoring values inside +-``amplitude``."""
    reversoes = 0
    lado = 0
    for valor in direcoes:
        if valor is None or abs(valor) < amplitude:
            continue
        atual = 1 if valor > 0 else -1
        if lado and atual != lado:
            reversoes += 1
        lado = atual
    return reversoes


def _duracoes(amostras: list[dict], inicio: float, fim: float) -> list[tuple[dict, float]]:
    """Each sample with the time it represents (until the next sample, or the session end)."""
    pares = []
    for indice, amostra in enumerate(amostras):
        proximo = amostras[indice + 1]["t"] if indice + 1 < len(amostras) else fim
        pares.append((amostra, max(0.0, min(proximo, fim) - max(amostra["t"], inicio))))
    return pares


def metricas_sessao(amostras: list[dict], eventos: list[dict], inicio: float, fim: Optional[float]) -> dict:
    """Summarise one session; ``fim=None`` (session still running) uses the last sample time."""
    if fim is None:
        fim = amostras[-1]["t"] if amostras else inicio
    duracao = max(0.0, fim - inicio)
    pares = _duracoes(amostras, inicio, fim)

    tempo_por_modo: dict[str, float] = defaultdict(float)
    parado = 0.0
    velocidades = []
    for amostra, dt in pares:
        tempo_por_modo[amostra["modo"]] += dt
        if amostra["velocidade"] == 0:
            parado += dt
        else:
            velocidades.append(abs(amostra["velocidade"]))

    folgas = [a["folga_min_m"] for a in amostras if a.get("folga_min_m") is not None]
    contagem: dict[str, int] = defaultdict(int)
    tempo_quase = 0.0
    for evento in eventos:
        contagem[evento["tipo"]] += 1
        if evento["tipo"] == "quase_colisao_fim":
            tempo_quase += float(evento["detalhe"].get("duracao_s", 0.0))

    minutos = duracao / 60
    reversoes = contar_reversoes(a["direcao"] for a in amostras)
    return {
        "duracao_s": round(duracao, 1),
        "amostras": len(amostras),
        "tempo_por_modo_s": {modo: round(t, 1) for modo, t in sorted(tempo_por_modo.items())},
        "quase_colisoes": contagem["quase_colisao"],
        "tempo_em_quase_colisao_s": round(tempo_quase, 2),
        "folga_minima_m": round(min(folgas), 3) if folgas else None,
        "folga_media_m": round(statistics.fmean(folgas), 3) if folgas else None,
        "paradas_emergencia": contagem["parada"],
        "correcoes_ia": contagem["correcao"],
        "trocas_de_modo": contagem["modo"],
        "falhas_kinect": contagem["kinect_perdido"],
        "falhas_arduino": contagem["arduino_erro"],
        "reversoes_direcao": reversoes,
        "reversoes_direcao_por_min": round(reversoes / minutos, 2) if minutos > 0 else None,
        "velocidade_media_pct": round(statistics.fmean(velocidades), 1) if velocidades else 0.0,
        "tempo_parado_pct": round(100 * parado / duracao, 1) if duracao > 0 else None,
    }


def _estatisticas(valores: list[float]) -> dict:
    return {
        "n": len(valores),
        "media": round(statistics.fmean(valores), 3),
        "desvio": round(statistics.stdev(valores), 3) if len(valores) > 1 else None,
        "min": round(min(valores), 3),
        "max": round(max(valores), 3),
    }


def comparar_condicoes(sessoes: list[dict]) -> dict:
    """Per-condition descriptive statistics of the finished sessions.

    ``sessoes`` items carry ``condicao`` and ``metricas``. Metrics that are ``None`` in a session
    (e.g. no clearance reading at all) are left out of that metric's sample instead of counted as 0.
    """
    por_condicao: dict[str, list[dict]] = defaultdict(list)
    for sessao in sessoes:
        por_condicao[sessao["condicao"]].append(sessao["metricas"])

    resultado = {}
    for condicao, lista in sorted(por_condicao.items()):
        metricas = {}
        for nome in METRICAS_COMPARADAS:
            valores = [m[nome] for m in lista if m.get(nome) is not None and math.isfinite(m[nome])]
            metricas[nome] = _estatisticas(valores) if valores else None
        resultado[condicao] = {"sessoes": len(lista), "metricas": metricas}
    return resultado
