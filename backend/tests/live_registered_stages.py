"""Run one real DeepSeek/Qlib iteration through HTTP without storing the API key."""
import argparse
import getpass
import os
import sys
import time
from pathlib import Path
from uuid import uuid4


def wait_for(read, predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = read()
        if predicate(value):
            return value
        time.sleep(1)
    raise TimeoutError('等待研究状态更新超时')


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('datasets', type=Path)
    args.add_argument('--resume', type=Path)
    options = args.parse_args()
    root = Path(__file__).resolve().parents[2]
    test_root = (root / '.runtime').resolve()
    state = options.resume.resolve() if options.resume else test_root / f'live-stages-{uuid4().hex[:12]}'
    if state.parent != test_root or not state.name.startswith('live-stages-'):
        raise ValueError('Resume accepts only an isolated live-stages directory under .runtime')
    os.environ.update(QUANT_DATASETS_ROOT=str(options.datasets.resolve()), QUANT_STATE_ROOT=str(state),
                      QUANT_ARTIFACT_ROOT=str(state / 'outputs'), QUANT_FACTOR_DB=str(state / 'factors.sqlite3'))
    sys.path.insert(0, str(root / 'backend'))
    key = getpass.getpass('DeepSeek API key (hidden): ').strip()
    if not key:
        raise ValueError('DeepSeek API Key required')

    from fastapi.testclient import TestClient
    from app.main import app, research_runtimes
    from app.research_v2.registered_stages import registered_stage_registry

    registry = registered_stage_registry().entries
    requested = {'stage.hypothesis', 'stage.preparation', 'stage.experiment',
                 'stage.evaluation', 'stage.report', 'stage.reflection'}
    # The harness approves each proposal as returned; the agent selects the operations.
    brief = ('研究股票三日价格反转：使用 Qlib 表达式 Ref($close,3)/$close-1。请只完成一次包含分析报告和研究反思的完整迭代，'
             '根据已经得到的产物自己提出下一项操作，每项都等待审批。固定使用 A 股 test250、80 只股票、LightGBM、'
             '8 个 boosting 轮次、提前停止 4 轮。训练 2018-01-02 到 2018-04-27，'
             '验证 2018-05-02 到 2018-06-29，测试 2018-07-02 到 2018-08-31。')
    print(f'Isolated state: {state}', flush=True)
    with TestClient(app) as client:
        if options.resume:
            created, = client.get('/api/research/sessions').raise_for_status().json()
            assert created['brief'] == brief
        else:
            created = client.post('/api/research/sessions', json={'hypothesis': brief, 'market': 'stock', 'approval_mode': 'manual',
                                                                 'deepseek_api_key': key}).raise_for_status().json()
        base = f'/api/research/sessions/{created["id"]}'
        print(f'Session: {created["id"]}', flush=True)

        def snapshot():
            return client.get(base).raise_for_status().json()

        previous = snapshot()
        visited = {node['capability_id'] for node in previous['nodes'] if node['status'] == 'completed'}
        if options.resume:
            print(f'RESUME {sorted(visited)}', flush=True)
            if requested <= visited:
                def resume_observation():
                    runtime = research_runtimes[None]
                    runtime.remember_key(created['id'], key)
                    runtime._maybe_observe(created['id'])

                client.portal.call(resume_observation)
            elif not any(item['status'] == 'pending' for item in previous['proposals']):
                client.post(base + '/messages', json={
                    'request_id': str(uuid4()), 'deepseek_api_key': key,
                    'message': '继续原先的一次迭代。保留已完成的节点及批准参数，让 Agent 自行选出下一步并通过结构化工具申请审批。',
                }).raise_for_status()
        while True:
            current = wait_for(snapshot, lambda s: not s['session']['active_turn'], 135)
            if current['agent_error']:
                raise AssertionError(current['agent_error'])
            pending = [item for item in current['proposals'] if item['status'] == 'pending']
            if not pending and requested <= visited:
                break
            if len(pending) != 1:
                raise AssertionError(f'Agent returned {len(pending)} pending proposals after {sorted(visited)}: '
                                     f'{current["messages"][-1]["content"]}')
            action, = pending
            stage = action['capability_id']
            if stage != 'stage.diagnostic' and (stage not in requested or stage in visited):
                raise AssertionError(f'Unexpected stage proposed by agent: {stage}')
            if stage == 'stage.diagnostic' and any(p['status'] == 'approved' and p['capability_id'] == stage
                    and p['input_versions'] == action['input_versions'] and p['parameters'] == action['parameters']
                    for p in current['proposals']):
                raise AssertionError('Agent repeated an identical diagnostic')
            spec = registry[stage]
            spec.module_input.model_validate(action['preflight']['stage_input'])
            print(f'APPROVE {stage}', flush=True)
            execution = client.post(base + f'/proposals/{action["id"]}/approve', json={
                'version': action['version'], 'digest': action['digest'], 'deepseek_api_key': key,
            }).raise_for_status().json()
            result = wait_for(lambda: client.get(base + f'/executions/{execution["id"]}').raise_for_status().json(),
                              lambda item: item['status'] not in ('queued', 'running'), 600)
            if result['status'] != 'completed':
                raise AssertionError(f'{stage}: {result["error"]}')
            state_after = snapshot()
            artifact, = [item for item in state_after['artifacts'] if item['execution_id'] == execution['id']]
            assert artifact['type'] == spec.artifact_type
            assert artifact['metadata']['stage_input'] == action['preflight']['stage_input']
            output = spec.output_schema.model_validate(artifact['content'])
            if stage == 'stage.hypothesis':
                assert output.source == 'DEEPSEEK' and output.factor_specifications
            if stage == 'stage.experiment':
                assert output.execution_status == 'COMPLETED' and {item['group'] for item in output.group_results} == {'control', 'experiment'}
                settings = output.training_metadata['settings']
                assert {key: settings[key] for key in (
                    'market', 'instrument_limit', 'model', 'num_boost_round', 'early_stopping_rounds',
                    'train_start', 'train_end', 'valid_start', 'valid_end', 'test_start', 'test_end',
                )} == {
                    'market': 'test250', 'instrument_limit': 80, 'model': 'LightGBM', 'num_boost_round': 8,
                    'early_stopping_rounds': 4, 'train_start': '2018-01-02', 'train_end': '2018-04-27',
                    'valid_start': '2018-05-02', 'valid_end': '2018-06-29',
                    'test_start': '2018-07-02', 'test_end': '2018-08-31',
                }, settings
            if stage == 'stage.evaluation':
                series = client.get(base + f'/artifacts/{artifact["id"]}/series').raise_for_status().json()
                assert output.evaluation_status == 'COMPLETED' and series['control'] and series['experiment']
                print(f'Evaluation curve points: control={len(series["control"])}, experiment={len(series["experiment"])}', flush=True)
            visited.add(stage)
            print(f'PASS {stage} ({spec.module_input.__name__} -> {spec.output_schema.__name__})', flush=True)
        ended = wait_for(snapshot, lambda s: not s['session']['active_turn'], 135)
        assert not ended['agent_error'], ended['agent_error']
        assert not any(item['status'] == 'pending' for item in ended['proposals']), 'Agent proposed another iteration'
        assert len([item for item in ended['approvals'] if item['decision'] == 'approved']) == len(ended['nodes'])
        reflection, = [item for item in ended['artifacts'] if item['type'] == 'StageReflection' and item['quality'] == 'verified']
        output = registry['stage.reflection'].output_schema.model_validate(reflection['content'])
        assert output.hypothesis_assessment and output.rationale
        assert output.decision in ('ASSESSMENT_ONLY', 'PROPOSE_FOLLOWUP')
        assert bool(output.next_factor_specifications) == (output.decision == 'PROPOSE_FOLLOWUP')
        print(f'PASS one iteration, {len(visited)} agent-selected stages, all approvals recorded', flush=True)


if __name__ == '__main__':
    main()
