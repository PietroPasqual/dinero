# Vale converter reais para dólares para buscar rendimento?

**Pesquisa de 29 de novembro de 2026.** No ano encerrado em 27 de novembro, quatro aplicações consecutivas em títulos curtos do Tesouro dos EUA renderam **7,86% em reais**, antes de custos e impostos. A Selic efetiva acumulou **14,10%** nas mesmas datas. No laboratório Spot, duas regras que alternam entre caixa em reais e um ativo foram testadas em USDT/BRL e BTC/BRL. As quatro tentativas reprovaram. A conclusão vale para as janelas medidas.

## Conversão e juros em dólar

Comprar dólares e mantê-los parados dá exposição à variação do câmbio. Para medir separadamente os juros, simulamos comprar uma Treasury bill (T-bill) de 13 semanas pelo preço do leilão, mantê-la até o vencimento e reinvestir o valor integral mais três vezes. As datas de emissão e vencimento coincidiram em cada rolagem. Escolhemos a cadeia de quatro vencimentos consecutivos mais recente com preços de emissão e PTAX disponíveis nas duas pontas. [Como funcionam as T-bills](https://www.treasurydirect.gov/marketable-securities/treasury-bills/) · [Preços oficiais dos leilões](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data)

| De 28/11/2025 a 27/11/2026 | Sem custo cambial | Custo ilustrativo de 1% em cada conversão |
|---|---:|---:|
| Dólar parado, medido em reais | +3,92% | +1,85% |
| Quatro T-bills, medidas em reais | +7,86% | +5,71% |
| Selic efetiva acumulada, referência bruta em reais | +14,10% | +14,10% |
| PTAX final que igualaria o retorno das T-bills ao da Selic | R$ 5,8635 | R$ 5,9826 |

A PTAX de venda passou de R$ 5,3338 para R$ 5,5430. Os títulos acumularam **3,79% em USD**. O patrimônio em reais varia pelo produto dos dois fatores, juros em dólar e câmbio. Na coluna de custos, descontamos 1% do saldo na ida e 1% na volta. É uma hipótese que você pode substituir pelo seu custo efetivo. [Dólar de venda, série 1 do BCB](https://dadosabertos.bcb.gov.br/dataset/1-taxa-de-cambio---livre---dolar-americano-venda---diario) · [Selic efetiva diária, série 11 do BCB](https://dadosabertos.bcb.gov.br/pt_BR/dataset/11-taxa-de-juros---selic)

A PTAX é uma referência. A cotação de uma remessa pode incluir spread, tarifas e IOF. O estudo supõe acesso ao preço de leilão, reinvestimento integral e manutenção até o vencimento. O retorno disponível por meio de um intermediário pode variar com o preço de compra, taxas, tributação e valores mínimos. A Selic acumulada serve de referência bruta. Para comparar produtos acessíveis, substitua-a pelo retorno líquido do produto em reais no mesmo prazo. [Metodologia da PTAX](https://dadosabertos.bcb.gov.br/dataset/dolar-americano-usd-todos-os-boletins-diarios) · [Regras do Tesouro Direto](https://www.tesourodireto.com.br/sobre-o-tesouro/regras-e-regulamento)

**Para repetir a comparação**, execute na pasta de `cli.py`. O comando lê os CSVs congelados na pasta `validacao`. Ele mantém as datas históricas quando você altera o custo.

```bash
python cli.py cambio
python cli.py cambio --custo-cambio-pct 1 --detalhes
```

## Duas regras adicionadas ao Dinero

**Momentum com banda** (`momentum_banda_spot`). A hipótese é que o movimento dos últimos meses pode persistir e que exigir uma variação mínima reduz trocas perto de zero. A regra entra acima de +1%, sai abaixo de −1% e mantém a posição entre os limites. O treino compara 90, 180 e 365 barras. O estudo de referência analisou contratos futuros e a termo de diversos mercados. A banda e a restrição a compra ou caixa são adaptações desta pesquisa. [Moskowitz, Ooi e Pedersen, *Time Series Momentum*](https://doi.org/10.1016/j.jfineco.2011.11.003)

**Média longa** (`media_longa_spot`). A hipótese é que sair em tendências de baixa pode reduzir as maiores quedas. A regra entra quando o preço supera a média simples e volta para reais quando cai abaixo dela. O treino compara 150, 200 e 250 barras. Faber descreveu uma regra mensal com média de dez meses. Aqui, a decisão é diária e há uma barra de atraso nas duas regras. As grades foram fixadas antes dos testes. [Faber, *A Quantitative Approach to Tactical Asset Allocation*](https://mebfaber.com/2017/12/13/episode-86-quantitative-approach-tactical-asset-allocation/)

O par **USDT/BRL** permite testar compras e vendas Spot com cotações negociadas. USDT é um token que busca acompanhar o dólar e pode desviar da paridade. O teste usa o preço do token na Binance, com caixa em reais sem remuneração, sem empréstimos ou remuneração no USDT. O teste de T-bills acima usa títulos do Tesouro americano e dólar medido pela PTAX. [Descrição do USDT pelo emissor](https://tether.to/en/faqs/) · [Dados de mercado Spot da Binance](https://developers.binance.com/en/docs/products/spot/rest-api)

### Resultado fora da amostra

Usamos 1.824 candles diários fechados por par, sem lacunas, de 01/12/2021 a 28/11/2026. O resultado abaixo cobre apenas os fechamentos das barras rotuladas de **05/12/2024 a 28/11/2026**, em UTC. A CLI separou treino e teste por seis barras e reajustou os parâmetros usando apenas o treino anterior. O saldo da estratégia inclui taxa de 0,10% por lado e slippage estimado de 0,052% em USDT/BRL e 0,193% em BTC/BRL. O spread estimado em BTC/BRL ultrapassou o limite de alerta da auditoria. Comprar e manter é a variação bruta do preço no mesmo período.

| Registro no diário | Par e regra | Retorno em BRL | Comprar e manter | Maior queda da regra | Operações fechadas | p do Gate 4 |
|---|---|---:|---:|---:|---:|---:|
| 56 | USDT/BRL · momentum | −12,24% | −6,44% | −20,40% | 6 | 0,7682 |
| 57 | USDT/BRL · média longa | −19,32% | −6,44% | −26,82% | 18 | 0,9603 |
| 58 | BTC/BRL · momentum | −30,57% | −42,72% | −39,12% | 3 | 0,3993 |
| 59 | BTC/BRL · média longa | −29,28% | −42,72% | −36,14% | 6 | 0,3807 |

Comprar e manter USDT teve queda máxima de 22,51%, e comprar e manter BTC, de 54,07%. No BTC, as duas regras reduziram a pior queda, mas ambas tiveram perdas nominais em reais e ficaram abaixo das 30 operações fechadas exigidas. O momentum em BTC chegou a passar os dois testes de treino. Reprovou quando aplicado fora da amostra. Nas mesmas datas de fechamento, a Selic acumulou aproximadamente **29,84% brutos**, usando as taxas de 06/12/2024 a 27/11/2026. A janela desta tabela é mais longa que a da simulação de T-bills. [Selic efetiva diária](https://dadosabertos.bcb.gov.br/pt_BR/dataset/11-taxa-de-juros---selic)

### Repetir os testes

Em `quant_lab_v3`, execute o comando abaixo. Para as demais linhas da tabela, use os valores correspondentes de `--symbol` e `--strategy`. O sistema elevou as permutações do Gate 4 para 600 e 640 nos testes de BTC conforme o histórico de tentativas. Uma nova execução usa as datas e o diário disponíveis naquele momento.

```bash
python cli.py gates --market spot_brl --symbol USDTBRL --strategy momentum_banda_spot --interval 1d --days 1825 --adaptive-slippage --is-perms 1000 --wf-perms 150 --detalhes
python cli.py resumo
python cli.py dashboard
```

Para conferir as medições congeladas, os preços usados estão em `validacao/USDTBRL-1d-20261129.csv` e `validacao/BTCBRL-1d-20261129.csv`. Os quatro relatórios completos ocupam as linhas 56 a 59 de `experiments/journal.jsonl`. As 55 linhas anteriores continuam disponíveis. A simulação cambial determinística lê `validacao/BCB-20261127.csv` e `validacao/Treasury-13w-20261127.csv`, com os preços por US$ 100 de face e os identificadores dos títulos. Na Selic, cada taxa diária entra do início inclusive ao vencimento final exclusive.

Se a despesa futura for em reais, o critério econômico é o retorno líquido medido em reais frente à alternativa local de prazo comparável. Se a despesa for em dólares, ter parte do valor na moeda do compromisso pode reduzir o risco de faltar dinheiro na data do pagamento, mesmo em um período em que a Selic rende mais.
