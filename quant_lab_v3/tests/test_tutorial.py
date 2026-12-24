"""Tutorial e busca: linguagem simples, janelas novas encontráveis e nenhum texto que indique compra."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE

HTML = TEMPLATE.read_text(encoding="utf-8")
PASSOS = re.search(r"(?s)const TUT_STEPS = \[(.*?)\n\];", HTML).group(1)
BOTOES = {"perfilBtn": "Quanto posso arriscar?", "longoBtn": "E no longo prazo?", "rendaBtn": "CDB, LCI ou Tesouro?"}


class TestTutorial(unittest.TestCase):
    def test_cita_cada_botao_pelo_nome_que_aparece_na_tela(self) -> None:
        for id_, nome in BOTOES.items():
            self.assertRegex(HTML, rf'id="{id_}"[^>]*>{re.escape(nome)}<')
            self.assertIn(nome, PASSOS)

    def test_linguagem_simples_e_sem_indicar_compra(self) -> None:
        for termo in ("python", "pine script", "atr", "muralha", "paradigma", "compre", "invista", "recomendamos"):
            self.assertNotRegex(PASSOS.lower(), rf"\b{termo}\b")
        self.assertIn("não provada", PASSOS)

    def test_contador_inicial_bate_com_o_numero_de_passos(self) -> None:
        total = len(re.findall(r"\btitle:", PASSOS))
        self.assertIn(f'id="tutCounter" class="mono" style="color:var(--muted);">1 / {total}<', HTML)

    def test_busca_encontra_as_janelas(self) -> None:
        busca = re.search(r"(?ms)^function buildCmdEntries\(.*?^\}$", HTML).group(0)
        for id_ in BOTOES:
            self.assertIn(f"'{id_}'", busca)


if __name__ == "__main__":
    unittest.main()
