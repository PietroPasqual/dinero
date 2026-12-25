"""TR (Taxa Referencial) do Banco Central, que se soma ao juro da poupança e se atualiza com o painel."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")
# Banco Central, SGS 7811, de 12/2025 a 12/2026.
TR = {"2025-12": 0.1742, "2026-01": 0.1718, "2026-02": 0.1207, "2026-03": 0.1735, "2026-04": 0.1679, "2026-05": 0.1687, "2026-06": 0.1709,
      "2026-07": 0.1729, "2026-08": 0.1693, "2026-09": 0.1690, "2026-10": 0.1616, "2026-11": 0.1196, "2026-12": 0.1705}
ESPERADO = {"mes": "2026-12", "valor": 0.1705, "media12": 0.1614}


class TestTrDoBancoCentral(unittest.TestCase):
    def test_guarda_o_ultimo_mes_e_a_media_de_12(self) -> None:
        from quant_lab.poupanca import resumir_tr

        self.assertEqual(resumir_tr(TR), ESPERADO)

    def test_recusa_serie_curta_com_buraco_ou_valor_impossivel(self) -> None:
        from quant_lab.poupanca import resumir_tr

        sem_marco = {m: v for m, v in TR.items() if m != "2026-03"}
        for ruim in ({}, dict(list(TR.items())[-11:]), sem_marco, {**TR, "2026-12": 1.7}, {**TR, "2026-12": -0.1}, {**TR, "2026-12": float("nan")}):
            with self.assertRaises(ValueError, msg=str(ruim)):
                resumir_tr(ruim)

    def test_baixa_a_serie_mensal_e_insiste_quando_o_banco_central_recusa(self) -> None:
        from quant_lab.poupanca import baixar_tr

        pedidos = []

        def serie(codigo, de, ate):
            pedidos.append((codigo, de, ate))
            if len(pedidos) == 1:
                raise HTTPError("https://bcb", 502, "Bad Gateway", {}, None)
            return pd.DataFrame({"data": [m + "-01" for m in TR], "valor": list(TR.values())})

        with patch("quant_lab.poupanca.fetch_bcb_series_sgs", serie), patch("quant_lab.expectativas.time.sleep"):
            self.assertEqual(baixar_tr(date(2026, 12, 25)), ESPERADO)
        self.assertEqual(pedidos, [(7811, "01/12/2025", "25/12/2026")] * 2)

    def test_fica_com_a_mais_nova(self) -> None:
        from quant_lab.poupanca import mais_nova

        novo = {"mes": "2027-01", "valor": 0.17, "media12": 0.16}
        self.assertEqual(mais_nova(ESPERADO, None, novo), novo)
        self.assertEqual(mais_nova(ESPERADO, novo, None), novo)
        self.assertEqual(mais_nova(novo, ESPERADO, ESPERADO), novo)

    def test_arquivo_salvo_e_atualizacao_diaria(self) -> None:
        from quant_lab.poupanca import ARQUIVO
        from quant_lab.view_export import build_dinero_view_html

        salvo = json.loads(ARQUIVO.read_text(encoding="utf-8"))
        self.assertEqual(set(salvo), {"mes", "valor", "media12"})
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('"tr":' + json.dumps(salvo, separators=(",", ":")), build_dinero_view_html(Path(tmp) / "v.html").read_text(encoding="utf-8"))
        self.assertIn('current["tr"] = mais_nova(', (RAIZ / "cli.py").read_text(encoding="utf-8"))


class TestTrNoPainel(unittest.TestCase):
    def _ref(self, tr):
        return _rodar_js(["textoNumero", "referenciaTr"], f"return referenciaTr({json.dumps(tr)});")

    def test_campo_recebe_a_media_e_o_texto_mostra_o_ultimo_mes(self) -> None:
        r = self._ref(ESPERADO)
        self.assertEqual(r["campo"], "0,16")
        self.assertIn("12 meses", r["texto"])
        self.assertIn("12/2026", r["texto"])
        self.assertIn("0,17%", r["texto"])

    def test_pagina_sem_a_tr_mantem_o_valor_escrito_no_html(self) -> None:
        self.assertIsNone(self._ref(None))
        self.assertIsNone(self._ref({"mes": "2026-12"}))
        self.assertIn("referenciaTr(EMBEDDED_DATA.tr)", HTML)


if __name__ == "__main__":
    unittest.main()
