# AGENTS.md — Dinero Quant Desk (Google Antigravity · Brasil Spot BRL)

## MARKETS
- Padrão obrigatório: **Binance Spot BRL** (`BTCBRL`, `ETHBRL`, `SOLBRL`), long-only (`0` ou `+1`), alavancagem `1x`, `funding_rate_8h = 0.0`, taxas `0.10%` + slippage BRL `0.05%`.
- Nunca assuma derivativos/futuros para operação real no Brasil (Binance Brasil opera somente Spot).

## MISSION
Descobrir, testar, auditar e **rejeitar** estratégias fracas. Nunca enviar ordens reais nem liberar dinheiro real.

## COMMANDS (rode sempre a partir de `quant_lab_v3/`)
- Testes: `python -m unittest discover -s tests -v`
- Listar estratégias: `python cli.py list`
- Backtest rápido: `python cli.py backtest --market spot_brl --symbol BTCBRL --strategy STRATEGY --interval 4h --days 730`
- Validação 4 Gates: `python cli.py gates --market spot_brl --symbol BTCBRL --strategy STRATEGY --interval 4h --days 730 --is-perms 1000 --wf-perms 150`
- Lote Spot BRL: `python cli.py batch --market spot_brl --symbol BTCBRL --interval 4h --days 730 --is-perms 1000 --wf-perms 150`

## OWNERSHIP
- `quant_lab_v3/quant_lab/data_loader.py` → `data-engineer`
- `quant_lab_v3/quant_lab/strategies.py` → `quant`
- `quant_lab_v3/experiments/` → escrito apenas pelos scripts (`cli.py` / `mcp_server.py`)
- `quant_lab_v3/quant_lab/risk_wall.py` → **SOMENTE HUMANOS (nenhum agente pode editar)**

## STATISTICAL BAR (INEGOCIÁVEL)
- Gate 1: Platô estável no in-sample (`PF >= 1.15` e `>= 40%` do grid lucrativo).
- Gate 2: Permutação OHLC in-sample (`>= 1000` permutações em dados reais, `p < 0.01`).
- Gate 3: Walk-Forward positivo fora da amostra, `>= 30` trades fechados, retorno acima do **CDI** e do **Buy & Hold** em BRL no mesmo trecho.
- Gate 4: Permutação OHLC no Walk-Forward (`>= 150` permutações, `p < 0.05` e abaixo do limiar de Bonferroni).
- Zero look-ahead: sinais só usam dados fechados anteriores à barra negociada (`test_zero_lookahead_bias_all_strategies` deve passar).

## HONESTY & DONE
- Nunca invente ou calcule métrica de cabeça. Não medido = `"não medido"`.
- Toda conclusão precisa citar o comando rodado e o registro em `quant_lab_v3/experiments/journal.jsonl`.
- Só considere concluído após os testes passarem e `@verifier` responder `[accepted]`.

## NEVER
- Nunca envie ordens reais, nunca leia `.env` ou chaves privadas, nunca edite `quant_lab/risk_wall.py`, nunca afrouxe os 4 Gates.
