"""CSV Local: aceita arquivos do Brasil (ponto e vírgula, vírgula decimal, colunas em português) sem mudar os americanos."""

from __future__ import annotations

import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

DIAS = [date(2026, 1, 1) + timedelta(days=i) for i in range(30)]


def _ler(texto: str) -> dict:
    return _rodar_js(["datasIso", "lerCsv"], f"return lerCsv({json.dumps(texto)});")


def _csv(cabecalho: str, linha, dias=DIAS) -> str:
    return "\n".join([cabecalho, *(linha(d, i) for i, d in enumerate(dias))])


class TestCsvBr(unittest.TestCase):
    def test_formato_americano_continua_igual(self) -> None:
        r = _ler(_csv("timestamp,open,high,low,close,volume", lambda d, i: f"{d},10.125,11.5,9.25,{10 + i}.622,1000"))
        self.assertEqual((r["o"][0], r["h"][0], r["l"][0], r["c"][0], r["c"][-1]), (10.125, 11.5, 9.25, 10.622, 39.622))
        self.assertEqual((r["datas"][0], r["datas"][-1]), ("2026-01-01", "2026-01-30"))

    def test_ponto_e_virgula_com_virgula_decimal(self) -> None:
        r = _ler("\ufeff" + _csv("Data;Abertura;Máxima;Mínima;Fechamento", lambda d, i: f"{d:%d/%m/%Y};1.234,56;1.300,00;1.200,10;1.2{i:02d},50"))
        self.assertEqual((r["o"][0], r["h"][0], r["l"][0], r["c"][0], r["c"][-1]), (1234.56, 1300, 1200.1, 1200.5, 1229.5))
        self.assertEqual(r["datas"][-1], "2026-01-30")

    def test_aspas_e_mais_recente_primeiro(self) -> None:
        r = _ler(_csv('"Data","Último","Abertura","Máxima","Mínima","Vol.","Var%"',
                      lambda d, i: f'"{d:%d.%m.%Y}","5,6{i:02d}","5,500","5,700","5,400","","0,10%"', DIAS[::-1]))
        self.assertEqual((r["datas"][0], r["datas"][-1]), ("2026-01-01", "2026-01-30"))
        self.assertEqual((r["c"][0], r["c"][-1], r["o"][0]), (5.629, 5.6, 5.5))

    def test_milhar_sem_centavos(self) -> None:
        r = _ler(_csv("Data;Abertura;Máxima;Mínima;Fechamento", lambda d, i: f"{d:%d/%m/%Y};271.979;280.000;990;1.271.979"))
        self.assertEqual((r["o"][0], r["l"][0], r["c"][0]), (271979, 990, 1271979))
        r = _ler(_csv("date,open,high,low,close", lambda d, i: f'{d},"271,979.50","280,000.00","1,000.00","272,000.00"'))
        self.assertEqual((r["o"][0], r["l"][0]), (271979.5, 1000))

    def test_ponto_decimal_com_colunas_em_portugues(self) -> None:
        r = _ler(_csv("Data;Abertura;Máxima;Mínima;Fechamento", lambda d, i: f"{d};10.125;11.5;9.25;10.622"))
        self.assertEqual((r["o"][0], r["c"][0]), (10.125, 10.622))

    def test_metatrader(self) -> None:
        r = _ler(_csv("<DATE>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>", lambda d, i: f"{d:%Y.%m.%d}\t10.5\t11.5\t9.5\t10.{i:02d}"))
        self.assertEqual((r["datas"][0], r["o"][0], r["c"][-1]), ("2026-01-01", 10.5, 10.29))

    def test_erros_explicam_o_que_falta(self) -> None:
        self.assertIn("30 linhas", _ler("date,open\n2026-01-01,1")["erro"])
        self.assertIn("Abertura", _ler(_csv("Data;Preço", lambda d, i: f"{d};1"))["erro"])
        self.assertIn("30 linhas", _ler(_csv("date,open,high,low,close", lambda d, i: f"{d},a,b,c,d"))["erro"])

    def test_arquivo_antigo_do_windows_e_preco_lido_aparecem_no_painel(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("new TextDecoder('windows-1252')", html)
        self.assertIn("Último preço lido:", html)


if __name__ == "__main__":
    unittest.main()
