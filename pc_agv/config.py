"""Configuracao do agv: logging e variaveis de ambiente AGV_*.

Every setting is read once, at import time, through the ``env_*`` helpers below.
They give each variable a typed default and fail fast with a :class:`ConfigError`
that names the variable and the accepted values, instead of a bare ``ValueError``
from ``int()`` deep inside a hardware thread.
"""

import logging
import math
import os
import sys
from typing import Optional


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
)
log = logging.getLogger("agv")
logging.getLogger("werkzeug").setLevel(logging.WARNING)


class ConfigError(ValueError):
    """An AGV_* environment variable has a value the server cannot use."""


_TRUE_VALUES = frozenset({"1", "true", "yes", "on", "sim"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off", "nao", "não"})


def _raw(name: str) -> Optional[str]:
    """Value of the variable without surrounding spaces; None when unset or blank."""
    value = os.environ.get(name)
    if value is None or not value.strip():
        return None
    return value.strip()


def env_str(name: str, default: str) -> str:
    """Text setting; blank counts as unset."""
    value = _raw(name)
    return default if value is None else value


def env_bool(name: str, default: bool) -> bool:
    """On/off setting. Accepts 1/0, true/false, yes/no, on/off (any case).

    Anything else is rejected: before, ``AGV_LIDAR_ENABLED=true`` silently meant
    *off* (only ``"1"`` was on) and ``AGV_ZED_STRICT_DEVICE=false`` meant *on*.
    """
    value = _raw(name)
    if value is None:
        return default
    lowered = value.lower()
    if lowered in _TRUE_VALUES:
        return True
    if lowered in _FALSE_VALUES:
        return False
    raise ConfigError(f"{name} must be a boolean (1/0, true/false, yes/no, on/off), got {value!r}")


def _check_range(name: str, value, minimum, maximum):
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} must be <= {maximum}, got {value}")
    return value


def env_int(name: str, default: int, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    """Integer setting, optionally bounded (inclusive)."""
    value = _raw(name)
    if value is None:
        return default
    try:
        number = int(value)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {value!r}") from None
    return _check_range(name, number, minimum, maximum)


def env_float(name: str, default: float, minimum: Optional[float] = None, maximum: Optional[float] = None) -> float:
    """Finite decimal setting, optionally bounded (inclusive). NaN and infinity are rejected."""
    value = _raw(name)
    if value is None:
        return default
    try:
        number = float(value)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {value!r}") from None
    if not math.isfinite(number):
        raise ConfigError(f"{name} must be a finite number, got {value!r}")
    return _check_range(name, number, minimum, maximum)


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_HOST = env_str("AGV_HOST", "0.0.0.0")
DEFAULT_PORT = env_int("AGV_PORT", 5000, 1, 65535)
CONTROL_LOOP_SECONDS = env_float("AGV_CONTROL_LOOP_SECONDS", 0.12, 0.01)
AUTO_LOOP_SECONDS = env_float("AGV_AUTO_LOOP_SECONDS", 0.18, 0.01)
# Watchdog: para o agv se nenhum comando manual chegar neste intervalo (0 = desativado)
WATCHDOG_TIMEOUT_S = env_float("AGV_WATCHDOG_TIMEOUT_S", 2.0, 0.0)
# FPS dos streams MJPEG — reduzido para funcionar bem com sinal fraco.
VIDEO_FPS = env_int("AGV_VIDEO_FPS", 6, 1, 60)
DEPTH_FPS = env_int("AGV_DEPTH_FPS", 4, 1, 60)
ZED_FPS = env_int("AGV_ZED_FPS", 60, 1, 120)
# FPS do stream da camera traseira para o navegador (o de cima e o da captura).
ZED_STREAM_FPS = env_int("AGV_ZED_STREAM_FPS", 10, 1, 60)
ZED_WIDTH = env_int("AGV_ZED_WIDTH", 640, 1)
ZED_HEIGHT = env_int("AGV_ZED_HEIGHT", 360, 1)
ZED_STREAM_MAX_WIDTH = env_int("AGV_ZED_STREAM_MAX_WIDTH", 960, 160)
ZED_JPEG_QUALITY = env_int("AGV_ZED_JPEG_QUALITY", 60, 1, 100)
ZED_DEVICE = env_str("AGV_ZED_DEVICE", "/dev/video0")
ZED_NAME_HINT = env_str("AGV_ZED_NAME_HINT", "zed").lower()
ZED_STRICT_DEVICE = env_bool("AGV_ZED_STRICT_DEVICE", True)
# Sem ZED conectada, usa qualquer outra webcam (ex.: a integrada do notebook) no lugar dela.
ZED_WEBCAM_GENERICA = env_bool("AGV_ZED_WEBCAM_GENERICA", True)
KINECT_RELEASE_UVCVIDEO = env_bool("AGV_KINECT_RELEASE_UVCVIDEO", False)
MIN_FORWARD_PWM = env_int("AGV_MIN_FORWARD_PWM", 170, 0, 255)
MIN_TURN_PWM = env_int("AGV_MIN_TURN_PWM", 140, 0, 255)
KINECT_STABILIZATION_ENABLED = env_bool("AGV_KINECT_STABILIZATION", True)
KINECT_TILT_MIN = env_float("AGV_KINECT_TILT_MIN", -18.0)
KINECT_TILT_MAX = env_float("AGV_KINECT_TILT_MAX", 18.0)
KINECT_TILT_INTERVAL = env_float("AGV_KINECT_TILT_INTERVAL", 0.5, 0.0)
KINECT_TILT_DEADBAND = env_float("AGV_KINECT_TILT_DEADBAND", 0.6)
KINECT_TILT_NEUTRAL = env_float("AGV_KINECT_TILT_NEUTRAL", 0.0)
KINECT_TILT_GAIN = env_float("AGV_KINECT_TILT_GAIN", 1.20)
KINECT_TILT_SMOOTHING = env_float("AGV_KINECT_TILT_SMOOTHING", 0.45)
KINECT_TILT_MANUAL_HOLD = env_float("AGV_KINECT_TILT_MANUAL_HOLD", 2.5)
KINECT_TILT_PITCH_DEADBAND = env_float("AGV_KINECT_TILT_PITCH_DEADBAND", 0.8)
KINECT_TILT_MAX_STEP = env_float("AGV_KINECT_TILT_MAX_STEP", 2.5)
FACE_SCAN_INTERVAL = env_float("AGV_FACE_SCAN_INTERVAL", 0.7, 0.0)
FACE_MATCH_THRESHOLD = env_float("AGV_FACE_MATCH_THRESHOLD", 0.665)
FACE_IMPOSTOR_MARGIN = env_float("AGV_FACE_IMPOSTOR_MARGIN", 0.05)
FACE_SELECTED_MAX_DISTANCE = env_float("AGV_FACE_SELECTED_MAX_DISTANCE", 0.52)
FACE_DETECT_MODEL = env_str("AGV_FACE_DETECT_MODEL", "hog").lower()
FACE_SCAN_MAX_WIDTH = env_int("AGV_FACE_SCAN_MAX_WIDTH", 640, 160)


def _pasta_de_dados() -> str:
    # O executavel do PyInstaller (onefile) roda numa pasta temporaria que e apagada ao
    # fechar: nele os dados ficam em logs/ ao lado do executavel.
    definida = env_str("AGV_DADOS_DIR", "")
    if definida:
        return os.path.abspath(definida)
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "logs")
    return os.path.join(PROJECT_ROOT, "logs")


# Dados gerados em execucao (rostos e aprendizado). Fora do Git.
DADOS_DIR = _pasta_de_dados()
FACE_DB_DIR = DADOS_DIR
FACE_UPLOADS_DIR = os.path.join(FACE_DB_DIR, "faces")
ENCODINGS_FILE = os.path.join(FACE_DB_DIR, "encodings.pkl")
# Auto-aprendizado (pc_agv/aprendizado): banco, ritmo da gravacao e treino automatico.
IA_DB_FILE = os.path.join(DADOS_DIR, "aprendizado.db")
IA_AMOSTRAS_HZ = env_float("AGV_IA_AMOSTRAS_HZ", 5.0, 0.1)
IA_MAX_AMOSTRAS = env_int("AGV_IA_MAX_AMOSTRAS", 150000, 1)
IA_MIN_AMOSTRAS = env_int("AGV_IA_MIN_AMOSTRAS", 150, 1)
# Treina sozinho a cada N amostras novas, com o AGV parado (0 = so pelo botao).
IA_TREINO_AUTOMATICO = env_int("AGV_IA_TREINO_AUTOMATICO", 400, 0)
# No modo IA, um comando do operador vale como correcao por este tempo.
IA_CORRECAO_JANELA_S = env_float("AGV_IA_CORRECAO_JANELA_S", 1.0, 0.0)
# Auto-mapeamento (pc_agv/mapeamento). Parametros intrinsecos da camera de profundidade
# do Kinect v1 em 640x480 (calibracao de referencia de N. Burrus); ajuste se calibrar o seu.
KINECT_DEPTH_FX = env_float("AGV_KINECT_DEPTH_FX", 594.21, 1.0)
KINECT_DEPTH_CX = env_float("AGV_KINECT_DEPTH_CX", 339.31)
# Distancia (m) do eixo das rodas ate o Kinect, para a frente. A odometria usa para saber
# que, girando no lugar, quem fica parado e o eixo e nao o Kinect.
KINECT_AVANCO_M = env_float("AGV_KINECT_AVANCO_M", 0.0)
MAPA_DB_FILE = os.path.join(DADOS_DIR, "mapas.db")
MAPA_HZ = env_float("AGV_MAPA_HZ", 4.0, 0.1)
MAPA_RESOLUCAO_M = env_float("AGV_MAPA_RESOLUCAO_M", 0.05, 0.005)
MAPA_TAMANHO_M = env_float("AGV_MAPA_TAMANHO_M", 30.0, 1.0)
# RPLIDAR (pc_agv/hardware/rplidar.py): laser 360 graus somado ao Kinect.
LIDAR_ENABLED = env_bool("AGV_LIDAR_ENABLED", True)
# Vazio = /dev/rplidar (regra udev do projeto) ou a primeira porta CP210x encontrada.
LIDAR_PORT = env_str("AGV_LIDAR_PORT", "")
LIDAR_BAUD = env_int("AGV_LIDAR_BAUD", 115200, 1)
# PWM do motor nos modelos A2/A3 (0 a 1023); o A1 liga o motor pelo DTR.
LIDAR_MOTOR_PWM = env_int("AGV_LIDAR_MOTOR_PWM", 660, 0, 1023)
# Montagem: em que angulo do LIDAR (graus, sentido horario, como ele mede) fica a frente
# do AGV, e onde ele esta em relacao ao eixo das rodas (m, x para a frente, y para a esquerda).
LIDAR_FRENTE_GRAUS = env_float("AGV_LIDAR_FRENTE_GRAUS", 0.0)
LIDAR_X_M = env_float("AGV_LIDAR_X_M", 0.0)
LIDAR_Y_M = env_float("AGV_LIDAR_Y_M", 0.0)
# Leituras mais perto que isso sao o proprio AGV (chassi, cabos, Kinect) ou ruido.
LIDAR_MIN_M = env_float("AGV_LIDAR_MIN_M", 0.15, 0.0)
LIDAR_MAX_M = env_float("AGV_LIDAR_MAX_M", 8.0, 0.1)
# Faixas de angulo do AGV (graus, 0 = frente, positivo para a esquerda) a ignorar,
# ex.: "170:190,85:95" para colunas do chassi que ficam na frente do laser.
LIDAR_MASCARA = env_str("AGV_LIDAR_MASCARA", "")
# Retangulo do AGV em torno do eixo das rodas: as folgas do LIDAR sao medidas da borda.
AGV_FRENTE_M = env_float("AGV_FRENTE_M", 0.30, 0.0)
AGV_TRASEIRA_M = env_float("AGV_TRASEIRA_M", 0.30, 0.0)
AGV_LARGURA_M = env_float("AGV_LARGURA_M", 0.50, 0.0)
# Varredura mais velha que isso nao vale para seguranca nem para o mapa.
LIDAR_VELHO_S = env_float("AGV_LIDAR_VELHO_S", 0.6, 0.05)
# Gravador de operacao (pc_agv/registro): amostras de telemetria, eventos e sessoes de experimento.
REGISTRO_ENABLED = env_bool("AGV_REGISTRO_ENABLED", True)
REGISTRO_DB_FILE = os.path.join(DADOS_DIR, "registro.db")
REGISTRO_HZ = env_float("AGV_REGISTRO_HZ", 5.0, 0.2, 50.0)
# Folga (m) abaixo da qual conta uma quase-colisao; mesmo limite do nivel "perigo" do painel.
REGISTRO_QUASE_COLISAO_M = env_float("AGV_REGISTRO_QUASE_COLISAO_M", 0.35, 0.05, 5.0)
# Amostras fora de sessao mais velhas que isso sao apagadas (0 = nunca); sessoes nunca sao apagadas.
REGISTRO_RETENCAO_DIAS = env_float("AGV_REGISTRO_RETENCAO_DIAS", 7.0, 0.0)
# Tamanho maximo de upload (foto de rosto); acima disso a API responde 413.
MAX_UPLOAD_MB = env_float("AGV_MAX_UPLOAD_MB", 10.0, 0.1)


# Pares que so fazem sentido em ordem: falha logo na partida em vez de no meio da operacao.
if KINECT_TILT_MIN > KINECT_TILT_MAX:
    raise ConfigError(f"AGV_KINECT_TILT_MIN ({KINECT_TILT_MIN}) must be <= AGV_KINECT_TILT_MAX ({KINECT_TILT_MAX})")
if LIDAR_MIN_M >= LIDAR_MAX_M:
    raise ConfigError(f"AGV_LIDAR_MIN_M ({LIDAR_MIN_M}) must be < AGV_LIDAR_MAX_M ({LIDAR_MAX_M})")
