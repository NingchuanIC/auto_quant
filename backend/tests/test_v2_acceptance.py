"""Acceptance at the default workbench HTTP boundary; all LLM replies here are offline."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core.config import ARTIFACT_ROOT, MLRUNS_ROOT
from app.integrations.qlib.daily_rank_ic import FILENAME, daily_rank_ic
from app.main import app, research_runtimes
from app.modules.evaluation.contracts import EvaluationOutput
from app.modules.experiment.module import MockExperiment
from app.modules.hypothesis.module import MockHypothesis
from app.modules.preparation.contracts import PreparationSettings
from app.research_v2 import registered_stages as stages
from app.research_v2.agent import AgentReply
from app.research_v2.basic_check import CheckThresholds, basic_check
from app.research_v2.runtime import file_record
from test_registered_development_window import legacy_evaluation_registry, local_prices
from test_research_v2_qlib import wait_until
from test_workbench_diagnosis_flow import draft


class OfflineModel:
    def __init__(self, decision):
        self.decision = decision
        self.evidence = None

    async def generate(self, request):
        data = json.loads(request.user_prompt)
        if request.module_name == 'diagnosis':
            reply = dict(reading=data['reading'], risk_interpretation='区间描述本轮组合排名增益的估计范围。',
                         next_step='在另一开发窗口复核排名增益。')
        elif request.module_name == 'report':
            reply = dict(summary='比较本轮开发期两组表现。', limitations=['仅限开发期。'],
                         findings=[dict(metric='cumulative_return', interpretation='两组累计收益的比较。')])
        else:
            assert request.module_name == 'reflection'
            self.evidence = data['metadata']['analysis_report']['risk_evidence']
            reply = dict(decision=self.decision, evidence_field='status' if 'walk_forward' in self.evidence else 'periods', rationale='依据两期配对排名增益和样本覆盖作决定。',
                         hypothesis_assessment=self.evidence['conclusion'] or '本轮证据已记录。',
                         validation_target='固定公式后检验增益方向能否重复。' if self.decision != 'END' else '')
        return SimpleNamespace(response=reply)


class Workbench:
    def __init__(self, client, monkeypatch, market, decision, *, legacy=True, title='隔离验收'):
        self.client = client
        self.runtime = research_runtimes[None]
        self.model = OfflineModel(decision)
        self.requests = {}

        async def planner(runtime, sid, turn, key):
            if turn['source'] == 'event':
                return AgentReply('已记录执行结果。')
            return AgentReply('提交验收阶段。', self.requests[turn['message']])

        original = stages.LLMHypothesis.execute
        async def hypothesis(service, inp, context):
            if inp.context.get('factor_constraints'):
                return await original(service, inp, context)
            return await MockHypothesis().execute(inp, context)

        monkeypatch.setattr(self.runtime, 'agent', planner)
        monkeypatch.setattr(stages, 'gateway', lambda _: self.model)
        monkeypatch.setattr(stages.LLMHypothesis, 'execute', hypothesis)
        self.sid = client.post('/api/research/sessions', json=dict(title=title, market=market, approval_mode='auto',
                               maximum_iterations=2, deepseek_api_key='offline')).raise_for_status().json()['id']
        self.base = '/api/research/sessions/' + self.sid
        if legacy:
            legacy_evaluation_registry(self.runtime.registry, monkeypatch)

    def state(self):
        return self.client.get(self.base).raise_for_status().json()

    def stage(self, name, *artifacts, **params):
        previous = {p['id'] for p in self.state()['proposals']}
        key = str(uuid4())
        self.requests[key] = draft(name, *artifacts, **params)
        body = dict(request_id=key, message=key, deepseek_api_key='offline')
        response = wait_until(lambda: self.client.post(self.base + '/messages', json=body),
                              lambda r: r.status_code != 409, seconds=10)
        response.raise_for_status()
        # Replay the same user request ID during the same approval/execution window.
        replay = self.client.post(self.base + '/messages', json=body).raise_for_status().json()
        assert replay['id'] == response.json()['id'] == key
        def ready(s):
            assert not s['agent_error'], s['agent_error']
            assert not any(e['error'] for e in s['executions']), [e['error'] for e in s['executions'] if e['error']]
            return any(p['capability_id'] == 'stage.' + name and p.get('execution_id')
                       and p['id'] not in previous for p in s['proposals'])
        snapshot = wait_until(self.state, ready, seconds=20)
        p = next(p for p in snapshot['proposals'] if p['id'] not in previous and p.get('execution_id'))
        execution = wait_until(lambda: self.client.get(self.base + '/executions/' + p['execution_id']).json(),
                               lambda e: e['status'] not in ('queued', 'running'))
        assert execution['status'] == 'completed', execution
        completed = self.state()
        assert len(completed['proposals']) == len(previous) + 1
        return next(a for a in completed['artifacts'] if a.get('execution_id') == execution['id'])

    def round(self, settings, recorded=None):
        hyp = self.stage('hypothesis')
        if recorded:
            experiment = recorded(self, hyp)
        else:
            prep = self.stage('preparation', hyp, settings=settings)
            experiment = self.stage('experiment', prep)
        evaluation = self.stage('evaluation', experiment)
        check = evaluation['content']['metadata']['basic_check']
        diag = [self.stage('diagnosis', evaluation, experiment)] if check['status'] == 'needs_diagnosis' else []
        report = self.stage('report', evaluation, *diag)
        ref = self.stage('reflection', hyp, evaluation, report)
        risk = report['content']['risk_evidence']
        assert self.model.evidence == risk == ref['metadata']['stage_input']['evaluation']['metadata']['analysis_report']['risk_evidence']
        assert risk['evaluation_id'] == evaluation['id'] and risk['diagnosis_id'] == (diag[0]['id'] if diag else None)
        if ref['content']['decision'] == 'RECHECK_WINDOW':
            nxt = self.stage('hypothesis', self.stage('iteration', ref))
            assert nxt['metadata']['iteration'] == 2
            assert nxt['content']['factor_specifications'] == hyp['content']['factor_specifications']
        else:
            assert ref['content']['decision'] == 'END' and not ref['content']['next_factor_specifications']
        return experiment, evaluation, diag, risk


def known_days(case, split):
    size = 4 if case == 'bad' and split == 'validation' else 40
    dates = pd.bdate_range('2020-01-02' if split == 'train' else '2020-06-01', periods=size)
    clustered = case == 'cluster' and split == 'validation'
    n = 5 if clustered else 6
    labels = np.tile(np.arange(1, n + 1), (size, 1))
    a = labels.copy()
    a[:, [0, 1]] = a[:, [1, 0]]
    b = labels.astype(float)
    if clustered:
        a[:] = [1, 5, 4, 3, 2]  # Spearman 0 against [1, 2, 3, 4, 5].
        b[:] = a
        b[18:22] = labels[18:22]  # exactly four adjacent days at +1
    elif split == 'validation' and case == 'reversed':
        b[:] = a
        b[:, [2, 3]] = b[:, [3, 2]]
    idx = pd.MultiIndex.from_product([dates, range(n)], names=['datetime', 'instrument'])
    control, experiment, returns = (pd.Series(v.ravel(), index=idx) for v in (a, b, labels))
    if split == 'validation' and case == 'bad':
        # Day 1 valid. Day 2 constant B. Day 3 missing labels. Day 4 missing B.
        experiment.loc[dates[1]] = 1
        experiment = experiment.drop(dates[3], level='datetime')
        returns = returns.drop(dates[2], level='datetime')
    if split == 'validation' and case in ('missing', 'constant'):
        experiment[:] = np.nan if case == 'missing' else 1
    returns = returns * .001
    return daily_rank_ic(split, dates, dates[-1], control, experiment, returns), (control, experiment, returns)


def replay_experiment(w, hyp, rows, signals, tmp_path):
    from mlflow.tracking import MlflowClient
    ctx = SimpleNamespace(run_id='recorded', iteration_id='iteration-1')
    out = asyncio.run(MockExperiment().execute(None, ctx))
    out.execution_status = 'COMPLETED'
    MLRUNS_ROOT.mkdir(parents=True, exist_ok=True)
    tracking = MlflowClient(tracking_uri=MLRUNS_ROOT.as_uri())
    exp_id = tracking.create_experiment('fixed-signals-' + uuid4().hex)
    a, b, label = signals
    for name, scores in [('control', a), ('experiment', b)]:
        run = tracking.create_run(exp_id).info.run_id
        for filename, frame in [('pred.pkl', scores.to_frame('score')), ('label.pkl', label.to_frame('LABEL0'))]:
            path = tmp_path / filename
            frame.to_pickle(path)
            tracking.log_artifact(run, str(path))
        tracking.set_terminated(run)
        out.group_results.append(dict(group=name, experiment_id=exp_id, recorder_id=run))
    valid = [r['date'] for r in rows if r['split'] == 'validation']
    settings = PreparationSettings(asset_type='future', market='main_dev', train_start='2020-01-02', train_end='2020-03-02',
                                   valid_start=valid[0], valid_end=valid[-1], test_start='2021-01-04', test_end='2021-06-30')
    out.training_metadata.update(prediction_split='validation', settings=settings.model_dump(mode='json'),
                                 segments={'valid': [valid[0], valid[-1]], 'test': [valid[0], valid[-1]]},
                                 daily_rank_ic={'status': 'available', 'filename': FILENAME})
    identifier = str(uuid4())
    path = ARTIFACT_ROOT / identifier / FILENAME
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'rows': rows}))
    artifact = dict(id=identifier, type='StageExperiment', node_stage='experiment', session_id=w.sid, market='future',
                    quality='verified', node_id=identifier, version=1, content=out.model_dump(mode='json'), files=[file_record(path)],
                    metadata=dict(iteration=1, stage_lineage={'hypothesis': hyp['id']},
                                  stage_input={'factor_specifications': hyp['content']['factor_specifications']}))
    with w.runtime.store.transaction(w.sid) as records:
        records.put('node', dict(id=identifier, capability_id='stage.experiment', status='completed', output_artifact_ids=[identifier]))
        records.put('artifact', artifact)
    return artifact


@pytest.mark.parametrize('case', ['stable', 'reversed', 'cluster', 'bad'])
def test_known_signals_at_workbench(monkeypatch, tmp_path, case):
    monkeypatch.setenv('MLFLOW_ALLOW_FILE_STORE', 'true')
    train_rows, _ = known_days(case, 'train')
    valid, signals = known_days(case, 'validation')
    rows = train_rows + valid
    with TestClient(app) as client:
        w = Workbench(client, monkeypatch, 'future', 'RECHECK_WINDOW' if case == 'reversed' else 'END')
        _, ev, diag, risk = w.round(None, lambda w, h: replay_experiment(w, h, rows, signals, tmp_path))
        if case == 'bad':
            assert ev['content']['metadata']['backtest_status'] == 'insufficient_evidence'
            assert all(g['metrics']['cumulative_return'] is None for g in ev['content']['groups'])
            series = client.get(f"{w.base}/artifacts/{ev['id']}/series").raise_for_status().json()
            assert series == {'control': [], 'experiment': []}
        if case == 'reversed':
            # Two independently approved sibling hypotheses and evaluations, in the same session and iteration.
            sibling = w.stage('hypothesis', research_request='独立分支复核')
            other = w.stage('evaluation', replay_experiment(w, sibling, rows, signals, tmp_path))
            count = len(w.state()['nodes'])
            key = str(uuid4())
            w.requests[key] = draft('report', other, diag[0])
            body = dict(request_id=key, message=key, deepseek_api_key='offline')
            wait_until(lambda: client.post(w.base + '/messages', json=body),
                       lambda r: r.status_code != 409, seconds=10).raise_for_status()
            rejected = wait_until(w.state, lambda state: state['agent_error'], seconds=10)
            assert rejected['agent_error']['code'] == 'INCOMPATIBLE_ARTIFACT'
            assert len(rejected['nodes']) == count
    check = ev['content']['metadata']['basic_check']
    train, val = (risk['periods'][s] for s in ('train', 'validation'))
    assert train['valid_days'] == 40 and train['mean_gain'] == pytest.approx(2/35)
    assert val['valid_days'] == (1 if case == 'bad' else 40)
    assert val['mean_gain'] == pytest.approx({'stable': 2/35, 'reversed': -2/35, 'cluster': .1, 'bad': 2/35}[case])
    assert [t['code'] for t in check['triggers']] == {
        'reversed': ['gain_reversed'], 'cluster': ['high_validation_gain']}.get(case, [])
    if case == 'bad':
        assert risk['status'] == 'insufficient' and not diag
        assert [r['delta_b_minus_a'] for r in valid[1:]] == [None]*3
        assert (val['unscorable_days'], val['low_breadth_days']) == (1, 2)
    elif case == 'stable':
        assert risk['status'] == 'routine' and not diag
    else:
        ci = risk['interval']
        assert risk['status'] == 'diagnosed'
        expected = (0., .30) if case == 'cluster' else (-2/35, -2/35)
        assert (ci['lower'], ci['upper']) == pytest.approx(expected)
        assert ci['valid_days'] == 40 and ci['config'] == dict(seed=42, confidence=.95, block_length=5, draws=2000)
        if case == 'cluster':
            assert sum(r['delta_b_minus_a'] > .99 for r in valid) == 4
            assert ci['candidate_blocks'] == 36 and diag[0]['content']['reading'] == 'includes_zero'
            relaxed = CheckThresholds(high_validation_gain=.11)
            same_sample = basic_check(dict(status='available', rows=rows, experiment_artifact_id='fixture'),
                                      EvaluationOutput.model_validate(ev['content']), relaxed)
            assert same_sample['status'] == 'routine' and not same_sample['triggers']


@pytest.mark.parametrize('case', ['missing', 'constant'])
def test_no_scorable_validation_days(monkeypatch, tmp_path, case):
    monkeypatch.setenv('MLFLOW_ALLOW_FILE_STORE', 'true')
    train, _ = known_days(case, 'train')
    valid, signals = known_days(case, 'validation')
    with TestClient(app) as client:
        workbench = Workbench(client, monkeypatch, 'future', 'END')
        _, _, diag, risk = workbench.round(
            None, lambda worker, hyp: replay_experiment(worker, hyp, train + valid, signals, tmp_path))
    assert not diag and risk['status'] == 'insufficient'
    period = risk['periods']['validation']
    assert period['valid_days'] == 0
    assert period['mean_rank_ic_a'] is period['mean_rank_ic_b'] is period['mean_gain'] is None
    assert all(r['delta_b_minus_a'] is None for r in valid)
    reason = 'insufficient_shared_instruments' if case == 'missing' else 'constant_experiment'
    assert all(reason in r['reasons'] for r in valid)


def market_root(monkeypatch, market, root):
    var = 'STOCK_DATA_ROOT' if market == 'stock' else 'FUTURE_DATA_ROOT'
    monkeypatch.setattr(stages, var, root)
    monkeypatch.setenv('QUANT_' + var, str(root))


def measured_run(monkeypatch, market, settings):
    with TestClient(app) as client:
        w = Workbench(client, monkeypatch, market, 'END')
        exp, ev, diag, risk = w.round(settings)
        daily = client.get(f"{w.base}/artifacts/{ev['id']}/daily-rank-ic").raise_for_status().json()
        curves = client.get(f"{w.base}/artifacts/{ev['id']}/series").raise_for_status().json()
        assert daily['status'] == 'available' and curves['control'] and curves['experiment']
        assert ev['content']['metadata']['evaluation_window']['split'] == 'validation'
        return exp, ev, daily['rows'], curves, diag, risk


def change_holdout_only(root, settings):
    calendar = (root / 'qlib_cn/calendars/day.txt').read_text().splitlines()
    start = calendar.index(settings['test_start']) + 1  # Qlib binary header occupies slot zero
    end = calendar.index(settings['test_end']) + 2
    assert end == len(calendar) + 1 and start < end
    for field in ('open', 'high', 'low', 'close'):
        files = list((root / 'features' / (field + '.day')).glob('*.bin'))
        assert files
        for path in files:
            before = np.fromfile(path, dtype='<f4')
            after = before.copy()
            after[start:end] *= np.linspace(3, 9, end-start)
            after.tofile(path)
            loaded = np.fromfile(path, dtype='<f4')
            assert loaded[:start].tobytes() == before[:start].tobytes()
            assert np.all(loaded[start:end] != before[start:end])


@pytest.mark.parametrize('market,pool', [('stock', 'test250'), ('future', 'main_dev')])
def test_holdout_price_mutation(monkeypatch, tmp_path, market, pool):
    local_prices(tmp_path, market, pool, end='2020-03-31')
    market_root(monkeypatch, market, tmp_path)
    limits = CheckThresholds(min_shared_instruments=2, min_valid_days=2, high_cumulative_return=.000001)
    monkeypatch.setattr(stages, 'basic_check', lambda daily, output: basic_check(daily, output, limits))
    settings = dict(asset_type=market, market=pool, model='LinearModel', baseline_factor_ids=['base:ROC5'],
                    train_start='2020-01-02', train_end='2020-01-31', valid_start='2020-02-01', valid_end='2020-02-28',
                    test_start='2020-03-02', test_end='2020-03-31')
    first = measured_run(monkeypatch, market, settings)
    change_holdout_only(tmp_path, settings)
    second = measured_run(monkeypatch, market, settings)
    exp1, ev1, rows1, curves1, diag1, risk1 = first
    exp2, ev2, rows2, curves2, diag2, risk2 = second
    assert exp1['id'] != exp2['id'] and ev1['id'] != ev2['id']
    for g1, g2 in zip(exp1['content']['group_results'], exp2['content']['group_results'], strict=True):
        assert g1['group'] == g2['group'] and g1['recorder_id'] != g2['recorder_id']
        pred1, = stages.recorder_files([g1], ['pred.pkl'])
        pred2, = stages.recorder_files([g2], ['pred.pkl'])
        a, b = pd.read_pickle(pred1), pd.read_pickle(pred2)
        assert len(a) and str(a.index.get_level_values('datetime').max().date()) < settings['test_start']
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    assert ev1['content']['metadata']['worker_hash_seed'] == ev2['content']['metadata']['worker_hash_seed'] == 42
    assert rows1 == rows2
    assert curves1 == curves2
    def metrics(ev):
        return {g['group']: g['metrics'] for g in ev['content']['groups']}
    assert metrics(ev1) == metrics(ev2)
    assert diag1 and diag2, (risk1, risk2)
    # IDs and the daily file digest encode the separately committed experiment provenance.
    def diagnostic_evidence(artifact):
        return {k:v for k,v in artifact['content'].items() if k not in ('evaluation_id', 'experiment_id', 'daily_rank_ic_sha256')}
    assert diagnostic_evidence(diag1[0]) == diagnostic_evidence(diag2[0])
    assert risk1['triggers'] == risk2['triggers'] and risk1['interval']['completed_draws'] == 2000
    print('HOLDOUT', market, 'days', risk1['interval']['valid_days'], 'interval',
          risk1['interval']['lower'], risk1['interval']['upper'], 'metrics', metrics(ev1))


@pytest.mark.parametrize('market,pool', [('stock', 'test250'), ('future', 'main_dev')])
def test_local_market_at_default_workbench(monkeypatch, market, pool):
    dataset = os.environ.get('QUANT_V2_SMOKE_DATASET')
    if not dataset:
        pytest.skip('Set QUANT_V2_SMOKE_DATASET for the local default-workbench acceptance run')
    root = Path(dataset) / ('stock' if market == 'stock' else 'futures')
    market_root(monkeypatch, market, root)
    settings = dict(asset_type=market, market=pool, model='LightGBM', baseline_factor_ids=['base:ROC5'],
                    num_boost_round=8, early_stopping_rounds=4, train_start='2018-01-02', train_end='2018-04-27',
                    valid_start='2018-05-02', valid_end='2018-06-29', test_start='2018-07-02', test_end='2018-08-31')
    if market == 'stock':
        settings['instrument_limit'] = 80
    exp, ev, rows, curves, diag, risk = measured_run(monkeypatch, market, settings)
    assert len(exp['content']['group_results']) == 2
    assert risk['periods']['validation']['valid_days'] >= 20
    assert ev['content']['metadata']['evaluation_window']['end'] < settings['test_start']
    print('LOCAL', market, risk['status'], risk['periods'], risk['triggers'], risk['interval'])


def test_coverage_gaps_cannot_hide_out_of_window_or_duplicate_inputs():
    from app.integrations.qlib.evaluation_worker import development_coverage
    rows, (a, b, label) = known_days('bad', 'validation')
    window = dict(split='validation', start=rows[0]['date'], end=rows[-1]['date'])
    signals = {'control': (a.to_frame(), label.to_frame()), 'experiment': (b.to_frame(), label.to_frame())}
    assert development_coverage(signals, window)[0] == window
    with pytest.raises(ValueError, match='超出批准'):
        development_coverage(signals, {**window, 'end': rows[-2]['date']})
    signals['control'] = (pd.concat([a,a]).to_frame(), label.to_frame())
    with pytest.raises(ValueError, match='唯一'):
        development_coverage(signals, window)


def test_reopen_legacy_session_from_workbench():
    from test_report_risk import artifact, FIXTURE
    sample = json.loads(FIXTURE.read_text(encoding='utf-8'))['report']
    with TestClient(app) as client:
        base = '/api/research/sessions'
        sid = client.post(base, json=dict(title='历史研究', deepseek_api_key='offline')).raise_for_status().json()['id']
        base += '/' + sid
        store = research_runtimes[None].store
        with store.transaction(sid) as records:
            evaluation = artifact('evaluation', {'metadata': {'basic_check': sample['basic_check']}}, {})
            legacy = {k:v for k,v in sample.items() if k not in ('risk_evidence', 'diagnosis', 'basic_check')}
            report = artifact('report', legacy, {'evaluation': evaluation['id']}, [evaluation['id']])
            records.put('artifact', evaluation)
            records.put('artifact', report)
            old_test = {k:v for k,v in legacy.items() if k != 'window_role'}
            old_test.update(evaluation_id='earlier-eval', test_window='2017-01-03 至 2017-03-31')
            records.put('artifact', {**artifact('report', old_test, {}), 'id': 'legacy-test'})
        state = client.get(base).raise_for_status().json()
        reports = {a['id']:a['content'] for a in state['artifacts'] if a['type'] == 'StageReport'}
        for key, content in reports.items():
            assert client.get(f'{base}/artifacts/{key}').json()['content'] == content
        old = reports['legacy-test']
        assert old['test_window'] == old_test['test_window'] and old['risk_evidence']['status'] == 'unrecorded'
        recovered = reports[report['id']]['risk_evidence']
        assert recovered['periods'] == sample['basic_check']['periods'] and recovered['diagnosis_id'] is None
        assert recovered['status'] == 'insufficient'
