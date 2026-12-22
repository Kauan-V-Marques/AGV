"""SQLite database of the operation recorder (logs/registro.db).

Three tables: ``amostras`` (telemetry samples at a few Hz), ``eventos`` (mode changes, near misses,
stops...) and ``sessoes`` (experiment runs with an anonymous participant code and a condition).
Samples and events reference the session that was running when they were recorded (or NULL).
"""

import json
import sqlite3
import threading
import time
from typing import Any, Iterator, Optional

from pc_agv import sqlite_util


ESQUEMA = """
CREATE TABLE IF NOT EXISTS sessoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    participante TEXT NOT NULL,
    condicao TEXT NOT NULL,
    observacao TEXT NOT NULL DEFAULT '',
    inicio REAL NOT NULL,
    fim REAL
);
-- No maximo uma sessao aberta por vez
CREATE UNIQUE INDEX IF NOT EXISTS sessoes_uma_aberta ON sessoes ((fim IS NULL)) WHERE fim IS NULL;

CREATE TABLE IF NOT EXISTS amostras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    t REAL NOT NULL,
    sessao_id INTEGER REFERENCES sessoes (id) ON DELETE CASCADE,
    modo TEXT NOT NULL,
    velocidade INTEGER NOT NULL,
    direcao INTEGER NOT NULL,
    fonte TEXT,
    folga_frente_m REAL,
    folga_lidar_m REAL,
    folga_min_m REAL,
    fps_rgb REAL,
    kinect_ok INTEGER NOT NULL,
    lidar_ok INTEGER NOT NULL,
    arduino_ok INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS amostras_t ON amostras (t);
CREATE INDEX IF NOT EXISTS amostras_sessao ON amostras (sessao_id, t);

CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    t REAL NOT NULL,
    sessao_id INTEGER REFERENCES sessoes (id) ON DELETE CASCADE,
    tipo TEXT NOT NULL,
    detalhe TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS eventos_t ON eventos (t);
CREATE INDEX IF NOT EXISTS eventos_sessao ON eventos (sessao_id, t);
"""

COLUNAS_AMOSTRA = (
    "t",
    "sessao_id",
    "modo",
    "velocidade",
    "direcao",
    "fonte",
    "folga_frente_m",
    "folga_lidar_m",
    "folga_min_m",
    "fps_rgb",
    "kinect_ok",
    "lidar_ok",
    "arduino_ok",
)


class SessaoAberta(Exception):
    """There is already a running session."""


def _evento(linha) -> dict:
    evento = dict(linha)
    try:
        evento["detalhe"] = json.loads(evento["detalhe"])
    except ValueError:
        evento["detalhe"] = {}
    return evento


class BancoRegistro:
    def __init__(self, caminho: str):
        self.caminho = caminho
        self._lock = threading.Lock()
        self._con = sqlite_util.conectar(caminho)
        with self._lock, self._con:
            self._con.executescript(ESQUEMA)

    def fechar(self) -> None:
        with self._lock:
            self._con.close()

    # --- gravacao ------------------------------------------------------------------------

    def gravar(self, amostras: list[dict], eventos: list[dict]) -> None:
        """Insert a batch of samples and events in one transaction (one fsync per batch)."""
        if not amostras and not eventos:
            return
        marcadores = ", ".join("?" for _ in COLUNAS_AMOSTRA)
        with self._lock, self._con:
            self._con.executemany(
                f"INSERT INTO amostras ({', '.join(COLUNAS_AMOSTRA)}) VALUES ({marcadores})",
                [tuple(a.get(c) for c in COLUNAS_AMOSTRA) for a in amostras],
            )
            self._con.executemany(
                "INSERT INTO eventos (t, sessao_id, tipo, detalhe) VALUES (?, ?, ?, ?)",
                [(e["t"], e.get("sessao_id"), e["tipo"], json.dumps(e.get("detalhe") or {})) for e in eventos],
            )

    def apagar_antigos(self, antes_de: float) -> dict:
        """Retention: delete samples/events older than ``antes_de`` that belong to no session.

        Session data is kept: it is the experiment's raw material.
        """
        with self._lock, self._con:
            amostras = self._con.execute(
                "DELETE FROM amostras WHERE t < ? AND sessao_id IS NULL", (antes_de,)
            ).rowcount
            eventos = self._con.execute(
                "DELETE FROM eventos WHERE t < ? AND sessao_id IS NULL", (antes_de,)
            ).rowcount
        return {"amostras": amostras, "eventos": eventos}

    # --- sessoes -------------------------------------------------------------------------

    def abrir_sessao(self, participante: str, condicao: str, observacao: str = "") -> dict:
        try:
            with self._lock, self._con:
                cursor = self._con.execute(
                    "INSERT INTO sessoes (participante, condicao, observacao, inicio) VALUES (?, ?, ?, ?)",
                    (participante, condicao, observacao, time.time()),
                )
        except sqlite3.IntegrityError:
            raise SessaoAberta() from None
        return self.sessao(int(cursor.lastrowid))

    def fechar_sessao(self, sessao_id: int) -> Optional[dict]:
        with self._lock, self._con:
            cursor = self._con.execute(
                "UPDATE sessoes SET fim = ? WHERE id = ? AND fim IS NULL", (time.time(), int(sessao_id))
            )
        if not cursor.rowcount:
            return None
        return self.sessao(sessao_id)

    def sessao_aberta(self) -> Optional[dict]:
        with self._lock:
            linha = self._con.execute("SELECT * FROM sessoes WHERE fim IS NULL").fetchone()
        return dict(linha) if linha else None

    def sessao(self, sessao_id: int) -> Optional[dict]:
        with self._lock:
            linha = self._con.execute("SELECT * FROM sessoes WHERE id = ?", (int(sessao_id),)).fetchone()
        return dict(linha) if linha else None

    def sessoes(self, condicao: Optional[str] = None) -> list[dict]:
        consulta = "SELECT * FROM sessoes"
        parametros: tuple = ()
        if condicao:
            consulta += " WHERE condicao = ?"
            parametros = (condicao,)
        with self._lock:
            linhas = self._con.execute(consulta + " ORDER BY inicio DESC", parametros).fetchall()
        return [dict(linha) for linha in linhas]

    def apagar_sessao(self, sessao_id: int) -> bool:
        with self._lock, self._con:
            return self._con.execute("DELETE FROM sessoes WHERE id = ?", (int(sessao_id),)).rowcount > 0

    # --- leitura -------------------------------------------------------------------------

    def amostras_da_sessao(self, sessao_id: int) -> list[dict]:
        with self._lock:
            linhas = self._con.execute(
                "SELECT * FROM amostras WHERE sessao_id = ? ORDER BY t, id", (int(sessao_id),)
            ).fetchall()
        return [dict(linha) for linha in linhas]

    def iterar_amostras(self, sessao_id: int, lote: int = 500) -> Iterator[list[dict]]:
        """Samples of a session in batches (for streaming exports without loading everything)."""
        ultimo = 0
        while True:
            with self._lock:
                linhas = self._con.execute(
                    "SELECT * FROM amostras WHERE sessao_id = ? AND id > ? ORDER BY id LIMIT ?",
                    (int(sessao_id), ultimo, lote),
                ).fetchall()
            if not linhas:
                return
            ultimo = linhas[-1]["id"]
            yield [dict(linha) for linha in linhas]

    def eventos(
        self, sessao_id: Optional[int] = None, limite: int = 100, tipo: Optional[str] = None
    ) -> list[dict]:
        filtros, parametros = [], []
        if sessao_id is not None:
            filtros.append("sessao_id = ?")
            parametros.append(int(sessao_id))
        if tipo:
            filtros.append("tipo = ?")
            parametros.append(tipo)
        where = f"WHERE {' AND '.join(filtros)}" if filtros else ""
        with self._lock:
            linhas = self._con.execute(
                f"SELECT * FROM eventos {where} ORDER BY t DESC, id DESC LIMIT ?", (*parametros, int(limite))
            ).fetchall()
        return [_evento(linha) for linha in linhas]

    def eventos_da_sessao(self, sessao_id: int) -> list[dict]:
        with self._lock:
            linhas = self._con.execute(
                "SELECT * FROM eventos WHERE sessao_id = ? ORDER BY t, id", (int(sessao_id),)
            ).fetchall()
        return [_evento(linha) for linha in linhas]

    def contagem(self) -> dict[str, Any]:
        with self._lock:
            linha = self._con.execute(
                "SELECT (SELECT count(*) FROM amostras) AS amostras, (SELECT count(*) FROM eventos) AS eventos, "
                "(SELECT count(*) FROM sessoes) AS sessoes"
            ).fetchone()
        return dict(linha)
