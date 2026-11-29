# Quant Lab v3 — Pesquisa 4-Gates + Desk Bridge Read-Only (Freqtrade) + Decision Gates para Claude Opus 5.5

[Guia de uso em português e validação com BTC/BRL](GUIA.md) · [Pesquisa de câmbio, juros e estratégias Spot](PESQUISA-BRL.md)

Une o melhor dos dois mundos:
- **Pesquisa rigorosa (custo zero local):** motor determinístico com taxas, slippage e *funding rate*, 4 estratégias OHLC, permutação OHLC completa (4 Gates), diário anti-p-hacking (Bonferroni) e dashboard HTML automático.
- **Operação segura (Desk-in-a-Box para Opus 5.5):** ponte estritamente *read-only* para o Freqtrade em `dry_run` (`127.0.0.1`), camada de decisão tipada (local gratuita agora, compatível com TypeSafe Jev depois) e política de autonomia em 5 níveis (0–4).

## Estrutura

```
quant_lab_v3/
├── cli.py                         # CLI: list, registry, backtest, gates, batch, dashboard
├── requirements.txt               # numpy, pandas (mcp opcional para Claude Opus 5.5)
├── bridge/
│   └── freqtrade-config.example.json  # Config seguro travado em dry_run + 127.0.0.1
├── prompts/
│   └── opus_5_5_desk.md           # Prompt pronto para o Claude Opus 5.5
├── tests/
│   └── test_lab.py                # Testes de zero look-ahead, OHLC, bridge, gates e kill switch
└── quant_lab/
    ├── data_loader.py             # Binance pública + cache local + ticker registry + --demo
    ├── engine.py                  # Backtest determinístico (taxas, slippage, funding 8h)
    ├── strategies.py              # ema_crossover, donchian_breakout, rsi_mean_reversion, volatility_breakout
    ├── gates.py                   # 4 Gates com permutação OHLC completa
    ├── journal.py                 # Log JSONL + ajuste de Bonferroni
    ├── dashboard.py               # Gera experiments/dashboard.html com gráficos SVG
    ├── paper_trader.py            # Simulador paper com kill switch diário
    ├── freqtrade_bridge.py        # Ponte estritamente somente leitura para Freqtrade (localhost)
    ├── decision_gate.py           # 4 decisões tipadas + política de autonomia níveis 0-4
    └── mcp_server.py              # Servidor MCP completo para Claude Opus 5.5
```

## Nunca fez isso antes? Comece aqui

```bash
python cli.py comecar          # tour de 1 minuto, offline, explicando tudo em português simples
python cli.py glossario        # o que é drawdown, p-value, profit factor, Bonferroni... (ou: glossario drawdown)
python cli.py resumo           # o que já foi testado e se algo foi aprovado
```

Todo resultado agora vem com um **semáforo** e uma explicação em português:
- 🟢 passou em todos os testes → próximo passo é **paper trading** (dinheiro de mentira) por 2 semanas;
- 🟡 passou, mas pode ser sorte entre muitas tentativas → não opere;
- 🔴 reprovada → descarte.

O laboratório **nunca envia ordens** e nenhum resultado libera dinheiro real sozinho. Use `--detalhes` para ver também os números técnicos. No dashboard (`python cli.py dashboard`), cada cartão explica os 4 Gates em linguagem simples, e há um glossário no topo.

## Como começar passo a passo

### 1. Instalar e validar integridade (Fase 1)
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

### 2. Rodar os 4 Gates offline e abrir o dashboard
```bash
python cli.py batch --demo --is-perms 100 --wf-perms 50
```
Abra `experiments/dashboard.html` no navegador. Depois teste em dados reais da Binance (sem API key):
```bash
python cli.py gates --strategy donchian_long_only_spot --symbol BTCBRL --days 730   # usa no mínimo 1000/150 permutações (o Gate 4 sobe sozinho conforme o ativo acumula testes)
```

### 3. Conectar ao Claude Opus 5.5 via MCP (Fase 2)
```bash
pip install "mcp>=1.2.0,<2"   # o mcp 2.x renomeou FastMCP; não use 'pip install mcp' sem a trava
# Use o Python do .venv (onde estão numpy/pandas/mcp), não o python do sistema:
claude mcp add quant-lab -- /caminho/absoluto/para/quant_lab_v3/.venv/bin/python /caminho/absoluto/para/quant_lab_v3/quant_lab/mcp_server.py
# Windows: C:\caminho\quant_lab_v3\.venv\Scripts\python.exe C:\caminho\quant_lab_v3\quant_lab\mcp_server.py
```
O servidor sempre grava `experiments/` e `data_cache/` dentro da pasta do projeto, não importa de onde o Claude foi aberto.
Cole o conteúdo de `prompts/opus_5_5_desk.md` como instrução da sessão no Claude Code / Claude Desktop selecionando **Opus 5.5**.

### 4. Ligar o Freqtrade em `dry_run` (Fase 3)
1. Use `bridge/freqtrade-config.example.json` como base (mantenha `"dry_run": true` e `"listen_ip_address": "127.0.0.1"`).
2. Exporte as credenciais no ambiente antes de subir o servidor MCP (nunca coloque senhas no código):
   ```bash
   export FREQTRADE_API_URL="http://127.0.0.1:8080"
   export FREQTRADE_USERNAME="seu-usuario"
   export FREQTRADE_PASSWORD="sua-senha-forte"
   ```
3. (Opcional) Se um dia quiser plugar o **TypeSafe Jev** na camada de decisão tipada, basta definir `TYPESAFE_API_KEY` e `TYPESAFE_API_URL` no ambiente — sem alterar nenhuma linha de código.

## Paradigma Brasileiro (v4-BR — Base CDI/Selic & Multi-Ativo)

O Dinero agora modela o custo de oportunidade brasileiro diretamente no motor (`--market brasil_cdi`) e valida carteiras multi-ativo (`CDI + Dólar + BTC`) e cinco novas estratégias fracionárias sobre caixa remunerado a Selic/CDI. Veja a análise completa em [VALIDACAO-BRASIL.md](VALIDACAO-BRASIL.md).

```bash
python cli.py brasil
python cli.py backtest --demo --market brasil_cdi --strategy vol_target_cdi_br --interval 1d
```
