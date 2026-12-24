"""Tradução dos resultados para português simples, pensada para quem nunca operou.

Nada aqui calcula métrica nova nem estima nada: só lê o que o motor e os Gates já
calcularam e explica em palavras, com um semáforo (🟢 / 🟡 / 🔴) e o próximo passo.
"""

from __future__ import annotations

from .gates import G1_MIN_PF, G1_MIN_PLATEAU, G2_ALPHA, G3_MIN_PF, G4_ALPHA, vantagem_minima_detectavel

VERDE, AMARELO, VERMELHO = "🟢", "🟡", "🔴"

GLOSSARIO: dict[str, str] = {
    "estrategia": "Uma regra fixa que diz quando comprar e quando vender (ex.: 'compre quando o preço "
    "romper a máxima dos últimos 20 candles'). O laboratório testa se essa regra teria dado dinheiro.",
    "backtest": "Simulação da estratégia no passado, como se você tivesse seguido a regra à risca. "
    "Um backtest bonito sozinho NÃO prova nada: é fácil achar uma regra que funcionou no passado por sorte.",
    "candle": "Um 'tijolinho' de preço de um período (ex.: 4 horas) com abertura, máxima, mínima e fechamento.",
    "profit_factor": "Quanto a estratégia ganhou para cada 1 que perdeu. 1,00 = empatou; 1,20 = ganhou 1,20 "
    "para cada 1,00 perdido; abaixo de 1 = perdeu dinheiro.",
    "retorno": "Quanto o dinheiro cresceu ou encolheu no período, já descontando taxas.",
    "buy_and_hold": "Comparação mais simples possível: comprar a moeda no primeiro dia e não fazer mais nada. "
    "Se a estratégia não bate isso, ela só dá trabalho e paga taxas à toa.",
    "drawdown": "A maior queda do seu saldo a partir de um pico. -30% quer dizer que em algum momento você viu "
    "R$ 1.000 virarem R$ 700. É a métrica que mais testa os nervos de quem opera.",
    "taxas": "O que a corretora cobra a cada compra/venda, mais a diferença de preço na execução (slippage). "
    "Estratégias que operam muito podem perder tudo só em taxas.",
    "dentro_da_amostra": "O trecho do passado usado para escolher os parâmetros da estratégia (60% iniciais). "
    "Ir bem aqui é o mínimo, não é prova.",
    "fora_da_amostra": "O trecho que a estratégia nunca viu durante o ajuste (walk-forward). É o teste "
    "mais honesto: simula usar a regra no futuro.",
    "plato": "Se várias combinações de parâmetros parecidas também dão lucro, a ideia é robusta (um platô). "
    "Se só uma combinação exata funciona, provavelmente é sorte (um pico isolado).",
    "permutacao": "O laboratório embaralha os candles centenas de vezes, criando mercados falsos sem padrão "
    "nenhum, e roda a estratégia neles. Se ela vai igual de bem no mercado falso, o 'padrão' era ilusão.",
    "p_value": "A fração dos mercados falsos (embaralhados) em que a estratégia foi tão boa quanto no real. "
    "p = 0,30 quer dizer que em 30% dos mercados aleatórios ela foi igual ou melhor: não serve. "
    "Quanto menor, melhor.",
    "bonferroni": "Quanto mais estratégias você testa no mesmo ativo, maior a chance de uma passar por pura "
    "sorte. Por isso a régua do p-value fica mais exigente a cada teste novo no mesmo ativo.",
    "paper_trading": "Operar com dinheiro de mentira (dry_run), em tempo real, para ver se a estratégia se "
    "comporta como no teste. Obrigatório por pelo menos 2 semanas antes de qualquer dinheiro real.",
    "spot": "Comprar a moeda de verdade. Você só ganha se o preço subir (ou fica em caixa). Não tem "
    "alavancagem nem liquidação: é o jeito mais seguro para começar.",
    "futuros": "Contratos que permitem apostar na queda e usar alavancagem. Alavancagem multiplica ganhos E "
    "perdas e pode zerar a conta. Não recomendado para iniciantes.",
    "alavancagem": "Operar com mais dinheiro do que você tem, emprestado. Com 5x, uma queda de 20% zera a conta.",
    "funding": "Taxa paga a cada 8h por quem mantém posição em futuros perpétuos. Não existe no spot.",
    "cdi": "Taxa de referência da renda fixa líquida no Brasil (próxima à Selic). No paradigma brasileiro do Dinero, "
    "todo real que não está em um ativo de risco rende CDI — e qualquer estratégia precisa superar o CDI para valer o risco.",
    "excesso_cdi": "Quanto a estratégia rendeu acima (ou abaixo) de simplesmente deixar o dinheiro em Tesouro Selic / CDB 100% CDI.",
    "vol_target": "Alvo de volatilidade: em vez de entrar 100% ou 0%, o sistema ajusta o tamanho da posição inversamente à "
    "volatilidade do ativo e deixa o restante rendendo CDI. Muito usado por fundos multimercado quantitativos no Brasil.",
    "core_satelite": "Carteira com núcleo estrutural em Renda Fixa (CDI) e uma fatia menor (satélite) em risco/câmbio, "
    "rebalanceada apenas quando o peso desvia além de uma banda.",
    "cppi": "Constant Proportion Portfolio Insurance: seguro de carteira que define um piso de proteção na Selic (ex.: 92%–95% "
    "do pico) e só aloca o colchão excedente em ativos de risco.",
    "paridade_risco": "Divide o orçamento de risco entre ativos inversamente à volatilidade de cada um, evitando que um ativo "
    "muito volátil (como BTC) domine sozinho o risco da carteira.",
    "ir_regressivo": "Tabela oficial de Imposto de Renda da Renda Fixa no Brasil: 22,5% (até 180 dias), 20% (181 a 360), "
    "17,5% (361 a 720) e 15% (acima de 720 dias).",
}


def glossario(termo: str = "") -> dict[str, str]:
    """Retorna um termo do glossário (busca tolerante) ou o glossário inteiro."""
    if not termo:
        return dict(GLOSSARIO)
    chave = (
        termo.lower().strip().replace(" ", "_").replace("-", "_")
        .replace("ã", "a").replace("á", "a").replace("ç", "c").replace("é", "e").replace("ô", "o")
    )
    encontrados = {k: v for k, v in GLOSSARIO.items() if chave in k or k in chave}
    return encontrados or {"nao_encontrado": f"Termo '{termo}' não está no glossário. Termos: {', '.join(GLOSSARIO)}."}


# ── Formatação ────────────────────────────────────────────────────────────────

def _num(x: float, casas: int = 1) -> str:
    return f"{x:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(x: float) -> str:
    return f"{'+' if x > 0 else ''}{_num(x)}%"


def _moeda(currency: str | None) -> str:
    return "R$" if (currency or "").upper() == "BRL" else "US$"


# ── Backtest simples ──────────────────────────────────────────────────────────

def explain_backtest(metrics: dict, initial_capital: float = 1000.0) -> dict:
    """Explica um backtest simples (sem Gates)."""
    m = _moeda(metrics.get("currency"))
    ret = float(metrics.get("total_return_pct", 0.0))
    bh = metrics.get("buy_and_hold_return_pct")
    dd = float(metrics.get("max_drawdown_pct", 0.0))
    fees = float(metrics.get("total_fees_pct", 0.0))
    trades = int(metrics.get("closed_trades", 0))
    final = float(metrics.get("final_capital", initial_capital))

    frases = [f"Começando com {m} {_num(initial_capital, 0)}, você terminaria com {m} {_num(final, 0)} ({_pct(ret)})."]
    bateu_bh = None
    if bh is not None:
        bateu_bh = ret > float(bh)
        frases.append(
            f"Só comprar e segurar a moeda daria {_pct(float(bh))}: a estratégia "
            + ("foi MELHOR que não fazer nada." if bateu_bh else "foi PIOR que não fazer nada.")
        )
    cdi_bm = float(metrics.get("cdi_benchmark_return_pct", 0.0) or 0.0)
    if cdi_bm > 0.0:
        exc_cdi = float(metrics.get("excess_return_vs_cdi_pct", ret - cdi_bm))
        pct_cdi = float(metrics.get("pct_of_cdi", 0.0))
        frases.append(
            f"Referência brasileira (CDI/Selic no período): {_pct(cdi_bm)}. "
            f"A estratégia entregou {_num(pct_cdi, 1)}% do CDI ({_pct(exc_cdi)} de excesso)."
        )
        frases.append(f"No pior momento, o saldo chegou a cair {_num(abs(dd))}% a partir de um pico.")
    frases.append(f"Foram {trades} operações, e as taxas consumiram {_num(fees)}% do capital.")

    if ret > 0 and bateu_bh is not False:
        semaforo = AMARELO
        resumo = "Resultado positivo no passado, mas isso ainda não prova nada."
    elif ret > 0:
        semaforo = VERMELHO
        resumo = "Lucrou, mas menos do que só segurar a moeda: não compensa o trabalho e o risco."
    elif bateu_bh:
        semaforo = VERMELHO
        resumo = "Perdeu dinheiro, ainda que menos do que só segurar a moeda. Perder menos ainda é perder."
    else:
        semaforo = VERMELHO
        resumo = "Perdeu dinheiro e foi pior do que só segurar a moeda."

    if metrics.get("liquidated"):
        semaforo = VERMELHO
        resumo = "A conta foi LIQUIDADA: com essa alavancagem, um movimento contra a posição zerou o saldo."

    return {
        "semaforo": semaforo,
        "resumo": resumo,
        "explicacao": frases,
        "proximo_passo": "Um backtest simples pode ter dado certo por sorte. Antes de qualquer conclusão, "
        "rode os 4 Gates (run_validation_gates).",
        "pode_operar_dinheiro_real": False,
    }


# ── 4 Gates ───────────────────────────────────────────────────────────────────

def explain_gates(report: dict, bonferroni_alpha: float | None = None, tests_on_symbol: int | None = None,
                  *, demo: bool = False, planejados: int = 1) -> dict:
    """Explica um relatório dos 4 Gates em português simples, gate por gate."""
    wf = report.get("gate3_wf_metrics", {}) or {}
    m = _moeda(wf.get("currency"))
    regra_antiga = "gate3_min_trades" not in report  # teste feito antes da regra de mínimo de operações
    min_trades = int(report.get("gate3_min_trades", 30))
    trades = int(wf.get("closed_trades", 0))
    ret = float(wf.get("total_return_pct", 0.0))
    bh = wf.get("buy_and_hold_return_pct")
    dd = float(wf.get("max_drawdown_pct", 0.0))

    g1, g2, g3, g4 = (bool(report.get(f"gate{i}_passed")) for i in (1, 2, 3, 4))
    pf1 = float(report.get("gate1_in_sample_pf", 0.0))
    plateau = float(report.get("gate1_plateau_ratio_pct", 0.0))
    p2 = float(report.get("gate2_p_value", 1.0))
    pf3 = float(report.get("gate3_wf_pf", 0.0))
    p4 = float(report.get("gate4_wf_p_value", 1.0))
    alpha = float(bonferroni_alpha) if bonferroni_alpha is not None else G4_ALPHA

    # Gate 1
    if g1:
        t1 = f"Ganhou {_num(pf1, 2)} para cada 1 perdido e {_num(plateau, 0)}% das variações de parâmetros também lucraram."
    elif pf1 >= G1_MIN_PF:
        t1 = (f"Até lucrou ({_num(pf1, 2)} para cada 1 perdido), mas só {_num(plateau, 0)}% das variações de "
              f"parâmetros lucraram (precisa {_num(G1_MIN_PLATEAU * 100, 0)}%). Funciona só num ajuste específico: sinal de sorte.")
    else:
        t1 = (f"Ganhou só {_num(pf1, 2)} para cada 1 perdido (precisa pelo menos {_num(G1_MIN_PF, 2)}). "
              "Nem no passado usado para ajustar ela foi bem.")

    # Gate 2
    t2 = (f"Em {_num(p2 * 100, 1)}% dos mercados falsos (preços embaralhados) ela foi igual ou melhor "
          f"(precisa ser menos de {_num(G2_ALPHA * 100, 0)}%). "
          + ("Esse resultado foi raro nas permutações do treino." if g2 else "Ou seja, o resultado parece acaso."))

    # Gate 3
    partes3 = [f"No trecho que ela nunca viu: {_pct(ret)} com {trades} operações, pior queda de {_num(abs(dd))}%."]
    if bh is not None:
        partes3.append(f"Só segurar a moeda dava {_pct(float(bh))}.")
    embargo = int(report.get("gate3_embargo_bars", 0) or 0)
    if embargo > 0:
        partes3.append(f"(Embargo purgado de {embargo} barras entre treino e teste.)")
    if trades < min_trades and regra_antiga:
        partes3.append(f"Pela regra atual (mínimo {min_trades} operações) seria reprovado; "
                       "este teste foi feito antes dessa regra existir.")
    elif trades < min_trades:
        partes3.append(f"Operações de menos para concluir algo (mínimo {min_trades}).")
    elif pf3 < G3_MIN_PF or ret <= 0:
        partes3.append(f"Precisava lucrar com pelo menos {_num(G3_MIN_PF, 2)} para cada 1 perdido; fez {_num(pf3, 2)}.")
    cdi3 = report.get("gate3_cdi_return_pct")  # ausente nas rodadas anteriores a esta exigência
    if cdi3 is not None:
        if ret <= float(cdi3):
            partes3.append(f"Não venceu o CDI do período ({_pct(float(cdi3))}).")
        if bh is not None and ret <= float(bh):
            partes3.append("Rendeu menos que só segurar o ativo, com mais trabalho e custo.")
    mix = report.get("gate3_mix_return_pct")
    if mix is not None:
        partes3.append(f"Uma carteira parada, sempre com {_num(float(report['gate3_mix_exposure_pct']), 0)}% investidos, "
                       f"rendeu {_pct(float(mix))}, com pior queda de {_num(abs(float(report['gate3_mix_max_dd_pct'])))}%.")
        if ret <= float(mix):
            partes3.append("A regra não rendeu mais que ela: escolher a hora de entrar e sair não ajudou.")
    t3 = " ".join(partes3)

    # Gate 4
    t4 = (f"Nesse trecho novo, {_num(p4 * 100, 1)}% dos mercados falsos foram tão bons quanto "
          f"(precisa menos de {_num(G4_ALPHA * 100, 0)}%).")
    bonf_ok = p4 < alpha
    if max(tests_on_symbol or 1, planejados) > 1:
        motivo = (f"este teste faz parte de um lote declarado de {planejados} testes"
                  if planejados >= (tests_on_symbol or 1) else f"este ativo já teve {tests_on_symbol} testes")
        t4 += (f" Como {motivo}, a régua sobe para menos de "
               f"{_num(alpha * 100, 2)}%: " + ("passou também." if bonf_ok else "não passou."))

    gates = [
        {"gate": 1, "pergunta": "Funcionou no passado, de forma robusta?", "passou": g1, "explicacao": t1},
        {"gate": 2, "pergunta": "Foi melhor que o acaso no passado?", "passou": g2, "explicacao": t2},
        {"gate": 3, "pergunta": "Funcionou em dados que ela nunca viu?", "passou": g3, "explicacao": t3},
        {"gate": 4, "pergunta": "Esse resultado novo foi melhor que o acaso?", "passou": g4, "explicacao": t4},
    ]

    atencao: list[str] = []
    if wf.get("liquidated"):
        atencao.append("A conta foi LIQUIDADA no trecho novo: essa alavancagem zerou o saldo.")
    if trades < min_trades and pf3 >= G3_MIN_PF:
        atencao.append(f"O lucro fora da amostra parece bom, mas veio de só {trades} operações. "
                       "A amostra é pequena demais para avaliar a consistência do ganho.")
    if not report.get("overall_passed") and ret > 0 and trades >= min_trades:
        atencao.append(f"O retorno recente de {_pct(ret)} é tentador, mas os outros testes mostram que pode ser "
                       "sorte. Não se guie por esse número sozinho.")
    if bh is not None and ret > float(bh) and ret <= 0:
        atencao.append("Perdeu menos que segurar a moeda, mas ainda perdeu dinheiro.")
    if report.get("gate3_edge_decay_warning") and ret > 0:
        h1 = float(report.get("gate3_first_half_return_pct", 0.0))
        h2 = float(report.get("gate3_second_half_return_pct", 0.0))
        atencao.append(
            f"Alerta de decaimento de edge fora da amostra: 1ª metade fez {_pct(h1)}, mas 2ª metade caiu para {_pct(h2)}."
        )

    anos = float(report.get("gate3_anos") or 0.0)
    alcance = vantagem_minima_detectavel(anos, min(alpha, G4_ALPHA))
    if not report.get("overall_passed") and alcance is not None:
        atencao.append(f"Com {_num(anos)} {'ano' if anos < 2 else 'anos'} de teste, só uma vantagem muito grande apareceria "
                       f"(Sharpe de uns {_num(alcance)} acima do CDI). Não provada não quer dizer que nunca funciona.")

    primeiro_falho = next((g["gate"] for g in gates if not g["passou"]), None)
    if report.get("overall_passed") and bonf_ok:
        semaforo = VERDE
        resumo = "Passou em todos os testes, inclusive na régua de múltiplos testes."
        proximo = ("Próximo passo: 2 semanas de paper trading (dinheiro de mentira, dry_run). "
                   "Compare o resultado simulado com os custos e as quedas previstos.")
    elif report.get("overall_passed"):
        semaforo = AMARELO
        resumo = ("Passou nos 4 Gates, mas não na régua de múltiplos testes deste ativo: "
                  "pode ser a 'sortuda' entre muitas tentativas.")
        proximo = "Não opere. Confirme em outro ativo ou período antes de considerar paper trading."
    else:
        semaforo = VERMELHO
        motivo = {
            1: "não funcionou bem nem no passado usado para ajustá-la",
            2: "o bom resultado no passado parece acaso",
            3: "não funcionou em dados que ela nunca tinha visto",
            4: "o resultado em dados novos parece acaso",
        }.get(primeiro_falho or 0, "não passou em todos os testes")
        resumo = f"Não provada: parou no Gate {primeiro_falho}, porque {motivo}. Não use esta estratégia."
        proximo = "Descarte esta estratégia neste ativo. Nada para operar, nem em simulação."

    if demo:
        resumo = f"Demonstração com preços sintéticos. {resumo.split('.')[0]}."
        proximo = "Para avaliar a estratégia, rode os testes com candles reais."

    return {
        "semaforo": semaforo,
        "resumo": resumo,
        "gates": gates,
        "atencao": atencao,
        "proximo_passo": proximo,
        "moeda": m,
        "pode_operar_dinheiro_real": False,
    }


# ── Visão geral do journal ────────────────────────────────────────────────────

def explain_journal(rows: list[dict]) -> dict:
    """Resumo simples de tudo que já foi testado (lê as linhas do journal)."""
    from .journal import asset_key  # import local para evitar ciclo

    reais = [r for r in rows if not str(r.get("symbol", "")).upper().startswith("DEMO")]
    aprovadas = [r for r in reais if r["report"].get("overall_passed") and r.get("bonferroni_wf_passed")]
    por_ativo: dict[str, int] = {}
    for r in reais:
        k = asset_key(r["symbol"])
        por_ativo[k] = por_ativo.get(k, 0) + 1

    ativos = [
        {
            "ativo": k,
            "testes_feitos": n,
            "proximo_teste_precisa_p_menor_que": round(G4_ALPHA / (n + 1), 5),
        }
        for k, n in sorted(por_ativo.items())
    ]

    if aprovadas:
        semaforo = VERDE
        resumo = (f"{len(aprovadas)} de {len(reais)} testes reais aprovados em tudo. "
                  "Esses podem ir para paper trading (dinheiro de mentira) por 2 semanas.")
    else:
        semaforo = VERMELHO
        resumo = (f"Nenhum dos {len(reais)} testes com dados reais foi aprovado. "
                  "Não há nada para operar, nem em simulação. Isso é normal: a maioria das ideias não funciona, "
                  "e descobrir isso no teste é muito mais barato que no mercado.")

    return {
        "semaforo": semaforo,
        "resumo": resumo,
        "testes_reais": len(reais),
        "aprovadas": [
            {"ativo": r["symbol"], "estrategia": r["report"]["strategy"]} for r in aprovadas
        ],
        "por_ativo": ativos,
        "lembrete": "Cada teste novo no mesmo ativo deixa a régua mais exigente (Bonferroni). "
        "Teste poucas ideias, com uma justificativa clara para cada uma.",
    }
