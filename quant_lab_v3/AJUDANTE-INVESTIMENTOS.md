# Dinero View — Documentação Técnica, Embasamento Científico & Regulatório e Passo a Passo

> **Escopo e enquadramento regulatório:** o Dinero View é uma ferramenta educacional, aberta e de autoatendimento (*self-directed*) para simulação histórica, organização de carteira, cálculo tributário e planejamento de aportes executada 100% no navegador. **Não presta consultoria nem recomendação de investimento** nos termos da [Resolução CVM nº 19/2021](https://conteudo.cvm.gov.br/legislacao/resolucoes/resol019.html) (alterada pelas Resoluções 179/23 e 250/26).

---

## 1. Diagnóstico do investidor brasileiro e validação do repositório

### 1.1 O problema real no Brasil (ANBIMA — 9ª Edição do Raio X do Investidor, 2026)
Os dados da [9ª edição do Raio X do Investidor Brasileiro (ANBIMA, abril de 2026)](https://www.anbima.com.br/pt_br/especial/raio-x-do-investidor-brasileiro.htm) ([relatório completo PDF](https://www.anbima.com.br/data/files/BE/05/B0/55/1EABD91008E6DAD9F82BA2A8/Raio-X-do-Investidor-9-edicao.pdf)) expõem exatamente por que ferramentas neutras, transparentes e com travas comportamentais são necessárias:
- **36% da população** (60,6 milhões de pessoas) investe em produtos financeiros, e **61% dos investidores ainda usam poupança** (em queda frente aos 75% de cinco anos antes, com migração gradual para títulos privados, que subiram de 8% para 20%).
- **31% da população não possui reserva financeira**; entre os 69% que dizem ter reserva, **43% consumiriam tudo em até 6 meses**.
- **Apenas 21% da população** já passou por algum curso ou treinamento de educação financeira — porém, entre quem passou, **39% mantêm perfil diversificado** (mais que o dobro da média populacional de 17%).
- **17% da população fez apostas online (*bets*) em 2025** (20% dos apostadores ainda enxergam apostas como "investimento"), e **42% dos investidores** já relataram exposição a tentativas de fraude ou golpe financeiro.
- **9% dos investidores já usam assistentes de IA** para buscar informação financeira, sobretudo na Geração Z (49%) e entre perfis diversificados (77%).

### 1.2 Validação técnica do repositório `dinero-main`
A auditoria no código-fonte (`quant_lab_v3/`, `docs/index.html` e `.github/workflows/dinero_daily.yml`) validou o motor quantitativo e identificou as lacunas que separavam o site de um **ajudante prático completo para o dia a dia do investidor**:

| Frente auditada | Estado inicial | Evolução implementada e validada |
| --- | --- | --- |
| Motor quantitativo & regras BR (`quant_lab_v3`) | 352 testes passando | Preservado integralmente (zero look-ahead, 4 Gates + Bonferroni, Selic/CDI, PTAX, IPCA, Focus). |
| Pipeline diário (`dinero_daily.yml`) | Ativo (08h, 12h, 16h BRT) | `docs/index.html` e `experiments/dinero_view.html` atualizados preservando os 729 dias live até 23/12/2026 e os 4 ETFs da B3 (`B5P211`, `BOVA11`, `GOLD11`, `IVVB11`). |
| Contraste, daltonismo e CVM (`test_visual.py`) | WCAG AA (>= 4,5:1) | 100% mantido; CSS novo usa exclusivamente tokens `:root`/`body.light-theme` e escala `--t1`..`--t5`. |
| Planejamento prático de aportes & tributos | Lacunas críticas | Adicionados no `#planoDialog`: **1) Rebalanceamento só com dinheiro novo**, **2) Simulador de meta e renda real acima do IPCA**, **3) Checklist pré-aporte persistente**, **4) Simulador de venda, DARF (6015/1897) e IOF regressivo (30 dias)**. |
| Gestão da carteira (`Meu Aporte`) | Sem composição visual, sem backup e sem extrato IR | Adicionados **composição proporcional visual**, **backup/restauração JSON validado** e **extrato CSV padrão Excel Brasil** com preço médio por ativo. |
| Higiene de UX/UI (`base-design-web`) | 2 chamadas `window.confirm()`, sem anti-FOUC e sem `@media print` | Confirmação inline em 2 cliques (reset 4,5 s), `<script id="themeInit">` anti-FOUC, `viewport-fit=cover, interactive-widget=resizes-content` e `@media print`. |
| Cobertura automatizada | 352 testes | **374/374 testes passando** (`+22` testes novos em `tests/test_ajudante_investimentos.py`). |

---

## 2. Embasamento científico, de mercado e regulatório

Cada decisão de produto no Dinero View é ancorada em evidência empírica e legislação brasileira vigente em 2026.

### 2.1 Alocação de ativos vs. *Market Timing* (com precisão acadêmica)
- **Referências:** Brinson, Hood & Beebower (1986), Xiong, Ibbotson, Idzorek & Chen (2010) — [*The Importance of Asset Allocation*](https://www.researchgate.net/publication/256006024_The_Importance_of_Asset_Allocation) — e revisão do [CFA Institute (*Setting the Record Straight on Asset Allocation*)](https://rpc.cfainstitute.org/blogs/enterprising-investor/2012/setting-the-record-straight-on-asset-allocation).
- **O que a evidência realmente mostra:** o estudo clássico de 1986 frequentemente é citado de forma imprecisa como se a alocação explicasse "93% do retorno". Como esclareceram Ibbotson e o CFA Institute, cerca de **três quartos da variação temporal** de uma carteira típica vêm do movimento geral do mercado (*beta*), enquanto a parcela restante se divide entre política de alocação específica e gestão ativa. Em carteiras tradicionais diversificadas, porém, a decisão de **estar exposto às classes certas** domina de longe tentativas frequentes de acertar topo e fundo — razão pela qual o Dinero View compara toda estratégia ativa contra uma **carteira parada** e contra o **CDI**.

### 2.2 Rebalanceamento por novos aportes (*Cash-Flow Rebalancing*)
- **Referências:** [Vanguard — *Best Practices for Portfolio Rebalancing* (Kinniry & Zilbering)](https://indexacapital.com/bundles/unaiadvisor/docs/papers/2010-Vanguard-Best-practices-for-portfolio-rebalancing.pdf) e [Vanguard — *Rebalancing your portfolio*](https://investor.vanguard.com/investor-resources-education/portfolio-management/rebalancing-your-portfolio).
- **Achado central:** rebalancear serve primariamente para **controlar risco** (impedir que um ativo volátil assuma peso excessivo após forte alta), e não para maximizar retorno. A diferença de retorno ajustado ao risco entre frequências mensais, trimestrais ou anuais é marginal; o fator decisivo em contas tributáveis é **evitar vendas que disparam imposto de renda e custos operacionais**, direcionando novos aportes e proventos apenas para as classes abaixo da meta.
- **No código (`calcularRebalanceamentoAporte`):** calcula o déficit de cada classe sobre o patrimônio pós-aporte (`metaValor - atualValor`, truncado em `>= 0`) e distribui o aporte exclusivamente nos déficits positivos.

### 2.3 Finanças comportamentais e o *Behavior Gap*
- **Referências:** [Morningstar — *Mind the Gap US 2026*](https://www.morningstar.com/business/insights/research/mind-the-gap) (agosto de 2026), [Morningstar Investing Insights](https://www.morningstar.com/podcasts/investing-insights/investors-still-need-mind-gap-their-funds-returns) e *Prospect Theory* de Kahneman & Tversky ([síntese acadêmica](https://en.wikipedia.org/wiki/Prospect_theory)).
- **Achado central:** nos 10 anos encerrados em 31/12/2025, o dólar médio investido em fundos e ETFs de ações nos EUA rendeu **8,7% a.a.** contra **9,9% a.a.** dos próprios fundos — uma perda comportamental de **1,2 p.p./ano (~12% do retorno total)** causada por entradas e saídas reativas. Fundos menos voláteis tiveram captura muito superior (em alternativos, os menos voláteis capturaram 98% do retorno total vs. captura negativa nos mais voláteis; fundos mais baratos capturaram 90,0% vs. 84,0% nos mais caros). Pela *Prospect Theory*, a aversão à perda leva o investidor a liquidar posições justamente no vale do drawdown.
- **No código:** combinação do **checklist pré-aporte (`#planoChecks`)**, do teto por pior queda histórica em **Quanto posso arriscar?** (`#perfilDialog`) e do alerta automático em `#planoDialog` quando a soma fora da Renda Fixa excede esse teto.

### 2.4 Acúmulo real e Taxa Segura de Retirada (*Safe Withdrawal Rate*)
- **Referências:** William Bengen (1994), *Trinity Study* (Cooley, Hubbard & Walz, 1998) e [Morningstar — *Safe Withdrawal Rate for Retirement*](https://www.morningstar.com/retirement/morningstars-retirement-income-research-finding-your-safe-withdrawal-rate) (dezembro de 2026; resumo metodológico em [Richify](https://www.richify.ai/learn/safe-withdrawal-rate)).
- **Achado central:** a regra dos **4%** funciona retirando 4% no primeiro ano e corrigindo esse valor pela inflação nos anos seguintes, calibrada para 30 anos nos EUA. Seu principal ponto de falha é o **risco de sequência de retornos** (*sequence-of-returns risk*) nos primeiros anos de retirada. Pesquisas recentes da Morningstar situam taxas iniciais seguras entre **~3% baixo e ~4%**, dependendo de valuations e juros reais.
- **No código (`simularMetaPatrimonial`):** calcula tudo em **poder de compra de hoje** (taxa real anual acima do IPCA, com dica automática do **Boletim Focus**) e exibe lado a lado as faixas de **4,0% a.a.** e **3,5% a.a.** (mais conservadora para horizontes longos), alertando que a conta é pré-IR.

### 2.5 Anti-Overfitting e *Multiple Testing* (4 Gates + Bonferroni)
- **Referência:** Bailey & López de Prado (2014), [*The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and Non-Normality* (SSRN 2460551)](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf) e [Folio Lab — DSR](https://www.foliolab.ai/docs/metrics/deflated-sharpe-ratio).
- **Achado central:** ao testar muitas regras e parâmetros, a probabilidade de um falso positivo ("sorte no passado") cresce rapidamente mesmo em séries aleatórias, e estratégias sobreajustadas tendem a inverter fora da amostra.
- **No código:** o motor `quant_lab_v3` exige aprovação simultânea nos **4 Gates** (platô in-sample, permutação OHLC `p < 0,01`, walk-forward acima do CDI e do Buy & Hold com `>= 30` operações, e permutação OOS abaixo do limiar de Bonferroni).

### 2.6 Marco tributário e regulatório brasileiro (atualizado 2026)

| Tema | Regra oficial verificada (2026) | Onde está aplicada no Dinero View |
| --- | --- | --- |
| **Consultoria vs. ferramenta educacional** | [Resolução CVM nº 19/2021](https://conteudo.cvm.gov.br/legislacao/resolucoes/resol019.html) (alt. Res. 179/23 e 250/26) | Aviso explícito em todos os diálogos; proibição testada de termos imperativos de compra (`test_perfil_risco.py`, `test_tutorial.py`, `test_ajudante_investimentos.py`). |
| **Renda Fixa — IR regressivo** | [Receita Federal (Tabela 2026)](https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/tabelas/2026) / Lei 11.033/2004: **22,5%** (<=180d), **20%** (181–360d), **17,5%** (361–720d), **15%** (>720d). Retido na fonte. | `aliquotaRendaFixa()`, `#rendaDialog`, `simularVendaDarf()`. |
| **Renda Fixa — IOF regressivo (< 30 dias)** | [Decreto 6.306/2007, art. 32](https://despezzas.com/blog/iof-resgate-antes-30-dias) ([tabela](https://www.paggo.com.br/blog/tabela-iof)): **96%** no 1º dia até **0%** no 30º dia corrido. Ordem exata: **IOF incide primeiro** sobre o rendimento; o **IR incide sobre o que sobra após o IOF**. | `IOF_TABELA`, `aliquotaIofRegressivo()` e `simularVendaDarf({ tipo: 'rf' })`. |
| **Ações BR à vista (B3)** | Isento de IR se vendas totais no mês <= **R$ 20.000**; acima disso, **15%** sobre o lucro líquido (permite compensar prejuízo anterior na mesma modalidade). **DARF código 6015** até o último dia útil do mês seguinte (mínimo R$ 10,00). | `impostoDoMes()` e `simularVendaDarf({ tipo: 'acao' })`. |
| **ETFs de Renda Variável (B3)** | **Sem isenção de R$ 20 mil**; **15%** em operações comuns (permite compensação de prejuízos). **DARF código 6015** (mínimo R$ 10,00). | `impostoDoMes()` e `simularVendaDarf({ tipo: 'etf_rv' })`. |
| **Criptoativos (corretora nacional)** | Isento até **R$ 35.000** em alienações no mês (soma todas as moedas; troca cripto-cripto conta como venda); acima disso, **15%** até R$ 5M de ganho (sem compensação de prejuízo de bolsa). **DARF código 1897** criado pelo **ADE Codar 16/2026** (DOU 29/04/2026), além da **DeCripto (IN RFB 2.291/2025)** ([referência 2026](https://www.traderbrasil.com/bitcoin-na-veia/calculadora-imposto-renda-criptomoedas.php)). | `simularVendaDarf({ tipo: 'cripto' })` com código `1897` e aviso de não compensação. |
| **Tesouro Direto (Custódia B3)** | [B3 Tarifas](https://www.b3.com.br/pt_br/produtos-e-servicos/tarifas/tarifas-de-tesouro-direto/) / [Tesouro Direto](https://www.tesourodireto.com.br/b/entenda-a-nova-taxa-de-custodia): **0,20% a.a.** (Tesouro Selic isento até R$ 10.000 em estoque por CPF; marcação a mercado no Tesouro IPCA+ em venda antecipada). | `#rendaDialog` (`compararRendaFixa()`). |
| **FGC** | [FGC Oficial](https://www.fgc.org.br/sobre-garantia-fgc) / [Banco Central](https://www.bcb.gov.br/meubc/faqs/p/valor-maximo-garantido-pelos-fundos): até **R$ 250 mil** por CPF e instituição/conglomerado, teto global de **R$ 1 milhão a cada 4 anos**. | `#rendaDialog` e checklist. |

---

## 3. Mapa técnico das melhorias entregues

Todas as alterações foram aplicadas em `quant_lab_v3/quant_lab/templates/dinero_view_template.html` e sincronizadas em `docs/index.html` e `quant_lab_v3/experiments/dinero_view.html`:


### 3.0 Novo diálogo `#inicioDialog` ("Começando do zero" — trilha para iniciantes)
Botão em destaque como primeiro atalho da tela (e indexado na busca `Ctrl+K` por `iniciante`, `reserva de emergencia`, `poupanca` e `glossario`):
- **1. Calculadora de Reserva de Emergência (`calcularReservaEmergencia`)**: calcula a meta (6 meses de gastos essenciais para CLT/renda estável ou 12 meses para autônomo/renda variável), o progresso atual e compara o tempo para completar a reserva rendendo ~100% do CDI líquido versus dinheiro parado.
- **2. Poupança vs. 100% do CDI líquido (`compararPoupancaCdi`)**: aplica a regra legal da Poupança (Lei 12.703/2012: 0,5% a.m. + TR quando Selic > 8,5% a.a., ou 70% da Selic quando <= 8,5% a.a., isenta de IR) contra 100% do CDI já descontando o IR regressivo de cada depósito com a Selic real do painel. A TR é um campo editável, preenchido com a média dos últimos 12 meses da [série 7811 do Banco Central](https://api.bcb.gov.br/dados/serie/bcdata.sgs.7811/dados/ultimos/12?formato=json) e atualizado todo dia pelo workflow (`quant_lab/poupanca.py`).
- **3. Roteiro guiado em 3 passos com atalhos diretos**: conecta o iniciante na ordem certa para **CDB, LCI ou Tesouro?**, **Quanto posso arriscar?** e **Planejar próximo aporte**.
- **4. Dicionário sem economês (`<details>`)**: explica em 1 frase simples os 8 termos essenciais (Selic, CDI, IPCA, Liquidez diária, FGC, Tesouro Direto, ETF e IOF regressivo).

1. **Diálogo `#planoDialog` ("Planejar próximo aporte")** — 4 ferramentas integradas em um único fluxo:
   - **Bloco 1 — Rebalanceamento sem venda (`calcularRebalanceamentoAporte`)**: presets didáticos (80/20, 60/40, 50/50), validação ao vivo de soma = 100%, importação em 1 clique da aba *Meu Aporte* (`preencherAtualDeMeuAporte`) e alerta automático caso a parcela de risco exceda o teto calculado em *Quanto posso arriscar?*.
   - **Bloco 2 — Simulador de acúmulo e renda real (`simularMetaPatrimonial`)**: juros compostos reais acima do IPCA com referência automática do Focus e estimativa de retirada sustentável a 4,0% e 3,5% a.a.
   - **Bloco 3 — Checklist pré-aporte (`carregarChecklistPlano`)**: 5 verificações salvas em `localStorage` (`dinero_checklist_plano`).
   - **Bloco 4 — Simulador de venda, DARF e IOF (`simularVendaDarf` + `aliquotaIofRegressivo`)**: calcula IOF dia a dia (1 a 30 dias), IR regressivo, isenções de R$ 20 mil / R$ 35 mil, abatimento de prejuízo anterior, regra de acúmulo abaixo de R$ 10,00 e código correto do DARF (`6015` ou `1897`).
2. **Aba `Meu Aporte` evoluída para rastreador real de carteira**:
   - **Barra e lista de composição atual (`renderCarteiraMix`)** em DOM seguro (`textContent`).
   - **Backup/Restauração JSON (`serializarBackupCompras` + `comprasSalvas`)** com validação estrita por `compraValida()`.
   - **Exportação de extrato CSV (`serializarExtratoComprasCsv`)** no padrão Excel Brasil (BOM UTF-8, separador `;`, vírgula decimal e preço médio por ativo para conferência do IR anual).
   - **Botão direto** para abrir `#planoDialog` já preenchido com os saldos atuais.
3. **Polimento UX/UI (`base-design-web`)**:
   - Remoção total de `window.confirm()`, substituído por confirmação inline em 2 cliques (4,5 s de reset).
   - Script síncrono anti-FOUC (`<script id="themeInit">`) antes da primeira pintura.
   - Viewport mobile blindado (`viewport-fit=cover, interactive-widget=resizes-content`) e folha `@media print`.

---

## 4. Passo a passo operacional

### Etapa 1 — Validar e aplicar no seu clone local
1. Extraia `dinero-main-ajudante-investimentos.zip` ou copie os 5 arquivos atualizados para o repositório `PietroPasqual/dinero`:
   - `quant_lab_v3/quant_lab/templates/dinero_view_template.html`
   - `quant_lab_v3/tests/test_ajudante_investimentos.py`
   - `quant_lab_v3/AJUDANTE-INVESTIMENTOS.md`
   - `docs/index.html`
   - `quant_lab_v3/experiments/dinero_view.html`
2. Rode a suíte completa de testes:
   ```bash
   cd quant_lab_v3
   python -m unittest discover -s tests -v
   ```
   Confirme **`Ran 387 tests ... OK`**.
3. Faça a homologação local em navegador (desktop e largura mobile `<= 768px`):
   ```bash
   python -m http.server 8000 -d ../docs
   ```
   - Teste o fluxo completo em **Planejar próximo aporte** (rebalanceamento 60/40, meta real 10 anos, checklist persistente e simulador de DARF para Ações <= 20k, ETFs, Cripto > 35k com DARF 1897 e Renda Fixa em 10 dias com IOF).
   - Em **Meu Aporte**, registre 2 compras, confira a barra de composição, teste **Salvar backup (JSON)**, **Baixar extrato (CSV)**, a confirmação em 2 cliques de **Apagar todas** e a restauração do JSON.
   - Teste `Ctrl+K` com `darf`, `iof`, `rebalancear` e `checklist`, além de alternar tema claro/escuro e recarregar (zero flash).

### Etapa 2 — Publicar no GitHub Pages
```bash
git status
git add quant_lab_v3/quant_lab/templates/dinero_view_template.html \
        quant_lab_v3/tests/test_ajudante_investimentos.py \
        quant_lab_v3/AJUDANTE-INVESTIMENTOS.md \
        docs/index.html \
        quant_lab_v3/experiments/dinero_view.html
git commit -m "feat(view): ajudante completo de investimentos (rebalanceamento, meta real, DARF/IOF 2026, CSV/JSON)"
git push origin main
```
Na aba **Actions**, confirme a execução verde do workflow **Dinero Spot BRL (Pesquisa & Testes)** (que executa todos os 387 testes, atualiza os dados live e publica em `github-pages`).

### Etapa 3 — Rotina mensal de uso como ajudante de investimentos
1. **Checklist pré-aporte (1 min):** abra **Planejar próximo aporte** e confira os 5 itens (dívida cara zerada + reserva de 6+ meses em liquidez diária).
2. **Teto de risco semestral (2 min):** execute **Quanto posso arriscar?** sempre que mudar renda, horizonte ou reserva.
3. **Escolha da Renda Fixa do mês (2 min):** compare taxas reais do banco em **CDB, LCI ou Tesouro?** (já considerando IR, custódia B3 de 0,20% a.a. e FGC).
4. **Rebalanceamento sem imposto (2 min):** em **Planejar próximo aporte**, clique em **Puxar de Meu Aporte**, atualize a Renda Fixa/CDI e calcule quanto aportar em cada classe abaixo da meta.
5. **Antes de qualquer venda (1 min):** rode a **Seção 4 (Simular venda, DARF e IOF)** para checar se fica abaixo da isenção de R$ 20 mil / R$ 35 mil, se há IOF (< 30 dias) ou se gera DARF 6015 / 1897.
6. **Registro e backup (1 min):** lance as compras em **Meu Aporte**, salve o **backup JSON** e, no fim do ano, baixe o **extrato CSV** com os preços médios consolidados.

### Etapa 4 — Próximas evoluções recomendadas (roadmap atualizado)
| Prioridade | Evolução | Benefício direto |
| --- | --- | --- |
| **P1** | **Histórico de proventos/dividendos** em *Meu Aporte* | Medir retorno total (*total return*) somando valorização + dividendos/JCP. |
| **P2** | **Carteira de vendas realizadas** conectada ao simulador de DARF | Acumular automaticamente o total vendido no mês corrente e o saldo de prejuízo compensável. |
| **P3** | **Expandir ETFs nativos em `quant_lab/b3.py`** | Incluir ETF de Tesouro Selic (`LFTB11`/`LFTS11`) e FIIs para cobertura direta no gráfico e no rebalanceador. |
| **P4** | **Service Worker offline (`docs/sw.js`)** | Garantir abertura instantânea do PWA instalado no celular mesmo sem rede. |

---

## 5. Fontes e referências externas

1. **ANBIMA (Abril 2026)** — [*Raio X do Investidor Brasileiro — 9ª Edição*](https://www.anbima.com.br/pt_br/especial/raio-x-do-investidor-brasileiro.htm) e [Relatório Completo (PDF)](https://www.anbima.com.br/data/files/BE/05/B0/55/1EABD91008E6DAD9F82BA2A8/Raio-X-do-Investidor-9-edicao.pdf).
2. **Vanguard** — [*Rebalancing your portfolio*](https://investor.vanguard.com/investor-resources-education/portfolio-management/rebalancing-your-portfolio) e Kinniry Jr. & Zilbering, [*Best practices for portfolio rebalancing*](https://indexacapital.com/bundles/unaiadvisor/docs/papers/2010-Vanguard-Best-practices-for-portfolio-rebalancing.pdf).
3. **Morningstar (2026)** — [*Mind the Gap US 2026*](https://www.morningstar.com/business/insights/research/mind-the-gap) e [*Safe Withdrawal Rate for Retirement*](https://www.morningstar.com/retirement/morningstars-retirement-income-research-finding-your-safe-withdrawal-rate).
4. **Ibbotson, R. G. / CFA Institute** — [*The Importance of Asset Allocation*](https://www.researchgate.net/publication/256006024_The_Importance_of_Asset_Allocation) e [*Setting the Record Straight on Asset Allocation*](https://rpc.cfainstitute.org/blogs/enterprising-investor/2012/setting-the-record-straight-on-asset-allocation).
5. **Bailey, D. H. & López de Prado, M. (2014)** — [*The Deflated Sharpe Ratio* (SSRN 2460551)](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf).
6. **Kahneman, D. & Tversky, A.** — [*Prospect Theory*](https://en.wikipedia.org/wiki/Prospect_theory).
7. **CVM** — [*Resolução CVM nº 19/2021*](https://conteudo.cvm.gov.br/legislacao/resolucoes/resol019.html).
8. **Receita Federal & Tributação 2026** — [*Tabela de Tributação 2026*](https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/tabelas/2026), [*IOF regressivo — Decreto 6.306/2007*](https://despezzas.com/blog/iof-resgate-antes-30-dias) e [*DARF 6015 / DARF 1897 (ADE Codar 16/2026) e DeCripto*](https://www.traderbrasil.com/bitcoin-na-veia/calculadora-imposto-renda-criptomoedas.php).
9. **B3 & Tesouro Direto** — [*Tarifas de Tesouro Direto*](https://www.b3.com.br/pt_br/produtos-e-servicos/tarifas/tarifas-de-tesouro-direto/) e [*Taxa de custódia*](https://www.tesourodireto.com.br/b/entenda-a-nova-taxa-de-custodia).
10. **FGC & Banco Central** — [*Sobre a garantia do FGC*](https://www.fgc.org.br/sobre-garantia-fgc) e [*FAQ Banco Central*](https://www.bcb.gov.br/meubc/faqs/p/valor-maximo-garantido-pelos-fundos).
