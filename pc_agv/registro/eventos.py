"""Turns a stream of telemetry samples into discrete operation events.

Pure logic (no threads, no database), so every rule is unit-tested in isolation:

- ``modo``: the driving mode changed (manual / auto / ia)
- ``quase_colisao`` / ``quase_colisao_fim``: the smallest clearance went below the near-miss
  threshold, and later came back above it plus a hysteresis margin (one noisy reading around the
  threshold does not produce a burst of events)
- ``correcao``: in IA mode the operator took over the wheel (``active_source == "correcao"``)
- ``kinect_perdido`` / ``kinect_recuperado`` and ``arduino_erro`` / ``arduino_ok``: health changes

The emergency stop is reported by the route itself (it lasts a single control tick and could fall
between two samples).
"""

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Evento:
    t: float
    tipo: str
    detalhe: dict = field(default_factory=dict)


@dataclass
class DetectorEventos:
    limiar_m: float = 0.35
    histerese_m: float = 0.10
    _anterior: Optional[dict] = None
    _episodio_inicio: Optional[float] = None
    _episodio_minimo: float = float("inf")

    def __post_init__(self) -> None:
        if self.limiar_m <= 0:
            raise ValueError("limiar_m precisa ser positivo")
        if self.histerese_m < 0:
            raise ValueError("histerese_m nao pode ser negativa")

    @property
    def em_quase_colisao(self) -> bool:
        return self._episodio_inicio is not None

    def processar(self, amostra: dict[str, Any]) -> list[Evento]:
        """Feed one sample (see ``servico.capturar_amostra``) and return the events it triggers."""
        eventos: list[Evento] = []
        t = float(amostra["t"])
        anterior = self._anterior

        if anterior is not None:
            if amostra["modo"] != anterior["modo"]:
                eventos.append(Evento(t, "modo", {"de": anterior["modo"], "para": amostra["modo"]}))
            if amostra.get("fonte") == "correcao" and anterior.get("fonte") != "correcao":
                eventos.append(Evento(t, "correcao", {}))
            eventos += self._transicao(t, anterior, amostra, "kinect_ok", "kinect_perdido", "kinect_recuperado")
            eventos += self._transicao(t, anterior, amostra, "arduino_ok", "arduino_erro", "arduino_ok")

        eventos += self._quase_colisao(t, amostra.get("folga_min_m"))
        self._anterior = dict(amostra)
        return eventos

    @staticmethod
    def _transicao(t: float, anterior: dict, atual: dict, chave: str, caiu: str, voltou: str) -> list[Evento]:
        antes, agora = bool(anterior.get(chave)), bool(atual.get(chave))
        if antes and not agora:
            return [Evento(t, caiu, {})]
        if agora and not antes:
            return [Evento(t, voltou, {})]
        return []

    def _quase_colisao(self, t: float, folga: Optional[float]) -> list[Evento]:
        if folga is None:  # no clearance reading: decide nothing
            return []
        if self._episodio_inicio is None:
            if folga < self.limiar_m:
                self._episodio_inicio = t
                self._episodio_minimo = folga
                return [Evento(t, "quase_colisao", {"folga_m": round(folga, 3)})]
            return []
        self._episodio_minimo = min(self._episodio_minimo, folga)
        if folga >= self.limiar_m + self.histerese_m:
            detalhe = {
                "duracao_s": round(t - self._episodio_inicio, 2),
                "folga_minima_m": round(self._episodio_minimo, 3),
            }
            self._episodio_inicio = None
            self._episodio_minimo = float("inf")
            return [Evento(t, "quase_colisao_fim", detalhe)]
        return []
