import math
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase

from . import services
from .routers import LakebaseRouter
from .models import GoldRetornoDiario


class RentabilidadeCompostaTests(SimpleTestCase):
    def test_compoe_em_vez_de_somar(self):
        self.assertAlmostEqual(services.rentab_composta([0.01, 0.01]), 0.0201, places=12)
        self.assertNotAlmostEqual(services.rentab_composta([0.01, 0.01]), 0.02, places=6)

    def test_lista_vazia_e_nulos(self):
        self.assertIsNone(services.rentab_composta([]))
        self.assertIsNone(services.rentab_composta([None]))
        self.assertAlmostEqual(services.rentab_composta([0.05, None]), 0.05)

    def test_equivale_a_exp_soma_ln(self):
        rets = [0.003, -0.002, 0.0015, 0.004]
        esperado = math.exp(sum(math.log(1 + r) for r in rets)) - 1
        self.assertAlmostEqual(services.rentab_composta(rets), esperado, places=14)


class SerieCDITests(SimpleTestCase):
    def setUp(self):
        self.serie = services.SerieCDI([
            (date(2025, 1, 2), 0.001),
            (date(2025, 1, 3), 0.002),
            (date(2025, 1, 6), 0.003),
            (date(2025, 1, 7), 0.004),
        ])

    def test_periodo_entre_datas(self):
        # Janela inclui a data inicial: 03/01 a 06/01 -> (1.002)(1.003) − 1
        self.assertAlmostEqual(
            self.serie.periodo(date(2025, 1, 3), date(2025, 1, 6)), 1.002 * 1.003 - 1, places=14)

    def test_inicio_sem_dia_util_usa_proxima_data(self):
        # 04/01 (sábado) até 07/01 -> 06/01 e 07/01
        self.assertAlmostEqual(
            self.serie.periodo(date(2025, 1, 4), date(2025, 1, 7)), 1.003 * 1.004 - 1, places=14)

    def test_periodo_completo_e_vazio(self):
        self.assertAlmostEqual(
            self.serie.periodo(date(2000, 1, 1), date(2030, 1, 1)), 1.001 * 1.002 * 1.003 * 1.004 - 1, places=14)
        self.assertIsNone(self.serie.periodo(date(2025, 1, 4), date(2025, 1, 5)))
        self.assertIsNone(self.serie.periodo(date(2024, 1, 1), date(2024, 12, 31)))

    def test_acumulado_recomeca_do_zero(self):
        datas = self.serie.datas_entre(date(2025, 1, 6), date(2025, 1, 7))
        acum = self.serie.acumulado(datas)
        self.assertAlmostEqual(acum[0], 0.003)
        self.assertAlmostEqual(acum[1], 1.003 * 1.004 - 1)


class AuxiliaresTests(SimpleTestCase):
    def test_janelas(self):
        j = services.inicios_janelas(date(2025, 5, 31))
        self.assertEqual(j["mes"], date(2025, 5, 1))
        self.assertEqual(j["3m"], date(2025, 3, 1))  # dt > 28/02
        self.assertEqual(j["ano"], date(2025, 1, 1))
        self.assertIsNone(j["inicio"])

    def test_acumulado_fundo(self):
        datas = [date(2025, 1, d) for d in (2, 3, 6, 7)]
        acum = services.acumulado_fundo(datas, {date(2025, 1, 3): 0.01, date(2025, 1, 7): 0.01})
        self.assertIsNone(acum[0])                # antes do início do fundo
        self.assertAlmostEqual(acum[1], 0.01)
        self.assertAlmostEqual(acum[2], 0.01)     # sem retorno no dia: repete
        self.assertAlmostEqual(acum[3], 0.0201)

    def test_media_ponderada(self):
        self.assertAlmostEqual(services.media_ponderada([(0.1, 100), (0.2, 300), (None, 50), (0.9, 0)]), 0.175)
        self.assertIsNone(services.media_ponderada([(None, 10)]))

    def test_pct_cdi(self):
        self.assertAlmostEqual(services.pct_do_cdi(0.011, 0.01), 1.1)
        self.assertIsNone(services.pct_do_cdi(0.01, 0))
        self.assertIsNone(services.pct_do_cdi(0.01, None))

    def test_formatacao(self):
        self.assertEqual(services.fmt_pct(0.0123), "1,23%")
        self.assertEqual(services.fmt_pct(12.3456), "1.234,56%")
        self.assertEqual(services.fmt_pct(None), "–")
        self.assertEqual(services.fmt_mi(12_345_678), "R$ 12,3 mi")
        self.assertEqual(services.fmt_mi(-1_234_567_890), "R$ -1.234,6 mi")
        self.assertEqual(services.fmt_data(date(2025, 3, 7)), "07/03/2025")
        self.assertEqual(services.fmt_cnpj("12345678000199"), "12.345.678/0001-99")


class RouterTests(SimpleTestCase):
    def test_leitura_no_lakebase_e_sem_migracao(self):
        r = LakebaseRouter()
        self.assertEqual(r.db_for_read(GoldRetornoDiario), "lakebase")
        self.assertIsNone(r.db_for_read(User))
        self.assertIsNone(r.db_for_write(GoldRetornoDiario))
        self.assertFalse(r.allow_migrate("lakebase", "auth"))
        self.assertFalse(r.allow_migrate("default", "dashboard", "goldretornodiario"))
        self.assertIsNone(r.allow_migrate("default", "auth", "user"))

    def test_model_somente_leitura(self):
        with self.assertRaises(NotImplementedError):
            GoldRetornoDiario(cnpj="1", dt=date(2025, 1, 1)).save()


class AcessoTests(TestCase):
    def test_index_sem_sessao_redireciona(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith("/login/"))

    def test_api_sem_sessao_nao_retorna_dados(self):
        resp = self.client.get("/api/historico", {"cnpj": "12345678000199"})
        self.assertIn(resp.status_code, (401, 403))
        self.assertNotIn("series", resp.json())

    def test_login_renderiza(self):
        resp = self.client.get("/login/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Análise de Fundos")

    def test_banco_indisponivel_nao_da_500(self):
        User.objects.create_user("ana", password="senha-forte-123")
        self.client.login(username="ana", password="senha-forte-123")
        with mock.patch.object(services, "carregar_dados", side_effect=OperationalError("timeout")):
            with self.assertLogs("dashboard", level="ERROR"):
                resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Não foi possível conectar à base de dados")

    def test_api_valida_parametros(self):
        User.objects.create_user("ana", password="senha-forte-123")
        self.client.login(username="ana", password="senha-forte-123")
        cnpjs = [str(i).zfill(14) for i in range(7)]
        self.assertEqual(self.client.get("/api/historico", {"cnpj": cnpjs}).status_code, 400)
        self.assertEqual(self.client.get("/api/historico", {"inicio": "xx"}).status_code, 400)
