# 4 Gates em ETFs da B3 (BOVA11, IVVB11, GOLD11)

## Plano fixado antes das rodadas (24/12/2026)

- **Pergunta:** alguma das 8 regras mostradas no painel vence o CDI e o "só segurar" nesses ETFs, com robustez estatística?
- **Regras, nesta ordem:** `vol_target_cdi_br`, `dual_momentum_cdi_br`, `core_satelite_br`, `cppi_piso_cdi_br`, `reversao_cdi_br`, `media_longa_spot`, `momentum_banda_spot`, `donchian_long_only_spot`.
- **Uma rodada por regra e ETF (24 no total).** Resultado ruim não dá direito a nova tentativa com outros parâmetros ou outro período.
- **Dados:** candles diários do Yahoo Finance, até 3.650 dias, só pregões encerrados. O GOLD11 começa em dezembro de 2020.
- **CDI:** Selic diária oficial do Banco Central (série 11), acumulada entre um pregão e o seguinte. Vale para o caixa parado e para a exigência do Gate 3.
- **Custos:** 0,08% por troca de posição (`b3_avista`). Imposto fora da conta.
- **Réguas:** as mesmas de `AGENTS.md`, com 1.000 permutações no Gate 2, 320 no Gate 4 e correção por múltiplos testes.
- **Régua do Gate 4:** p < 0,05/8 = 0,00625 para as 8 regras de cada ETF, com 320 permutações. A ordem das rodadas não favorece ninguém.
- **Limites conhecidos antes de rodar:** o painel já mostrava essas regras nos últimos 2 anos desses ETFs, então o plano não é totalmente cego. `dual_momentum_cdi_br` e `cppi_piso_cdi_br` usam um CDI fixo de 14,1% ao ano dentro da regra, acima do real em boa parte do histórico.
- **Fora do teste:** B5P211, que só tem dados confiáveis desde janeiro de 2026.

Comando de cada rodada:

```bash
python cli.py gates --market b3_avista --symbol BOVA11 --strategy vol_target_cdi_br --days 3650 --is-perms 1000 --wf-perms 320 --testes-planejados 8
```

## Resultado (rodadas de 24/12/2026, registros 60 a 83 de `experiments/journal.jsonl`)

**Aprovadas: 0 de 24.** Passaram no Gate 1: 6. No Gate 2: 1. No Gate 3: 0. No Gate 4: 0.

- 8 rodadas renderam mais que o CDI e mais que só segurar o ETF no trecho novo. Nenhuma passou no Gate 4: em mais de 10% dos mercados embaralhados a regra foi tão bem quanto no real, e a régua é menos de 0,625%.
- 22 das 24 fecharam menos de 30 operações nesse trecho. Para elas a evidência é fraca, contra ou a favor.
- `core_satelite_br` e `cppi_piso_cdi_br` fecharam 0 operações porque ajustam o peso e quase nunca zeram a posição (o `core_satelite_br` só zera numa queda forte). O mínimo de 30 operações do Gate 3 é praticamente inalcançável para elas.
- Reprovar aqui significa que não há prova de vantagem da regra. Não significa que o ETF seja um investimento ruim.

A coluna "Gates" mostra os quatro na ordem 1, 2, 3 e 4. Trecho novo: BOVA11 e IVVB11 desde janeiro de 2023, GOLD11 desde agosto de 2024. Retornos com custos e sem imposto.

| ETF | Regra | Gate 1 (PF / platô) | Gate 2 (p) | Regra no trecho novo | CDI | Só segurar | Operações | Gate 4 (p) | Gates |
|---|---|---|---|---|---|---|---|---|---|
| BOVA11 | `vol_target_cdi_br` | 1,03 / 0% | 0,6154 | +53,6% | +62,7% | +62,4% | 32 | 0,5545 | ❌❌❌❌ |
| BOVA11 | `dual_momentum_cdi_br` | 1,05 / 4% | 0,6753 | +64,3% | +62,7% | +62,4% | 10 | 0,4050 | ❌❌❌❌ |
| BOVA11 | `core_satelite_br` | 1,04 / 0% | 0,6344 | +63,7% | +62,7% | +62,4% | 0 | 0,3894 | ❌❌❌❌ |
| BOVA11 | `cppi_piso_cdi_br` | 1,04 / 0% | 0,9321 | +64,2% | +62,7% | +62,4% | 0 | 0,2399 | ❌❌❌❌ |
| BOVA11 | `reversao_cdi_br` | 1,07 / 11% | 0,7612 | +65,8% | +62,7% | +62,4% | 13 | 0,3146 | ❌❌❌❌ |
| BOVA11 | `media_longa_spot` | 1,01 / 0% | 0,5984 | +30,7% | +62,7% | +62,4% | 26 | 0,6293 | ❌❌❌❌ |
| BOVA11 | `momentum_banda_spot` | 1,01 / 0% | 0,7303 | +60,8% | +62,7% | +62,4% | 7 | 0,2461 | ❌❌❌❌ |
| BOVA11 | `donchian_long_only_spot` | 1,12 / 58% | 0,3257 | +40,8% | +62,7% | +62,4% | 13 | 0,5701 | ❌❌❌❌ |
| IVVB11 | `vol_target_cdi_br` | 1,15 / 100% | 0,2288 | +56,9% | +62,7% | +103,0% | 33 | 0,9626 | ✅❌❌❌ |
| IVVB11 | `dual_momentum_cdi_br` | 1,13 / 93% | 0,5035 | +69,9% | +62,7% | +103,0% | 10 | 0,3458 | ❌❌❌❌ |
| IVVB11 | `core_satelite_br` | 1,12 / 100% | 0,4635 | +67,1% | +62,7% | +103,0% | 0 | 0,9377 | ❌❌❌❌ |
| IVVB11 | `cppi_piso_cdi_br` | 1,13 / 100% | 0,0310 | +71,0% | +62,7% | +103,0% | 0 | 0,6885 | ❌❌❌❌ |
| IVVB11 | `reversao_cdi_br` | 1,08 / 22% | 0,8442 | +63,3% | +62,7% | +103,0% | 12 | 0,7072 | ❌❌❌❌ |
| IVVB11 | `media_longa_spot` | 1,17 / 100% | 0,0769 | +54,2% | +62,7% | +103,0% | 18 | 0,9782 | ✅❌❌❌ |
| IVVB11 | `momentum_banda_spot` | 1,16 / 100% | 0,1409 | +79,4% | +62,7% | +103,0% | 10 | 0,7196 | ✅❌❌❌ |
| IVVB11 | `donchian_long_only_spot` | 1,16 / 100% | 0,3576 | +42,7% | +62,7% | +103,0% | 18 | 0,9408 | ✅❌❌❌ |
| GOLD11 | `vol_target_cdi_br` | 0,97 / 0% | 0,6833 | +48,8% | +35,6% | +44,0% | 11 | 0,1090 | ❌❌❌❌ |
| GOLD11 | `dual_momentum_cdi_br` | 1,61 / 56% | 0,0020 | +44,8% | +35,6% | +44,0% | 2 | 0,1963 | ✅✅❌❌ |
| GOLD11 | `core_satelite_br` | 1,02 / 0% | 0,5365 | +37,2% | +35,6% | +44,0% | 0 | 0,7726 | ❌❌❌❌ |
| GOLD11 | `cppi_piso_cdi_br` | 1,01 / 0% | 0,7473 | +33,8% | +35,6% | +44,0% | 0 | 0,9907 | ❌❌❌❌ |
| GOLD11 | `reversao_cdi_br` | 1,76 / 89% | 0,0310 | +35,0% | +35,6% | +44,0% | 7 | 0,6916 | ✅❌❌❌ |
| GOLD11 | `media_longa_spot` | 1,07 / 33% | 0,1419 | +46,7% | +35,6% | +44,0% | 6 | 0,2866 | ❌❌❌❌ |
| GOLD11 | `momentum_banda_spot` | 1,14 / 33% | 0,0649 | +40,5% | +35,6% | +44,0% | 3 | 0,7414 | ❌❌❌❌ |
| GOLD11 | `donchian_long_only_spot` | 1,11 / 25% | 0,2667 | +73,0% | +35,6% | +44,0% | 4 | 0,1433 | ❌❌❌❌ |

## Conferir

Os preços e a Selic usados estão em `validacao/{BOVA11,IVVB11,GOLD11}-1d-20261222.csv` e `validacao/SELIC-ETFS-20261222.csv`. O teste `test_dados_congelados_reproduzem_a_impressao_do_diario` confere que eles têm a mesma impressão digital (`dados_sha256`) gravada em cada rodada.
