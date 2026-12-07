"""Windows-compatible headless research, benchmark and evaluation commands."""

import argparse
import asyncio
import hashlib
import json
import logging
import os
import platform
import random
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

import yaml

from .artifacts import SECRET, redact
from .config import (
    BACKEND, MARKETS, PROFILE_NAME, ROOT, configure_process, dataset_fingerprint, dataset_root_for,
    digest_json, freeze_options, load_options, read_yaml, select_protocol, validate_name, write_json,
)
from .official_qlib import DATA_SOURCES, FEATURE_SETS, LAYOUTS, PROFILES
from app.integrations.qlib.run_protocol import RunProtocol
from app.research_v2.mode import ResearchMode

EXIT_CODES = {'COMPLETED': 0, 'AUTONOMOUS_STOP': 0, 'CORRECT_REJECTION': 0,
              'BLOCKED': 2, 'ERROR': 1, 'UNRECOVERABLE_FAILURE': 1, 'CANCELLED': 130,
              'BUDGET_EXHAUSTED': 3, 'INSUFFICIENT_REMAINING_BUDGET': 4}


def parser():
    cli = argparse.ArgumentParser(prog='python -m app.cli')
    commands = cli.add_subparsers(dest='command', required=True)
    for name in ('research', 'benchmark'):
        action = commands.add_parser(name)
        action.add_argument('--hypothesis', '--request')
        action.add_argument('--research-mode', choices=[mode.value for mode in ResearchMode])
        action.add_argument('--config', type=Path)
        action.add_argument('--profile', choices=[PROFILE_NAME])
        action.add_argument('--market', type=str.lower, choices=MARKETS)
        action.add_argument('--max-iterations', type=int)
        budget = action.add_mutually_exclusive_group()
        budget.add_argument('--budget-hours', type=float)
        budget.add_argument('--minutes', type=float)
        action.add_argument('--seed', type=int)
        action.add_argument('--run-name')
        action.add_argument('--output-dir', type=Path, help='Exact run directory. Defaults to runs/<run-name>.')
        action.add_argument('--resume', type=Path, help='Existing run directory. Frozen settings are read from config.yaml.')
        action.add_argument('--verbose', action='store_true')
        if name == 'benchmark':
            mode = action.add_mutually_exclusive_group()
            mode.add_argument('--execute', action='store_true', help='Explicitly authorize the benchmark.')
            mode.add_argument('--plan', action='store_true', help='Print the frozen plan without opening a model session.')
    evaluation = commands.add_parser('evaluate')
    evaluation.add_argument('--run', type=Path, help='Archived AutoQuant research run.')
    evaluation.add_argument('--profile', choices=[PROFILE_NAME, *PROFILES])
    evaluation.add_argument('--experiment-id')
    evaluation.add_argument('--retrain', action='store_true')
    evaluation.add_argument('--holdout', action='store_true')
    evaluation.add_argument('--holdout-window', nargs=2, metavar=('START', 'END'))
    evaluation.add_argument('--features', type=Path)
    evaluation.add_argument('--factor-metadata', type=Path)
    official = evaluation.add_mutually_exclusive_group()
    official.add_argument('--native-qlib', action='store_true', help='Run the pinned Microsoft workflow using task_train.')
    official.add_argument('--official-pipeline', action='store_true', help='Run the pinned protocol in AutoQuant workers.')
    evaluation.add_argument('--factor-set', choices=FEATURE_SETS)
    evaluation.add_argument('--compare-to', type=Path, help='Verify sample, label and protocol identity with a control run.')
    evaluation.add_argument('--output-dir', type=Path)
    evaluation.add_argument('--seed', type=int, help='Optional LightGBM seed override for an official profile.')
    evaluation.add_argument('--data-workers', type=int, help='Override only the Qlib data-loading worker count.')
    evaluation.add_argument('--lightgbm-threads', type=int, help='Override the CPU thread count of an official LightGBM workflow.')
    evaluation.add_argument('--audit-dataset', action='store_true', help='Save sample, feature and label fingerprints.')
    check_data = commands.add_parser('check-qlib-data', help='Check daily data for a pinned Qlib official profile.')
    check_data.add_argument('--profile', choices=PROFILES, default=PROFILES[0])
    check_data.add_argument('--market', choices=('csi300', 'csi500'), default='csi300')
    check_data.add_argument('--holdout', action='store_true', help='Audit the preregistered holdout without training.')
    check_data.add_argument('--holdout-window', nargs=2, metavar=('START', 'END'))
    for command in (evaluation, check_data):
        command.add_argument('--dataset-root', type=Path, required=command is check_data)
        command.add_argument('--layout', choices=LAYOUTS, default='auto')
        command.add_argument('--data-source', choices=DATA_SOURCES, default='unspecified')
        command.add_argument('--dataset-version', help='Provenance identifier for the inspected market data.')
        command.add_argument('--readiness-mode', choices=('strict', 'qlib_native_compatible'), default='strict')
    fingerprint = commands.add_parser('fingerprint', help='Inspect a market dataset before configuring a benchmark.')
    fingerprint.add_argument('--dataset-root', type=Path, required=True)
    fingerprint.add_argument('--market', type=str.lower, choices=MARKETS, required=True)
    return cli


@contextmanager
def run_lock(run, *, read_only=False):
    # A held file lock is released by the OS even after an interrupted process.
    lock_file = run / '.lock'
    with lock_file.open('r+b' if read_only else 'a+b') as lock:
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError('此运行目录已被另一个进程占用。') from None
        yield


def environment_receipt():
    from app.llm.settings import api_root, model_id, output_limit, temperature, thinking_mode

    def git(*args):
        try:
            return subprocess.check_output(['git', *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL,
                                           timeout=10, encoding='utf-8').strip()
        except (OSError, subprocess.SubprocessError):
            return None

    package_names = ('pyqlib', 'lightgbm', 'xgboost', 'torch', 'pandas', 'numpy', 'pyarrow', 'mlflow',
                     'deepagents', 'langgraph', 'langchain-anthropic', 'fastapi', 'PyYAML')
    packages = {}
    for name in package_names:
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    app = BACKEND / 'app'
    director = app / 'research_v2'
    prompt_files = [director / 'prompt-v2.md', *director.glob('skills/*/SKILL.md'), *app.glob('llm/prompts/*.txt')]
    prompt_hashes = {p.relative_to(BACKEND).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in sorted(prompt_files)}
    sources = {p.relative_to(BACKEND).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted(app.rglob('*.py'))}
    sources.update({p.relative_to(BACKEND).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in director.glob('stages/*/stage.json')})
    return {
        'git_commit': git('rev-parse', 'HEAD'), 'git_status': redact(git('status', '--porcelain=v1')),
        'python': platform.python_version(), 'platform': platform.platform(), 'dependencies': packages,
        'llm_models': {'director': model_id(), 'domain': model_id(), 'api_root': api_root(),
                       'temperature': temperature(), 'director_max_tokens': output_limit(8192),
                       'domain_max_tokens': output_limit(60000), 'director_thinking': 'disabled',
                       'domain_thinking': thinking_mode('enabled')},
        'prompts_and_skills': prompt_hashes, 'source_sha256': digest_json(sources),
    }


def archived_config(run):
    frozen = read_yaml(run / 'config.yaml')
    manifest = json.loads((run / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['config_sha256'] != digest_json(frozen):
        raise ValueError('生效配置与运行清单的指纹不同。')
    return frozen, manifest


def run_command(args):
    if args.minutes is not None:
        args.budget_hours = args.minutes / 60
    if args.resume:
        if any(getattr(args, name) is not None for name in
               ('hypothesis', 'config', 'market', 'max_iterations', 'budget_hours', 'profile', 'seed', 'output_dir',
                'run_name', 'research_mode')):
            raise ValueError('--resume 使用既有冻结配置，仅可搭配 --verbose。')
        run = args.resume.resolve()
        frozen, manifest = archived_config(run)
        if frozen['command'] != args.command:
            raise ValueError('请用原命令类型恢复。')
        if manifest.get('status') in ('COMPLETED', 'AUTONOMOUS_STOP', 'CORRECT_REJECTION', 'BUDGET_EXHAUSTED',
                                       'INSUFFICIENT_REMAINING_BUDGET', 'UNRECOVERABLE_FAILURE'):
            raise ValueError('运行已停止或预算已用尽，结果请使用 evaluate。')
        worker = RunProtocol.model_validate(frozen['worker'])
        root = Path(frozen['dataset_root'])
        asset_type, market = frozen['settings']['asset_type'], frozen['settings']['market']
        configure_process(run, asset_type, root, worker)
        if dataset_fingerprint(root, market)[0] != frozen['dataset_sha256']:
            raise ValueError('行情已变更，不能恢复该运行。')
        current = environment_receipt()
        if any(current[key] != manifest['environment'][key] for key in
               ('python', 'dependencies', 'llm_models', 'prompts_and_skills', 'source_sha256')):
            raise ValueError('代码、模型或运行依赖已变化，不能恢复该运行。')
    else:
        options = load_options(args)
        profile, protocol, market, asset_type, worker = select_protocol(options, args.command)
        root = dataset_root_for(asset_type, options.dataset_root)
        name = options.run_name or f'{args.command}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid4().hex[:6]}'
        validate_name(name)
        run = (args.output_dir or Path('runs') / name).resolve()
        if run.exists():
            raise ValueError('输出目录已存在，请更换名称或使用 --resume。')
        configure_process(run, asset_type, root, worker)
        frozen = freeze_options(options, args.command, profile, protocol, market, asset_type, worker, root)
    if getattr(args, 'plan', False) or (frozen.get('autonomous') and not getattr(args, 'execute', False)):
        print(json.dumps({'status': 'PLANNED', 'autonomous': frozen.get('autonomous', False),
                          'research_mode': frozen.get('research_mode', 'adaptive'),
                          'requires_execution_preflight': bool(frozen.get('autonomous')),
                          'dataset_sha256': frozen['dataset_sha256'], 'budget_hours': frozen['budget_hours'],
                          'seed': frozen['worker']['seed'], 'output': str(run)}, ensure_ascii=False))
        return 0
    if frozen.get('autonomous'):
        raise ValueError('此入口执行时需要显式研究目标。')
    key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not key:
        raise ValueError('未配置 DEEPSEEK_API_KEY。')
    if (key in json.dumps(frozen, ensure_ascii=False) or
            any(SECRET.search(s) for s in [*frozen['hypotheses'], frozen['research_preferences']])):
        raise ValueError('研究配置包含疑似凭据，请将凭据留在环境变量中。')
    if frozen.get('research_mode') == ResearchMode.BUDGET_DRIVEN:
        from app.llm.settings import use_direct_deepseek

        use_direct_deepseek()
    if not args.resume:
        environment = environment_receipt()
        run.mkdir(parents=True, exist_ok=False)
        manifest = {
            'run_id': str(uuid4()), 'run_name': name, 'protocol_version': frozen['protocol_version'],
            'config_sha256': digest_json(frozen), 'environment': environment,
            'dataset': {'version': frozen['dataset_version'], 'sha256': frozen['dataset_sha256']},
            'seed': worker.seed, 'status': 'STARTED',
            'research_mode': frozen['research_mode'],
            'budget_started_at': datetime.now(timezone.utc).isoformat(),
        }
        (run / 'config.yaml').write_text(yaml.safe_dump(frozen, allow_unicode=True, sort_keys=False), encoding='utf-8')
        write_json(run / 'manifest.json', manifest)
    os.environ['AUTOQUANT_HEADLESS_FIELDS'] = ','.join(frozen['allowed_fields'])
    with run_lock(run):
        logging.basicConfig(filename=run / 'run.log', encoding='utf-8', level=logging.WARNING)
        logging.getLogger('app.cli.runner').setLevel(logging.INFO)
        print(f'AutoQuant {args.command.title()}\nRun: {manifest["run_name"]}\nMarket: {market.upper()}\n'
              f'Model: {frozen["settings"]["model"]}\nBudget: {frozen["budget_hours"]:g}h', flush=True)
        from .runner import HeadlessResearchRunner

        random.seed(worker.seed)
        runner = HeadlessResearchRunner(run, frozen, manifest, server_key=key, verbose=args.verbose)
        result = asyncio.run(runner.execute(resume=bool(args.resume)))
    if (frozen['holdout'] and result.selected_experiment_id and
            result.status in ('COMPLETED', 'AUTONOMOUS_STOP', 'BUDGET_EXHAUSTED', 'INSUFFICIENT_REMAINING_BUDGET')):
        # A fresh process has a separate data root and cannot update the research DAG.
        child_env = {name: value for name, value in os.environ.items() if name != 'DEEPSEEK_API_KEY'}
        code = subprocess.run(
            [sys.executable, '-m', 'app.cli', 'evaluate', '--run', str(run), '--holdout', '--retrain'],
            cwd=BACKEND, env=child_env, check=False,
        ).returncode
        if code:
            write_json(run / 'holdout_error.json', {'status': 'ERROR', 'exit_code': code})
            return code
    return EXIT_CODES[result.status]


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == 'fingerprint':
            digest, days = dataset_fingerprint(args.dataset_root.resolve(), args.market)
            print(json.dumps({'sha256': digest, 'start': str(days[0]), 'end': str(days[-1]), 'days': len(days)}))
            return 0
        if args.command == 'check-qlib-data':
            from .official_qlib import check_data

            return check_data(args)
        if args.command == 'evaluate':
            if args.native_qlib or args.official_pipeline:
                from .official_qlib import evaluate_official

                return evaluate_official(args)
            if args.profile in PROFILES:
                raise ValueError('Official profiles require --native-qlib or --official-pipeline.')
            if not args.run:
                raise ValueError('Archived evaluation requires --run.')
            if (args.dataset_root or args.factor_set or args.compare_to or args.output_dir or args.holdout_window
                    or args.seed is not None
                    or args.layout != 'auto' or args.data_source != 'unspecified' or args.dataset_version
                    or args.readiness_mode != 'strict' or args.data_workers is not None or args.audit_dataset):
                raise ValueError('Dataset, comparability and output options require an official evaluation mode.')
            from .evaluate import evaluate

            run = args.run.resolve()
            frozen, manifest = archived_config(run)
            if args.profile and args.profile != frozen['profile']:
                raise ValueError('指定 Profile 与原始冻结协议不一致。')
            if manifest['status'] == 'STARTED':
                raise ValueError('运行尚未落盘结束状态。')
            with run_lock(run, read_only=True):
                return asyncio.run(evaluate(args, run, frozen))
        return run_command(args)
    except KeyboardInterrupt:
        print('Execution: CANCELLED', file=sys.stderr)
        return EXIT_CODES['CANCELLED']
    except Exception as error:
        problem = str(error)
        key = os.environ.get('DEEPSEEK_API_KEY', '')
        if key:
            problem = problem.replace(key, '[REDACTED]')
        print(f'Execution: ERROR\nReason: {redact(problem)}', file=sys.stderr)
        return EXIT_CODES['ERROR']


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='replace')
    raise SystemExit(main())
