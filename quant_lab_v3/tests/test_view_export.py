"""Regressões do Dinero View (HTML estático publicado no GitHub Pages)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from quant_lab.view_export import build_dinero_view_html

TEMPLATE = Path(__file__).resolve().parents[1] / "quant_lab" / "templates" / "dinero_view_template.html"


class TestDineroViewExport(unittest.TestCase):
    def test_modal_do_tutorial_fica_antes_do_script_principal(self) -> None:
        # Se o modal vier depois do <script>, getElementById('closeTutBtn') devolve null,
        # o script aborta antes do listener de 'load' e nenhum gráfico é desenhado.
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertLess(html.index('id="tutorialModal"'), html.index("<script>"))

    def test_html_gerado_tem_dados_embutidos_e_sem_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = build_dinero_view_html(Path(tmp) / "view.html")
            html = out.read_text(encoding="utf-8")
        self.assertNotIn("__EMBEDDED_DATA__", html)
        self.assertIn('"BTCBRL"', html)
        self.assertLess(html.index('id="tutorialModal"'), html.index("<script>"))


if __name__ == "__main__":
    unittest.main()
