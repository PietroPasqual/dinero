# Guia do Dinero para quem pesquisa estratégias em reais

[Pesquisa mais recente sobre reais, dólar e duas novas estratégias](PESQUISA-BRL.md)

O Dinero permite testar uma regra de compra e venda antes de considerar uma simulação em tempo real. **Na primeira revisão de 29/11/2026, nenhum dos 48 testes com dados de mercado recebeu aprovação para paper trading.** Há também sete rodadas de demonstração. Várias rodadas testam a mesma estratégia em ativos ou períodos diferentes.

## Primeiros cinco minutos

Após extrair o ZIP, abra um terminal na pasta que contém `cli.py` (`quant_lab_v3`). Use Python 3.12, a versão configurada no workflow do projeto. No Linux ou macOS, prepare o ambiente assim.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

No Windows PowerShell, use `.\.venv\Scripts\Activate.ps1` para ativar o ambiente. Depois da instalação, os comandos abaixo funcionam offline.

```bash
python cli.py comecar
python cli.py list
python cli.py backtest --demo --market spot_brl --strategy donchian_long_only_spot
python cli.py glossario drawdown
python cli.py resumo
python cli.py dashboard
```

Abra `experiments/dashboard.html` no navegador. O tour e o backtest com `--demo` usam preços inventados. O resumo e o painel leem as rodadas gravadas no diário. Em `list`, a marca `SPOT-OK` identifica as estratégias que podem comprar ou ficar em caixa no mercado à vista.

## Testar uma hipótese com dados da Binance

Escolha a regra, o par e o período antes de ver o resultado. O exemplo abaixo testa se seguir uma tendência com médias móveis em BTC/BRL compensa os custos de negociar. A consulta aos preços é pública e dispensa chaves. Execute na pasta de `cli.py`.

```bash
python cli.py data-audit --market spot_brl --symbol BTCBRL --interval 4h --days 730 --detalhes
python cli.py gates --market spot_brl --symbol BTCBRL --strategy ema_regime_long_only_spot --interval 4h --days 730 --adaptive-slippage --is-perms 1000 --wf-perms 150 --detalhes
python cli.py resumo
```

1. **Confira os dados.** Veja quantas barras foram obtidas, se há lacunas e qual é o volume nos períodos menos líquidos. A auditoria sinaliza problemas, mas o comando pode continuar mesmo com avisos. Lacunas ou uma série desatualizada pedem investigação antes de interpretar o retorno.
2. **Confira os custos.** O perfil Spot BRL usa exposição de até 1×, funding zero e taxa de 0,10% por lado. O slippage padrão é de 0,05% por lado. Com `--adaptive-slippage`, o programa eleva essa estimativa quando metade do spread estimado supera o padrão. O preço efetivo de execução pode variar.
3. **Leia o trecho fora da amostra (OOS).** Em cada janela, o programa escolhe os parâmetros usando o treino anterior. A CLI deixa seis barras de intervalo entre o treino e o teste por padrão. Compare o retorno líquido, a maior queda desde um pico (drawdown) e a contagem de operações fechadas. O indicador de comprar e manter acompanha o preço bruto do ativo durante as mesmas barras.
4. **Guarde o diário.** Cada execução de `gates` acrescenta uma linha a `experiments/journal.jsonl`. O programa conta as tentativas anteriores do mesmo ativo, inclusive em outras moedas de cotação, e ajusta o limite do Gate 4. Rode uma pesquisa por vez sobre a mesma cópia do diário. No GitHub Actions, o workflow fornece o diário como artefato de cada execução. O próximo job parte do histórico presente no checkout.

## Como decidir ao ler os quatro testes

| Teste | O que conferir |
|---|---|
| 1 · Estabilidade no treino | O melhor *profit factor* (PF) precisa alcançar 1,15. Pelo menos 40% das configurações precisam ter PF acima de 1,05. O motor calcula PF pela soma dos ganhos e perdas por barra. |
| 2 · Acaso no treino | O sistema embaralha os candles e repete a busca de parâmetros. Em dados reais, usa pelo menos 1.000 permutações e exige p < 0,01. |
| 3 · Desempenho fora da amostra | Exige retorno positivo após custos, PF de pelo menos 1,05 e 30 operações fechadas. Comprar e manter é a referência de retorno e queda para interpretar o resultado. |
| 4 · Acaso fora da amostra | O sistema repete o teste em séries embaralhadas. Exige p < 0,05 e, para aprovar a simulação, p abaixo de 0,05 dividido pelo número de testes no ativo. O programa aumenta as permutações além do piso de 150 conforme o histórico. |

O p-valor mede quão incomum foi o desempenho frente às séries embaralhadas desse teste. A probabilidade de a próxima operação dar lucro continua desconhecida. Vermelho indica reprovação. Amarelo indica que os quatro Gates passaram e a correção por múltiplas tentativas falhou. Verde em dados reais permite acompanhar a regra em **paper trading**. Em simulação, registre preço previsto, preço simulado, custos e drawdown para comparar com o teste. O laboratório não envia ordens.

## Caso verificado em BTC/BRL

A rodada acima usou 4.379 candles fechados de quatro horas, sem lacunas detectadas. O primeiro candle abriu em 29/11/2024 às 16h UTC e o último em 29/11/2026 às 08h UTC. O trecho fora da amostra começa em 11/02/2026 às 12h UTC. A taxa usada foi 0,10% e o slippage estimado foi 0,068% por lado.

| Medida fora da amostra | Médias móveis | Comprar e manter |
|---|---:|---:|
| Retorno no período | +9,38% | −3,33% |
| Maior queda desde um pico | −12,17% | −27,00% |

**A estratégia reprovou nos quatro Gates.** No treino, o melhor PF foi 0,991 e nenhuma configuração alcançou o platô exigido. O Gate 2 obteve p = 0,2038. Fora da amostra, o PF chegou a 1,101, mas houve apenas 27 operações fechadas. No Gate 4, p = 0,05526 em 560 permutações. O limite corrigido para a 14ª tentativa no BTC era cerca de 0,00357. O ganho observado e a queda menor que a do ativo justificam olhar os números, mas são insuficientes para avançar a estratégia à simulação.

O ZIP original identificava o commit `b48bf332b30ed3eb1cdf7b054ebdc62721e7df46`. Suas 54 linhas históricas incluem 47 rodadas de mercado e sete demos. A linha 55 contém esta revisão. O histórico anterior foi preservado com as métricas produzidas pelas versões da época.

## Conferir o resultado depois que os preços mudarem

A CLI usa uma janela móvel. Para repetir **esta** medição, use o CSV congelado incluído no pacote e os parâmetros abaixo. Salve o trecho em um arquivo Python ao lado de `cli.py` e execute-o ali. O código compara o relatório completo com a linha 55, sem acrescentar uma tentativa ao diário. A proteção `if __name__` permite usar os processos de cálculo também no Windows.

```python
import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pandas as pd

from quant_lab.engine import BacktestConfig, df_to_ohlc
from quant_lab.gates import run_four_gates
from quant_lab.strategies import get_strategy


if __name__ == "__main__":
    csv = Path("validacao/BTCBRL-4h-20261129.csv")
    assert hashlib.sha256(csv.read_bytes()).hexdigest() == (
        "bba278e35853e3b1596c232d3888c21a5693081d3e98d60d87e46ef989e6f452"
    )
    cfg = replace(BacktestConfig.for_market("spot_brl"), slippage_rate=0.00068)
    report = run_four_gates(
        df_to_ohlc(pd.read_csv(csv)), get_strategy("ema_regime_long_only_spot"),
        cfg, is_perms=1000, wf_perms=560, embargo_bars=6, seed=42,
    )
    lines = Path("experiments/journal.jsonl").read_text(encoding="utf-8").splitlines()
    antigo, novo = json.loads(lines[54])["report"], report.to_dict()
    # Campos criados depois dessa rodada ficam de fora da comparação.
    m_antigo, m_novo = antigo.pop("gate3_wf_metrics"), novo["gate3_wf_metrics"]
    assert {k: novo[k] for k in antigo} == antigo
    assert {k: m_novo[k] for k in m_antigo} == m_antigo
    print("Relatório reproduzido.")
```

## O que mudou nesta revisão

- Em BRL, o Gate 3 só aprova quem rendeu mais que o CDI e mais que só segurar o ativo no mesmo trecho fora da amostra. Com dados reais, vale o maior entre a Selic oficial do período e 14,10% ao ano; nenhuma taxa informada baixa esse piso. No `spot_brl` o caixa parado não rende, então a exigência é dura para estratégias que ficam muito tempo fora do mercado; o modo `brasil_cdi` remunera esse caixa: nos gates, a 14,10% ou à taxa de `--cdi-anual`; no `backtest` simples, pela Selic oficial de cada dia.
- Em BRL, o Gate 3 também exige render mais que uma **carteira parada**, que mantém o tempo todo a exposição média da regra. Se a parada vai igual ou melhor, escolher a hora de entrar e sair não ajudou. A média só é conhecida no fim e a parada não paga reajustes. Rodadas antigas do diário não têm esse campo.
- No painel, cada teste reprovado diz o que faltou, por exemplo "Faltou ter pelo menos 30 operações". A comparação usa as réguas atuais de `gates.py`, mesmo em rodadas antigas.
- Em "Como o dinheiro cresceu", passe o mouse ou toque em um dia para ler quanto teria a estratégia, o CDI e quem só segurou. São valores antes do imposto; a resposta no topo do painel já desconta o imposto.
- O resumo diz "não provada" e mostra o alcance do teste: a menor vantagem sobre o CDI que aquele tempo de dados mostraria em 80% das vezes. É uma aproximação e não muda nenhum gate.
- `python validacao/medir_longo_prazo.py` mede carteiras simples desde 2000 para o botão "E no longo prazo?". Com `--congelado`, refaz a conta só com o CSV guardado. É estudo, não passa pelos 4 Gates.
- O botão "CDB, LCI ou Tesouro?" compara quanto sobra depois do imposto, com as taxas que a pessoa digitar. LCI e LCA emitidas a partir de 1/1/2027 pagam 5% ([Lei 15.588/2026](https://legis.senado.leg.br/norma/44661902/publicacao/44668630), arts. 36, 38 e 40). O CDI usado é a última Selic do painel, mantida igual até o fim.
- No mercado `b3_avista`, o CDI e as taxas anuais usam 252 pregões por ano, e não 365 dias. Com dados reais, o caixa e a exigência de CDI do Gate 3 usam a Selic diária do Banco Central, e `--cdi-anual` é recusado.
- `--testes-planejados N` fixa a régua do Gate 4 em 0,05/N desde o primeiro teste de um lote declarado antes. O diário guarda as datas e uma impressão digital dos dados de cada rodada.
- O motor conta uma operação para o mínimo do Gate 3 quando ela fecha. Uma posição aberta no fim da série ainda afeta o patrimônio. Liquidação encerra a operação.
- O Gate 4 compara o p-valor com o limite corrigido antes de arredondar para exibição. O painel conta aprovações para simulação usando dados reais e a decisão corrigida.
- O primeiro treino do walk-forward é idêntico em todas as permutações do Gate 4. O motor reaproveita o ajuste do Gate 1 nessa janela e refaz a busca nas janelas seguintes. A rodada de BTC/BRL produziu as mesmas métricas e distribuições antes e depois dessa otimização.
- A pesquisa Spot recusa estratégias que podem vender a descoberto e configurações de funding diferente de zero.

Para investigar uma melhora de rendimento, registre antes do próximo teste a alteração proposta e o motivo econômico. Por exemplo, se a hipótese for reduzir custos negociando menos, compare a nova regra e a original no mesmo período reservado, com os mesmos custos. Observe retorno líquido, drawdown e número de operações. Se a ideia surgiu ao olhar o caso acima, reserve um período posterior para avaliá-la. Ajustes repetidos sobre os mesmos candles diminuem o valor deles como confirmação independente.
