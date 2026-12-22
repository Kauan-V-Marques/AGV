import os
import sys
import unittest
from unittest.mock import patch

from pc_agv import config


class PastaDeDadosTest(unittest.TestCase):
    def test_codigo_fonte_usa_logs_do_projeto(self):
        with patch.dict(os.environ, {"AGV_DADOS_DIR": ""}), patch.object(sys, "frozen", False, create=True):
            self.assertEqual(config._pasta_de_dados(), os.path.join(config.PROJECT_ROOT, "logs"))

    def test_executavel_guarda_os_dados_ao_lado_do_binario(self):
        # No onefile o codigo roda numa pasta temporaria apagada ao fechar o programa.
        binario = os.path.abspath(os.path.join("dist", "launch_production"))
        with (
            patch.dict(os.environ, {"AGV_DADOS_DIR": ""}),
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", binario),
        ):
            self.assertEqual(config._pasta_de_dados(), os.path.join(os.path.dirname(binario), "logs"))

    def test_variavel_de_ambiente_tem_prioridade(self):
        pasta = os.path.abspath("dados-agv")
        with patch.dict(os.environ, {"AGV_DADOS_DIR": pasta}), patch.object(sys, "frozen", True, create=True):
            self.assertEqual(config._pasta_de_dados(), pasta)

    def test_rostos_ficam_na_pasta_de_dados(self):
        self.assertEqual(config.FACE_DB_DIR, config.DADOS_DIR)
        self.assertEqual(os.path.dirname(config.ENCODINGS_FILE), config.DADOS_DIR)


class VariaveisTipadasTest(unittest.TestCase):
    """env_* le cada AGV_* com tipo e faixa e falha com mensagem que nomeia a variavel."""

    def _com(self, valor):
        return patch.dict(os.environ, {"AGV_TESTE": valor})

    def test_ausente_ou_vazia_usa_o_padrao(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGV_TESTE", None)
            self.assertEqual(config.env_int("AGV_TESTE", 7), 7)
            self.assertEqual(config.env_float("AGV_TESTE", 1.5), 1.5)
            self.assertTrue(config.env_bool("AGV_TESTE", True))
            self.assertEqual(config.env_str("AGV_TESTE", "x"), "x")
        with self._com("   "):
            self.assertEqual(config.env_int("AGV_TESTE", 7), 7)
            self.assertEqual(config.env_str("AGV_TESTE", "x"), "x")

    def test_inteiro(self):
        with self._com(" 42 "):
            self.assertEqual(config.env_int("AGV_TESTE", 0), 42)
        with self._com("4.5"), self.assertRaisesRegex(config.ConfigError, "AGV_TESTE must be an integer"):
            config.env_int("AGV_TESTE", 0)

    def test_faixa(self):
        with self._com("0"), self.assertRaisesRegex(config.ConfigError, "AGV_TESTE must be >= 1"):
            config.env_int("AGV_TESTE", 5, 1, 10)
        with self._com("11"), self.assertRaisesRegex(config.ConfigError, "AGV_TESTE must be <= 10"):
            config.env_int("AGV_TESTE", 5, 1, 10)
        with self._com("10"):
            self.assertEqual(config.env_int("AGV_TESTE", 5, 1, 10), 10)

    def test_decimal_rejeita_texto_nan_e_infinito(self):
        with self._com("0.25"):
            self.assertEqual(config.env_float("AGV_TESTE", 0.0), 0.25)
        for valor in ("abc", "nan", "inf", "-inf"):
            with self.subTest(valor=valor), self._com(valor), self.assertRaises(config.ConfigError):
                config.env_float("AGV_TESTE", 0.0)

    def test_booleano_aceita_as_formas_comuns(self):
        for valor in ("1", "true", "TRUE", "yes", "on", "sim"):
            with self.subTest(valor=valor), self._com(valor):
                self.assertTrue(config.env_bool("AGV_TESTE", False))
        for valor in ("0", "false", "False", "no", "off", "nao"):
            with self.subTest(valor=valor), self._com(valor):
                self.assertFalse(config.env_bool("AGV_TESTE", True))

    def test_booleano_invalido_falha_em_vez_de_virar_falso(self):
        # Antes, AGV_LIDAR_ENABLED=true desligava o LIDAR (so "1" ligava).
        with self._com("talvez"), self.assertRaisesRegex(config.ConfigError, "AGV_TESTE must be a boolean"):
            config.env_bool("AGV_TESTE", True)

    def test_config_error_e_value_error(self):
        self.assertTrue(issubclass(config.ConfigError, ValueError))

    def test_valores_padrao_dentro_das_faixas(self):
        self.assertTrue(1 <= config.DEFAULT_PORT <= 65535)
        self.assertGreaterEqual(config.VIDEO_FPS, 1)
        self.assertLess(config.LIDAR_MIN_M, config.LIDAR_MAX_M)
        self.assertLessEqual(config.KINECT_TILT_MIN, config.KINECT_TILT_MAX)


if __name__ == "__main__":
    unittest.main()
