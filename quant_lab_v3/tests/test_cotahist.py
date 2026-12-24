"""Preços dos ETFs conferidos com o arquivo oficial da B3 (COTAHIST) nos dias em que o Yahoo falha."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab import b3, cotahist
from quant_lab.cotahist import conferir, dias_para_conferir, ler


def _linha(dia: str, ticker: str, o: float, h: float, l: float, c: float, mercado: str = "010", bdi: str = "14") -> str:
    p = lambda v: f"{round(v * 100):013d}"
    corpo = f"01{dia.replace('-', '')}{bdi}{ticker:<12}{mercado}{'NOME':<12}{'CI':<10}{'':3}R$  "
    return (corpo + p(o) + p(h) + p(l) + p(c - 1) + p(c) + p(c) + p(c) + f"{10:05d}{123:018d}{45600:018d}").ljust(245)


def _yahoo(linhas: list[tuple]) -> pd.DataFrame:
    df = pd.DataFrame(linhas, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"] + " 13:00", utc=True)
    return df


# seg 14/12 a sex 18/12: falta quarta (16), quinta (17) parada, sexta com mínima absurda.
BASE = [("2026-12-14", 10, 11, 9.5, 10.5, 5), ("2026-12-15", 10.5, 11, 10, 10.8, 5),
        ("2026-12-17", 10.8, 10.8, 10.8, 10.8, 0), ("2026-12-18", 10.8, 11.2, 8, 11, 5)]
CERTO = {"2026-12-16": [10.8, 11.1, 10.7, 11.0, 123], "2026-12-17": [11, 11.3, 10.9, 11.2, 123], "2026-12-18": [11.2, 11.4, 10.9, 11.0, 123]}


class TestLeitura(unittest.TestCase):
    def test_le_precos_e_quantidade_so_do_mercado_a_vista(self) -> None:
        texto = "\n".join(["00COTAHIST", _linha("2026-12-23", "BOVA11", 163.27, 164.73, 162.83, 164.69),
                           _linha("2026-12-23", "BOVA11", 1, 1, 1, 1, mercado="070"), _linha("2026-12-23", "OUTRO3", 1, 1, 1, 1), "99"])
        self.assertEqual(ler(texto, ["BOVA11"]), {"2026-12-23": {"BOVA11": [163.27, 164.73, 162.83, 164.69, 123]}})


class TestConferencia(unittest.TestCase):
    def test_escolhe_dia_ausente_parado_ou_com_preco_absurdo(self) -> None:
        self.assertEqual(dias_para_conferir(_yahoo(BASE)), ["2026-12-16", "2026-12-17", "2026-12-18"])
        self.assertEqual(dias_para_conferir(_yahoo(BASE[:2])), [])

    def test_troca_e_inclui_o_preco_oficial_em_ordem(self) -> None:
        df, n = conferir(_yahoo(BASE), "BOVA11", {d: {"BOVA11": v} for d, v in CERTO.items()})
        self.assertEqual(n, 3)
        self.assertEqual(df["timestamp"].dt.strftime("%Y-%m-%d").tolist(), ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"])
        self.assertEqual(df["close"].tolist(), [10.5, 10.8, 11.0, 11.2, 11.0])
        self.assertEqual(df["low"].tolist()[-1], 10.9)

    def test_dia_guardado_vale_mesmo_sem_defeito_aparente(self) -> None:
        df, n = conferir(_yahoo(BASE), "BOVA11", {"2026-12-15": {"BOVA11": [10.5, 11.1, 10, 10.8, 9]}})
        self.assertEqual((df["high"].tolist()[1], n), (11.1, 1))

    def test_centavo_quebrado_do_yahoo_nao_conta_como_mudanca(self) -> None:
        yahoo = _yahoo([("2026-12-14", 10.4999999, 11.0000001, 9.5, 10.5, 5), *BASE[1:2]])
        self.assertEqual(conferir(yahoo, "BOVA11", {"2026-12-14": {"BOVA11": [10.5, 11, 9.5, 10.5, 9]}})[1], 0)

    def test_feriado_tira_candle_parado_e_nao_inventa_pregao(self) -> None:
        df, n = conferir(_yahoo(BASE), "BOVA11", {"2026-12-16": {}, "2026-12-17": {}})
        self.assertEqual(df["timestamp"].dt.strftime("%Y-%m-%d").tolist(), ["2026-12-14", "2026-12-15", "2026-12-18"])
        self.assertEqual(n, 1)

    def test_sem_arquivo_oficial_nada_muda(self) -> None:
        df, n = conferir(_yahoo(BASE), "BOVA11", {})
        self.assertEqual((len(df), n), (4, 0))

    def test_ativo_sem_negocio_no_pregao_mantem_o_que_veio(self) -> None:
        df, n = conferir(_yahoo(BASE), "B5P211", {d: {"BOVA11": v} for d, v in CERTO.items()})
        self.assertEqual((len(df), n), (4, 0))

    def test_preco_em_outra_escala_e_recusado(self) -> None:
        dobro = {d: {"BOVA11": [x * 10 for x in v[:4]] + [1]} for d, v in CERTO.items()}
        df, n = conferir(_yahoo(BASE), "BOVA11", dobro)
        self.assertEqual((len(df), n), (4, 0))


class TestDownload(unittest.TestCase):
    def _zip(self, texto: str) -> bytes:
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("COTAHIST.TXT", texto)
        return b.getvalue()

    def test_404_e_feriado_e_outros_erros_ficam_sem_resposta(self) -> None:
        def abrir(req, timeout):
            url = req if isinstance(req, str) else req.full_url
            if "D16122026" in url:
                raise urllib.error.HTTPError(url, 404, "x", {}, None)
            if "D17122026" in url:
                raise urllib.error.HTTPError(url, 403, "x", {}, None)
            return io.BytesIO(self._zip(_linha("2026-12-18", "BOVA11", 11.2, 11.4, 10.9, 11)))

        with mock.patch("urllib.request.urlopen", abrir):
            r = cotahist.baixar_dias(["2026-12-16", "2026-12-17", "2026-12-18"])
        self.assertEqual(r, {"2026-12-16": {}, "2026-12-18": {"BOVA11": [11.2, 11.4, 10.9, 11.0, 123]}})

    def test_sincronizacao_usa_o_guardado_e_baixa_so_o_que_falta(self) -> None:
        pedidos: list[list[str]] = []
        longo = [(str(d.date()), 10, 11, 9.8, 10.5 + i % 2 / 10, 5) for i, d in enumerate(pd.bdate_range("2026-10-01", "2026-12-11"))] + BASE
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(b3, "baixar_historico_fechado", lambda t, d: _yahoo(longo)), \
                mock.patch.object(cotahist, "guardados", lambda: {"2026-12-16": {"BOVA11": CERTO["2026-12-16"]}}), \
                mock.patch.object(cotahist, "baixar_dias", lambda dias: pedidos.append(list(dias)) or {"2026-12-17": {"BOVA11": CERTO["2026-12-17"]}}):
            status = b3.sincronizar_etfs_b3(("BOVA11", "B5P211"), pasta_out=Path(tmp))
            df = pd.read_csv(Path(tmp) / "BOVA11-1d.csv")
            relido = b3.carregar_etfs_b3_salvos(Path(tmp))["BOVA11"]
        self.assertEqual(pedidos, [["2026-12-17", "2026-12-18"]])
        self.assertEqual(df["close"].tolist()[-3:], [11.0, 11.2, 11.0])
        self.assertEqual(len(relido), len(df))
        self.assertIn("2 dias acertados", status["BOVA11"])

    def test_arquivo_guardado_cobre_os_defeitos_conhecidos(self) -> None:
        g = json.loads(cotahist.ARQUIVO.read_text(encoding="utf-8"))["dias"]
        for dia in ("2025-10-24", "2026-10-26", "2026-12-18", "2026-12-21"):
            self.assertEqual(sorted(g[dia]), ["BOVA11", "GOLD11", "IVVB11"])
        self.assertEqual(g["2026-10-26"]["BOVA11"][0], 169.0)
        self.assertEqual(g["2025-12-25"], {})
        self.assertGreater(sum(bool(v) for v in g.values()), 490)


if __name__ == "__main__":
    unittest.main()
