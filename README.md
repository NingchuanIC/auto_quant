# Quantitative research workspace

A local modular-monolith: React dashboard, FastAPI, LangGraph orchestration, DeepSeek-backed hypothesis generation, Qlib data preparation, and real Qlib model training for control and experimental groups. Evaluation runs Qlib signal analysis and portfolio backtests; DeepSeek produces the final reflection.

## Run locally

On this Windows workspace a Conda environment is available at `.conda-env`, containing Python and Node.js. In two PowerShell terminals, run:

```powershell
& 'D:\ruanjian\anaconda\Scripts\conda.exe' run --no-capture-output -p 'D:\important\shengyuan\auto_agent\.conda-env' python -m uvicorn app.main:app --app-dir 'D:\important\shengyuan\auto_agent\backend' --host 127.0.0.1 --port 8000
```

```powershell
cd D:\important\shengyuan\auto_agent\frontend
& 'D:\ruanjian\anaconda\Scripts\conda.exe' run --no-capture-output -p 'D:\important\shengyuan\auto_agent\.conda-env' npm run dev
```

Alternatively, create a fresh Python environment as follows:

Python 3.11+ and Node 20+ are required. From the project root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
cd backend
python -m uvicorn app.main:app --reload
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173; API documentation is at http://127.0.0.1:8000/docs. Enter a DeepSeek API Key and a request. The request is sent to DeepSeek and may incur API charges. The key is held in backend memory for this run (including revisions), removed on completion or failure, and is not added to checkpoints or event payloads. It is not persisted by the frontend. A DeepSeek API Key is needed for both hypothesis generation and final analysis. `REVISE` at the maximum iteration ends with `ITERATION_LIMIT`. State and events disappear when the backend restarts. Workflow state is in memory; training runs in a stoppable subprocess.

Preparation downloads Qlib's published CN daily example data into `data/qlib_cn` when missing and checks a small sample. These checks do not guarantee complete coverage or data quality. Training uses Qlib DatasetH and the selected LightGBM or XGBoost model. The control group uses 20 Alpha158 expressions and the experimental group adds the new factor expressions. Only allowlisted Qlib expressions with checked fields may run; custom Python and unsupported expressions stop the run. Both groups share settings and split dates. The label is `Ref($close,-2)/Ref($close,-1)-1`; the last two trading days of training and validation are removed to prevent labels crossing split boundaries. Feature normalization is fitted on the adjusted training interval. Setting an instrument limit uses a fixed list rather than historical index membership. Logs and loss metrics are streamed; stopping kills the training process, and an interrupted Qlib recorder may need cleanup. Model, config, predictions and labels are stored in Qlib's local Recorder under `data/mlruns`; graph state contains references only. Evaluation uses Qlib SigAnaRecord and PortAnaRecord with TopkDropoutStrategy (top 50, drop 5) and explicit transaction costs; charts show compounded net returns. DeepSeek analyzes normalized results without automatically starting another iteration. In manual mode intermediate stages pause; a completed reflection ends the loop. Results depend on example data and assumptions and do not guarantee live performance.

Run checks with `cd backend; python -m pytest` and `cd frontend; npm run build`.

See [architecture](docs/architecture.md), [module contracts](docs/module-contracts.md), [workflow](docs/workflow.md), [extension guide](docs/extension-guide.md), [Qlib integration contracts](docs/qlib-integration-contracts.md), [Qlib workflow mapping](docs/qlib-workflow-mapping.md), and [Qlib compatibility](docs/qlib-compatibility.md).
