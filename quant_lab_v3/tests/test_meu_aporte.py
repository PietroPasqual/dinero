"""Meu Aporte: fora do período dos dados o painel avisa, em vez de trocar a data em silêncio."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

DATAS = ["2024-12-25", "2024-12-26", "2024-12-30"]


def _entrada(alvo: str, datas: list[str] = DATAS) -> dict:
    return _rodar_js(["entradaAporte"], f"return entradaAporte({json.dumps(datas)}, {alvo!r});")


class TestMeuAporte(unittest.TestCase):
    def test_data_dentro_do_periodo_usa_o_proximo_dia_com_preco(self) -> None:
        for alvo, idx in (("2024-12-25", 0), ("2024-12-27", 2), ("2024-12-30", 2)):
            self.assertEqual(_entrada(alvo), {"idx": idx, "motivo": ""})

    def test_data_antes_ou_depois_dos_dados_nao_calcula(self) -> None:
        for alvo in ("2019-03-01", "2024-12-24", "2024-12-31"):
            r = _entrada(alvo)
            self.assertEqual(r["idx"], -1)
            self.assertIn("de 25/12/2024 a 30/12/2024", r["motivo"])

    def test_compra_depois_do_ultimo_preco_explica_quando_calcula(self) -> None:
        self.assertIn("quando o painel tiver o preço desse dia", _entrada("2024-12-31")["motivo"])
        self.assertNotIn("quando o painel tiver", _entrada("2019-03-01")["motivo"])

    def test_traco_sem_calculo_fica_sem_cor(self) -> None:
        corpo = re.search(r"(?ms)^function limparAporte\(.*?^\}$", TEMPLATE.read_text(encoding="utf-8")).group(0)
        self.assertIn("classList.remove('pos', 'neg')", corpo)

    def test_ganho_e_perda_tem_cor_no_tema_claro(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        regra = "body.light-theme .kpi-val.pos { color:var(--bull); }\nbody.light-theme .kpi-val.neg { color:var(--bear); }\nbody.light-theme .kpi-val.cdi-c { color:var(--cdi); }"
        self.assertIn(regra, html)
        self.assertRegex(html, r"body\.light-theme \{ --bear:[^}]*--amber:#b45309;")
        self.assertIn("body.light-theme .b3-badge { color:#1e40af; }\nbody.light-theme .b3-badge.isento { color:#065f46; }", html)

    def test_valores_dos_controles_e_selo_dos_gates_sao_legiveis_no_tema_claro(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("body.light-theme .slider-head span:last-child { color:#0f172a; }", html)
        self.assertIn("body.light-theme .gate-ok { color:#065f46; }", html)

    def test_sem_data_ou_csv_sem_datas(self) -> None:
        self.assertEqual(_entrada("")["idx"], -1)
        self.assertIn("Escolha a data", _entrada("")["motivo"])
        r = _entrada("2025-01-01", ["1", "2", "3"])
        self.assertEqual(r["idx"], -1)
        self.assertIn("não tem datas", r["motivo"])

    def test_painel_usa_a_regra_e_limpa_os_numeros(self) -> None:
        corpo = re.search(r"(?ms)^function computeAporteMetrics\(.*?^\}$", TEMPLATE.read_text(encoding="utf-8")).group(0)
        self.assertIn("entradaAporte(dates, state.myAporte.date)", corpo)
        self.assertNotIn("idx = dates.length - 1", corpo)
        self.assertEqual(corpo.count("limparAporte()"), 2)  # sem aporte e sem cálculo


if __name__ == "__main__":
    unittest.main()
