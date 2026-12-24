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
        self.assertIn("Se não aparecer <strong>aprovada nos 4 Gates</strong>", PASSOS)
        self.assertIn("perder valor se vendido antes", PASSOS)

    def test_contador_inicial_bate_com_o_numero_de_passos(self) -> None:
        total = len(re.findall(r"\btitle:", PASSOS))
        self.assertIn(f'id="tutCounter" class="mono" style="color:var(--muted);">1 / {total}<', HTML)

    def test_botao_principal_e_legivel_no_tema_claro(self) -> None:
        self.assertRegex(HTML, r"body\.light-theme \.btn\.active[^{]*\{ background:#174a78; color:#fff;")

    def test_teclado_comeca_no_tutorial_e_a_busca_nao_abre_atras(self) -> None:
        abrir = re.search(r"(?ms)^function abrirTutorial\(.*?^\}$", HTML).group(0)
        self.assertIn("nextTutBtn').focus()", abrir)
        self.assertIn("if (!document.getElementById('tutorialModal').classList.contains('open')) openCmdModal();", HTML)

    def test_fechar_devolve_o_foco_a_quem_abriu(self) -> None:
        for id_ in ("footerTutorial", "tutorialBtn"):
            self.assertRegex(HTML, rf"getElementById\('{id_}'\)\??\.addEventListener\('click', [^\n]*abrirTutorial\(e\.currentTarget\)")
        self.assertIn("origemTutorial.focus()", re.search(r"(?ms)^function fecharTutorial\(.*?^\}$", HTML).group(0))

    def test_busca_ignora_acento(self) -> None:
        busca = re.search(r"(?ms)^function renderCmdList\(.*?^\}$", HTML).group(0)
        self.assertIn("semAcento(query", busca)
        self.assertIn("semAcento(e.label)", busca)

    def test_botao_comum_continua_legivel_com_o_mouse_em_cima_no_tema_claro(self) -> None:
        self.assertLess(HTML.index("body.light-theme .btn:hover, body.light-theme select:hover {"), HTML.index("body.light-theme .btn.active,"))
        self.assertIn("body.light-theme .pill:not(.active):hover { color:#17253a; }", HTML)
        azul = re.search(r"(?m)^body\.light-theme \.btn\.active,.*$", HTML).group(0)
        for classe in ("cdi-on", "cdi-off", "btn-tut"):  # sem o .btn, o :hover acima venceria a cor azul
            self.assertIn(f"body.light-theme .btn.{classe}", azul)

    def test_busca_por_risco_encontra_o_limite(self) -> None:
        self.assertIn("limite de risco", re.search(r"(?ms)^function buildCmdEntries\(.*?^\}$", HTML).group(0))

    def test_busca_encontra_as_janelas(self) -> None:
        busca = re.search(r"(?ms)^function buildCmdEntries\(.*?^\}$", HTML).group(0)
        for id_ in BOTOES:
            self.assertIn(f"'{id_}'", busca)


if __name__ == "__main__":
    unittest.main()
