"""Initialize the MLflow experiment before Qlib opens a recorder."""

from pathlib import Path


def ensure_experiment(root, name):
    from filelock import FileLock
    from mlflow.tracking import MlflowClient

    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Qlib 0.9.7 strips the leading slash and doesn't decode percent escapes
    # when constructing its creation lock. Use the actual filesystem path.
    with FileLock(str(root / 'filelock'), timeout=60):
        client = MlflowClient(tracking_uri=root.as_uri())
        if client.get_experiment_by_name(name) is None:
            client.create_experiment(name)
