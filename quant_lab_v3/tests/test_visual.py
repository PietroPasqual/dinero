"""Aparência: letras legíveis, contraste nos dois temas, cores só nos tokens e a resposta contra o CDI em primeiro lugar."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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
        botao = re.search(r'id="applyAporteBtn"[^>]*>([^<]+)<', HTML).group(1).strip()
        self.assertIn(f"toque em “{botao}”", JS)
        self.assertIn(f"toque em <strong>{botao}</strong>", HTML)
        self.assertNotIn("“Calcular”", JS)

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

    def test_grafico_do_dinheiro_diz_a_conclusao(self) -> None:
        r = _rodar_js(["fmtBRL", "fraseDinheiro"], """return [[24.07, 30.22, 16, 25], [35.70, 30.23, 29, 25], [31.1, 30.23, 23, 25], [30.22, 30.22, 25, 25]]
            .map(([retPct, cdiPct, retLiq, cdiLiq]) => fraseDinheiro({retPct, cdiPct, retLiq, cdiLiq}, 10000));""")
        self.assertEqual([t.replace("\u00a0", " ") for t in r], [
            "No fim do período completo, a estratégia ficou R$ 615 abaixo do CDI, antes do imposto.",
            "No fim do período completo, a estratégia ficou R$ 547 acima do CDI, antes do imposto.",
            "No fim do período completo, a estratégia ficou R$ 87 acima do CDI, antes do imposto. Depois do imposto, ficou abaixo.",
            "No fim do período completo, a estratégia empatou com o CDI, antes do imposto."])

    def test_empate_usa_a_mesma_regra_do_titulo(self) -> None:
        r = _rodar_js(["fmtBRL", "fraseDinheiro"], """return [1e4, 1e5].map(c =>
            fraseDinheiro({retPct: 13.016, cdiPct: 13, retLiq: 10.786, cdiLiq: 10.8}, c));""")
        self.assertEqual(r, ["No fim do período completo, a estratégia empatou com o CDI, antes do imposto."] * 2)
        virou = _rodar_js(["fmtBRL", "fraseDinheiro"], "return fraseDinheiro({retPct: 31, cdiPct: 30, retLiq: 25.02, cdiLiq: 25}, 1e4);")
        self.assertTrue(virou.endswith("acima do CDI, antes do imposto. Depois do imposto, empatou."), virou)

    def test_valor_minimo_nao_vira_zero(self) -> None:
        r = _rodar_js(["fraseInvestido", "quantoCaiu"],
                      "return [fraseInvestido([0, 0.01], 0.02), quantoCaiu(-0.02), quantoCaiu(-6.81)];")
        self.assertIn("Em média, menos de 0,1% do total.", r[0])
        self.assertEqual(r[1:], ["menos de 0,1%", "-6,8%"])

    def test_grafico_do_investido_diz_a_conclusao(self) -> None:
        r = _rodar_js(["fraseInvestido"], "return [fraseInvestido([0, 0.4, 0.4, 0], 20.5), fraseInvestido([0, 0], 0)];")
        self.assertEqual(r, ["No período completo, teve dinheiro no ativo em 50% do tempo. Em média, 20,5% do total.",
                             "No período completo, não investiu no ativo em nenhum momento."])

    def test_ganhar_do_cdi_vem_com_aviso_forte(self) -> None:
        r = _rodar_js(["avisoPassado"], "return [avisoPassado(31.7, 25.7), avisoPassado(16.5, 25.7), avisoPassado(25.72, 25.7)];")
        self.assertIn("em geral não repetiu", r[0])
        self.assertEqual(r[1:], ["", ""])

    def _constancia(self, estrategia: list[float], cdi: list[float]) -> dict:
        return _rodar_js(["constancia"], f"return constancia({json.dumps(estrategia)}, {json.dumps(cdi)});")

    def test_constancia_separa_as_metades_e_os_melhores_dias(self) -> None:
        cdi = [100.0] * 101
        # Ganha 10% em um único dia da primeira metade e depois perde 0,1% por dia na segunda.
        eq = [100.0] * 20 + [110.0] * 31 + [110.0 * 0.999 ** k for k in range(1, 51)]
        r = self._constancia(eq, cdi)
        self.assertAlmostEqual(r["metades"][0], 10.0)
        self.assertAlmostEqual(r["metades"][1], (0.999 ** 50 - 1) * 100)
        self.assertAlmostEqual(r["semMelhores"], (eq[-1] / 1.1 / 100 - 1) * 100)

    def test_constancia_usa_o_cdi_no_lugar_dos_melhores_dias(self) -> None:
        cdi = [100 * 1.001 ** k for k in range(101)]
        r = self._constancia([c * (1.05 if k >= 10 else 1) for k, c in enumerate(cdi)], cdi)
        self.assertAlmostEqual(r["semMelhores"], 0.0)

    def test_constancia_precisa_de_dias_suficientes(self) -> None:
        self.assertIsNone(self._constancia([100.0] * 59, [100.0] * 59))

    def test_frase_da_constancia(self) -> None:
        r = _rodar_js(["fraseConstancia"], """return [{metades: [10.06, -1.9], semMelhores: -14.5}, {metades: [0.01, 2], semMelhores: 0.3}, null]
            .map(fraseConstancia);""")
        self.assertEqual(r[0], {"valor": "1 de 2", "texto": "Contra o CDI, antes do imposto: +10,1 p.p. na primeira metade e -1,9 p.p. "
                                "na segunda. Se nos 5 melhores dias tivesse rendido só o CDI, a diferença total seria de -14,5 p.p."})
        self.assertEqual(r[1]["valor"], "1 de 2")
        zero = _rodar_js(["fraseConstancia"], "return fraseConstancia({metades: [-0.02, 0.6], semMelhores: -4.8});")
        self.assertIn(" 0,0 p.p. na primeira metade", zero["texto"])
        self.assertEqual(r[2], {"valor": "—", "texto": "São poucos dias para dizer."})

    def test_aviso_conta_quando_a_vantagem_veio_de_uma_metade(self) -> None:
        r = _rodar_js(["avisoPassado"], """return [[10, -2], [-2, 10], [3, 3], [-1, -1]]
            .map(metades => avisoPassado(31, 25, {metades})).concat(avisoPassado(20, 25, {metades: [1, -1]}));""")
        self.assertIn("só venceu o CDI na primeira metade do período", r[0])
        self.assertIn("só venceu o CDI na segunda metade do período", r[1])
        for texto in r[2:4]:
            self.assertNotIn("metade", texto)
        self.assertEqual(r[4], "")

    def test_metade_sem_investir_e_explicada(self) -> None:
        r = _rodar_js(["constancia", "fraseConstancia", "avisoPassado"], """
            const cdi = Array(101).fill(100), eq = cdi.map((v, i) => i < 60 ? 100 : 105), pos = cdi.map((v, i) => i < 55 ? 0 : 0.5);
            const c = constancia(eq, cdi, pos), d = constancia(eq, cdi, pos.map(() => 0.5));
            return [c.investiu, d.investiu, fraseConstancia(c).texto, avisoPassado(31, 25, c), fraseConstancia(d).texto, avisoPassado(31, 25, d)];""")
        self.assertEqual(r[:2], [[False, True], [True, True]])
        self.assertIn("Na primeira metade, ela não investiu no ativo.", r[2])
        self.assertIn("a vantagem veio só da segunda metade do período: na primeira, ela não investiu no ativo.", r[3])
        self.assertNotIn("não investiu", r[4] + r[5])

    def test_arquivo_do_usuario_fala_em_barras(self) -> None:
        r = _rodar_js(["fraseConstancia"], "return fraseConstancia({metades: [1, 2], semMelhores: 0.3}, true).texto;")
        self.assertIn("Se nas 5 melhores barras tivesse", r)

    def test_queda_diz_se_ja_voltou_ao_topo(self) -> None:
        r = _rodar_js(["dataBr", "quandoVoltou"], """const d = ['2025-01-01', '2025-01-02', '2025-01-03'];
            return [quandoVoltou([0, -5, 0], d), quandoVoltou([0, -5, -1], d), quandoVoltou([0, 0, 0], d)];""")
        self.assertEqual(r, [" Voltou ao ponto mais alto em 03/01/2025.", " Ainda não voltou ao ponto mais alto.", ""])
        barra = _rodar_js(["dataBr", "quandoVoltou"], "return quandoVoltou([0, -5, 0], ['1', '2', '3']);")
        self.assertEqual(barra, " Voltou ao ponto mais alto na barra 3.")

    def test_estrategias_tem_nome_simples_e_o_tecnico_ao_lado(self) -> None:
        bloco = re.search(r'(?s)<select id="strategySelect">.*?</select>', HTML).group(0)
        opcoes = re.findall(r'<option value="(\w+)">([^<]+)</option>', bloco)
        self.assertEqual(len(opcoes), 8)
        for chave, texto in opcoes:
            self.assertRegex(texto, r"^[^()]+ \([^()]+\)$", chave)
        nomes = _rodar_js(["nomeEstrategia"], f"return {json.dumps([t for _, t in opcoes])}.map(nomeEstrategia);")
        self.assertEqual(len(set(nomes)), 8)
        for nome in nomes:
            self.assertNotRegex(nome, r"[()]|Vol-Target|Momentum|CPPI|Donchian|Z-Score")

    def test_sem_investir_em_nenhuma_metade(self) -> None:
        r = _rodar_js(["fraseConstancia"], "return fraseConstancia({metades: [0, 0], semMelhores: 0, investiu: [false, false]}).texto;")
        self.assertIn("Ela não investiu no ativo em nenhuma das metades.", r)
        self.assertNotIn("Na primeira metade, ela", r)

    def test_opcoes_avancadas_ficam_recolhidas(self) -> None:
        extras = re.search(r'(?s)<details class="mais-camadas".*?</details>', HTML).group(0)
        self.assertEqual(re.findall(r'data-ov="(\w+)"', extras), ["bb", "donchian", "riskwall", "volcone"])
        self.assertIn('<details class="origem"', HTML)

    def test_pagina_nao_pula_ao_carregar(self) -> None:
        self.assertIn("#splash:not(.done) ~ * { visibility: hidden; }", CSS)
        self.assertIn("if (document.querySelector('#splash:not(.done)')) return;", HTML)

    def test_resposta_vem_antes_do_grafico(self) -> None:
        self.assertLess(HTML.index('id="plainVerdict"'), HTML.index('id="mainCanvas"'))
        self.assertLess(HTML.index('id="mainCanvas"'), HTML.index('class="mkt-strip"'))


if __name__ == "__main__":
    unittest.main()
