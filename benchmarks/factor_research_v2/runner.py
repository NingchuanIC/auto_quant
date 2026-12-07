"""Windows-native development pilot for Factor Research Benchmark V2."""

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
import getpass
import json
import logging
import os
from pathlib import Path
import random
import re
import subprocess
import sys
from uuid import uuid4

from .common import (CONFIG, CORE_METHODS, DIRECTORY, EMBEDDING, FIELDS, INPUTS, METHODS, OUTPUT,
                     RD_COMMIT, RD_PYTHON, RD_SOURCE, RESEARCH, ROOT, SEED, THREADS, WORKERS,
                     add_backend_path, public_task, read, reference_module, sha, write)
from .model import DEFAULT_MODEL, MODELS, BenchmarkModel

CATEGORIES = {
    'price_and_momentum': 4, 'volume_and_liquidity': 4, 'volatility_and_risk_adjustment': 4,
    'price_volume_interaction': 5, 'conditional_factors': 5, 'redundancy_and_negative_controls': 5, 'invalid': 3,
}
SEED_INSTRUCTIONS = (
    '先按原文完整实现并单独计算 Seed Factor，再依据反馈自主实验、选择或停止。'
    '所有滚动窗口包含当日并须完整，标准差为样本标准差。原文另有规定时遵循原文。'
    '研究结论应记录因子选择、实验依据及限制。'
)
BUDGET_SEED_INSTRUCTIONS = SEED_INSTRUCTIONS.replace('自主实验、选择或停止', '在预算内持续评价和改进')


def load_tasks(filename):
    path = DIRECTORY / filename
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    prefix = 'D' if filename == 'development_tasks.jsonl' else 'F'
    identities = set()
    for row in rows:
        task = public_task(row)
        identifier = task['task_id']
        if (set(row) != {*task, 'category', 'reference'} or not re.fullmatch(prefix + r'[0-9]{3}', identifier)
                or identifier in identities or tuple(task['allowed_fields']) != FIELDS
                or not isinstance(task['input'], str) or not 0 < len(task['input'].strip()) <= 3000
                or row['category'] not in CATEGORIES
                or row['reference'] != (None if row['category'] == 'invalid' else identifier)):
            raise ValueError(f'Invalid or duplicate V2 task: {identifier}')
        identities.add(identifier)
    manifest = read(DIRECTORY / 'manifest.json')
    if sha(rows) != manifest['task_files'][filename]:
        raise ValueError(f'Frozen V2 task file changed: {filename}')
    return rows


def clean_environment(seed=SEED, llm=DEFAULT_MODEL):
    system = {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
              'PROGRAMDATA', 'COMSPEC', 'PATHEXT', 'SYSTEMDRIVE', 'NUMBER_OF_PROCESSORS',
              'PROCESSOR_ARCHITECTURE', 'CONDA_PREFIX', 'HOMEDRIVE', 'HOMEPATH'}
    env = {k: v for k, v in os.environ.items() if k.upper() in system}
    env.update(PYTHONHASHSEED=str(seed), PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1',
               PYTHON_DOTENV_DISABLED='1',
               OMP_NUM_THREADS=str(THREADS), MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
               PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / 'backend'))), MLFLOW_ALLOW_FILE_STORE='true',
               MLFLOW_DISABLE_AGENT_HINT='1')
    if llm.provider == 'deepseek':
        env.update(QUANT_DEEPSEEK_MODEL=llm.model, QUANT_DEEPSEEK_API_BASE=llm.base_url,
                   QUANT_DEEPSEEK_MAX_TOKENS=str(llm.max_tokens), QUANT_DEEPSEEK_THINKING=llm.thinking)
        if llm.temperature is not None:
            env['QUANT_DEEPSEEK_TEMPERATURE'] = str(llm.temperature)
    else:
        env['QUANT_OPENAI_MAX_TOKENS'] = str(llm.max_tokens)
    return env


def preflight(methods=CORE_METHODS):
    add_backend_path()
    from app.cli.config import read_yaml
    from .data_view import fingerprint as hash_view, inventory, sha256_file
    from .native import pinned

    if os.name != 'nt':
        raise ValueError('Research execution requires Windows native Python.')
    expected = read_yaml(CONFIG)['dataset_sha256']
    provider = RESEARCH / 'qlib_cn'
    calendar = (provider / 'calendars/day.txt').read_text(encoding='utf-8-sig').splitlines()
    fingerprint = hash_view(provider, inventory(provider))
    if fingerprint != expected or calendar[-1] != '2020-08-04' or calendar != sorted(set(calendar)):
        raise ValueError('The truncated research snapshot differs from the pinned input.')
    if 'rd_agent' not in methods:
        return fingerprint
    if not RD_PYTHON.is_file() or pinned('rev-parse', 'HEAD').decode().strip() != RD_COMMIT:
        raise ValueError('The pinned RD-Agent checkout and native interpreter are required.')
    if rd_source_receipt() != read(DIRECTORY / 'manifest.json')['rd_agent_checkout']:
        raise ValueError('The RD-Agent native transport overlay differs from the verified checkout.')
    projection = read(INPUTS / 'projection.json')
    if projection['dataset_full_sha256'] != expected:
        raise ValueError('RD-Agent quote projection belongs to another snapshot.')
    for entry in projection['files']:
        split = Path(entry['path']).parent.name
        if sha256_file(INPUTS / split / 'daily_pv.h5') != entry['sha256']:
            raise ValueError(f'The {split} RD-Agent quote projection has changed.')
    if any(not (EMBEDDING / name).is_file() for name in ('tokenizer.json', 'model_optimized.onnx')):
        raise ValueError('The existing RD-Agent local embedding is missing.')
    return fingerprint


def rd_source_receipt():
    from .data_view import sha256_file
    from .native import pinned

    paths = pinned('diff', '--name-only', '-z', 'HEAD', '--', 'rdagent').decode('utf-8').split('\0')
    return {'head': pinned('rev-parse', 'HEAD').decode().strip(),
            'local_overlays': {name: sha256_file(RD_SOURCE / name) for name in paths if name}}


def autoquant(path, task, key, fingerprint, started, hours, seed, llm, research_mode='adaptive'):
    from app.cli.config import LaunchOptions, configure_process, digest_json, freeze_options, read_yaml, select_protocol

    run = path / 'research'
    config = read_yaml(CONFIG)
    config.update(hypothesis=task['input'], dataset_root=RESEARCH, seed=seed, budget_hours=hours,
                  research_preferences=BUDGET_SEED_INSTRUCTIONS if research_mode == 'budget_driven' else SEED_INSTRUCTIONS,
                  research_mode=research_mode)
    options = LaunchOptions.model_validate(config)
    profile, protocol, market, asset, worker = select_protocol(options, 'benchmark')
    worker = worker.model_copy(update={'num_threads': THREADS, 'data_workers': WORKERS, 'device_type': 'cpu'})
    configure_process(run, asset, RESEARCH, worker, load_project_env=False)
    from app.cli.runner import HeadlessResearchRunner

    frozen = freeze_options(options, 'benchmark', profile, protocol, market, asset, worker, RESEARCH,
                            verified_sha256=fingerprint)
    frozen['guided_task'] = task
    os.environ.update(AUTOQUANT_CACHE_DATA_SHA256=fingerprint, AUTOQUANT_HEADLESS_FIELDS=','.join(FIELDS))
    from app.cli.__main__ import EXIT_CODES, environment_receipt, run_lock

    resume = (run / 'manifest.json').is_file()
    if resume:
        manifest = read(run / 'manifest.json')
        if (manifest.get('config_sha256') != digest_json(frozen)
                or manifest['budget_started_at'] != started or manifest['environment']['source_sha256']
                != environment_receipt()['source_sha256']):
            raise ValueError('Cannot resume after the frozen runtime configuration changed.')
    else:
        manifest = {'run_id': str(uuid4()), 'budget_started_at': started, 'mock_llm': False, **llm.receipt(),
                    'research_mode': research_mode, 'config_sha256': digest_json(frozen),
                    'environment': environment_receipt(), 'status': 'STARTED'}
        if research_mode == 'budget_driven' and llm.provider == 'deepseek':
            manifest['api_network'] = {'base_url': llm.base_url, 'proxy_bypass': True}
        run.mkdir(exist_ok=True)
        write(run / 'config.yaml', frozen)  # JSON is a subset of YAML.
        write(run / 'manifest.json', manifest)
    with run_lock(run):
        result = asyncio.run(HeadlessResearchRunner(
            run, frozen, manifest, server_key=llm.model_key(key),
        ).execute(resume=resume))
    return EXIT_CODES[result.status]


def rd_agent(path, key, hours, seed, llm):
    native = path / 'native'
    native.mkdir()
    os.chdir(native)
    sys.path.insert(0, str(RD_SOURCE))
    # The pinned overlay uses RD_BENCH_DEEPSEEK to enable JSON mode and usage receipts.
    os.environ.update(
        PYTHONPATH=os.pathsep.join(map(str, (ROOT / 'backend', ROOT, RD_SOURCE))),
        LITELLM_CHAT_MODEL='openai/' + llm.model, LITELLM_CHAT_OPENAI_BASE_URL=llm.base_url,
        LITELLM_CHAT_STREAM='false', LITELLM_CHAT_MAX_TOKENS=str(llm.max_tokens),
        LITELLM_LOG_LLM_CHAT_CONTENT='false', LOG_LLM_CHAT_CONTENT='false', LITELLM_LOCAL_MODEL_COST_MAP='true',
        MAX_RETRY='3', RD_BENCH_DEEPSEEK='1', RD_BENCH_WALL_CLOCK='1', RD_BENCH_RUN_ROOT=str(native),
        RD_BENCH_RUN_ID=path.parents[3].name, WORKSPACE_PATH=str(native / 'workspaces'),
        RD_BENCH_FACTOR_SANDBOX=str(DIRECTORY / 'candidate.py'),
        FACTOR_CoSTEER_DATA_FOLDER=str(INPUTS / 'full'), FACTOR_CoSTEER_DATA_FOLDER_DEBUG=str(INPUTS / 'debug'),
        RD_BENCH_LOCAL_EMBEDDING=str(EMBEDDING), MODEL_CoSTEER_ENV_TYPE='conda', CACHE_WITH_PICKLE='false',
        MULTI_PROC_N='1', STEP_SEMAPHORE='1', ENABLE_MLFLOW='true', MLFLOW_TRACKING_URI=(native / 'mlruns').as_uri(),
        HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
    )
    if llm.temperature is not None:
        os.environ['LITELLM_CHAT_TEMPERATURE'] = str(llm.temperature)
    from rdagent.oai.backend import litellm as backend
    from .rd_agent_guided import main
    from .native import native_transport
    from .rd_chat import rd_chat_transport

    # RD-Agent takes the credential through its existing client settings.
    backend.LITELLM_SETTINGS.chat_openai_api_key = key
    with rd_chat_transport(backend, llm, key), native_transport(
            native / 'workspaces', RESEARCH / 'qlib_cn', THREADS, WORKERS, seed):
        return main(path / 'task_input.json', hours)


def worker(path, method, fingerprint, started, hours, seed, llm, research_mode='adaptive'):
    add_backend_path()
    import psutil

    direct = research_mode == 'budget_driven' and method == 'autoquant'
    key = (os.environ.pop(llm.key_env, '') if direct else sys.stdin.readline()).strip()
    if not key:
        raise ValueError(f'Missing {llm.key_env} credential.')
    if direct and llm.provider == 'deepseek':
        from app.llm.settings import use_direct_deepseek

        use_direct_deepseek()
    process = psutil.Process()
    cpus = process.cpu_affinity()[:THREADS]
    if len(cpus) != THREADS:
        raise RuntimeError(f'The research profile requires {THREADS} logical processors.')
    process.cpu_affinity(cpus)
    random.seed(seed)
    logging.basicConfig(level=logging.WARNING)
    if method == 'rd_agent':
        return rd_agent(path, key, hours, seed, llm)
    task = read(path / 'task_input.json')
    if method == 'autoquant':
        return autoquant(path, task, key, fingerprint, started, hours, seed, llm, research_mode)
    from .baselines import run

    return run(path / 'research', method, task, llm.model_key(key), provider=RESEARCH / 'qlib_cn',
               started=started, hours=hours, model=llm.model, seed=seed, threads=THREADS, workers=WORKERS)


def launch(path, task, method, key, fingerprint, *, hours, seed, llm, research_mode='adaptive', resume=False):
    add_backend_path()
    from app.services.worker_job import WorkerJob

    path.mkdir(parents=True, exist_ok=resume)
    task_file = path / 'task_input.json'
    checkpoint = path / 'launch_checkpoint.json'
    if resume and task_file.is_file() and read(task_file) != public_task(task):
        raise ValueError('Cannot resume a changed task input.')
    if not task_file.is_file():
        write(task_file, public_task(task))
    if checkpoint.is_file():
        started = datetime.fromisoformat(read(checkpoint)['started_at_utc'])
    else:
        started = datetime.now(timezone.utc)
        if research_mode == 'budget_driven':
            write(checkpoint, {'started_at_utc': started.isoformat()})
    deadline = started + timedelta(hours=hours)
    print(f'{task["task_id"]} {method} started ({hours * 60:.2f} min)', flush=True)
    direct = method == 'autoquant' and research_mode == 'budget_driven'
    python = RD_PYTHON if method == 'rd_agent' else sys.executable
    command = [str(python), '-B', '-u', '-m', 'benchmarks.factor_research_v2.runner', '_worker', str(path), method, fingerprint,
               started.isoformat(), str(hours), str(seed), llm.provider, llm.model, llm.reasoning_effort,
               str(llm.max_tokens), research_mode]
    environment = clean_environment(seed, llm)
    if direct:
        environment[llm.key_env] = key
    supervisor_timeout = False
    job = WorkerJob()
    try:
        with (path / 'worker.log').open('ab' if resume else 'xb') as stream, subprocess.Popen(
            command, cwd=path, env=environment, stdin=subprocess.DEVNULL if direct else subprocess.PIPE,
            stdout=stream, stderr=subprocess.STDOUT,
        ) as child:
            try:
                job.assign(child.pid)
                if not direct:
                    child.stdin.write(key.encode('ascii') + b'\n')
                    child.stdin.close()
                print(f'{task["task_id"]} worker PID {child.pid}', flush=True)
                cutoff = max(deadline, datetime.now(timezone.utc)) + timedelta(seconds=75) if direct else deadline
                if direct:
                    with (path / 'worker.log').open(encoding='utf-8', errors='replace') as progress:
                        while child.poll() is None and datetime.now(timezone.utc) < cutoff:
                            for line in progress:
                                print(line.rstrip(), flush=True)
                            try:
                                child.wait(timeout=2)
                            except subprocess.TimeoutExpired:
                                continue
                        for line in progress:
                            print(line.rstrip(), flush=True)
                code = child.wait(timeout=max(0.1, (cutoff - datetime.now(timezone.utc)).total_seconds()))
            except subprocess.TimeoutExpired:
                supervisor_timeout = True
                job.close()
                child.wait(timeout=15)
                code = 1 if direct else 3
            except BaseException:
                child.kill()
                raise
    finally:
        job.close()
    outcome = {0: 'COMPLETED', 2: 'BLOCKED', 3: 'BUDGET_EXHAUSTED'}.get(code, 'ERROR')
    if direct:
        summary = read(path / 'research/summary.json')
        outcome = summary.get('status', 'INTERRUPTED')
    receipt = {'status': outcome, 'exit_code': code, 'started_at_utc': started.isoformat(),
               'deadline_utc': deadline.isoformat(), 'recorded_at_utc': datetime.now(timezone.utc).isoformat()}
    if direct:
        receipt.update(research_mode=research_mode, supervisor_timeout=supervisor_timeout, worker_pid=child.pid)
        with (path / 'supervisor_attempts.jsonl').open('a', encoding='utf-8') as attempts:
            attempts.write(json.dumps(receipt, ensure_ascii=False) + '\n')
    write(path / 'supervisor.json', receipt)
    if outcome != 'INTERRUPTED':
        write(path / 'launch_result.json', receipt)
    print(f'{task["task_id"]} {method}: {outcome}', flush=True)
    return outcome


def credential(llm):
    key = os.environ.pop(llm.key_env, '').strip()
    if not key:
        if not sys.stdin.isatty():
            raise ValueError(f'Provide {llm.key_env} or run from a terminal for hidden input.')
        key = getpass.getpass(f'{llm.provider} API key: ').strip()
    if not 0 < len(key) <= 512 or any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError(f'Missing or invalid {llm.key_env} credential.')
    return key


def pilot(root, tasks, methods, hours, seed, *, split='development', window=None, llm=DEFAULT_MODEL,
          formal_freeze=None, research_mode='adaptive', resume=False):
    from filelock import FileLock

    with FileLock(str(OUTPUT / 'native.lock'), timeout=0):
        if root.exists() and not resume:
            raise FileExistsError(root)
        print('Verifying local research inputs.', flush=True)
        fingerprint = preflight(methods)
        if formal_freeze and fingerprint != formal_freeze['research_dataset_sha256']:
            raise ValueError('The research dataset does not match the formal freeze.')
        manifest = {
            'benchmark': 'factor-research-v2', 'tasks': tasks, 'tasks_sha256': sha(tasks), 'methods': methods,
            'seed': seed, 'split': split, 'holdout_window': window,
            'budget_hours_per_method': hours, 'dataset_sha256': fingerprint,
            **({'formal_freeze': formal_freeze} if formal_freeze else {}),
            **llm.receipt(),
            'research_mode': research_mode,
            'rd_agent_commit': RD_COMMIT if 'rd_agent' in methods else None, 'threads': THREADS, 'workers': WORKERS, 'mock_llm': False,
        }
        if resume:
            if read(root / 'task_manifest.json') != manifest:
                raise ValueError('Cannot resume a changed or missing batch manifest.')
        else:
            root.mkdir(exist_ok=False)
            write(root / 'task_manifest.json', manifest)
        key = credential(llm)
        if 'rd_agent' in methods:
            write(root / 'rd_agent_checkout.json', rd_source_receipt())
        outcomes = read(root / 'pilot_status.json') if resume else {}
        for task in tasks:
            for method in methods:
                path = root / 'methods' / method / task['task_id'] / f'seed-{seed}'
                label = f'{task["task_id"]}/{method}'
                if resume and (record := read(path / 'launch_result.json')):
                    if outcomes.get(label, record['status']) != record['status']:
                        raise ValueError(f'Inconsistent terminal receipt for {label}.')
                    outcomes[label] = record['status']
                    write(root / 'pilot_status.json', outcomes)
                    continue
                kwargs = {'research_mode': research_mode} if research_mode != 'adaptive' else {}
                if resume:
                    kwargs['resume'] = True
                outcome = launch(path, task, method, key, fingerprint, hours=hours, seed=seed, llm=llm, **kwargs)
                if outcome == 'INTERRUPTED':
                    print(f'{label} worker exited before a terminal summary. Recovering from the original checkpoint.',
                          flush=True)
                    kwargs['resume'] = True
                    outcome = launch(path, task, method, key, fingerprint, hours=hours, seed=seed, llm=llm, **kwargs)
                outcomes[label] = outcome
                write(root / 'pilot_status.json', outcomes)
        return int(any(state not in ('COMPLETED', 'BUDGET_EXHAUSTED', 'INSUFFICIENT_REMAINING_BUDGET',
                                     'CORRECT_REJECTION') for state in outcomes.values()))


def main(argv=None, *, execute=False):
    add_backend_path()
    from app.research_v2.mode import ResearchMode

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch', default='development-pilot')
    parser.add_argument('--split', choices=('development', 'formal'), default='development')
    parser.add_argument('--task', nargs='+')
    parser.add_argument('--method', nargs='+', choices=METHODS)
    parser.add_argument('--minutes', type=int, choices=(30, 60, 180, 360), default=30)
    parser.add_argument('--research-mode', choices=[mode.value for mode in ResearchMode], default='adaptive',
                        help='Research mode for AutoQuant.')
    parser.add_argument('--resume', action='store_true', help='Resume the same budget-driven AutoQuant batch.')
    parser.add_argument('--seed', type=int, choices=range(42, 47), default=SEED)
    parser.add_argument('--provider', choices=MODELS, default=DEFAULT_MODEL.provider)
    parser.add_argument('--model', help='Defaults to deepseek-flash or gpt-5.4-mini for the selected provider.')
    parser.add_argument('--reasoning-effort', default=DEFAULT_MODEL.reasoning_effort,
                        help='DeepSeek: none/low/high/max. OpenAI: none/low/medium/high/xhigh.')
    parser.add_argument('--max-output-tokens', type=int, default=DEFAULT_MODEL.max_tokens,
                        help='Maximum output tokens per OpenAI request, including reasoning. Defaults to 8192.')
    args = parser.parse_args(argv)
    try:
        llm = BenchmarkModel(args.provider, args.model or MODELS[args.provider][0], args.reasoning_effort,
                             args.max_output_tokens)
    except ValueError as exc:
        parser.error(str(exc))
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}', args.batch):
        parser.error('Invalid batch ID.')
    formal = args.split == 'formal'
    methods = args.method or (METHODS if formal else CORE_METHODS)
    if len(set(methods)) != len(methods):
        parser.error('Methods must be unique.')
    if args.resume and (not execute or args.research_mode != 'budget_driven' or methods != ['autoquant']):
        parser.error('--resume requires run with --research-mode budget_driven --method autoquant.')
    manifest = read(DIRECTORY / 'manifest.json')
    evaluation = manifest['common_evaluation']
    formal_freeze = None
    if formal:
        from .formal_registration import verify_admission, verify_freeze

        if manifest['formal_status'] != 'frozen':
            parser.error('Formal execution requires a frozen registry.')
        try:
            verify_admission(manifest)
            formal_freeze = verify_freeze(manifest)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        tasks = load_tasks('tasks.jsonl')
        if Counter(task['category'] for task in tasks) != manifest['target_formal_categories']:
            parser.error('Formal task quotas do not match the frozen registry.')
        window = evaluation.get('formal_holdout_window')
        if not isinstance(window, list) or len(window) != 2:
            parser.error('The formal Holdout window is missing.')
        try:
            definitions = reference_module('formal').REFERENCES
        except (ImportError, AttributeError) as exc:
            parser.error(f'Cannot load formal reference definitions: {exc}')
        if not {row['reference'] for row in tasks if row['reference']} <= definitions.keys():
            parser.error('Some formal Seed Factor definitions are missing.')
    else:
        tasks = load_tasks('development_tasks.jsonl')
        window = evaluation['pilot_holdout_window']
    if args.task:
        identifiers = set(args.task)
        if len(identifiers) != len(args.task) or not identifiers <= {row['task_id'] for row in tasks}:
            parser.error('Select unique registered development task IDs.')
        tasks = [row for row in tasks if row['task_id'] in identifiers]
    if not execute:
        print(json.dumps({'batch': args.batch, 'tasks': [public_task(task) for task in tasks],
                          'split': args.split, 'methods': methods, 'minutes': args.minutes,
                          'seed': args.seed, 'holdout_window': window, 'planned_runs': len(tasks) * len(methods),
                          'research_mode': args.research_mode,
                          **llm.receipt()},
                         ensure_ascii=False, indent=2))
        return 0
    OUTPUT.mkdir(parents=True, exist_ok=True)
    return pilot(OUTPUT / args.batch, tasks, methods, args.minutes / 60, args.seed,
                 split=args.split, window=window, llm=llm, formal_freeze=formal_freeze,
                 **({'resume': True} if args.resume else {}),
                 **({'research_mode': args.research_mode} if args.research_mode != 'adaptive' else {}))


if __name__ == '__main__':
    if sys.argv[1:2] != ['_worker']:
        raise SystemExit('Use python -m benchmarks.factor_research_v2.')
    path, method, fingerprint, started, hours, seed, provider, model, effort, max_tokens, *mode = sys.argv[2:]
    raise SystemExit(worker(Path(path), method, fingerprint, started, float(hours), int(seed),
                            BenchmarkModel(provider, model, effort, int(max_tokens)), *mode))
