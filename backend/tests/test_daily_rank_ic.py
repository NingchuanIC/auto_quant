import json
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.integrations.qlib.daily_rank_ic import FILENAME, daily_rank_ic


def series(day, values):
    return pd.Series(list(values.values()), index=pd.MultiIndex.from_product(
        [[pd.Timestamp(day)], values.keys()], names=['datetime', 'instrument']), dtype=float)


def test_hand_calculation_shuffled_rows_and_different_missing_instruments():
    dates = pd.bdate_range('2020-02-03', periods=3)
    control = pd.concat([series(dates[0], dict(x=3, y=2, z=1)),
                         series(dates[1], dict(x=1, y=0, z=2, w=np.nan, v=3)),
                         series(dates[2], dict(x=5, y=5, z=5))])
    experiment = pd.concat([series(dates[0], dict(y=3, z=2, x=1)),
                            series(dates[1], dict(v=1, w=8, z=2, y=np.inf, x=3)),
                            series(dates[2], dict(z=4, y=2, x=1))]).swaplevel().iloc[::-1]
    label = pd.concat([series(dates[0], dict(y=.02, x=.01, z=.03)),
                       series(dates[1], dict(x=.01, y=.05, z=.02, w=.09, v=.03)),
                       series(dates[2], dict(x=.01, y=.02, z=.03))])
    rows = daily_rank_ic('validation', dates, dates[-1], control, experiment, label)
    for row, date in zip(rows, dates, strict=True):
        assert (row['date'], row['split'], row['valid_count']) == (date.date().isoformat(), 'validation', 3)
    for row, expected in zip(rows[:2], [(-1, .5, 1.5), (1, -1, -2)], strict=True):
        assert row['status'] == 'ok' and not row['reasons']
        assert (row['rank_ic_a'], row['rank_ic_b'], row['delta_b_minus_a']) == pytest.approx(expected)
    assert rows[2]['status'] == 'unavailable' and rows[2]['reasons'] == ['constant_control']
    assert rows[2]['rank_ic_b'] == pytest.approx(1)
    assert rows[2]['rank_ic_a'] is rows[2]['delta_b_minus_a'] is None


@pytest.mark.parametrize('a,b,y,count,reasons', [
    ([1, 2], [1, 2], [np.inf, np.nan], 0, ['invalid_label', 'insufficient_shared_instruments']),
    ([1, 2], [np.nan, 2], [1, 2], 1, ['insufficient_shared_instruments']),
    ([1, 2], [2, 1], [1, 1], 2, ['constant_label']),
    ([2, 1], [4, 4], [1, 2], 2, ['constant_experiment']),
    ([1, 1], [2, 2], [1, 2], 2, ['constant_control', 'constant_experiment']),
])
def test_uncomputable_days(a, b, y, count, reasons):
    dates = pd.bdate_range('2020-02-03', periods=3)
    inputs = [series(dates[0], dict(zip('xy', values))) for values in (a, b, y)]
    observed, empty, purged = daily_rank_ic('train', dates, dates[1], *inputs)
    assert observed['valid_count'] == count
    assert observed['reasons'] == reasons
    assert empty['reasons'] == ['no_observations']
    assert purged['reasons'] == ['label_boundary_purged']
    for row in (observed, empty, purged):
        assert row['status'] == 'unavailable' and row['delta_b_minus_a'] is None


def test_tied_ranks_use_average_and_duplicate_keys_are_rejected():
    dates = pd.bdate_range('2020-02-03', periods=1)
    control = series(dates[0], dict(x=1, y=1, z=9))
    label = series(dates[0], dict(x=1, y=2, z=3))
    row, = daily_rank_ic('train', dates, dates[0], control, label, label)
    assert row['rank_ic_a'] == pytest.approx(np.sqrt(3) / 2)
    with pytest.raises(ValueError, match='唯一'):
        daily_rank_ic('train', dates, dates[0], pd.concat([control, control]), label, label)


def test_evaluation_fetches_its_own_experiment_and_distinguishes_missing_history():
    from app.core.config import ARTIFACT_ROOT
    from app.main import app, research_runtimes
    from app.research_v2.runtime import file_record

    with TestClient(app) as client:
        store = research_runtimes[None].store
        session_id = store.create('每日诊断', 'stock')['id']
        base = f'/api/research/sessions/{session_id}/artifacts'
        with store.transaction(session_id) as records:
            for branch in ('one', 'two', 'legacy'):
                path = ARTIFACT_ROOT / str(uuid4()) / FILENAME
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({'source': {'branch': branch}, 'rows': []}))
                legacy = branch == 'legacy'
                ref = {} if legacy else {'daily_rank_ic': {'status': 'available', 'filename': FILENAME}}
                records.put('artifact', dict(id=branch, type='StageExperiment', content={'training_metadata': ref},
                                             files=[] if legacy else [file_record(path)]))
                records.put('artifact', dict(id='eval-' + branch, type='StageEvaluation',
                                             metadata={'stage_lineage': {'experiment': branch}}))
                if branch == 'two':
                    changed_path = path
        for branch in ('two', 'one'):
            for identifier in (branch, 'eval-' + branch):
                result = client.get(f'{base}/{identifier}/daily-rank-ic').raise_for_status().json()
                assert result['status'] == 'available' and result['experiment_artifact_id'] == branch
                assert result['source']['branch'] == branch
        assert client.get(f'{base}/eval-legacy/daily-rank-ic').json() == {
            'status': 'unavailable', 'reason': 'experiment_has_no_daily_rank_ic', 'experiment_artifact_id': 'legacy'}
        changed_path.write_text('{}')
        assert client.get(f'{base}/eval-two/daily-rank-ic').status_code == 409
