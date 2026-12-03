"""Replay or inspect committed Qlib experiments without constructing a ResearchRuntime."""

import hashlib
import json
import os
import sqlite3
from datetime import date
from pathlib import Path
from uuid import uuid4

from .artifacts import redact
from .config import configure_process, dataset_fingerprint, write_json
from .metrics import read_rd_metrics
from app.integrations.qlib.run_protocol import RunProtocol


def evaluation_sources(run, args, summary):
    if not (run / 'research.sqlite3').is_file():
        raise ValueError('运行目录缺少 research.sqlite3。')
    with sqlite3.connect((run / 'research.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        pairs = [(kind, json.loads(body)) for kind, body in db.execute(
            "SELECT json_extract(body,'$.type'),body FROM records WHERE kind='artifact' ORDER BY rowid")
                 if kind in ('StageExperiment', 'StageEvaluation')]
    experiments = {item['id']: item for kind, item in pairs if kind == 'StageExperiment' and item['quality'] == 'verified'}
    evaluations = [item for kind, item in pairs if kind == 'StageEvaluation' and item['quality'] == 'verified']
    selected = args.experiment_id or summary.get('selected_experiment_id')
    if selected:
        evaluations = [item for item in evaluations if item['input_artifact_ids'] == [selected]]
        if not evaluations:
            raise ValueError('所选训练没有经核验的评估。')
    if args.holdout:
        evaluations = [item for item in evaluations if item['id'] == summary['selected_evaluation_id']]
    if not evaluations:
        raise ValueError('运行目录没有可独立复核的评估。')
    evaluation = evaluations[-1]
    source = evaluation['input_artifact_ids']
    if len(source) != 1 or source[0] not in experiments:
        raise ValueError('评估缺少完整的训练来源。')
    trained = experiments[source[0]]
    return trained, evaluation


def replay_input(trained, context, frozen, summary, args, external_features):
    from app.modules.experiment.contracts import ExperimentInput
    from app.modules.preparation.contracts import PreparedFactor, PreparationSettings
    from app.integrations.qlib.contracts import FactorSpecification

    inp = ExperimentInput.model_validate(trained['metadata']['stage_input'])
    inp.run_id, inp.iteration_id = context.run_id, context.iteration_id
    if args.holdout or external_features:
        source_settings = inp.preparation.settings.model_dump(mode='json')
        if args.holdout:
            holdout = frozen['holdout']
            source_settings.update(test_start=holdout['start'], test_end=holdout['end'])
            batch = summary['best_experiment']
            initial = {f['id'] for f in frozen['initial_factors']}
            cumulative = [f['specification'] for f in batch['baseline'] if f['id'] not in initial]
            inp.factor_specifications = [FactorSpecification.model_validate(f) for f in [*cumulative, *batch['factors']]]
        else:
            inp.factor_specifications = []
        source_settings.update(baseline_factors=frozen['initial_factors'],
                               baseline_factor_ids=[f['id'] for f in frozen['initial_factors']])
        inp.preparation.settings = PreparationSettings.model_validate(source_settings)
        import re
        inp.preparation.factors = [
            PreparedFactor(name=factor.factor_name, category='新因子', status='READY',
                           expression=factor.qlib_expression, detail='Replay of a committed candidate',
                           required_fields=sorted(set(re.findall(r'\$[A-Za-z_][A-Za-z0-9_]*', factor.qlib_expression.lower()))))
            for factor in inp.factor_specifications
        ]
    return inp


async def evaluate(args, run, frozen):
    summary = json.loads((run / 'summary.json').read_text(encoding='utf-8'))
    trained, evaluation = evaluation_sources(run, args, summary)
    if args.features and not (args.retrain and args.factor_metadata):
        raise ValueError('--features 需要 --retrain 及 --factor-metadata。')
    if args.factor_metadata and not args.features:
        raise ValueError('--factor-metadata 需要 --features。')
    if args.holdout and (not args.retrain or not frozen['holdout'] or not summary['selected_experiment_id']
                        or args.experiment_id or args.features or summary['status'] not in ('COMPLETED', 'BUDGET_EXHAUSTED')):
        raise ValueError('Holdout 需要已结束运行的冻结最佳实验、独立协议与 --retrain。')
    if args.holdout and (run / 'holdout_summary.json').exists():
        raise ValueError('此冻结运行已有 Holdout 收据。')
    retrain_id = str(uuid4())
    report_dir = run / 'evaluations' / retrain_id
    output = report_dir / 'outputs' if args.retrain else run / 'outputs'
    settings = frozen['settings']
    root = Path(frozen['holdout']['stock_root'] if args.holdout else frozen['dataset_root'])
    if args.retrain:
        digest, days = dataset_fingerprint(root, settings['market'])
        expected = frozen['holdout']['sha256'] if args.holdout else frozen['dataset_sha256']
        if digest != expected:
            raise ValueError('重放数据指纹与冻结配置不符。')
        if args.holdout:
            start = date.fromisoformat(frozen['holdout']['start'])
            end = date.fromisoformat(frozen['holdout']['end'])
            if (days[0] > date.fromisoformat(settings['train_start']) or days[-1] <= end
                    or sum(start <= day <= end for day in days) < settings['label_horizon_days'] + 2):
                raise ValueError('Holdout 集未覆盖冻结训练期、充分的保留期及回测尾部。')
    configure_process(run, settings['asset_type'], root, RunProtocol.model_validate(frozen['worker']), output=output)
    os.environ['AUTOQUANT_HEADLESS_FIELDS'] = ','.join(frozen['allowed_fields'])
    if not args.retrain:
        for record in evaluation.get('files', []):
            path = (output / record['path']).resolve()
            if not path.is_relative_to(output.resolve()) or path.stat().st_size != record['size']:
                raise ValueError('评估文件与已提交的记录不一致。')
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != record['sha256']:
                    raise ValueError('评估文件与已提交的 SHA-256 不一致。')
    report_dir.mkdir(parents=True)
    content = evaluation['content']
    signal_window = trained['content']['training_metadata'].get('segments', {}).get('test')
    external_features = None
    if args.features:
        from app.integrations.qlib.external_features import load_matrix

        path, metadata = args.features.resolve(), args.factor_metadata.resolve()
        _, _, checksums = load_matrix(path, metadata)
        external_features = {'path': str(path), 'metadata': str(metadata), 'sha256': checksums}
    inputs = None
    if args.retrain:
        from app.contracts.base import ExecutionContext
        from app.core.events import InMemoryEventBus
        from app.integrations.qlib.experiment import QlibExperimentBackend
        from app.integrations.qlib.evaluation import QlibEvaluationBackend
        from app.modules.evaluation.contracts import EvaluationInput
        from importlib.metadata import version

        ctx = ExecutionContext(run_id=retrain_id, iteration_id='iteration-1', correlation_id=retrain_id)
        inp = replay_input(trained, ctx, frozen, summary, args, external_features)
        inputs = inp.model_dump(mode='json')
        write_json(report_dir / 'experiment.json', redact(inputs))
        events = InMemoryEventBus()
        artifact = await QlibExperimentBackend(events, external_features=external_features).execute(inp, ctx)
        result = await QlibEvaluationBackend(events, isolate_recorder=True).execute(EvaluationInput(experiment=artifact), ctx)
        content = result.model_dump(mode='json')
        signal_window = artifact.training_metadata['segments']['test']
        qlib_version = version('pyqlib')
    else:
        qlib_version = evaluation.get('provenance', {}).get('qlib_version')
    mapped = {}
    if settings['asset_type'] == 'stock':
        mapped = {
            group['group']: read_rd_metrics(output, group, qlib_version=qlib_version,
                                           evaluation_window=group.get('evaluation_window'), signal_window=signal_window)
            for group in content['groups']
        }
        saved = content.get('metadata', {}).get('benchmark_metrics')
        if saved and any(name not in saved or value['raw_metrics'] != saved[name]['raw_metrics'] for name, value in mapped.items()):
            raise ValueError('复核得到的原生 Recorder 指标与原始评估收据不同。')
    receipt = {
        'mode': 'holdout' if args.holdout else 'retrain' if args.retrain else 'recorder',
        'protocol': frozen['protocol_version'], 'source_experiment_id': trained['id'],
        'source_evaluation_id': evaluation['id'], 'source_evidence_refs': evaluation['evidence_ids'],
        'application': content, 'benchmark_metrics': mapped, 'external_features': external_features,
        'inputs': inputs,
    }
    target = report_dir / 'summary.json'
    write_json(target, redact(receipt))
    if args.holdout:
        write_json(run / 'holdout_summary.json', {'evaluation': target.relative_to(run).as_posix(), **redact(receipt)})
    print(f'Evaluation: {receipt["mode"]} · {target}', flush=True)
    return 0
