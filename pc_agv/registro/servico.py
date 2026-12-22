"""Operation recorder: samples the shared state a few times per second, detects events and keeps
experiment sessions (anonymous participant code + condition) with their metrics.

Writes are batched (one transaction per second) so the recorder never competes with the control
loop for the disk. Without a database (corrupted file, read-only disk) the AGV keeps working and
the recorder reports the error, exactly like the learning and mapping services.
"""

import csv
import io
import math
import os
import re
import threading
from typing import Any, Iterator, Optional

from pc_agv import estado, util
from pc_agv.config import (
    REGISTRO_DB_FILE,
    REGISTRO_ENABLED,
    REGISTRO_HZ,
    REGISTRO_QUASE_COLISAO_M,
    REGISTRO_RETENCAO_DIAS,
    log,
)
from pc_agv.registro.banco import COLUNAS_AMOSTRA, BancoRegistro, SessaoAberta
from pc_agv.registro.eventos import DetectorEventos
from pc_agv.registro.metricas import comparar_condicoes, metricas_sessao

# Anonymous codes only (P01, piloto-2...): no names or personal data in the research database (LGPD)
PADRAO_PARTICIPANTE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
PADRAO_CONDICAO = re.compile(r"^[a-z0-9_]{1,30}$")
GRAVAR_A_CADA_S = 1.0
RETENCAO_A_CADA_S = 3600.0

_lock = threading.Lock()
_banco: Optional[BancoRegistro] = None
_erro_banco: Optional[str] = None
_detector = DetectorEventos(limiar_m=REGISTRO_QUASE_COLISAO_M)
_pendentes: dict[str, list] = {"amostras": [], "eventos": []}
_sessao: Optional[dict] = None
_contagem = {"amostras": 0, "eventos": 0}
_ultima_amostra: Optional[dict] = None


def iniciar(caminho: Optional[str] = None) -> bool:
    """Open the recorder database. Without it the AGV runs normally, it just records nothing."""
    global _banco, _erro_banco, _sessao
    caminho = caminho or REGISTRO_DB_FILE
    with _lock:
        if _banco is not None:
            return True
    try:
        os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
        banco = BancoRegistro(caminho)
        aberta = banco.sessao_aberta()
    except Exception as exc:
        log.error("Banco do registro indisponivel (%s); nada sera gravado, arquivo preservado: %s", exc, caminho)
        with _lock:
            _erro_banco = str(exc)
        return False
    with _lock:
        _banco, _erro_banco, _sessao = banco, None, aberta
    return True


def encerrar() -> None:
    global _banco
    gravar_pendentes()
    with _lock:
        banco, _banco = _banco, None
    if banco is not None:
        banco.fechar()


def _numero(valor: Any) -> Optional[float]:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def capturar_amostra(agora: Optional[float] = None) -> dict:
    """One telemetry sample from the shared state (each dict read under its own lock)."""
    agora = util.now() if agora is None else agora
    with estado.control_lock:
        modo = estado.control_state["mode"]
        velocidade = int(estado.control_state["active_speed"])
        direcao = int(estado.control_state["active_steering"])
        fonte = estado.control_state["active_source"]
        arduino_ok = estado.control_state["arduino_error"] is None
    with estado.state_lock:
        folga_frente = _numero(estado.state["center_clearance_m"])
        fps_rgb = _numero(estado.state["fps_rgb"])
        kinect_ok = bool(estado.state["kinect_ok"])
    with estado.lidar_lock:
        lidar_ok = bool(estado.lidar_state["ok"])
        folgas_lidar = [_numero(v) for v in (estado.lidar_state["folgas"] or {}).values()]
    folgas_lidar = [f for f in folgas_lidar if f is not None]
    folga_lidar = min(folgas_lidar) if lidar_ok and folgas_lidar else None
    candidatas = [f for f in (folga_frente, folga_lidar) if f is not None]
    return {
        "t": agora,
        "modo": modo,
        "velocidade": velocidade,
        "direcao": direcao,
        "fonte": fonte,
        "folga_frente_m": folga_frente,
        "folga_lidar_m": folga_lidar,
        "folga_min_m": min(candidatas) if candidatas else None,
        "fps_rgb": fps_rgb,
        "kinect_ok": kinect_ok,
        "lidar_ok": lidar_ok,
        "arduino_ok": arduino_ok,
    }


def registrar_amostra(amostra: dict) -> list[dict]:
    """Queue a sample, run the event detector on it and return the events it produced."""
    global _ultima_amostra
    with _lock:
        sessao_id = _sessao["id"] if _sessao else None
        amostra = {**amostra, "sessao_id": sessao_id}
        eventos = [
            {"t": e.t, "tipo": e.tipo, "detalhe": e.detalhe, "sessao_id": sessao_id}
            for e in _detector.processar(amostra)
        ]
        _pendentes["amostras"].append(amostra)
        _pendentes["eventos"].extend(eventos)
        _ultima_amostra = amostra
    return eventos


def registrar_evento(tipo: str, detalhe: Optional[dict] = None, agora: Optional[float] = None) -> None:
    """Record an event reported by another module (e.g. the emergency stop route)."""
    with _lock:
        _pendentes["eventos"].append(
            {
                "t": util.now() if agora is None else agora,
                "tipo": tipo,
                "detalhe": detalhe or {},
                "sessao_id": _sessao["id"] if _sessao else None,
            }
        )


def gravar_pendentes() -> bool:
    """Flush the queued samples/events in one transaction. False when there is no database."""
    with _lock:
        banco = _banco
        amostras, eventos = _pendentes["amostras"], _pendentes["eventos"]
        if banco is None:
            # Without a database keep only a bounded backlog (the last minute at most)
            limite = int(REGISTRO_HZ * 60)
            del amostras[:-limite]
            del eventos[:-limite]
            return False
        _pendentes["amostras"], _pendentes["eventos"] = [], []
    try:
        banco.gravar(amostras, eventos)
    except Exception as exc:
        log.warning("Falha ao gravar o registro (%s); %d amostras descartadas", exc, len(amostras))
        return False
    with _lock:
        _contagem["amostras"] += len(amostras)
        _contagem["eventos"] += len(eventos)
    return True


def aplicar_retencao(agora: Optional[float] = None) -> Optional[dict]:
    if REGISTRO_RETENCAO_DIAS <= 0:
        return None
    with _lock:
        banco = _banco
    if banco is None:
        return None
    agora = util.now() if agora is None else agora
    return banco.apagar_antigos(agora - REGISTRO_RETENCAO_DIAS * 86400)


def registro_loop() -> None:
    """Thread body: sample at REGISTRO_HZ, flush every second, apply retention every hour."""
    if not REGISTRO_ENABLED:
        return
    intervalo = 1.0 / REGISTRO_HZ
    ultima_gravacao = ultima_retencao = util.now()
    while not estado.stop_event.is_set():
        agora = util.now()
        try:
            registrar_amostra(capturar_amostra(agora))
            if agora - ultima_gravacao >= GRAVAR_A_CADA_S:
                gravar_pendentes()
                ultima_gravacao = agora
            if agora - ultima_retencao >= RETENCAO_A_CADA_S:
                aplicar_retencao(agora)
                ultima_retencao = agora
        except Exception:
            log.exception("Erro no gravador de operacao")
        estado.stop_event.wait(intervalo)
    gravar_pendentes()


# --- sessoes ---------------------------------------------------------------------------------


def _banco_ou_erro() -> tuple[Optional[BancoRegistro], Optional[str]]:
    with _lock:
        if _banco is None:
            return None, "banco_indisponivel"
        return _banco, None


def iniciar_sessao(participante: Any, condicao: Any, observacao: Any = "") -> tuple[bool, Any]:
    global _sessao
    participante = str(participante or "").strip()
    condicao = str(condicao or "").strip().lower()
    observacao = str(observacao or "").strip()[:200]
    if not PADRAO_PARTICIPANTE.match(participante):
        return False, "participante_invalido"
    if not PADRAO_CONDICAO.match(condicao):
        return False, "condicao_invalida"
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    gravar_pendentes()  # samples taken before the session do not belong to it
    try:
        sessao = banco.abrir_sessao(participante, condicao, observacao)
    except SessaoAberta:
        return False, "sessao_em_andamento"
    with _lock:
        _sessao = sessao
    registrar_evento("sessao_inicio", {"participante": participante, "condicao": condicao})
    log.info("Sessao %s iniciada (participante %s, condicao %s)", sessao["id"], participante, condicao)
    return True, sessao


def encerrar_sessao(sessao_id: int) -> tuple[bool, Any]:
    global _sessao
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    with _lock:
        aberta = _sessao
    if aberta is None or aberta["id"] != sessao_id:
        return False, "sessao_nao_esta_aberta" if banco.sessao(sessao_id) else "sessao_inexistente"
    registrar_evento("sessao_fim")
    gravar_pendentes()
    sessao = banco.fechar_sessao(sessao_id)
    with _lock:
        _sessao = None
    return True, detalhar_sessao(sessao_id)[1] if sessao else None


def _com_metricas(banco: BancoRegistro, sessao: dict) -> dict:
    amostras = banco.amostras_da_sessao(sessao["id"])
    eventos = banco.eventos_da_sessao(sessao["id"])
    fim = sessao["fim"]
    if fim is None:
        fim = max(util.now(), sessao["inicio"])
    return {**sessao, "metricas": metricas_sessao(amostras, eventos, sessao["inicio"], fim)}


def listar_sessoes(condicao: Optional[str] = None) -> tuple[bool, Any]:
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    gravar_pendentes()
    return True, [_com_metricas(banco, s) for s in banco.sessoes(condicao)]


def detalhar_sessao(sessao_id: int) -> tuple[bool, Any]:
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    gravar_pendentes()
    sessao = banco.sessao(sessao_id)
    if sessao is None:
        return False, "sessao_inexistente"
    return True, {**_com_metricas(banco, sessao), "eventos": banco.eventos_da_sessao(sessao_id)}


def apagar_sessao(sessao_id: int) -> tuple[bool, Any]:
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    with _lock:
        if _sessao and _sessao["id"] == sessao_id:
            return False, "sessao_em_andamento"
    return (True, None) if banco.apagar_sessao(sessao_id) else (False, "sessao_inexistente")


def comparacao() -> tuple[bool, Any]:
    """Descriptive statistics per condition over the finished sessions."""
    ok, sessoes = listar_sessoes()
    if not ok:
        return ok, sessoes
    return True, comparar_condicoes([s for s in sessoes if s["fim"] is not None])


def eventos_recentes(limite: int = 100, tipo: Optional[str] = None) -> tuple[bool, Any]:
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    gravar_pendentes()
    return True, banco.eventos(limite=limite, tipo=tipo)


def exportar_csv(sessao_id: int) -> tuple[bool, Any]:
    """CSV generator of a session's samples (streamed in batches), or an error code."""
    banco, erro = _banco_ou_erro()
    if banco is None:
        return False, erro
    gravar_pendentes()
    if banco.sessao(sessao_id) is None:
        return False, "sessao_inexistente"

    colunas = ["t_relativo_s", *COLUNAS_AMOSTRA]

    def gerar() -> Iterator[str]:
        buffer = io.StringIO()
        escritor = csv.DictWriter(buffer, fieldnames=colunas, extrasaction="ignore", lineterminator="\n")
        escritor.writeheader()
        inicio = None
        for lote in banco.iterar_amostras(sessao_id):
            for amostra in lote:
                inicio = amostra["t"] if inicio is None else inicio
                escritor.writerow({**amostra, "t_relativo_s": round(amostra["t"] - inicio, 3)})
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
        if buffer.getvalue():
            yield buffer.getvalue()

    return True, gerar()


def status_snapshot() -> dict:
    with _lock:
        sessao = dict(_sessao) if _sessao else None
        return {
            "habilitado": REGISTRO_ENABLED,
            "banco_ok": _banco is not None,
            "erro_banco": _erro_banco,
            "hz": REGISTRO_HZ,
            "limiar_quase_colisao_m": _detector.limiar_m,
            "em_quase_colisao": _detector.em_quase_colisao,
            "amostras_gravadas": _contagem["amostras"],
            "eventos_gravados": _contagem["eventos"],
            "pendentes": len(_pendentes["amostras"]),
            "sessao": sessao,
            "ultima_folga_m": _ultima_amostra.get("folga_min_m") if _ultima_amostra else None,
        }
