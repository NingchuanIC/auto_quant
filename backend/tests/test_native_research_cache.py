import numpy as np
import pandas as pd
import yaml

from app.integrations.qlib.research_cache import completed_control, panel_digest, publish_control
from app.integrations.qlib.recorder_store import ensure_experiment


def test_panel_identity_preserves_values_keys_and_missingness():
    values = np.array([1, 0x7ff8000000000001], dtype=np.uint64).view(np.float64)
    first = pd.DataFrame({'close': values}, index=['a', 'b'])
    other = first.copy()
    other.loc['b', 'close'] = np.nan
    assert panel_digest(first) == panel_digest(other)
    assert panel_digest(first) != panel_digest(other.iloc[::-1])
    assert panel_digest(first) != panel_digest(other.fillna(0))


def test_only_finished_intact_control_can_be_reused(tmp_path):
    group = {'experiment_id': '123', 'recorder_id': 'abc'}
    run = tmp_path / '123' / 'abc'
    artifacts = run / 'artifacts'
    artifacts.mkdir(parents=True)
    for name in ('model','dataset_config','pred','label','validation_pred','validation_label'):
        (artifacts / (name + '.pkl')).write_bytes(name.encode())
    meta = run / 'meta.yaml'
    receipt = tmp_path / 'cache.json'
    publish_control(receipt, tmp_path, group, 'label-hash')
    def set_status(status):
        meta.write_text(yaml.safe_dump({'status':status, 'end_time':42, 'lifecycle_stage':'active'}))
    set_status(3)
    assert completed_control(receipt, tmp_path)['group'] == group
    set_status(4)
    assert completed_control(receipt, tmp_path) is None
    set_status(3)
    (artifacts/'pred.pkl').write_bytes(b'changed')
    assert completed_control(receipt, tmp_path) is None
    receipt.write_text('{')
    assert completed_control(receipt, tmp_path) is None


def test_recorder_uri_with_spaces_and_unicode_is_idempotent(tmp_path, monkeypatch):
    from mlflow.tracking import MlflowClient

    monkeypatch.setenv('MLFLOW_ALLOW_FILE_STORE', 'true')
    root = tmp_path / '空间 with spaces' / 'mlruns'
    ensure_experiment(root, 'control')
    ensure_experiment(root, 'control')
    assert MlflowClient(tracking_uri=root.as_uri()).get_experiment_by_name('control') is not None
