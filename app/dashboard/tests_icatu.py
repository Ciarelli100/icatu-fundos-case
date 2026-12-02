"""Testes da página Icatu. Não dependem do Lakebase: só funções puras e views
com o cadastro simulado."""

import math
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from . import icatu_services as svc


class RankingTests(SimpleTestCase):
    def test_volatilidade_menor_e_melhor(self):
        vols = {"a": 0.20, "b": 0.05, "c": 0.10, "d": 0.15, "e": 0.30, "f": 0.25, "g": 0.12, "h": 0.08}
        rk = svc.ranking(vols, maior_melhor=svc.SENTIDO["vol"])
        self.assertEqual(rk["b"]["pos"], 1)
        self.assertEqual(rk["b"]["quartil"], 1)
        self.assertEqual(rk["b"]["percentil"], 100.0)
        self.assertEqual(rk["e"]["pos"], 8)
        self.assertEqual(rk["e"]["quartil"], 4)
        self.assertEqual(rk["e"]["percentil"], 0.0)

    def test_rentabilidade_maior_e_melhor(self):
        rents = {"a": 0.10, "b": 0.05, "c": 0.20, "d": 0.01, "e": 0.15}
        rk = svc.ranking(rents, maior_melhor=svc.SENTIDO["rentab"])
        self.assertEqual([k for k, _ in sorted(rk.items(), key=lambda kv: kv[1]["pos"])], ["c", "e", "a", "b", "d"])
        self.assertEqual(rk["c"]["quartil"], 1)
        self.assertEqual(rk["d"]["quartil"], 4)

    def test_drawdown_menos_negativo_e_melhor(self):
        dds = {"a": -0.30, "b": -0.01, "c": -0.10, "d": -0.05, "e": -0.20}
        rk = svc.ranking(dds, maior_melhor=svc.SENTIDO["dd"])
        self.assertEqual(rk["b"]["pos"], 1)
        self.assertEqual(rk["a"]["pos"], 5)

    def test_empates_e_nulos(self):
        rk = svc.ranking({"a": 1, "b": 2, "c": 2, "d": 0, "e": 3, "f": None})
        self.assertEqual(rk["e"]["pos"], 1)
        self.assertEqual(rk["b"]["pos"], 2)
        self.assertEqual(rk["c"]["pos"], 2)
        self.assertEqual(rk["a"]["pos"], 4)
        self.assertNotIn("f", rk)
        self.assertEqual(rk["a"]["n"], 5)

    def test_grupo_pequeno_sem_quartil_nem_percentil(self):
        rk = svc.ranking({"a": 0.1, "b": 0.2, "c": 0.3, "d": 0.4})
        for r in rk.values():
            self.assertIsNone(r["quartil"])
            self.assertIsNone(r["percentil"])
            self.assertIsNone(r["pos"])
            self.assertEqual(r["n"], 4)

    def test_diferenca_respeita_sentido(self):
        self.assertEqual(svc.diferenca(0.10, 0.15, maior_melhor=False)[1], True)   # vol menor: melhor
        self.assertEqual(svc.diferenca(0.20, 0.15, maior_melhor=False)[1], False)
        self.assertEqual(svc.diferenca(0.20, 0.15, maior_melhor=True)[1], True)
        self.assertEqual(svc.diferenca(None, 0.15, maior_melhor=True), (None, None))


class AcumuladosTests(SimpleTestCase):
    def test_mediana_dos_acumulados(self):
        s1 = [0.01, 0.03, 0.02]
        s2 = [0.02, 0.01, 0.05]
        s3 = [0.00, 0.02, 0.04]
        med, p25, p75 = svc.faixa_acumulados([s1, s2, s3])
        self.assertEqual(med, [0.01, 0.02, 0.04])
        self.assertAlmostEqual(p25[0], 0.005)
        self.assertAlmostEqual(p75[2], 0.045)

    def test_mediana_ignora_nulos(self):
        med, _, _ = svc.faixa_acumulados([[None, 0.02], [0.01, 0.04], [0.03, 0.06]])
        self.assertAlmostEqual(med[0], 0.02)
        self.assertAlmostEqual(med[1], 0.04)

    def test_nao_e_acumulado_da_mediana_diaria(self):
        # Retornos diários de 3 fundos em 2 dias; acumulados no dia 2: 10%, 10%, −0,25%.
        rets = [[0.10, 0.00], [0.00, 0.10], [0.05, -0.05]]
        acumulados = [[r[0], (1 + r[0]) * (1 + r[1]) - 1] for r in rets]
        med, _, _ = svc.faixa_acumulados(acumulados)
        self.assertAlmostEqual(med[1], 0.10)
        # O acumulado da mediana diária (5% e 0%) daria 5%, que é outra coisa.
        acum_da_mediana_diaria = (1 + 0.05) * (1 + 0.00) - 1
        self.assertNotAlmostEqual(med[1], acum_da_mediana_diaria)

    def test_drawdown(self):
        self.assertAlmostEqual(svc.max_drawdown([0.10, -0.20, 0.05]), 0.88 / 1.10 - 1)
        self.assertEqual(svc.max_drawdown([0.01, 0.02]), 0.0)
        self.assertAlmostEqual(svc.max_drawdown([-0.10]), -0.10)  # pico inicial = 1
        self.assertIsNone(svc.max_drawdown([]))

    def test_quantil(self):
        self.assertEqual(svc.quantil([3, 1, 2], 0.5), 2)
        self.assertAlmostEqual(svc.quantil([1, 2, 3, 4], 0.25), 1.75)
        self.assertIsNone(svc.quantil([None], 0.5))

    def test_sharpe_e_vol(self):
        self.assertAlmostEqual(svc.anualizar_vol(0.01), 0.01 * math.sqrt(252))
        self.assertAlmostEqual(svc.sharpe(0.001, 0.01), 0.1 * math.sqrt(252))
        self.assertIsNone(svc.sharpe(0.001, 0))


class ElegibilidadeTests(SimpleTestCase):
    dt_ref = date(2025, 5, 30)

    def test_historico_incompleto_fica_fora(self):
        inicio_12m = svc.inicios_janelas_icatu(self.dt_ref)["12m"]
        self.assertEqual(inicio_12m, date(2024, 5, 31))
        self.assertFalse(svc.elegivel(date(2024, 8, 1), self.dt_ref, inicio_12m, self.dt_ref))
        self.assertTrue(svc.elegivel(date(2023, 1, 2), self.dt_ref, inicio_12m, self.dt_ref))
        self.assertTrue(svc.elegivel(inicio_12m, self.dt_ref, inicio_12m, self.dt_ref))  # igual ao início: entra

    def test_desde_o_inicio_e_fundo_encerrado(self):
        self.assertTrue(svc.elegivel(date(2025, 4, 1), self.dt_ref, None, self.dt_ref))
        self.assertFalse(svc.elegivel(date(2023, 1, 2), date(2024, 12, 30), None, self.dt_ref))

    def test_janelas(self):
        j = svc.inicios_janelas_icatu(self.dt_ref)
        self.assertEqual(list(j), ["mes", "3m", "ano", "12m", "inicio"])
        self.assertEqual(j["mes"], date(2025, 5, 1))
        self.assertIsNone(j["inicio"])


CADASTRO_FAKE = {
    "dt_ref": date(2025, 5, 30),
    "fundos": {
        "11111111000111": {"cnpj": "11111111000111", "nome": "Icatu Teste", "icatu": True, "pl": 1e9,
                           "classe_xp": "RF", "classe_anbima": "RF", "gestor": "Icatu Vanguarda",
                           "inicio": date(2023, 1, 2), "fim": date(2025, 5, 30)},
        "22222222000122": {"cnpj": "22222222000122", "nome": "Par", "icatu": False, "pl": 1e8,
                           "classe_xp": "RF", "classe_anbima": "RF", "gestor": "Outra",
                           "inicio": date(2023, 1, 2), "fim": date(2025, 5, 30)},
    },
    "icatu": ["11111111000111"],
}


class AcessoIcatuTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_pagina_exige_login(self):
        resp = self.client.get("/icatu/")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith("/login/"))

    def test_apis_sem_login_nao_retornam_dados(self):
        for url in ("/api/icatu/detalhe", "/api/icatu/acumulado"):
            resp = self.client.get(url, {"cnpj": "11111111000111"})
            self.assertIn(resp.status_code, (401, 403))
            self.assertNotIn("cards", resp.json())
            self.assertNotIn("datas", resp.json())

    def test_cnpj_nao_icatu_retorna_404(self):
        User.objects.create_user("ana", password="senha-forte-123")
        self.client.login(username="ana", password="senha-forte-123")
        with mock.patch.object(svc, "obter_cadastro", return_value=CADASTRO_FAKE):
            for url in ("/api/icatu/detalhe", "/api/icatu/acumulado"):
                self.assertEqual(self.client.get(url, {"cnpj": "22222222000122"}).status_code, 404)
                self.assertEqual(self.client.get(url, {"cnpj": "99999999000199"}).status_code, 404)

    def test_parametros_invalidos(self):
        User.objects.create_user("ana", password="senha-forte-123")
        self.client.login(username="ana", password="senha-forte-123")
        with mock.patch.object(svc, "obter_cadastro", return_value=CADASTRO_FAKE):
            self.assertEqual(self.client.get("/api/icatu/detalhe", {"cnpj": "11111111000111", "janela": "5y"}).status_code, 400)
            self.assertEqual(self.client.get("/api/icatu/detalhe", {"cnpj": "11111111000111", "grupo": "x"}).status_code, 400)
