"""Gerador de dashboard HTML estático (zero dependências externas) para inspecionar os 4 Gates."""

from __future__ import annotations

import html
import json
from pathlib import Path

from .explain import GLOSSARIO, explain_gates, explain_journal
from .journal import DEFAULT_JOURNAL, load_experiments


def _svg_histogram(scores: list[float], real_val: float, title: str, width: int = 420, height: int = 160) -> str:
    if not scores:
        return ""
    mn = min(min(scores), real_val)
    mx = max(max(scores), real_val)
    if mx - mn < 1e-6:
        mx = mn + 0.1
    bins = 24
    counts = [0] * bins
    for s in scores:
        idx = int((s - mn) / (mx - mn) * (bins - 1))
        counts[max(0, min(bins - 1, idx))] += 1
    max_c = max(counts) or 1
    pad_l, pad_r, pad_t, pad_b = 12, 12, 24, 24
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    bar_w = plot_w / bins

    rects = []
    for i, c in enumerate(counts):
        bh = (c / max_c) * plot_h
        x = pad_l + i * bar_w
        y = pad_t + (plot_h - bh)
        rects.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(bar_w - 1.5, 1):.1f}" height="{bh:.1f}" fill="#475569" rx="2"/>')

    real_x = pad_l + ((real_val - mn) / (mx - mn)) * plot_w
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg">'
        f'<text x="{pad_l}" y="15" fill="#cbd5e1" font-size="11" font-weight="600">{html.escape(title)}</text>'
        + "".join(rects)
        + f'<line x1="{real_x:.1f}" y1="{pad_t}" x2="{real_x:.1f}" y2="{pad_t + plot_h}" stroke="#22c55e" stroke-width="2.5" stroke-dasharray="4 2"/>'
        + f'<text x="{min(real_x + 4, width - 95):.1f}" y="{pad_t + 12}" fill="#4ade80" font-size="10" font-weight="700">Real: {real_val:.3f}</text>'
        + f'<text x="{pad_l}" y="{height - 6}" fill="#94a3b8" font-size="10">{mn:.2f}</text>'
        + f'<text x="{width - pad_r - 28}" y="{height - 6}" fill="#94a3b8" font-size="10">{mx:.2f}</text>'
        + "</svg>"
    )


def _svg_equity(equity: list[float], title: str, width: int = 420, height: int = 160, moeda: str = "$") -> str:
    if len(equity) < 2:
        return ""
    mn, mx = min(equity), max(equity)
    if mx - mn < 1e-6:
        mx = mn + 1.0
    pad_l, pad_r, pad_t, pad_b = 12, 12, 24, 24
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    step = max(1, len(equity) // 180)
    sampled = equity[::step]
    pts = []
    for i, val in enumerate(sampled):
        x = pad_l + (i / max(len(sampled) - 1, 1)) * plot_w
        y = pad_t + (1.0 - (val - mn) / (mx - mn)) * plot_h
        pts.append(f"{x:.1f},{y:.1f}")
    color = "#22c55e" if equity[-1] >= equity[0] else "#ef4444"
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg">'
        f'<text x="{pad_l}" y="15" fill="#cbd5e1" font-size="11" font-weight="600">{html.escape(title)}</text>'
        f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{" ".join(pts)}"/>'
        f'<text x="{pad_l}" y="{height - 6}" fill="#94a3b8" font-size="10">Mín: {moeda} {mn:,.0f}</text>'
        f'<text x="{width - pad_r - 90}" y="{height - 6}" fill="#94a3b8" font-size="10">Máx: {moeda} {mx:,.0f}</text>'
        + "</svg>"
    )


def build_dashboard(
    journal_path: Path = DEFAULT_JOURNAL,
    output_html: Path = Path("experiments/dashboard.html"),
) -> Path:
    """Gera um dashboard HTML auto-contido a partir do journal de experimentos."""
    all_rows = load_experiments(journal_path)
    experiments = list(reversed(all_rows))
    visao = explain_journal(all_rows)
    output_html.parent.mkdir(parents=True, exist_ok=True)

    total = len(experiments)
    n_demo = sum(1 for e in experiments if str(e["symbol"]).upper().startswith("DEMO"))
    passed = len(visao["aprovadas"])
    rejected = total - n_demo - passed

    symbols_seen = sorted({str(e["symbol"]) for e in experiments})
    cards_html: list[str] = []
    for idx, exp in enumerate(experiments, start=1):
        rep = exp["report"]
        is_demo = str(exp["symbol"]).upper().startswith("DEMO")
        ok = bool(not is_demo and rep.get("overall_passed") and exp.get("bonferroni_wf_passed"))
        badge_cls = "badge-pass" if ok else "badge-fail"
        badge_txt = "APROVADA (PAPER)" if ok else "REJEITADA"
        wf_m = rep.get("gate3_wf_metrics", {})
        exp_s = explain_gates(rep, exp.get("bonferroni_wf_alpha"), exp.get("tests_on_this_symbol"), demo=is_demo,
                              planejados=(exp.get("contexto") or {}).get("testes_planejados", 1))
        if is_demo:
            badge_txt = "DEMONSTRAÇÃO"
        gate_lines = "".join(
            f'<li class="{"ok" if g["passou"] else "no"}"><b>{"✅" if g["passou"] else "❌"} Gate {g["gate"]} — '
            f'{html.escape(g["pergunta"])}</b><br>{html.escape(g["explicacao"])}</li>'
            for g in exp_s["gates"]
        )
        avisos = "".join(f'<p class="warn">⚠️ {html.escape(a)}</p>' for a in exp_s["atencao"])
        demo_tag = '<span class="demo">dados de mentira (demo)</span>' if is_demo else ""

        g_pills = "".join(
            f'<span class="pill {"pill-ok" if flag else "pill-no"}">{label}: {"PASS" if flag else "FAIL"}</span>'
            for label, flag in [
                (f"G1 PF {rep['gate1_in_sample_pf']}", rep["gate1_passed"]),
                (f"G2 p={rep['gate2_p_value']}", rep["gate2_passed"]),
                (f"G3 WF PF {rep['gate3_wf_pf']}", rep["gate3_passed"]),
                (f"G4 WF p={rep['gate4_wf_p_value']}", rep["gate4_passed"]),
            ]
        )

        hist_g2 = _svg_histogram(rep.get("gate2_perm_scores", []), rep["gate1_in_sample_pf"], "Gate 2 — Permutação In-Sample (PF)")
        hist_g4 = _svg_histogram(rep.get("gate4_perm_scores", []), rep["gate3_wf_pf"], "Gate 4 — Permutação Walk-Forward (PF)")
        eq_svg = _svg_equity(
            rep.get("gate3_equity_curve", []), "Gate 3 — Saldo no trecho que ela nunca viu", moeda=exp_s["moeda"]
        )

        bh_dd = wf_m.get("buy_and_hold_max_dd_pct")
        bh_dd_str = f"{bh_dd:.2f}%" if bh_dd is not None else "n/d"
        bh_ret = wf_m.get("buy_and_hold_return_pct")
        bh_str = f"{bh_ret:+.2f}%" if bh_ret is not None else "n/d"
        decay_flag = rep.get("gate3_edge_decay_warning", False)
        decay_str = (
            f"Sim ({rep.get('gate3_first_half_return_pct', 0):+.1f}% → {rep.get('gate3_second_half_return_pct', 0):+.1f}%)"
            if decay_flag
            else f"Não ({rep.get('gate3_first_half_return_pct', 0):+.1f}% → {rep.get('gate3_second_half_return_pct', 0):+.1f}%)"
        )

        cards_html.append(
            f"""
            <article class="card exp-card" data-symbol="{html.escape(str(exp['symbol']))}" data-strategy="{html.escape(rep['strategy'])}" data-status="{'demo' if is_demo else 'pass' if ok else 'fail'}" data-demo="{'yes' if is_demo else 'no'}">
              <div class="card-head">
                <div>
                  <h2>#{idx} · {html.escape(rep['strategy'])} <span class="muted">({html.escape(exp['symbol'])} · {html.escape(exp['interval'])})</span> {demo_tag}</h2>
                  <p class="plain">{exp_s['semaforo']} {html.escape(exp_s['resumo'])}</p>
                </div>
                <span class="badge {badge_cls}">{badge_txt}</span>
              </div>
              <ul class="gates">{gate_lines}</ul>
              {avisos}
              <p class="next">➡️ {html.escape(exp_s['proximo_passo'])}</p>
              <details class="tech"><summary>Números e gráficos técnicos</summary>
              <p class="verdict">{html.escape(rep['verdict'])}</p>
              <div class="pills">{g_pills}</div>
              <div class="meta-grid">
                <div><span>Melhores Parâmetros</span><strong>{html.escape(json.dumps(rep['best_params']))}</strong></div>
                <div><span>Platô Lucrativo (G1)</span><strong>{rep['gate1_plateau_ratio_pct']}%</strong></div>
                <div><span>Retorno OOS vs Buy&amp;Hold</span><strong>{wf_m.get('total_return_pct', 0):+.2f}% vs {bh_str}</strong></div>
                <div><span>Max Drawdown OOS vs Buy&amp;Hold</span><strong>{wf_m.get('max_drawdown_pct', 0)}% vs {bh_dd_str}</strong></div>
                <div><span>Trades OOS / Taxas</span><strong>{wf_m.get('closed_trades', 0)} tr / {wf_m.get('total_fees_pct', 0)}%</strong></div>
                <div><span>Decaimento OOS (1ª→2ª met.)</span><strong>{decay_str}</strong></div>
                <div><span>Sharpe / Sortino</span><strong>{wf_m.get('sharpe_ratio', 0)} / {wf_m.get('sortino_ratio', 0)}</strong></div>
                <div><span>Testes no ativo (Bonferroni α)</span><strong>{exp.get('tests_on_this_symbol', 1)} (α={exp.get('bonferroni_wf_alpha', 0.05)})</strong></div>
              </div>
              <div class="charts">{eq_svg}{hist_g2}{hist_g4}</div>
              <p class="hint">Nos histogramas, as barras cinzas são os mercados falsos (embaralhados) e a linha verde é o
              resultado real. Se a linha verde está no meio das barras, o resultado é indistinguível do acaso.</p>
              </details>
            </article>
            """
        )

    sym_options = '<option value="ALL">Todos os ativos</option>' + "".join(
        f'<option value="{html.escape(s)}">{html.escape(s)}</option>' for s in symbols_seen
    )
    glossary_html = "".join(
        f"<dt>{html.escape(k.replace('_', ' '))}</dt><dd>{html.escape(v)}</dd>" for k, v in GLOSSARIO.items()
    )
    page = f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Quant Lab — Painel</title>
<style>
  body {{ margin: 0; background: #0f172a; color: #e2e8f0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  .wrap {{ max-width: 1220px; margin: 0 auto; padding: 28px 16px 60px; }}
  h1 {{ margin: 0 0 6px; font-size: 24px; }}
  .sub {{ color: #94a3b8; margin: 0 0 20px; font-size: 14px; line-height: 1.45; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 18px; }}
  .kpi {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px 14px; }}
  .kpi span {{ display: block; font-size: 12px; color: #94a3b8; }}
  .kpi strong {{ font-size: 22px; }}
  .filters {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 18px; background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px; align-items: center; }}
  .filters select, .filters input {{ background: #0f172a; color: #e2e8f0; border: 1px solid #475569; border-radius: 8px; padding: 8px 10px; font-size: 13px; }}
  .filters label {{ font-size: 13px; color: #cbd5e1; display: flex; align-items: center; gap: 6px; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; margin-bottom: 16px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }}
  .card-head h2 {{ margin: 0; font-size: 17px; word-break: break-word; }}
  .muted {{ color: #94a3b8; font-weight: 400; font-size: 13px; }}
  .verdict {{ margin: 6px 0 0; color: #cbd5e1; font-size: 13px; }}
  .badge {{ padding: 5px 10px; border-radius: 999px; font-size: 11px; font-weight: 700; white-space: nowrap; }}
  .badge-pass {{ background: #14532d; color: #86efac; }}
  .badge-fail {{ background: #450a0a; color: #fca5a5; }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0; }}
  .pill {{ padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: 600; }}
  .pill-ok {{ background: #064e3b; color: #6ee7b7; }}
  .pill-no {{ background: #3f1d2b; color: #fda4af; }}
  .meta-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 10px; margin-bottom: 14px; }}
  .meta-grid div {{ background: #0f172a; border-radius: 8px; padding: 10px 12px; }}
  .meta-grid span {{ display: block; font-size: 11px; color: #94a3b8; margin-bottom: 3px; }}
  .meta-grid strong {{ font-size: 13px; word-break: break-word; }}
  .charts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }}
  .plain {{ margin: 8px 0 0; font-size: 14px; font-weight: 600; }}
  .demo {{ font-size: 11px; background: #334155; color: #cbd5e1; padding: 2px 8px; border-radius: 999px; vertical-align: middle; }}
  .gates {{ list-style: none; padding: 0; margin: 14px 0 6px; display: grid; gap: 8px; }}
  .gates li {{ background: #0f172a; border-radius: 8px; padding: 10px 12px; font-size: 13px; line-height: 1.45; border-left: 3px solid #475569; }}
  .gates li.ok {{ border-left-color: #22c55e; }}
  .gates li.no {{ border-left-color: #ef4444; }}
  .warn {{ background: #422006; color: #fde68a; border-radius: 8px; padding: 9px 12px; font-size: 13px; margin: 8px 0; }}
  .next {{ font-size: 13px; color: #cbd5e1; margin: 10px 0; }}
  details.tech {{ margin-top: 10px; }}
  details summary {{ cursor: pointer; color: #93c5fd; font-size: 13px; padding: 6px 0; }}
  .hint {{ color: #94a3b8; font-size: 12px; }}
  .overview {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px 18px; margin-bottom: 18px; }}
  .overview p {{ margin: 0 0 8px; line-height: 1.5; }}
  .glossary dt {{ font-weight: 700; margin-top: 10px; text-transform: capitalize; }}
  .glossary dd {{ margin: 2px 0 0; color: #cbd5e1; font-size: 13px; line-height: 1.5; }}
  .chart-svg {{ width: 100%; height: auto; background: #0f172a; border-radius: 8px; border: 1px solid #334155; }}
</style>
</head>
<body>
  <div class="wrap">
    <h1>Quant Lab — Painel de Pesquisa (Spot BRL)</h1>
    <p class="sub">Cada cartão é uma regra de compra e venda testada no passado. Para ser aprovada, ela precisa passar
    nos 4 testes (Gates) e no orçamento de Bonferroni. Este painel só mostra testes: nenhuma ordem é enviada.</p>
    <section class="overview">
      <p><strong>{visao['semaforo']} {html.escape(visao['resumo'])}</strong></p>
      <p class="hint">{html.escape(visao['lembrete'])}</p>
      <details class="glossary"><summary>Não entendeu algum termo? Abra o glossário</summary><dl>{glossary_html}</dl></details>
    </section>
    <div class="kpis">
      <div class="kpi"><span>Testes com dados reais</span><strong>{total - n_demo}</strong></div>
      <div class="kpi"><span>Testes de demonstração</span><strong>{n_demo}</strong></div>
      <div class="kpi"><span>Aprovadas (paper trading)</span><strong style="color:#4ade80">{passed}</strong></div>
      <div class="kpi"><span>Testes reais sem aprovação</span><strong style="color:#f87171">{rejected}</strong></div>
    </div>
    <div class="filters">
      <select id="fSymbol" onchange="applyFilters()">{sym_options}</select>
      <select id="fStatus" onchange="applyFilters()">
        <option value="ALL">Todos os vereditos</option>
        <option value="pass">Somente aprovadas</option>
        <option value="fail">Somente reprovadas</option>
      </select>
      <input id="fSearch" type="search" placeholder="Filtrar estratégia..." oninput="applyFilters()"/>
      <label><input id="fHideDemo" type="checkbox" onchange="applyFilters()"/> Ocultar DEMO</label>
    </div>
    <div id="cardsContainer">
      {"".join(cards_html) if cards_html else '<p class="sub">Nenhum experimento registrado ainda.</p>'}
    </div>
  </div>
<script>
function applyFilters() {{
  const sym = document.getElementById('fSymbol').value;
  const st = document.getElementById('fStatus').value;
  const q = document.getElementById('fSearch').value.toLowerCase().trim();
  const hideDemo = document.getElementById('fHideDemo').checked;
  document.querySelectorAll('.exp-card').forEach(el => {{
    const okSym = (sym === 'ALL' || el.dataset.symbol === sym);
    const okSt = (st === 'ALL' || el.dataset.status === st);
    const okQ = (!q || el.dataset.strategy.toLowerCase().includes(q) || el.dataset.symbol.toLowerCase().includes(q));
    const okDemo = (!hideDemo || el.dataset.demo === 'no');
    el.style.display = (okSym && okSt && okQ && okDemo) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""
    output_html.write_text(page, encoding="utf-8")
    return output_html
