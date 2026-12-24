"""Aparência: letras legíveis, contraste nos dois temas, cores só nos tokens e a resposta contra o CDI em primeiro lugar."""

from __future__ import annotations

import inspect
import itertools
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab import gates
from quant_lab.view_export import _extract_gates_summary
from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")
CSS = re.search(r"(?s)<style>(.*?)</style>", HTML).group(1)
JS = HTML[HTML.index("const EMBEDDED_DATA"):]


def _tokens(seletor: str) -> dict[str, str]:
    blocos = re.findall(rf"(?ms)^{re.escape(seletor)} \{{(.*?)\}}", CSS)
    return dict(re.findall(r"--([\w-]+):\s*([^;]+);", blocos[0])) if len(blocos) == 1 else {}


ESCURO = _tokens(":root")
TEMAS = {"escuro": ESCURO, "claro": {**ESCURO, **_tokens("body.light-theme")}}


def _luz(cor: str) -> float:
    canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in canais)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(a: str, b: str) -> float:
    claro, escuro = sorted((_luz(a), _luz(b)), reverse=True)
    return (claro + 0.05) / (escuro + 0.05)


# Machado, Oliveira e Fernandes (2009): como cada cor chega a quem tem daltonismo total de vermelho ou de verde.
DALTONISMO = {
    "vermelho": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "verde": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
}


def _oklab(cor: str, visao: str | None) -> tuple[float, float, float]:
    rgb = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    if visao:
        r, g, b = (min(1.0, max(0.0, m[0] * r + m[1] * g + m[2] * b)) for m in DALTONISMO[visao])
    l, m, s = (c ** (1 / 3) for c in (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
                                      0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
                                      0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _distancia(a: str, b: str, visao: str | None = None) -> float:
    return 100 * sum((x - y) ** 2 for x, y in zip(_oklab(a, visao), _oklab(b, visao))) ** 0.5


class TestLeitura(unittest.TestCase):
    def test_texto_tem_contraste_nos_dois_temas(self) -> None:
        for tema, t in TEMAS.items():
            for texto in ("text", "muted", "accent", "bull", "bear", "aviso"):
                for fundo in ("bg", "panel", "panel-2"):
                    self.assertGreaterEqual(_contraste(t[texto], t[fundo]), 4.5, f"{tema}: {texto} em {fundo}")
            for texto, fundo in (("on-fill", "fill"), ("bull", "ok-bg"), ("bear", "bad-bg"), ("aviso", "aviso-bg"), ("text", "sel-bg"), ("accent", "sel-bg"), ("bull", "sel-bg"), ("bear", "sel-bg")):
                self.assertGreaterEqual(_contraste(t[texto], t[fundo]), 4.5, f"{tema}: {texto} em {fundo}")

    def test_cor_do_texto_dos_controles_vem_dos_tokens_testados(self) -> None:
        for regra in (
            ".btn.active, .mini-btn.active, .tf-btn.active { color: var(--on-fill); background: var(--fill);",
            ".pos { color: var(--bull); }", ".neg { color: var(--bear); }",
            ".gate-ok, .b3-badge.isento { color: var(--bull); background: var(--ok-bg); }",
            ".gate-fail { color: var(--bear); background: var(--bad-bg); }",
            ".b3-badge { color: var(--accent); background: var(--sel-bg); }",
            "select:hover, .btn:hover, .mini-btn:hover, .pill:hover { border-color: var(--accent); }",
        ):
            self.assertIn(regra, CSS)

    def test_series_do_grafico_aparecem_nos_dois_temas(self) -> None:
        for tema, t in TEMAS.items():
            for serie in ("serie", "cdi", "amber", "purple", "sky"):
                self.assertGreaterEqual(_contraste(t[serie], t["panel"]), 3, f"{tema}: {serie}")

    def test_poucos_tamanhos_de_letra_e_nenhum_miudo(self) -> None:
        escala = {k: v for k, v in ESCURO.items() if re.fullmatch(r"t\d", k)}
        self.assertLessEqual(len(escala), 6)
        self.assertGreaterEqual(min(float(v.removesuffix("px")) for v in escala.values()), 13)
        for valor in re.findall(r"font(?:-size)?:\s*([^;}\"]+)", CSS + HTML[:HTML.index("const EMBEDDED_DATA")].split("</style>")[1]):
            self.assertRegex(valor, r"^(var\(--t\d\)|inherit)$")

    def test_cores_so_nos_tokens(self) -> None:
        fora = re.sub(r"(?ms)^(:root|body\.light-theme) \{.*?\}", "", CSS)
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b(?=[^{}]*\})|rgba?\(", fora), [])
        self.assertEqual(re.findall(r"'#[0-9a-fA-F]{6}'|rgba?\(\d", JS), [])

    def test_fontes_citadas_sao_carregadas(self) -> None:
        link = re.search(r'fonts\.googleapis\.com/css2\?([^"]+)"', HTML).group(1).replace("+", " ")
        for fonte in set(re.findall(r"'([A-Z][\w ]+)'", " ".join(re.findall(r"font-family:([^;}]+)|--fonte:([^;]+)", CSS)[0]))):
            self.assertIn(f"family={fonte}:", link)
        self.assertNotIn("JetBrains", HTML)

    def test_movimento_reduzido_e_foco_visivel(self) -> None:
        self.assertIn("@media (prefers-reduced-motion: reduce)", CSS)
        self.assertRegex(CSS, r":focus-visible \{ outline:")


class TestEntendimento(unittest.TestCase):
    def test_nada_de_sigla_solta_nos_precos_do_dia(self) -> None:
        for nome in ("Abertura", "Máxima", "Mínima", "Fechamento"):
            self.assertIn(f"<span>{nome}</span>", HTML)

    def test_explicacao_nao_depende_do_mouse(self) -> None:
        self.assertNotIn('class="tip"', HTML)

    def test_cada_estrategia_tem_explicacao(self) -> None:
        select = re.search(r'(?s)<select id="strategySelect".*?</select>', HTML).group(0)
        textos = re.search(r"(?ms)^const ESTRATEGIA_TEXTO = \{(.*?)^\};", HTML).group(1)
        for valor in re.findall(r'<option value="(\w+)"', select):
            self.assertRegex(textos, rf"(?m)^  {valor}: '[^']{{40,}}'")

    def _resposta(self, estrategia: float, cdi: float, segurar: float) -> dict:
        d = json.dumps({"estrategia": estrategia, "cdi": cdi, "segurar": segurar})
        return _rodar_js(["respostaCdi"], f"return respostaCdi({d});")

    def test_resposta_compara_com_o_cdi_depois_do_imposto(self) -> None:
        self.assertEqual(self._resposta(21.33, 25.74, -56.91)["titulo"], "A estratégia rendeu menos que o CDI")
        self.assertEqual(self._resposta(30, 25.74, 80)["titulo"], "A estratégia rendeu mais que o CDI")
        self.assertEqual(self._resposta(25.77, 25.74, 80)["titulo"], "A estratégia empatou com o CDI")
        self.assertEqual(self._resposta(-3, 25.74, 80)["titulo"], "A estratégia perdeu dinheiro")
        corpo = re.search(r"(?ms)^function renderResposta\(.*?^\}$", HTML).group(0)
        for campo in ("m.retLiq", "m.cdiLiq", "m.bhLiq"):
            self.assertIn(campo, corpo)

    def test_barras_comecam_do_zero_e_a_maior_ocupa_tudo(self) -> None:
        r = self._resposta(20, 25, -50)["larguras"]
        self.assertAlmostEqual(r["cdi"], 100)
        self.assertAlmostEqual(r["estrategia"], 96)
        self.assertAlmostEqual(r["segurar"], 40)

    def test_teste_4_so_passa_abaixo_da_regua_de_bonferroni(self) -> None:
        base = {"g1_ok": False, "g2_ok": False, "g3_ok": False, "g4_ok": True, "g4_p": 0.0495}
        r = _rodar_js(["testesGates"], f"""const b = {json.dumps(base)};
            return [testesGates({{...b, bonferroni_passed: false}}), testesGates({{...b, bonferroni_passed: true}})];""")
        self.assertEqual(r, [[False, False, False, False], [False, False, False, True]])

    def test_aprovacao_exige_a_regua_de_bonferroni(self) -> None:
        r = _rodar_js(["statusGates"], """return [false, true].map(b =>
            statusGates({interval: '1d', overall: true, bonferroni_passed: b}).aprovada);""")
        self.assertEqual(r, [False, True])

    def test_nota_dos_testes_fala_da_rodada_e_nao_de_hoje(self) -> None:
        nota = _rodar_js(["notaTentativas"], "return notaTentativas({tests_on_symbol: 1, bonferroni_alpha: 0.05});")
        self.assertIn("Nesta rodada, a conta era de 1 teste neste ativo.", nota)
        varios = _rodar_js(["notaTentativas"], "return notaTentativas({tests_on_symbol: 16, bonferroni_alpha: 0.003125});")
        self.assertIn("Nesta rodada, a conta era de 16 testes neste ativo.", varios)
        self.assertNotIn("teste nº", nota + varios)
        self.assertIn("exigia p menor que 0,05000", nota)
        self.assertNotIn("hoje", nota)
        self.assertIn("conta também os testes planejados no mesmo lote", nota)

    def test_avisos_so_citam_botoes_que_existem(self) -> None:
        aviso = _rodar_js(["outroAtivo"], "return outroAtivo({asset: null}, 'BTCBRL', null);")
        botao = re.search(r'id="applyAporteBtn"[^>]*>([^<]+)<', HTML).group(1).strip()
        self.assertIn(f"“{botao}”", aviso)

    def test_dinheiro_parado_sem_selic_nao_e_chamado_de_cdi(self) -> None:
        textos = re.search(r"(?ms)^const ESTRATEGIA_TEXTO = \{.*?^\};", HTML).group(0).replace("const ", "globalThis.")
        r = _rodar_js(["textoEstrategia", "legendaAlocacao"], textos + """
            return [Object.keys(ESTRATEGIA_TEXTO).map(e => textoEstrategia(e, false)).concat(legendaAlocacao(false)),
                    [textoEstrategia('vol_target_cdi_br', true), legendaAlocacao(true)]];""")
        for texto in r[0]:
            self.assertNotRegex(texto, r"(fica|espera|volta para|Verde:|Deixa pelo menos 80%|Fica) (no|o) CDI")
        self.assertEqual(r[1], ["Compra só quando o preço está acima da média de 100 dias. Quanto mais o preço balança, "
                                "menos dinheiro ela arrisca. O resto fica no CDI.", "Azul: no ativo. Verde: no CDI."])

    def test_dia_da_pior_queda(self) -> None:
        r = _rodar_js(["dataBr", "quandoCaiu"], "return [quandoCaiu(0, '2025-01-01'), quandoCaiu(-5, '2025-10-15'), quandoCaiu(-5, '17')];")
        self.assertEqual(r, ["Sem queda no período", "Em 15/10/2025, contando do ponto mais alto até ali",
                             "Na barra 17, contando do ponto mais alto até ali"])

    def test_resposta_vem_antes_do_grafico(self) -> None:
        self.assertLess(HTML.index('id="plainVerdict"'), HTML.index('id="mainCanvas"'))
        self.assertLess(HTML.index('id="mainCanvas"'), HTML.index('class="mkt-strip"'))


class TestMotivoDaReprovacao(unittest.TestCase):
    """O painel mostra a régua do GUIA.md e do AGENTS.md que cada teste não alcançou."""

    BASE = {"g1_ok": False, "g1_pf": 1.3, "g1_plato": 80.0, "g2_ok": False, "g2_p": 0.03,
            "g3_ok": False, "g3_pf": 1.2, "g3_ret": 44.83, "g3_trades": 40, "g3_cdi": 35.63, "g3_bh": 44.02, "g3_mix": 20.0,
            "g4_ok": False, "g4_p": 0.2, "bonferroni_alpha": 0.00625, "bonferroni_passed": False}

    def _faltou(self, **campos) -> list[str]:
        return self._faltou_em([campos])[0]

    def _faltou_em(self, rodadas: list[dict]) -> list[list[str]]:
        reguas = re.search(r"(?m)^const REGUAS = .*?;$", HTML).group(0).replace("const REGUAS", "globalThis.REGUAS")
        gs = json.dumps([{**self.BASE, **campos} for campos in rodadas])
        return _rodar_js(["testesGates", "faltouNosTestes"], f"{reguas} return {gs}.map(faltouNosTestes);")

    def test_reguas_do_painel_sao_as_do_motor(self) -> None:
        r = json.loads(re.sub(r"(\w+):", r'"\1":', re.search(r"(?m)^const REGUAS = (.*?);$", HTML).group(1)))
        minimo = inspect.signature(gates.run_four_gates).parameters["min_oos_trades"].default
        self.assertEqual(r, {"g1Pf": gates.G1_MIN_PF, "g1Plato": gates.G1_MIN_PLATEAU * 100, "g2P": gates.G2_ALPHA,
                             "g3Pf": gates.G3_MIN_PF, "g3Operacoes": minimo, "g4P": gates.G4_ALPHA})

    def test_poucas_operacoes_aparecem_mesmo_quando_rendeu_mais(self) -> None:
        self.assertEqual(self._faltou(g3_trades=2)[2], "ter pelo menos 30 operações")

    def test_lista_todas_as_reguas_que_faltaram_no_teste_3(self) -> None:
        self.assertEqual(self._faltou(g3_trades=5, g3_pf=0.883, g3_ret=10.0)[2],
                         "ter pelo menos 30 operações, lucro ÷ perda de 1,05 (foi 0,88), render mais que o CDI, "
                         "render mais que só segurar e render mais que a carteira parada")

    def test_ultimo_motivo_com_virgula_decimal_tambem_leva_e(self) -> None:
        self.assertEqual(self._faltou(g3_trades=21, g3_pf=0.883)[2],
                         "ter pelo menos 30 operações e lucro ÷ perda de 1,05 (foi 0,88)")

    def test_prejuizo_sem_comparacao_gravada(self) -> None:
        self.assertEqual(self._faltou(g3_ret=-3.0, g3_cdi=None, g3_bh=None, g3_mix=None)[2], "ter lucro")

    def test_treino_e_sorte(self) -> None:
        f = self._faltou(g1_pf=1.112, g1_plato=33.3)
        self.assertEqual(f[0], "lucro ÷ perda de 1,15 e 40% dos ajustes com lucro")
        self.assertEqual(f[1], "ficar abaixo de 1%")
        self.assertEqual(f[3], "ficar abaixo de 0,625%")

    def test_regua_do_teste_4_nunca_passa_de_5_por_cento(self) -> None:
        self.assertEqual(self._faltou(bonferroni_alpha=0.2)[3], "ficar abaixo de 5%")

    def test_teste_que_passou_nao_tem_motivo_e_reprovado_sempre_tem(self) -> None:
        self.assertEqual(self._faltou(g1_ok=True, g2_ok=True, g3_ok=True, g4_ok=True, bonferroni_passed=True), ["", "", "", ""])
        self.assertTrue(all(self._faltou()))

    def test_todas_as_rodadas_gravadas_tem_motivo(self) -> None:
        rodadas = _extract_gates_summary()
        for (chave, g), motivos in zip(rodadas.items(), self._faltou_em(list(rodadas.values()))):
            passou = [g["g1_ok"], g["g2_ok"], g["g3_ok"], g["g4_ok"] and g["bonferroni_passed"]]
            self.assertEqual([not m for m in motivos], passou, chave)


class TestGraficos(unittest.TestCase):
    def test_linhas_do_mesmo_grafico_se_distinguem_com_daltonismo(self) -> None:
        juntas = (("serie", "cdi", "amber"), ("text", "sky", "purple", "amber"), ("candle-alta", "candle-baixa"))
        for tema, t in TEMAS.items():
            for grupo in juntas:
                for a, b in itertools.combinations(grupo, 2):
                    self.assertGreaterEqual(_distancia(t[a], t[b]), 15, f"{tema}: {a} e {b}")
                    for visao in DALTONISMO:
                        self.assertGreaterEqual(_distancia(t[a], t[b], visao), 8, f"{tema}, {visao}: {a} e {b}")

    def test_linha_de_preco_nao_usa_a_cor_da_estrategia(self) -> None:
        corpo = re.search(r"(?ms)^function renderMainPane\(.*?^\}$", HTML).group(0)
        self.assertIn("drawLine(ctx, ohlc.c, start, end, plotW, plotH, minP, maxP, cor('text')", corpo)

    def test_os_tres_graficos_tem_datas(self) -> None:
        for nome in ("renderMainPane", "renderEquityPane", "renderAllocPane"):
            corpo = re.search(rf"(?ms)^function {nome}\(.*?^\}}$", HTML).group(0)
            self.assertIn("drawDatas(ctx, h, plotW, start, end);", corpo, nome)

    def test_dinheiro_mostra_o_valor_das_tres_linhas_no_dia(self) -> None:
        for ident in ("eqDia", "eqEstrategia", "eqCdi", "eqSegurar", "allocDia"):
            self.assertEqual(HTML.count(f'id="{ident}"'), 1, ident)

    def test_texto_do_dia_apontado(self) -> None:
        r = _rodar_js(["dataBr", "fmtPct", "noDia", "textoAlocacao"], """return [
            textoAlocacao('alloc', '2026-11-07', 0.302, -1), textoAlocacao('dd', '2025-10-15', 0, -5.634),
            textoAlocacao('dd', '2025-10-15', 0, 0), textoAlocacao('dd', '2025-10-15', 0, -0.001), textoAlocacao('alloc', '17', 1, 0)];""")
        self.assertEqual(r, ["Em 07/11/2026: 30% investido", "Em 15/10/2025: 5,63% abaixo do ponto mais alto",
                             "Em 15/10/2025: no ponto mais alto", "Em 15/10/2025: no ponto mais alto", "Na barra 17: 100% investido"])

    def test_linhas_sem_pontas_falsas(self) -> None:
        corpo = re.search(r"(?ms)^function drawLine\(.*?^\}$", HTML).group(0)
        self.assertIn("ctx.lineJoin = 'round';", corpo)

    def test_niveis_de_risco_tem_nome_quando_cabem(self) -> None:
        r = _rodar_js(["cabemRotulos"], "return [cabemRotulos([40, 80, 120, 160], 14), cabemRotulos([40, 48, 56, 64], 14), cabemRotulos([90], 14)];")
        self.assertEqual(r, [True, False, True])

    def test_marca_do_eixo_da_lugar_ao_preco_atual(self) -> None:
        corpo = re.search(r"(?ms)^function drawGridY\(.*?^\}$", HTML).group(0)
        self.assertIn("Math.abs(y - livre) >= 16", corpo)
        principal = re.search(r"(?ms)^function renderMainPane\(.*?^\}$", HTML).group(0)
        self.assertIn("ultimo >= minP && ultimo <= maxP", principal)

    def test_etiqueta_da_compra_fica_fora_da_area_dos_precos(self) -> None:
        principal = re.search(r"(?ms)^function renderMainPane\(.*?^\}$", HTML).group(0)
        self.assertNotIn("PAD_T + 22", principal)
        self.assertGreater(principal.index("Sua compra"), principal.index("drawDatas("))

    def test_fundo_azul_segue_o_que_o_tutorial_promete(self) -> None:
        self.assertIn("quanto mais forte, maior a parte em risco", HTML)
        principal = re.search(r"(?ms)^function renderMainPane\(.*?^\}$", HTML).group(0)
        self.assertIn("ctx.globalAlpha = 0.08 + pos[start + i] * 0.16;", principal)

    def test_legenda_repete_o_tracejado_do_grafico(self) -> None:
        for token in ("cdi", "muted"):
            self.assertIn(f'<span class="legend-dot tracejada" style="color:var(--{token})">', HTML)

    def _marcas(self, menor: float, maior: float, n: int) -> dict:
        return _rodar_js(["marcasEixo"], f"return marcasEixo({menor}, {maior}, {n});")

    def test_eixo_usa_valores_redondos_dentro_do_grafico(self) -> None:
        self.assertEqual(self._marcas(206866, 716121, 5)["valores"], [300000, 400000, 500000, 600000, 700000])
        self.assertEqual(self._marcas(3200, 13900, 4)["valores"], [4000, 6000, 8000, 10000, 12000])
        self.assertEqual(self._marcas(0, 100, 2)["valores"], [0, 50, 100])

    def test_eixo_tem_marcas_em_qualquer_escala(self) -> None:
        for menor, maior in ((5.61, 5.72), (0.0001, 0.00013), (-34.8, 0), (99, 101), (9990, 10010)):
            for n in (2, 3, 5):
                v = self._marcas(menor, maior, n)["valores"]
                self.assertTrue(2 <= len(v) <= 9, (menor, maior, n, v))
                self.assertTrue(all(menor - 1e-9 <= x <= maior + 1e-9 for x in v))

    def test_casas_do_eixo_bastam_para_o_passo(self) -> None:
        self.assertEqual(_rodar_js(["casasDoPasso"], "return [2000, 1, 0.5, 0.2, 0.05, 0.001].map(casasDoPasso);"), [0, 0, 1, 1, 2, 3])

    def test_dias_vizinhos_nao_se_sobrepoem_nem_deixam_fresta(self) -> None:
        for largura in (278, 877):
            r = _rodar_js(["faixasDeDias"], f"return faixasDeDias(730, {largura}, 2, i => i < 700 || i === 715);")
            for (_, x, w), (_, x2, _w2) in zip(r[:-2], r[1:-1]):
                self.assertAlmostEqual(x + w, x2)
            self.assertGreaterEqual(r[-1][2], 0.5)
            self.assertEqual(r[-1][0], 715)


class TestAbas(unittest.TestCase):
    def test_abas_dizem_qual_esta_aberta(self) -> None:
        self.assertIn('<div class="tabs" role="tablist"', HTML)
        abas = re.findall(r'<button id="(\w+)" class="tab-btn[^"]*" role="tab" aria-selected="(\w+)" aria-controls="(\w+)" data-tab="(\w+)"([^>]*)>', HTML)
        self.assertEqual(len(abas), 5)
        self.assertEqual([a[1] for a in abas], ["true"] + ["false"] * 4)
        for ident, _, controla, alvo, _ in abas:
            self.assertEqual(controla, alvo)
            self.assertRegex(HTML, rf'<div id="{alvo}"[^>]*role="tabpanel" aria-labelledby="{ident}"')


if __name__ == "__main__":
    unittest.main()
