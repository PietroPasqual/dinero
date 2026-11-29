# Reestruturação do Dinero para o Paradigma Brasileiro (v4-BR)

**Validação empírica de 29 de novembro de 2026.** O Dinero deixou de pensar apenas em quatro ideias importadas de trading binário (tendência, rompimento, reversão e momentum 0/1 com caixa parado a 0%) e passou a operar sobre o **paradigma financeiro brasileiro**: caixa ocioso remunerado a Selic/CDI, alocação fracionária, carteiras multi-ativo (`CDI + Dólar + BTC`), tributação local (IR regressivo de Renda Fixa e regra de isenção mensal de R$ 35 mil em cripto nacional) e validação estatística por **excesso de retorno sobre o CDI**.

## O que mudou na forma de pensar do software

1. **Caixa em reais nunca rende 0% (`engine.py`, mercado `brasil_cdi`)**: toda fração `(1 - w)` fora do ativo de risco rende diariamente a taxa Selic/CDI (série real do BCB ou taxa anual configurável via `--cdi-anual`). O motor calcula automaticamente `cdi_benchmark_return_pct`, `excess_return_vs_cdi_pct`, `pct_of_cdi` e `sharpe_vs_cdi`.
2. **Os 4 Gates agora exigem bater o CDI (`gates.py`)**: quando há remuneração de caixa, o *Profit Factor* de otimização, permutação e *walk-forward* é medido sobre o **excesso de retorno acima do CDI**. Ficar 100% parado no CDI resulta em `PF = 0,0`, impedindo que o juro alto mascare uma estratégia sem alfa real.
3. **Além das 4 ideias estrangeiras (`strategies.py` e `brasil.py`)**: o laboratório agora entende **5 novas estratégias individuais com alocação fracionária sobre CDI** (`vol_target_cdi_br`, `dual_momentum_cdi_br`, `core_satelite_br`, `cppi_piso_cdi_br`, `reversao_cdi_br`) e **6 arquétipos de carteira multi-ativo brasileira** (`CDI + Dólar/USDT + BTC/BRL`).

## Validação empírica (05/12/2024 a 27/11/2026 · 722 dias corridos)

Dados congelados oficiais em `validacao/`: `BCB-20261127.csv` (Séries 1 e 11 do BCB), `BTCBRL-1d-20261129.csv` e `USDTBRL-1d-20261129.csv`. No período, a **Selic efetiva acumulou +29,84% brutos (+25,37% líquidos após IR de 15%)**, enquanto **USDT/BRL caiu −7,36%** e **BTC/BRL caiu −42,75%**.

### 1. Carteiras Multi-Ativo Brasileiras (`python cli.py brasil`)

| Carteira | Ideia | Bruto (BRL) | Líq. IR (BRL) | % do CDI | Max DD | Vol. Anual | Pesos médios (CDI/USD/BTC) | Custos |
|---|---|---:|---:|---:|---:|---:|---|---:|
| `selic_100_br` | Referência Renda Fixa BR | +29,84% | +25,37% | 100,0% | 0,00% | 0,47% | 100 / 0 / 0 | 0,00% |
| `cppi_multi_br` | CPPI Piso 95% Selic | +25,12% | +21,44% | 84,2% | −0,69% | 1,92% | 94 / 3 / 3 | 1,62% |
| `core_cdi_hedge_voltarget_br` | Core CDI + Hedge + Vol-Target | +24,93% | +21,53% | 83,5% | −1,73% | 3,43% | 87 / 8 / 6 | 1,40% |
| `carteira_permanente_br` | Alocação 70/20/10 por Bandas | +13,65% | +10,84% | 45,7% | −3,58% | 4,54% | 72 / 19 / 9 | 0,28% |
| `paridade_risco_br` | Inverse-Vol Risk Parity BR | +8,39% | +5,80% | 28,1% | −4,62% | 4,83% | 66 / 25 / 8 | 0,25% |
| `dual_momentum_macro_br` | Rotação Macro Hurdle CDI | +8,26% | +4,80% | 27,7% | −7,82% | 6,69% | 88 / 1 / 10 | 0,47% |

### 2. Estratégias Individuais nos 4 Gates com Hurdle CDI (5 anos: 01/12/2021 a 28/11/2026)

Treino in-sample (60% iniciais) e teste fora da amostra *walk-forward* com embargo de 6 barras, taxa 0,10% + slippage real (`0,193%` BTC/BRL, `0,052%` USDT/BRL) e hurdle CDI de 14,10% a.a.:

| Ativo | Estratégia BR | Gate 1 (PF IS) | Gate 2 (p IS) | Retorno OOS (BRL) | Exc. vs CDI | Max DD OOS | Gate 4 (p OOS) |
|---|---|---:|---:|---:|---:|---:|---:|
| BTC/BRL | `core_satelite_br` | 1,33 (OK) | 0,010 (OK) | +24,12% | −5,74 p.p. | −1,75% | 0,307 |
| BTC/BRL | `reversao_cdi_br` | 1,70 (OK) | 0,045 | +20,09% | −9,76 p.p. | −3,81% | 0,842 |
| BTC/BRL | `cppi_piso_cdi_br` | 1,11 | 0,030 | +17,80% | −12,06 p.p. | −5,94% | 0,515 |
| BTC/BRL | `vol_target_cdi_br` | 1,24 (OK) | 0,030 | +17,60% | −12,26 p.p. | −8,41% | 0,238 |
| BTC/BRL | `dual_momentum_cdi_br` | 1,25 (OK) | 0,030 | +6,04% | −23,82 p.p. | −9,50% | 0,802 |
| USDT/BRL | `dual_momentum_cdi_br` | 0,97 | 0,443 | +30,34% | +0,48 p.p. | −2,75% | 0,050 |
| USDT/BRL | `cppi_piso_cdi_br` | 0,89 | 0,502 | +26,85% | −3,00 p.p. | −0,45% | 0,703 |
| USDT/BRL | `core_satelite_br` | 0,95 | 0,075 | +25,86% | −4,00 p.p. | −0,66% | 0,683 |
| USDT/BRL | `reversao_cdi_br` | 1,32 (OK) | 0,020 | +24,09% | −5,77 p.p. | −1,05% | 0,822 |
| USDT/BRL | `vol_target_cdi_br` | 0,78 | 0,766 | +14,47% | −15,39 p.p. | −3,31% | 0,960 |

## Como reproduzir

```bash
python cli.py brasil
python cli.py brasil --sem-isencao-35k --detalhes
python cli.py backtest --demo --market brasil_cdi --strategy vol_target_cdi_br --interval 1d
python cli.py gates --demo --market brasil_cdi --strategy dual_momentum_cdi_br --interval 1d
python -m unittest discover -s tests -v
```
