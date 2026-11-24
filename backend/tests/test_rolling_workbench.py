import asyncio
import json
import os
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app, research_runtimes
from app.research_v2 import rolling_jobs, rolling_training
from app.research_v2.contracts import ResearchError, Decision
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.walk_forward import decision, score, RollingRule
from test_research_v2_qlib import wait_until
from test_v2_acceptance import Workbench, known_days, replay_experiment, market_root
from test_workbench_diagnosis_flow import draft


@pytest.mark.parametrize('case', ['stop', 'pass', 'retry', 'cancel_retry', 'insufficient'])
def test_default_gate(monkeypatch, tmp_path, case):
    monkeypatch.setenv('MLFLOW_ALLOW_FILE_STORE', 'true')
    started, release = Event(), Event()
    calls = []
    async def runner(ev, experiment, state, save):
        calls.append(state['attempt'])
        save(current=2)
        started.set()
        await asyncio.to_thread(release.wait, 12)
        if case == 'retry' and state['attempt'] == 1:
            raise RuntimeError('模拟拟合失败')
        rule = RollingRule.model_validate(state['rule'])
        hits = 2 if case == 'stop' else 1
        folds = []
        for i in range(3):
            rows = [dict(split=s, valid_count=5, rank_ic_a=0., rank_ic_b=x,delta_b_minus_a=x,status='ok',reasons=[])
                    for s,x in [('train', .03),('validation', 0 if i<hits else .01)] for _ in range(20)]
            folds.append(score(dict(number=i+1), [] if case=='insufficient' and i==2 else rows, rule))
        return decision(folds, rule)
    monkeypatch.setattr(rolling_jobs,'run_windows',runner)
    train, _ = known_days('stable','train')
    valid, signals = known_days('stable','validation')
    with TestClient(app) as client:
        w = Workbench(client, monkeypatch, 'future','END',legacy=False)
        hyp = w.stage('hypothesis')
        experiment = replay_experiment(w,hyp,train+valid,signals,tmp_path)
        ev = w.stage('evaluation', experiment)
        assert started.wait(5)
        url = f"{w.base}/artifacts/{ev['id']}"
        def state():
            return client.get(url).raise_for_status().json()['content']['metadata']['walk_forward']
        assert state()['current']==2 and state()['status']=='running'
        with pytest.raises(ResearchError,match='滚动验证'):
            w.runtime.preview(w.sid,draft('report',ev))
        # A proposal that was pending on a sibling before the stopping decision.
        pending = w.runtime.preview(w.sid,draft('evaluation',experiment))
        with w.runtime.store.transaction(w.sid) as records:
            records.put('proposal',pending)
        if case == 'stop':
            sibling = replay_experiment(w,hyp,train+valid,signals,tmp_path)
            queued_proposal = w.runtime.preview(w.sid, draft('evaluation', sibling))
            with w.runtime.store.transaction(w.sid) as records:
                records.put('proposal', queued_proposal)
            queued = client.post(w.base+f"/proposals/{queued_proposal['id']}/approve",
                json=dict(version=1,digest=queued_proposal['digest'])).raise_for_status().json()
            assert queued['status']=='queued'
        if case == 'cancel_retry':
            client.post(url+'/rolling/cancel?attempt=1').raise_for_status()
            assert state()['status']=='failed'
            for _ in range(2):
                client.post(url+'/rolling/retry?attempt=1').raise_for_status()
        release.set()
        result = wait_until(state, lambda r:r['status'] not in ('running','queued'))
        if case=='retry':
            assert result['status']=='failed' and '模拟拟合失败' in result['reason']
            for _ in range(2):
                client.post(url+'/rolling/retry?attempt=1').raise_for_status()
            result = wait_until(state, lambda r:r['status']=='passed')
            assert calls==[1,2] and result['hits']==1
        elif case == 'cancel_retry':
            assert calls==[1,2] and result['hits']==1
        else:
            assert calls==[1]
        snapshot = w.state()
        assert next(n for n in snapshot['nodes'] if n['id']==ev['node_id'])['status']=='completed'
        assert result['evaluation_id']==ev['id']
        if case=='stop':
            assert client.get(w.base+f"/executions/{queued['id']}").json()['status']=='canceled'
            assert next(p for p in snapshot['proposals'] if p['id']==pending['id'])['status']=='invalidated'
            assert result['hits']==2 and result['status']=='stopped'
            assert snapshot['session']['status']=='stopped' and snapshot['session']['stop_reason']==result['reason']
            for path,body in [('/messages',dict(request_id='after-stopped-session',message='下一轮')),
                    (f"/proposals/{pending['id']}/approve",dict(version=1,digest=pending['digest'])),
                    (f"/executions/{ev['execution_id']}/retry",{}),('/status/active',{})]:
                assert client.post(w.base+path,json=body).status_code==409
            with pytest.raises(ResearchError) as err:
                w.runtime.preview(w.sid,draft('hypothesis'))
            assert err.value.code=='RESEARCH_STOPPED'
            restored = ResearchRuntime(w.runtime.store,w.runtime.library)
            assert restored.store.snapshot(w.sid)['session']['stop_evaluation_id']==ev['id']
            other = restored.store.create('未停止的研究','future',brief='另一假设')
            assert restored.preview(other['id'],draft('hypothesis'))['preflight']
        elif case=='insufficient':
            assert result['status']=='insufficient' and '第 3 窗口' in result['reason']
            assert snapshot['session']['status']=='active'
        else:
            assert result['status']=='passed' and result['hits']==1
            response = client.post(w.base+f"/proposals/{pending['id']}/approve",
                json=dict(version=1,digest=pending['digest']))
            assert response.is_success, response.text
            assert response.json()['id']==ev['execution_id'] and len(calls)==(2 if case in ('retry','cancel_retry') else 1)
            report = w.stage('report',ev)
            reflection = w.stage('reflection',hyp,ev,report)
            assert reflection['content']['decision']=='END'
            assert report['content']['risk_evidence']['walk_forward']==result


@pytest.mark.skipif(not os.getenv('QUANT_V2_SMOKE_DATASET'),reason='需要本地 test250 行情包')
def test_real_test250(monkeypatch):
    root = Path(os.environ['QUANT_V2_SMOKE_DATASET'])/'stock'
    market_root(monkeypatch,'stock',root)
    monkeypatch.setattr(rolling_training,'STOCK_DATA_ROOT',root)
    settings = dict(asset_type='stock',market='test250',instrument_limit=80, model='LightGBM',
        baseline_factor_ids=['base:ROC5'], num_boost_round=8,early_stopping_rounds=4,
        train_start='2017-09-25',train_end='2017-12-29',valid_start='2018-01-02',valid_end='2018-06-29',
        test_start='2018-07-02',test_end='2018-08-31')
    with TestClient(app) as client:
        w = Workbench(client,monkeypatch,'stock','END',legacy=False,title='test250 三窗口验收（ROC5 与新增十日动量）')
        hyp = w.stage('hypothesis')
        prep = w.stage('preparation',hyp,settings=settings)
        experiment = w.stage('experiment',prep)
        ev = w.stage('evaluation',experiment)
        def result():
            return client.get(f"{w.base}/artifacts/{ev['id']}").json()['content']['metadata']['walk_forward']
        wf = wait_until(result,lambda r:r['status'] not in ('queued','running'),seconds=600)
        assert wf['status'] in ('passed','stopped'), wf
        assert len({r['recorder_id'] for f in wf['windows'] for r in f['recorders'].values()})==6
        print('REAL_TEST250',json.dumps(wf,ensure_ascii=False))
        if wf['status']=='passed':
            report = w.stage('report',ev)
            assert report['content']['risk_evidence']['walk_forward']==wf

