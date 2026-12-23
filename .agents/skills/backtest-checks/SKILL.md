---
name: backtest-checks
description: Checklist compartilhado de auditoria para qualquer backtest ou rodada dos 4 Gates no projeto dinero.
---

Antes de reportar ou aceitar qualquer resultado no `dinero`, confirme todos os itens abaixo:

- [ ] **Divisão temporal respeitada:** parâmetros otimizados apenas na janela de treino; OOS nunca usado para tunar.
- [ ] **Zero look-ahead:** `test_zero_lookahead_bias_all_strategies` passando e último candle aberto descartado.
- [ ] **Custos reais do mercado:** no Spot BRL, `fee_rate = 0.001`, `slippage_rate = 0.0005`, `funding_rate_8h = 0.0`, `leverage = 1.0`.
- [ ] **Spot-safe:** estratégias marcadas como `spot_compatible=True` jamais emitem posição `< 0`.
- [ ] **Permutações mínimas em dados reais:** Gate 2 com `>= 1000` permutações OHLC (`p < 0.01`) e Gate 4 com `>= 150` (`p < 0.05` e checado contra Bonferroni).
- [ ] **Amostra mínima OOS:** pelo menos `30` trades fechados fora da amostra no Gate 3.
- [ ] **Benchmark BRL:** retorno acima do CDI e do Buy & Hold no mesmo período (exigência do Gate 3); max drawdown comparado explicitamente.
- [ ] **Muralha de risco intacta:** `quant_lab/risk_wall.py` inalterado e sem chaves/ordens reais.
