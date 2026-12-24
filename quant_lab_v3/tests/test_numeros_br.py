"""Campos de valor aceitam o jeito brasileiro de escrever números: 10.000 é dez mil, não dez."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")
FUNCOES = ["numeroBr", "textoNumero", "erroNumero"]


class TestNumerosBr(unittest.TestCase):
    def test_le_o_formato_brasileiro(self) -> None:
        casos = {"10.000": 10000, "10000": 10000, "10.000,50": 10000.5, "1.234.567,8": 1234567.8, "R$ 5.000": 5000,
                 "7,43": 7.43, "7.43": 7.43, "7,43%": 7.43, "0.125": 0.125, "0,125": 0.125, " 12 ": 12, "5,622": 5.622}
        for texto, esperado in casos.items():
            self.assertEqual(_rodar_js(FUNCOES, f"return numeroBr({texto!r});"), esperado, texto)

    def test_recusa_o_que_nao_e_numero_claro(self) -> None:
        for texto in ("", "abc", "10,000.50", "1.00.000", "1,2,3", "1e5", "-5", "10.0000,5", "Infinity", ","):
            self.assertTrue(_rodar_js(FUNCOES, f"return Number.isNaN(numeroBr({texto!r}));"), texto)

    def test_o_texto_formatado_volta_ao_mesmo_numero(self) -> None:
        # Um preço salvo de 5.622 (dólar) não pode voltar como 5 mil.
        for n in (5.622, 10000, 0.125, 271979.12345, 1234567.8):
            self.assertEqual(_rodar_js(FUNCOES, f"return numeroBr(textoNumero({n}));"), n)
        self.assertEqual(_rodar_js(FUNCOES, "return textoNumero(10000);"), "10.000")

    def test_erro_explica_o_limite(self) -> None:
        r = _rodar_js(FUNCOES, "return [erroNumero('24', 1, 480, true), erroNumero('2,5', 1, 480, true), "
                               "erroNumero('500', 1, 480, true), erroNumero('abc', 0, 30, false), erroNumero('7.125', 0, 30, false)];")
        self.assertEqual(r[0], "")
        self.assertIn("inteiro", r[1])
        self.assertIn("de 1 a 480", r[2])
        self.assertIn("vírgula", r[3])
        self.assertIn("de 0 a 30", r[4])

    def test_campo_so_com_espacos_conta_como_vazio(self) -> None:
        r = _rodar_js(FUNCOES, "return [erroNumero('   ', 1, 9, false, true), erroNumero('', 1, 9, false, true), erroNumero('  ', 1, 9, false, false)];")
        self.assertEqual(r, ["Preencha este campo.", "Preencha este campo.", ""])
        self.assertIn("campo.required", HTML)

    def test_erro_de_campo_inteiro_nao_fala_em_virgula_decimal(self) -> None:
        self.assertNotIn("vírgula", _rodar_js(FUNCOES, "return erroNumero('500', 1, 480, true);"))

    def test_preco_pago_muito_longe_do_preco_do_dia_gera_aviso(self) -> None:
        r = _rodar_js(FUNCOES + ["avisoPreco"], "return [avisoPreco(5622, 5.6), avisoPreco(0.05, 5.6), avisoPreco(5.622, 5.6), avisoPreco(12, 5.6)];")
        self.assertIn("5,6", r[0])
        self.assertTrue(r[1])
        self.assertEqual(r[2:], ["", ""])

    def test_nenhum_campo_usa_o_leitor_do_navegador(self) -> None:
        self.assertNotIn('type="number"', HTML)
        for id_ in ("aporteValor", "aportePreco", "perfilValor", "perfilPerda", "rendaValor", "rendaMeses",
                    "rendaCdb", "rendaLci", "rendaIpca", "rendaInflacao"):
            self.assertRegex(HTML, rf'<input id="{id_}"[^>]*type="text"[^>]*data-min=[^>]*data-max=')
        self.assertIsNone(re.search(r"parseFloat\(document", HTML))


if __name__ == "__main__":
    unittest.main()
