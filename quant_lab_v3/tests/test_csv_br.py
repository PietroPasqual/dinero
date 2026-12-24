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
        r = _ler(_csv("timestamp,open,high,low,close,volume", lambda d, i: f"{d},10.125,41.5,9.25,{10 + i}.622,1000"))
        self.assertEqual((r["o"][0], r["h"][0], r["l"][0], r["c"][0], r["c"][-1]), (10.125, 41.5, 9.25, 10.622, 39.622))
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
        r = _ler(_csv("Data;Abertura;Máxima;Mínima;Fechamento", lambda d, i: f"{d:%d/%m/%Y};271.979;1.280.000;990;1.271.979"))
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

    def test_uma_celula_estragada_nao_muda_o_arquivo_inteiro(self) -> None:
        for ruim in ("10.2.5", "100.1.2"):
            r = _ler(_csv("date,open,high,low,close", lambda d, i: f"{d},10.5,99.5,9.5,{ruim if i == 3 else '97.71'}",
                          [date(2026, 1, 1) + timedelta(days=i) for i in range(40)]))
            self.assertEqual((set(r["c"]), len(r["c"])), ({97.71}, 39))

    def test_celula_sem_numero_nao_decide_o_formato(self) -> None:
        dias = [date(2026, 1, 1) + timedelta(days=i) for i in range(40)]
        for vazio in ("-", "n/d"):
            r = _ler(_csv("Data;Abertura;Máxima;Mínima;Fechamento", lambda d, i: f"{d:%d/%m/%Y};" + ";".join(["288.648" if i != 3 else vazio] * 4), dias))
            self.assertEqual((set(r["c"]), len(r["c"])), ({288648}, 39))
        r = _ler(_csv("date,open,high,low,close", lambda d, i: f'{d},"999.5","1,152","998","{"1,152" if i % 2 else "999.5"}"'))
        self.assertEqual((r["h"][0], r["c"][0], r["c"][1]), (1152, 999.5, 1152))

    def test_separador_e_aspas_dentro_de_textos(self) -> None:
        r = _ler(_csv('time,open,high,low,close,"Banda; sup"', lambda d, i: f"{d},10.5,11.5,9.5,10.7,3"))
        self.assertEqual(r["c"][0], 10.7)
        r = _ler(_csv("date,nome,open,high,low,close", lambda d, i: f'{d},cano 5",10.5,11.5,9.5,10.7'))
        self.assertEqual((r["c"][0], len(r["c"])), (10.7, 30))

    def test_precos_fora_da_faixa_do_dia_sao_recusados(self) -> None:
        # Vírgula decimal sem aspas num arquivo separado por vírgula: as colunas se deslocam.
        r = _ler(_csv("Data,Abertura,Máxima,Mínima,Fechamento", lambda d, i: f"{d:%d/%m/%Y},97,71,98,90,96,10,97,49"))
        self.assertIn("fora do intervalo", r["erro"])

    def test_fechamento_ajustado_ou_arredondado_e_aceito(self) -> None:
        # Ajuste por proventos e arredondamento deixam o fechamento fora da faixa do dia sem que o arquivo esteja errado.
        for linha in ("20.50,20.90,20.10,18.7345", "20.0000,20.00,20.00,20.0049"):
            for fim in ("", ",", ", ,,", ",1,234,567"):
                titulo = "date,open,high,low,close" + (",volume" if "567" in fim else "")
                r = _ler(_csv(titulo, lambda d, i: f"{d},{linha}{fim}"))
                self.assertEqual((len(r.get("c", [])), r.get("c", [0])[0]), (30, float(linha.split(",")[3])), linha + fim)
        r = _ler(_csv("Data;Abertura;Máxima;Mínima;Fechamento", lambda d, i: f"{d:%d/%m/%Y};20,50;20,90;20,10;18,73;"))
        self.assertEqual((len(r.get("c", [])), r.get("c", [0])[0]), (30, 18.73))

    def test_virgula_sem_aspas_e_recusada_com_ou_sem_volume(self) -> None:
        for titulo, linha in (("Data,Abertura,Máxima,Mínima,Fechamento,Volume", "97,71,98,90,96,10,97,49,1500"),
                              ("date,open,high,low,close", "5,53,5,60,5,48,5,57")):
            self.assertIn("fora do intervalo", _ler(_csv(titulo, lambda d, i: f"{d},{linha}")).get("erro", ""), titulo)

    def test_texto_do_arquivo_em_varios_formatos(self) -> None:
        texto = "Data;Máxima\n1;2"
        for cod, bom in (("utf-8", b""), ("utf-8", b"\xef\xbb\xbf"), ("cp1252", b""), ("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")):
            bruto = list(bom + texto.encode(cod))
            r = _rodar_js(["textoDoArquivo"], f"return textoDoArquivo(new Uint8Array({bruto}).buffer);")
            self.assertEqual(r.lstrip("\ufeff"), texto, cod)

    def test_preco_lido_mostra_os_centavos(self) -> None:
        # "5.531" num arquivo pode ser cinco mil ou cinco e meio: o aviso precisa mostrar qual foi entendido.
        r = _rodar_js(["precoLido"], "return [5531, 5.531, 1234.5, 0.00001234].map(precoLido);")
        self.assertEqual([x.replace("\xa0", " ") for x in r], ["R$ 5.531,00", "R$ 5,531", "R$ 1.234,50", "R$ 0,00001234"])
        self.assertIn("Último preço lido: ${precoLido(c[c.length - 1])}", TEMPLATE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
