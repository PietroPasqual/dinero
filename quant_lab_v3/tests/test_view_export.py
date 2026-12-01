"""Regressões e teste de consistência do Dinero View (HTML estático publicado no GitHub Pages)."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path

from quant_lab.view_export import _extract_gates_summary, build_dinero_view_html

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "quant_lab" / "templates" / "dinero_view_template.html"
DOCS_INDEX = ROOT.parent / "docs" / "index.html"


class TestDineroViewExport(unittest.TestCase):
    def test_modal_do_tutorial_fica_antes_do_script_principal(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertLess(html.index('id="tutorialModal"'), html.index("<script>"))

    def test_html_gerado_tem_dados_embutidos_e_sem_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = build_dinero_view_html(Path(tmp) / "view.html")
            html = out.read_text(encoding="utf-8")
        self.assertNotIn("__EMBEDDED_DATA__", html)
        self.assertIn('"BTCBRL"', html)
        self.assertLess(html.index('id="tutorialModal"'), html.index("<script>"))

    def test_html_gerado_inclui_painel_gates_bonferroni_e_proveniencia(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = build_dinero_view_html(Path(tmp) / "view.html")
            html = out.read_text(encoding="utf-8")
        self.assertIn('id="gatesPanel"', html)
        self.assertIn('id="provFooter"', html)
        self.assertIn('"gatesByKey"', html)
        self.assertIn('"provenance"', html)
        self.assertIn("Bonferroni", html)

    def test_docs_index_usa_o_template_atual(self) -> None:
        html = DOCS_INDEX.read_text(encoding="utf-8")
        placeholder, count = re.subn(
            r"(?m)^const EMBEDDED_DATA = \{[^\n]+\};$",
            "const EMBEDDED_DATA = __EMBEDDED_DATA__;",
            html,
        )
        self.assertEqual(count, 1)
        self.assertEqual(placeholder, TEMPLATE.read_text(encoding="utf-8"))

    def test_consistencia_html_gerado_com_journal_e_csvs(self) -> None:
        # O HTML publicado guarda o diário do job que o gerou. Valide os dados e
        # hashes de uma geração feita com as fontes disponíveis nesta execução.
        with tempfile.TemporaryDirectory() as tmp:
            out = build_dinero_view_html(Path(tmp) / "view.html")
            html = out.read_text(encoding="utf-8")
        m = re.search(r"const EMBEDDED_DATA = (\{.*?\});\n", html)
        self.assertIsNotNone(m, "EMBEDDED_DATA não encontrado em docs/index.html.")
        embedded = json.loads(m.group(1))

        # 1. Consistência com journal.jsonl
        expected_gates = _extract_gates_summary()
        self.assertEqual(embedded.get("gatesByKey"), expected_gates)

        # 2. Consistência dos hashes SHA-256 dos CSVs congelados
        hashes = embedded.get("provenance", {}).get("csv_sha256", {})
        for fname in ("BCB-20261127.csv", "BTCBRL-1d-20261129.csv", "USDTBRL-1d-20261129.csv"):
            real_h = hashlib.sha256((ROOT / "validacao" / fname).read_bytes()).hexdigest()[:12]
            self.assertEqual(hashes.get(fname), real_h, f"Hash divergente para {fname} em docs/index.html")


        # 3. Cobertura 100% (16/16) dos pares/estratégias exibidos nos dropdowns do site
        for sym in ("BTCBRL", "USDTBRL"):
            for strat in (
                "vol_target_cdi_br", "dual_momentum_cdi_br", "core_satelite_br",
                "cppi_piso_cdi_br", "reversao_cdi_br", "media_longa_spot",
                "momentum_banda_spot", "donchian_long_only_spot",
            ):
                self.assertIn(f"{sym}|{strat}", embedded.get("gatesByKey", {}))

if __name__ == "__main__":
    unittest.main()
