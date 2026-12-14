<p align="center"><img src="frontend/public/logo.png" width="88" alt="AutoQuant"></p>
<h1 align="center">AutoQuant</h1>
<p align="center"><strong>Turn a market hypothesis into a factor study you can audit.</strong></p>
<p align="center">
  <a href="README.md">简体中文</a> · English ·
  <a href="https://www.youtube.com/watch?v=_JiHgfZzS7U">▶ Watch the demo</a> ·
  <a href="docs/final_report/AutoQuant_Research_Report.pdf">Research paper</a> ·
  <a href="#quickstart">Quickstart</a> · <a href="#results">Results</a>
</p>

> Does a spike in five-day volume relative to its 60-day average improve stock rankings beyond an existing set of price and volume factors?

AutoQuant is a local research workbench for questions like this one. A language model proposes a factor and a test. The workbench checks fields, dates and approvals, then Microsoft Qlib trains the proposed model and its control. Follow a conclusion back to the exact expression, the comparison and the evidence that informed the next experiment.

[![Watch the AutoQuant demo on YouTube](https://img.youtube.com/vi/_JiHgfZzS7U/hqdefault.jpg)](https://www.youtube.com/watch?v=_JiHgfZzS7U)

[Watch on YouTube](https://www.youtube.com/watch?v=_JiHgfZzS7U) · [Open the simulated study after startup](http://127.0.0.1:8000/#demo)

## Quickstart

The workbench UI is in Chinese. The local walkthrough uses synthetic prices and requires neither market data nor a model key. To inspect the published experiment directly, jump to the [paper](docs/final_report/AutoQuant_Research_Report.pdf) or [full-precision tables](docs/final_report/supplementary/data/).

### 1. Start the workbench

Use **Windows PowerShell, Python 3.12 x64, Node.js 22.12+, npm 10+ and Git**. If you already have the source, start in the repository root and skip the first two lines.

~~~powershell
git clone https://github.com/NingchuanIC/auto_quant.git
Set-Location auto_quant
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --upgrade pip
& $python -m pip install "torch==2.15.0+cpu" --index-url https://download.pytorch.org/whl/cpu
& $python -m pip install -r backend/requirements.txt -c backend/constraints-windows-py312.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
npm --prefix frontend ci
npm --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
~~~

Leave the terminal running and open the [local demo](http://127.0.0.1:8000/#demo). It ranks 50 simulated stocks by ten-day momentum and compares subsequent five-day returns. Pause at a proposal, check its rules, approve it and compare the early and late periods. This walkthrough is separate from the CSI300 study.

### 2. Install sample data

Stop the server with `Ctrl+C` before installing data. If you have your own data, configure the market roots in [.env.example](.env.example) via your local `.env` instead.

~~~powershell
.\.venv\Scripts\python.exe scripts/install_stock_sample.py
.\.venv\Scripts\python.exe backend/scripts/verify_test250.py
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
~~~

The installer verifies a roughly 197 MB daily A-share snapshot and builds the `test250` pool. Selection requires complete basic fields from 2017-07-03 through 2019-04-26, introducing survivorship bias. Use this pool to exercise the workflow. Reproducing the paper requires the archived data snapshots and runtime versions. Futures and fundamental data require separate sources.

### 3. Test an idea

1. Open the [workbench](http://127.0.0.1:8000/). Choose DeepSeek or OpenAI in the API Key dialog. Local installations can also set `DEEPSEEK_API_KEY` before startup. Live runs send research text and result summaries to the provider and may incur fees.
2. Select stocks (股票) and manual approval (逐项审批). Paste the following brief and click **开始研究**.

   > Using LightGBM on test250, compare the baseline with a model that adds ten-day price momentum. Keep the train, validation and test windows fixed. Report Rank IC, turnover and maximum drawdown. Which results weaken the hypothesis?

3. Check the expression, dates and target before approval. A ten-day signal is `$close / Ref($close, 10) - 1`. The default target `Ref($close, -2) / Ref($close, -1) - 1` measures the return from the next close to the following close.
4. Compare both arms on matching dates and instruments. If rankings improve while costs rise, request a breakdown by period or check for overlap with existing factors. Save useful expressions to the factor sandbox.

## Results

The [paper](docs/final_report/AutoQuant_Research_Report.pdf) covers eight retrospectively selected CSI300 tasks on price, momentum, volume and liquidity. Each agent had 30 minutes per task. AutoQuant completed **39 training experiments and 35 formal paired evaluations**. It admitted 13 candidates, including five variants proposed after the initial submissions.

Independent replay used a shared evaluation protocol. Agents could see **Common** (2017-01-01 to 2020-08-01) during research. **Holdout** (2025-09-30 to 2026-09-14) was withheld. Values are means across tasks. Bold indicates the highest value in each column.

| Method | Common IC | Rank IC | ARR | Holdout IC | Rank IC | ARR |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Alpha20 | 0.0301 | 0.0333 | 4.72% | 0.0136 | 0.0103 | **3.61%** |
| Alpha20 + Original Seed | 0.0311 | 0.0338 | 4.93% | **0.0161** | **0.0118** | 2.71% |
| Guided RD-Agent | 0.0311 | 0.0341 | **6.88%** | 0.0149 | 0.0107 | 1.89% |
| **AutoQuant** | **0.0314** | **0.0343** | 5.63% | 0.0160 | 0.0109 | 2.19% |

IC measures correlation between predictions and realized returns. Rank IC measures rank correlation. ARR is annualized excess return after costs. Alpha20 fixes 20 expressions from Qlib's Alpha158 workflow. Original Seed adds an independent implementation of each task's starting idea.

AutoQuant led on Common IC and Rank IC. Alpha20 led on Holdout ARR. AutoQuant's Holdout ARR exceeded Guided RD-Agent's by 0.30 percentage points on average, with four wins apiece and a paired task-bootstrap 95% interval of −4.01 to +4.50 points. The tasks were selected after observing results and share a single later window that earlier project experiments had already examined. This comparison provides limited evidence of a persistent return advantage.

**Inside F005.** The first volume signal raised paired Common IC from 0.02659 to 0.03128 while Rank IC fell and turnover and costs rose. The three-day and five-day variants had a mean daily rank correlation of 0.925. The next experiment tested a detrended volume ratio. [Candidate sequence](docs/final_report/figures/case_f005.pdf) · [Task results](docs/final_experiment/tables/holdout_results.csv) · [Paired statistics](docs/final_experiment/tables/statistical_summary.json)

## Explore the code

- [React workbench](frontend/src/ResearchWorkbench.tsx) and [FastAPI routes](backend/app/research_v2/api.py) handle single studies, batches of up to 100 hypotheses and manual or automatic review.
- The [runtime](backend/app/research_v2/runtime.py) coordinates [registered stages](backend/app/research_v2/stages/), approvals, jobs and evidence. [Qlib adapters](backend/app/integrations/qlib/) support LightGBM, XGBoost, LinearModel and MLP.
- The [headless CLI](docs/HEADLESS_RESEARCH_CLI.md) runs and resumes studies. The [benchmark harness](benchmarks/factor_research_v2/) performs independent evaluation. See [contributing](CONTRIBUTING.md) for test commands.

## Local operation and limitations

Check [service health](http://127.0.0.1:8000/api/health) if the UI is unavailable. The start script accepts `-Port 8001`. The diagnostic script `scripts/doctor.py` checks both markets, so a stock-only installation will report missing futures files.

The default server has no authentication. Keep it on localhost. Keep market files in `datasets/` and back up `.runtime/`, which contains private research history and outputs. Keep credentials out of prompts and Git. See [security notes](SECURITY.md).

Futures simulations omit full margin, contract multiplier, daily settlement, rollover and fee mechanics. Historical results are for research purposes only.

## Citation

If you use AutoQuant in research, please cite the report and record the software commit, dataset version and evaluation windows. Citation is a scholarly courtesy and adds no license condition.

> AutoQuant Project. (2026, December). [*AutoQuant: A Trace-Based Framework for Autonomous Quantitative Factor Discovery*](docs/final_report/AutoQuant_Research_Report.pdf).

[BibTeX](CITATION.bib) · [GitHub citation metadata](CITATION.cff)

## Financial risk disclaimer

AutoQuant is for research and education only. It offers no investment advice, trade recommendations or guarantees of returns. Model-generated formulas and explanations may contain errors. Selection bias, overfitting, missing data, liquidity and trading costs may distort backtests. Past performance does not guarantee future results. Trading can result in loss of capital. Verify the data, code and conclusions independently. You are responsible for your own investment decisions.

## License

Original AutoQuant software is licensed under the [Apache License 2.0](LICENSE). Retain applicable [attribution notices](NOTICE) when redistributing it. Third-party code, external patches, market data, reports, figures and experimental archives are subject to their own rights and terms and are outside this software grant.
