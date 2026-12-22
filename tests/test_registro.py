"""Gravador de operacao: detector de eventos, metricas de sessao, banco, servico e rotas."""

import csv
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from apoio import EventoDeParada, estado_isolado, registro_isolado

from pc_agv import estado
from pc_agv.registro import servico as registro
from pc_agv.registro.banco import BancoRegistro, SessaoAberta
from pc_agv.registro.eventos import DetectorEventos
from pc_agv.registro.metricas import comparar_condicoes, contar_reversoes, metricas_sessao
from pc_agv.web import rotas


def amostra(t, modo="manual", velocidade=0, direcao=0, folga=1.0, fonte="web", kinect=True, arduino=True):
    return {
        "t": float(t),
        "modo": modo,
        "velocidade": velocidade,
        "direcao": direcao,
        "fonte": fonte,
        "folga_frente_m": folga,
        "folga_lidar_m": None,
        "folga_min_m": folga,
        "fps_rgb": 30.0,
        "kinect_ok": kinect,
        "lidar_ok": False,
        "arduino_ok": arduino,
    }


def tipos(eventos):
    return [e.tipo for e in eventos]


class TestDetectorEventos(unittest.TestCase):
    def test_primeira_amostra_so_define_a_referencia(self):
        self.assertEqual(DetectorEventos().processar(amostra(0, modo="auto")), [])

    def test_troca_de_modo(self):
        detector = DetectorEventos()
        detector.processar(amostra(0, modo="manual"))

        eventos = detector.processar(amostra(1, modo="ia"))

        self.assertEqual(tipos(eventos), ["modo"])
        self.assertEqual(eventos[0].detalhe, {"de": "manual", "para": "ia"})

    def test_quase_colisao_com_histerese(self):
        detector = DetectorEventos(limiar_m=0.35, histerese_m=0.10)
        folgas = [1.0, 0.30, 0.38, 0.20, 0.40, 0.44, 0.50, 0.30]
        todos = [detector.processar(amostra(t, folga=f)) for t, f in enumerate(folgas)]

        # 0.38 and 0.40 are inside the hysteresis band: the episode only ends at 0.50 (>= 0.45)
        self.assertEqual([tipos(e) for e in todos], [[], ["quase_colisao"], [], [], [], [], ["quase_colisao_fim"],
                                                     ["quase_colisao"]])
        self.assertEqual(todos[6][0].detalhe, {"duracao_s": 5.0, "folga_minima_m": 0.2})
        self.assertTrue(detector.em_quase_colisao)

    def test_sem_leitura_de_folga_nada_e_decidido(self):
        detector = DetectorEventos()
        self.assertEqual(detector.processar(amostra(0, folga=None)), [])
        self.assertFalse(detector.em_quase_colisao)

    def test_correcao_da_ia_e_saude_dos_componentes(self):
        detector = DetectorEventos()
        detector.processar(amostra(0, modo="ia", fonte="ia"))
        eventos = detector.processar(amostra(1, modo="ia", fonte="correcao", kinect=False, arduino=False))
        de_novo = detector.processar(amostra(2, modo="ia", fonte="correcao", kinect=True, arduino=True))

        self.assertEqual(tipos(eventos), ["correcao", "kinect_perdido", "arduino_erro"])
        self.assertEqual(tipos(de_novo), ["kinect_recuperado", "arduino_ok"])  # same correction: no new event

    def test_parametros_invalidos(self):
        with self.assertRaises(ValueError):
            DetectorEventos(limiar_m=0)
        with self.assertRaises(ValueError):
            DetectorEventos(histerese_m=-0.1)


class TestMetricas(unittest.TestCase):
    def test_reversoes_ignoram_oscilacao_perto_do_zero(self):
        self.assertEqual(contar_reversoes([0, 30, 10, -5, -40, 50, None, 60, -20]), 3)
        self.assertEqual(contar_reversoes([5, -5, 10, -10]), 0)
        self.assertEqual(contar_reversoes([]), 0)

    def test_metricas_de_uma_sessao(self):
        amostras = [
            amostra(0, "manual", 0, 0, 1.2),
            amostra(10, "manual", 60, 40, 0.8),
            amostra(20, "manual", 80, -40, 0.30),
            amostra(30, "auto", 40, 40, 0.6),
            amostra(45, "auto", 0, 0, 0.9),
        ]
        eventos = [
            {"tipo": "quase_colisao", "detalhe": {"folga_m": 0.3}},
            {"tipo": "quase_colisao_fim", "detalhe": {"duracao_s": 4.5, "folga_minima_m": 0.3}},
            {"tipo": "parada", "detalhe": {}},
            {"tipo": "modo", "detalhe": {"de": "manual", "para": "auto"}},
            {"tipo": "correcao", "detalhe": {}},
        ]

        m = metricas_sessao(amostras, eventos, inicio=0, fim=60)

        self.assertEqual(m["duracao_s"], 60)
        self.assertEqual(m["tempo_por_modo_s"], {"auto": 30.0, "manual": 30.0})
        self.assertEqual(m["tempo_parado_pct"], 41.7)  # 10 s + 15 s stopped out of 60 s
        self.assertEqual(m["velocidade_media_pct"], 60.0)
        self.assertEqual((m["quase_colisoes"], m["tempo_em_quase_colisao_s"]), (1, 4.5))
        self.assertEqual((m["folga_minima_m"], m["folga_media_m"]), (0.3, 0.76))
        self.assertEqual((m["paradas_emergencia"], m["trocas_de_modo"], m["correcoes_ia"]), (1, 1, 1))
        self.assertEqual((m["reversoes_direcao"], m["reversoes_direcao_por_min"]), (2, 2.0))

    def test_sessao_aberta_e_sem_amostras(self):
        aberta = metricas_sessao([amostra(5), amostra(8)], [], inicio=0, fim=None)
        vazia = metricas_sessao([], [], inicio=100, fim=100)

        self.assertEqual(aberta["duracao_s"], 8)
        self.assertEqual(vazia["duracao_s"], 0)
        self.assertIsNone(vazia["folga_minima_m"])
        self.assertIsNone(vazia["reversoes_direcao_por_min"])
        self.assertIsNone(vazia["tempo_parado_pct"])

    def test_comparacao_por_condicao(self):
        def sessao(condicao, quase, folga):
            return {"condicao": condicao, "metricas": {"quase_colisoes": quase, "folga_minima_m": folga}}

        resultado = comparar_condicoes(
            [sessao("com_ra", 1, 0.40), sessao("com_ra", 3, 0.30), sessao("sem_ra", 6, None)]
        )

        self.assertEqual(list(resultado), ["com_ra", "sem_ra"])
        com_ra = resultado["com_ra"]["metricas"]
        self.assertEqual(com_ra["quase_colisoes"], {"n": 2, "media": 2.0, "desvio": 1.414, "min": 1, "max": 3})
        self.assertEqual(com_ra["folga_minima_m"]["media"], 0.35)
        sem_ra = resultado["sem_ra"]["metricas"]
        self.assertEqual(sem_ra["quase_colisoes"]["desvio"], None)  # a single session has no spread
        self.assertIsNone(sem_ra["folga_minima_m"])  # None values are left out, not counted as 0
        self.assertIsNone(sem_ra["duracao_s"])


class TestBanco(unittest.TestCase):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.banco = BancoRegistro(os.path.join(self._pasta.name, "registro.db"))

    def tearDown(self):
        self.banco.fechar()
        self._pasta.cleanup()

    def test_uma_sessao_aberta_por_vez(self):
        sessao = self.banco.abrir_sessao("P01", "com_ra")
        with self.assertRaises(SessaoAberta):
            self.banco.abrir_sessao("P02", "sem_ra")

        self.assertEqual(self.banco.sessao_aberta()["id"], sessao["id"])
        self.assertIsNotNone(self.banco.fechar_sessao(sessao["id"])["fim"])
        self.assertIsNone(self.banco.fechar_sessao(sessao["id"]))  # already closed
        self.assertEqual(self.banco.abrir_sessao("P02", "sem_ra")["participante"], "P02")

    def test_retencao_preserva_dados_de_sessao(self):
        sessao = self.banco.abrir_sessao("P01", "com_ra")
        self.banco.gravar(
            [{**amostra(10), "sessao_id": None}, {**amostra(11), "sessao_id": sessao["id"]},
             {**amostra(500), "sessao_id": None}],
            [{"t": 10, "tipo": "modo", "detalhe": {}}, {"t": 11, "tipo": "parada", "sessao_id": sessao["id"]}],
        )

        removidos = self.banco.apagar_antigos(antes_de=100)

        self.assertEqual(removidos, {"amostras": 1, "eventos": 1})
        self.assertEqual(self.banco.contagem(), {"amostras": 2, "eventos": 1, "sessoes": 1})

    def test_leitura_em_lotes_filtros_e_cascata(self):
        sessao = self.banco.abrir_sessao("P01", "com_ra")
        self.banco.gravar([{**amostra(t), "sessao_id": sessao["id"]} for t in range(7)],
                          [{"t": t, "tipo": "modo" if t % 2 else "parada", "detalhe": {"t": t},
                            "sessao_id": sessao["id"]} for t in range(4)])

        lotes = list(self.banco.iterar_amostras(sessao["id"], lote=3))
        so_paradas = self.banco.eventos(tipo="parada", limite=10)

        self.assertEqual([len(lote) for lote in lotes], [3, 3, 1])
        self.assertEqual([e["detalhe"]["t"] for e in so_paradas], [2, 0])  # most recent first
        self.assertEqual(len(self.banco.eventos(sessao_id=sessao["id"], limite=2)), 2)
        self.assertTrue(self.banco.apagar_sessao(sessao["id"]))
        self.assertEqual(self.banco.contagem(), {"amostras": 0, "eventos": 0, "sessoes": 0})
        self.assertFalse(self.banco.apagar_sessao(sessao["id"]))

    def test_listagem_por_condicao(self):
        primeira = self.banco.abrir_sessao("P01", "com_ra")
        self.banco.fechar_sessao(primeira["id"])
        self.banco.abrir_sessao("P02", "sem_ra")

        self.assertEqual([s["participante"] for s in self.banco.sessoes("sem_ra")], ["P02"])
        self.assertEqual(len(self.banco.sessoes()), 2)


class TestServico(unittest.TestCase):
    def setUp(self):
        self._estado = estado_isolado()
        self._estado.__enter__()

    def tearDown(self):
        self._estado.__exit__(None, None, None)

    def test_amostra_junta_kinect_e_lidar(self):
        estado.state.update({"center_clearance_m": 0.9, "fps_rgb": 28.5, "kinect_ok": True})
        estado.control_state.update({"mode": "auto", "active_speed": 40, "active_steering": -10,
                                     "active_source": "autopilot", "arduino_error": None})
        estado.lidar_state.update({"ok": True, "folgas": {"frente": 1.4, "esquerda": 0.25, "tras": None}})

        dados = registro.capturar_amostra(agora=123.0)

        self.assertEqual((dados["t"], dados["modo"], dados["velocidade"], dados["direcao"]), (123.0, "auto", 40, -10))
        self.assertEqual((dados["folga_frente_m"], dados["folga_lidar_m"], dados["folga_min_m"]), (0.9, 0.25, 0.25))
        self.assertTrue(dados["arduino_ok"] and dados["lidar_ok"] and dados["kinect_ok"])

    def test_amostra_sem_leituras_validas(self):
        estado.state.update({"center_clearance_m": float("nan"), "kinect_ok": False})
        estado.lidar_state.update({"ok": False, "folgas": {"frente": 0.2}})  # offline LIDAR is ignored
        estado.control_state.update({"arduino_error": "porta fechada"})

        dados = registro.capturar_amostra(agora=1.0)

        self.assertIsNone(dados["folga_min_m"])
        self.assertFalse(dados["arduino_ok"])

    def test_sem_banco_guarda_so_um_minuto(self):
        with registro_isolado(abrir=False):
            for t in range(1000):
                registro.registrar_amostra(amostra(t))

            self.assertFalse(registro.gravar_pendentes())
            self.assertEqual(registro.status_snapshot()["pendentes"], int(registro.REGISTRO_HZ * 60))
            self.assertEqual(registro.iniciar_sessao("P01", "com_ra"), (False, "banco_indisponivel"))

    def test_arquivo_corrompido_nao_derruba_o_agv(self):
        with registro_isolado(abrir=False), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = os.path.join(pasta, "registro.db")
            with open(caminho, "wb") as arquivo:
                arquivo.write(b"isto nao e um banco sqlite" * 100)

            self.assertFalse(registro.iniciar(caminho))
            self.assertIsNotNone(registro.status_snapshot()["erro_banco"])
            with open(caminho, "rb") as arquivo:
                self.assertTrue(arquivo.read().startswith(b"isto nao e"))  # file preserved

    def test_loop_grava_amostras_e_eventos(self):
        with registro_isolado():
            estado.control_state.update({"mode": "manual"})
            with patch.object(estado, "stop_event", EventoDeParada(voltas=3)), \
                    patch.object(registro, "GRAVAR_A_CADA_S", 0.0):
                registro.registro_loop()

            status = registro.status_snapshot()
            self.assertEqual(status["amostras_gravadas"], 3)
            self.assertEqual(status["pendentes"], 0)

    def test_loop_desligado_nao_faz_nada(self):
        with registro_isolado(), patch.object(registro, "REGISTRO_ENABLED", False):
            registro.registro_loop()
            self.assertEqual(registro.status_snapshot()["amostras_gravadas"], 0)

    def test_retencao(self):
        with registro_isolado():
            registro.registrar_amostra(amostra(10))
            registro.gravar_pendentes()
            with patch.object(registro, "REGISTRO_RETENCAO_DIAS", 1.0):
                self.assertEqual(registro.aplicar_retencao(agora=10 + 2 * 86400), {"amostras": 1, "eventos": 0})
            with patch.object(registro, "REGISTRO_RETENCAO_DIAS", 0.0):
                self.assertIsNone(registro.aplicar_retencao())

    def test_sessao_aberta_e_retomada_depois_de_reiniciar(self):
        with registro_isolado() as caminho:
            ok, sessao = registro.iniciar_sessao("P07", "com_ra")
            self.assertTrue(ok)
            registro.encerrar()
            with patch.object(registro, "_sessao", None):
                registro.iniciar(caminho)
                self.assertEqual(registro.status_snapshot()["sessao"]["id"], sessao["id"])


class TestRotasRegistro(unittest.TestCase):
    def setUp(self):
        self.client = rotas.app.test_client()
        self._estado = estado_isolado()
        self._estado.__enter__()
        self._registro = registro_isolado()
        self._registro.__enter__()

    def tearDown(self):
        self._registro.__exit__(None, None, None)
        self._estado.__exit__(None, None, None)

    def _iniciar(self, participante="P01", condicao="com_ra"):
        return self.client.post("/api/registro/sessoes", json={"participante": participante, "condicao": condicao})

    def test_fluxo_completo_de_uma_sessao(self):
        criada = self._iniciar()
        self.assertEqual(criada.status_code, 201)
        sessao_id = criada.get_json()["sessao"]["id"]

        inicio = criada.get_json()["sessao"]["inicio"]
        for passo, (modo, velocidade, direcao, folga) in enumerate(
            [("manual", 50, 30, 1.0), ("manual", 60, -30, 0.3), ("manual", 40, 30, 0.6), ("auto", 30, 0, 0.9)]
        ):
            registro.registrar_amostra(amostra(inicio + passo, modo, velocidade, direcao, folga))
        self.client.post("/api/stop")

        encerrada = self.client.post(f"/api/registro/sessoes/{sessao_id}/encerrar")
        self.assertEqual(encerrada.status_code, 200)
        metricas = encerrada.get_json()["sessao"]["metricas"]
        self.assertEqual(metricas["amostras"], 4)
        self.assertEqual(metricas["quase_colisoes"], 1)
        self.assertEqual(metricas["folga_minima_m"], 0.3)
        self.assertEqual(metricas["paradas_emergencia"], 1)
        self.assertEqual(metricas["trocas_de_modo"], 1)
        self.assertEqual(metricas["reversoes_direcao"], 2)

        detalhe = self.client.get(f"/api/registro/sessoes/{sessao_id}").get_json()["sessao"]
        eventos = [e["tipo"] for e in detalhe["eventos"]]
        self.assertEqual(eventos[0], "sessao_inicio")
        self.assertIn("sessao_fim", eventos)
        self.assertIn("parada", eventos)
        self.assertEqual(detalhe["participante"], "P01")

        csv_resposta = self.client.get(f"/api/registro/sessoes/{sessao_id}/amostras.csv")
        linhas = list(csv.DictReader(io.StringIO(csv_resposta.get_data(as_text=True))))
        self.assertEqual(csv_resposta.mimetype, "text/csv")
        self.assertIn(f"sessao_{sessao_id}_amostras.csv", csv_resposta.headers["Content-Disposition"])
        self.assertEqual([linha["t_relativo_s"] for linha in linhas], ["0.0", "1.0", "2.0", "3.0"])
        self.assertEqual(linhas[1]["folga_min_m"], "0.3")

    def test_validacao_e_conflitos(self):
        self.assertEqual(self._iniciar(participante="Maria da Silva").status_code, 400)
        self.assertEqual(self._iniciar(condicao="Com RA!").get_json()["error"], "condicao_invalida")
        self.assertEqual(self.client.post("/api/registro/sessoes", json=[1, 2]).status_code, 400)
        sessao_id = self._iniciar().get_json()["sessao"]["id"]

        segunda = self._iniciar(participante="P02")
        self.assertEqual((segunda.status_code, segunda.get_json()["error"]), (409, "sessao_em_andamento"))
        self.assertEqual(self.client.post(f"/api/registro/sessoes/{sessao_id}/apagar").status_code, 409)
        self.assertEqual(self.client.post("/api/registro/sessoes/999/encerrar").status_code, 404)
        self.client.post(f"/api/registro/sessoes/{sessao_id}/encerrar")
        self.assertEqual(self.client.post(f"/api/registro/sessoes/{sessao_id}/encerrar").status_code, 409)
        self.assertEqual(self.client.get("/api/registro/sessoes/999").status_code, 404)
        self.assertEqual(self.client.get("/api/registro/sessoes/999/amostras.csv").status_code, 404)
        self.assertEqual(self.client.post(f"/api/registro/sessoes/{sessao_id}/apagar").status_code, 200)
        self.assertEqual(self.client.post(f"/api/registro/sessoes/{sessao_id}/apagar").status_code, 404)

    def test_listagem_comparacao_e_eventos(self):
        for participante, condicao, folgas in [("P01", "com_ra", [0.9, 0.8]), ("P02", "sem_ra", [0.9, 0.2, 0.9]),
                                               ("P03", "sem_ra", [0.3, 0.9])]:
            sessao = self._iniciar(participante, condicao).get_json()["sessao"]
            for passo, folga in enumerate(folgas):
                registro.registrar_amostra(amostra(sessao["inicio"] + passo, folga=folga))
            self.client.post(f"/api/registro/sessoes/{sessao['id']}/encerrar")

        sessoes = self.client.get("/api/registro/sessoes").get_json()["sessoes"]
        so_sem_ra = self.client.get("/api/registro/sessoes?condicao=sem_ra").get_json()["sessoes"]
        condicoes = self.client.get("/api/registro/comparacao").get_json()["condicoes"]
        quase = self.client.get("/api/registro/eventos?tipo=quase_colisao").get_json()["eventos"]

        self.assertEqual([s["participante"] for s in sessoes], ["P03", "P02", "P01"])
        self.assertEqual(len(so_sem_ra), 2)
        self.assertEqual(condicoes["com_ra"]["metricas"]["quase_colisoes"]["media"], 0)
        self.assertEqual(condicoes["sem_ra"]["sessoes"], 2)
        self.assertEqual(condicoes["sem_ra"]["metricas"]["quase_colisoes"]["media"], 1)
        self.assertEqual(len(quase), 2)

    def test_status_e_banco_indisponivel(self):
        status = self.client.get("/api/registro/status").get_json()["registro"]
        self.assertTrue(status["banco_ok"])
        self.assertIn("registro", self.client.get("/api/status").get_json())

        registro.encerrar()
        for resposta in (
            self.client.get("/api/registro/sessoes"),
            self.client.get("/api/registro/comparacao"),
            self.client.get("/api/registro/eventos"),
            self.client.get("/api/registro/sessoes/1"),
            self.client.get("/api/registro/sessoes/1/amostras.csv"),
            self.client.post("/api/registro/sessoes/1/encerrar"),
            self.client.post("/api/registro/sessoes/1/apagar"),
            self._iniciar(),
        ):
            self.assertEqual(resposta.status_code, 503)
            self.assertEqual(resposta.get_json()["error"], "banco_indisponivel")


if __name__ == "__main__":
    unittest.main()
