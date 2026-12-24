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
