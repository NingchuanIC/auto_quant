import json
import subprocess
import sys

import pytest

from benchmarks.factor_research_v2 import evaluation, reporting, runner
from benchmarks.factor_research_v2.common import ROOT, read, write
from benchmarks.factor_research_v2.model import DEFAULT_MODEL, BenchmarkModel


def test_plan_runs_without_product_or_site_packages():
    process = subprocess.run(
        [sys.executable, '-S', '-X', 'utf8', '-m', 'benchmarks.factor_research_v2',
         'plan', '--task', 'D002', '--seed', '43', '--minutes', '60'],
        cwd=ROOT, capture_output=True, encoding='utf8', check=True,
    )
    plan = json.loads(process.stdout)
    assert plan['seed'] == 43 and plan['minutes'] == 60
    assert plan['tasks'][0]['task_id'] == 'D002'
    assert len(plan['tasks']) == 1
    assert {key: plan[key] for key in DEFAULT_MODEL.receipt()} == DEFAULT_MODEL.receipt()


def test_plan_resolves_openai_profile_and_rejects_an_invalid_combination(capsys, monkeypatch):
    monkeypatch.setattr(runner, 'credential', lambda *_: pytest.fail('Unexpected key access'))
    assert runner.main(['--provider', 'openai', '--reasoning-effort', 'xhigh']) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan['model'] == 'gpt-5.4-mini'
    assert plan['provider'] == 'openai' and plan['reasoning_effort'] == 'xhigh'
    assert plan['max_tokens'] == 8192
    assert runner.main(['--provider', 'openai', '--model', 'gpt-6-luna', '--reasoning-effort', 'high',
                        '--max-output-tokens', '32768', '--task', 'D001', '--method', 'autoquant']) == 0
    assert json.loads(capsys.readouterr().out)['max_tokens'] == 32768
    with pytest.raises(SystemExit) as stopped:
        runner.main(['--provider', 'openai', '--model', 'deepseek-v4-pro'], execute=True)
    assert stopped.value.code == 2


def test_formal_plan_stops_before_preflight_or_model_when_pilot_has_not_passed(monkeypatch):
    from benchmarks.factor_research_v2.common import DIRECTORY

    registry = {**read(DIRECTORY / 'manifest.json'), 'formal_status': 'frozen',
                'development_pilot': {'passed': False}}
    registry.pop('formal_admission', None)
    monkeypatch.setattr(runner, 'read', lambda *_: registry)
    monkeypatch.setattr(runner, 'credential', lambda *_: pytest.fail('Unexpected key access'))
    monkeypatch.setattr(runner, 'preflight', lambda *_: pytest.fail('Unexpected native preflight'))
    with pytest.raises(SystemExit) as stopped:
        runner.main(['--split', 'formal'], execute=True)
    assert stopped.value.code == 2


def test_offline_batch_from_launch_to_paired_report(tmp_path, monkeypatch):
    import psutil

    calls = []
    tasks = runner.load_tasks('development_tasks.jsonl')[:2]
    methods = ('autoquant', 'rd_agent')
    batch = tmp_path / 'fixture'
    monkeypatch.setattr(runner, 'OUTPUT', tmp_path)
    monkeypatch.setattr(runner, 'preflight', lambda requested: 'fixture-data')
    profile = BenchmarkModel('openai', 'gpt-5.4-mini', 'medium')
    monkeypatch.setattr(runner, 'credential', lambda config: 'fixture-only' if config == profile else pytest.fail())
    monkeypatch.setattr(runner, 'rd_source_receipt', lambda: {'head': runner.RD_COMMIT})

    def fake_launch(path, task, method, key, fingerprint, *, hours, seed, llm):
        calls.append((task['task_id'], method))
        assert llm == profile and key == 'fixture-only'
        assert hours == 1 and seed == 43 and path.name == 'seed-43'
        path.mkdir(parents=True)
        write(path / 'task_input.json', runner.public_task(task))
        write(path / 'launch_result.json', {'status': 'COMPLETED'})
        return 'COMPLETED'

    monkeypatch.setattr(runner, 'launch', fake_launch)
    assert runner.pilot(batch, tasks, methods, hours=1, seed=43, llm=profile) == 0
    assert calls == [('D001', 'autoquant'), ('D001', 'rd_agent'),
                     ('D002', 'autoquant'), ('D002', 'rd_agent')]
    assert 'fixture-only' not in (batch / 'task_manifest.json').read_text(encoding='utf8')
    with pytest.raises(FileExistsError):
        runner.pilot(batch, tasks, methods, hours=1, seed=43)

    class FakeProcess:
        def cpu_affinity(self, cpus=None):
            return list(range(12))

    monkeypatch.setattr(psutil, 'Process', FakeProcess)
    output = tmp_path / 'independent'
    output.mkdir()

    def fake_freeze(source, dest, requested, arms, seed, window):
        assert source == batch and dest == output and seed == 43
        assert window == ['2023-01-01', '2024-12-31']
        outcomes = {}
        for task in requested:
            for method in arms:
                leaf = source / 'methods' / method / task['task_id'] / 'seed-43'
                evaluation_root = dest / 'evaluations' / method / task['task_id'] / 'seed-43'
                frozen = evaluation_root / 'frozen'
                frozen.mkdir(parents=True)
                write(frozen / 'best_factor_library.json', {'factors': [{'name': 'fixture'}]})
                outcomes[task['task_id'], method] = leaf, evaluation_root, 'COMPLETED'
        return outcomes

    def fake_control(destination, split, window, seed):
        assert destination == output and seed == 43
        return tmp_path / 'control', {'ARR': .03}

    def fake_official(path, *, seed, **kwargs):
        assert seed == 43 and path.is_relative_to(output)
        return {'ARR': .06 if 'autoquant' in path.parts else .04}

    monkeypatch.setattr(evaluation, 'freeze_batch', fake_freeze)
    monkeypatch.setattr(evaluation, 'common_control', fake_control)
    monkeypatch.setattr(evaluation, 'official', fake_official)
    monkeypatch.setattr(evaluation, 'adjudicate_seed', lambda *_: {'equivalent': True})
    monkeypatch.setattr(evaluation, 'reference_bundles', lambda root, tasks, window, **_:
                        {task['task_id']: (root / task['task_id'] / 'factors', None) for task in tasks})
    evaluation.evaluate(batch, output)
    result = read(output / 'evaluation_summary.json')
    assert result['llm'] == profile.receipt()
    assert result['paired']['observed_pairs'] == 2
    assert result['paired']['mean_paired_delta_arr'] == pytest.approx(.02)
    assert not (batch / 'evaluation_summary.json').exists()
    assert result['statuses'] == {'COMPLETED': 4}


@pytest.mark.parametrize(('field', 'value'), [('dataset_sha256', 'different'), ('reasoning_effort', 'low')])
def test_scaling_comparison_requires_the_same_data_and_model_settings(tmp_path, field, value):
    receipts = []
    tasks = runner.load_tasks('development_tasks.jsonl')[:1]
    for hours in (.5, 1):
        batch = tmp_path / str(hours)
        batch.mkdir()
        write(batch / 'task_manifest.json', {
            'tasks': tasks, 'tasks_sha256': runner.sha(tasks), 'methods': ['autoquant'],
            'dataset_sha256': 'fixed', 'seed': 42, 'model': 'fixture', 'temperature': .2,
            'max_tokens': 8192, 'thinking': 'disabled', 'workers': 2, 'threads': 12,
            'rd_agent_commit': None, 'budget_hours_per_method': hours,
        })
        write(batch / 'evaluation_summary.json', {
            'holdout_window': ['2023-01-01', '2024-12-31'],
            'results': [{'task_id': 'D001', 'method': 'autoquant', 'random_seed': 42, 'selected_count': 1,
                         'holdout': {'execution_status': 'COMPLETED', 'final_minus_alpha20': {'ARR': .02}}}],
        })
        receipts.append(batch)
    assert [r['budget_minutes'] for r in reporting.compare_budgets(receipts)['results']] == [30, 60]
    path = receipts[1] / 'task_manifest.json'
    changed = read(path)
    changed[field] = value
    write(path, changed)
    with pytest.raises(ValueError, match='same task selection'):
        reporting.compare_budgets(receipts)
