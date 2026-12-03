import csv
from datetime import datetime, timedelta, timezone
import json
import os
import struct
from types import SimpleNamespace

import pytest

from app.cli.official_qlib import apply_independent_window, load_profile


def test_binary_rebase_preserves_observation_bytes():
    from benchmarks.factor_research_v2 import data_view as view
    raw = struct.pack('<6f', 2, 100, 101, float('nan'), 103, 104)
    clipped = view.binary_slice(raw, 3, 6, 10)
    assert clipped[:4] == struct.pack('<f', 0)
    assert clipped[4:] == raw[8:20]
    assert view.binary_slice(raw, 8, 10, 10) is None


def test_factor_transport_validates_the_open_file(tmp_path):
    from benchmarks.factor_research_v2 import candidate as sandbox
    file = tmp_path / 'result.csv'
    file.write_bytes(b'123')
    with sandbox.open_regular(file, 3) as stream:
        assert stream.read() == b'123'
    with pytest.raises(ValueError):
        with sandbox.open_regular(file, 2):
            pass
    os.link(file, tmp_path / 'second-name')
    with pytest.raises(ValueError):
        with sandbox.open_regular(file, 3):
            pass


def test_holdout_window_only_updates_evaluation_and_handler_boundary():
    _, _, workflow = load_profile('rd_agent_common')
    dataset = workflow['task']['dataset']['kwargs']
    train = dataset['segments']['train'][:]
    valid = dataset['segments']['valid'][:]
    model = dict(workflow['task']['model']['kwargs'])
    start, end = apply_independent_window(workflow)
    assert dataset['segments'] == {'train': train, 'valid': valid, 'test': [start, end]}
    assert workflow['task']['model']['kwargs'] == model
    assert dataset['handler']['kwargs']['end_time'] == end
    records = [record for record in workflow['task']['record'] if record['class'] == 'PortAnaRecord']
    assert records[0]['kwargs']['config']['backtest']['start_time'] == start


def test_export_rejects_after_cutoff_choice_and_alpha20_collision(tmp_path):
    from benchmarks.factor_research_v2 import artifacts as exports
    summary = {'status': 'BUDGET_EXHAUSTED', 'best_experiment': {'in_budget': True,
               'finished_at': '2026-12-02T12:00:01+00:00'},
               'budget': {'deadline_utc': '2026-12-02T12:00:00+00:00'}}
    (tmp_path / 'summary.json').write_text(json.dumps(summary))
    (tmp_path / 'initial_factors.json').write_text('[]')
    with pytest.raises(ValueError, match='cutoff'):
        exports.aq_library(tmp_path)
    factor = next(iter(exports.read_alpha20()))
    with pytest.raises(ValueError, match='collides'):
        exports.save_matrix(tmp_path, {'method': 'autoquant', 'factors': [{'name': factor}]}, None)


def test_native_progress_preserves_failed_loop_and_best(tmp_path):
    from benchmarks.factor_research_v2 import artifacts as exports
    start = datetime(2026, 12, 2, tzinfo=timezone.utc)
    success = SimpleNamespace(result={'IC': .03}, sub_tasks=['fixture'])
    failure = SimpleNamespace(result=None, sub_tasks=['fixture'])
    timeline = {index: [SimpleNamespace(step_idx=0, end=start + timedelta(seconds=index + 1))]
                for index in range(2)}
    history = [(success, SimpleNamespace(decision=True)), (failure, SimpleNamespace(decision=False))]
    checkpoint = SimpleNamespace(steps=['feedback'], loop_trace=timeline, trace=SimpleNamespace(hist=history))
    exports.save_rd_progress(tmp_path, checkpoint, start)
    with (tmp_path / 'progress.csv').open(newline='', encoding='utf-8') as stream:
        first, last = list(csv.DictReader(stream))
    assert [first['decision'], last['decision']] == ['ACCEPTED', 'FAILED']
    assert [first['best_ic'], last['best_ic']] == ['0.03', '0.03']
    assert last['training_attempts'] == last['cumulative_cost'] == ''
