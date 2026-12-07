"""Isolated Qlib training process. Input/output are newline-delimited JSON."""
import json
import math
import os
import sys
from time import perf_counter
from pathlib import Path
from tempfile import TemporaryDirectory

from app.integrations.qlib.factor_values import InvalidFactorValues

class RollingSampleShortage(ValueError):
    """A rolling split contains no usable data for fitting or scoring."""


def emit(kind, **payload):
    print(json.dumps({"kind": kind, **payload}, ensure_ascii=False, allow_nan=False), flush=True)

def main():
    from app.integrations.qlib.labels import label_expression, last_signal_day, label_fingerprint
    data = json.loads(sys.stdin.readline())
    if 'official_workflow' in data:
        from app.integrations.qlib.official_workflow import train

        emit('result', **train(data['official_workflow'], split=True))
        return
    capture_validation = data.pop("capture_validation", False)
    ablation_factor_id = data.pop("ablation_factor_id", None)
    external = data.pop("external_features", None)
    # Qlib 0.9.7 uses MLflow's local file recorder; newer MLflow requires opt-in.
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    from app.contracts.research import ExperimentInput
    from app.integrations.qlib.expressions import compile_expression
    from app.integrations.qlib.preparation import DATA_DIR
    from app.core.config import FUTURE_DATA_ROOT, MLRUNS_ROOT
    from app.integrations.qlib.feature_catalog import FEATURE_ROOT, FUTURE_FEATURE_ROOT
    from app.integrations.qlib.feature_store import feature_provider_options
    from app.integrations.qlib.run_protocol import current_protocol
    inp = ExperimentInput.model_validate(data)
    factors = inp.factor_specifications
    if not factors and not external: raise ValueError("未提供新因子，无法建立实验组")
    ablation_index = None
    if ablation_factor_id is not None:
        targets = [i for i, factor in enumerate(factors) if factor.factor_id == ablation_factor_id]
        if not inp.research_validation_only or inp.rank_ic_source or len(targets) != 1:
            raise ValueError("消融需要唯一新增因子及仅验证期的训练配置")
        ablation_index, = targets
    new_expr = []
    for factor in factors:
        if factor.implementation_type != "QLIB_EXPRESSION" or not factor.qlib_expression:
            raise ValueError(f"因子 {factor.factor_name} 没有可安全执行的 Qlib 表达式")
        new_expr.append(compile_expression(factor.qlib_expression, inp.preparation.settings.asset_type))

    import qlib
    from qlib.data import D
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.data.dataset.loader import QlibDataLoader
    from qlib.data.dataset.processor import RobustZScoreNorm, Fillna, DropnaLabel
    from app.integrations.qlib.factor_values import candidate_relations
    from app.integrations.qlib.processors import CandidateNumericValidity, ControlFeatureSelector
    from qlib.workflow import R
    from qlib.workflow.record_temp import SignalRecord
    from app.integrations.qlib.daily_rank_ic import FILENAME, daily_rank_ic
    frame = None
    added_columns = []
    if external:
        from app.integrations.qlib.external_features import joined_loader, load_matrix

        frame, _, _ = load_matrix(external['path'], external['metadata'], external['sha256'])
        added_columns = [f'NEW_{len(new_expr) + i + 1}' for i in range(frame.shape[1])]

    settings = inp.preparation.settings
    protocol = current_protocol()
    seed = protocol.seed if protocol else 42
    threads = protocol.num_threads if protocol else 4
    data_dir = FUTURE_DATA_ROOT / 'qlib_cn' if settings.asset_type == 'future' else DATA_DIR
    feature_root = FUTURE_FEATURE_ROOT if settings.asset_type == 'future' else FEATURE_ROOT
    tracking = MLRUNS_ROOT
    tracking.mkdir(parents=True, exist_ok=True)
    experiment_name = f"agent-{inp.run_id}-{inp.iteration_id}"
    from app.integrations.qlib.recorder_store import ensure_experiment
    ensure_experiment(tracking, experiment_name)
    qlib.init(provider_uri=str(data_dir), region="cn", kernels=protocol.data_workers if protocol else 1,
              exp_manager={"class":"MLflowExpManager", "module_path":"qlib.workflow.expm", "kwargs":{"uri":tracking.as_uri(),"default_exp_name":"research"}},
              **feature_provider_options(data_dir, feature_root))
    from app.services.factor_library import builtins, validate_factor
    baseline = settings.baseline_factors if settings.baseline_factors is not None else builtins()
    if not baseline: raise ValueError('对照组至少需要一个因子')
    for factor in baseline: validate_factor(factor['name'], factor['expression'], factor['required_fields'], settings.asset_type)
    base_expr = [compile_expression(factor['expression'], settings.asset_type) for factor in baseline]
    base_names = [f'BASE_{i+1}' for i in range(len(baseline))]
    native_boundaries = bool(protocol and protocol.native_label_boundaries and not inp.research_validation_only)

    def purged_end(start, end):
        if native_boundaries:
            return str(end)
        dates = D.calendar(start_time=str(start), end_time=str(end), freq="day")
        return str(last_signal_day(dates, settings.label_horizon_days).date())
    train_end = purged_end(settings.train_start, settings.train_end)
    valid_end = purged_end(settings.valid_start, settings.valid_end)
    prediction_segment = (str(settings.valid_start), valid_end) if inp.research_validation_only else (
        str(settings.test_start), purged_end(settings.test_start, settings.test_end))
    # Ref extends the loader's final timestamp to fetch the exit close. Giving it the
    # final signal day bounds even its raw price reads within the approved window.
    data_end = prediction_segment[1]
    # Qlib SignalRecord asks for the "test" alias. In V2 it receives only validation rows.
    segments = {"train":(str(settings.train_start), train_end), "valid":(str(settings.valid_start), valid_end), "test":prediction_segment}
    if not native_boundaries:
        emit("log", message=f"各区间末尾剔除 {settings.label_horizon_days + 1} 个信号交易日，避免使用区间外收盘价。")
    group_results = []
    relations = []
    sample_fingerprint = None
    rolling = bool(inp.rank_ic_source and inp.rank_ic_source.window_number)
    if rolling and settings.model != 'LinearModel':
        dates = D.calendar(start_time=str(settings.train_start), end_time=str(settings.train_end), freq='day')
        purge = settings.label_horizon_days + 1
        inner_start = len(dates) - max(purge + 1, len(dates) // 5)
        if inner_start <= purge:
            raise RollingSampleShortage('训练期不足以划分内部早停区间')
        segments['train'] = (str(settings.train_start), str(dates[inner_start - purge - 1].date()))
        segments['valid'] = (str(dates[inner_start].date()), train_end)
    predictions = {'train': {}, 'validation': {}}
    shared_labels = {}
    if inp.rank_ic_source and not inp.research_validation_only:
        raise ValueError('逐日 Rank IC 需要验证期预测')
    instruments = settings.market
    if settings.instrument_limit:
        pool_end = settings.train_end if rolling else data_end
        instruments = D.list_instruments(D.instruments(settings.market), start_time=str(settings.train_start), end_time=str(pool_end), freq="day", as_list=True)[:settings.instrument_limit]
        if not instruments:
            if rolling:
                raise RollingSampleShortage('本窗训练期的股票池没有可用标的')
            raise ValueError("选定股票池没有可用标的")
        emit("log", message=f"限制使用 {len(instruments)} 个标的；作为固定列表，不会自动按指数成分历史变化。")
    shared_loader = None
    cache_path = None
    fingerprint = os.getenv('AUTOQUANT_CACHE_DATA_SHA256')
    if (fingerprint and protocol and protocol.rd_agent_template and settings.model == 'LightGBM'
            and capture_validation and not inp.rank_ic_source and ablation_index is None and not external):
        from app.integrations.qlib.research_cache import SharedLoader, cache_identity, completed_control, panel_digest, publish_control
        cache_root = tracking.parent / 'research_cache'
        cache_root.mkdir(exist_ok=True)
        key = cache_identity(fingerprint, settings, protocol, segments, baseline, label_expression(settings.label_horizon_days))
        shared_loader = SharedLoader(cache_root, key, base_expr, base_names, new_expr, label_expression(settings.label_horizon_days))
    for group, include_new in (("control", False), ("experiment", True)):
        emit("group", group=group, message="正在构建 Qlib 数据集")
        kept = [i for i in range(len(new_expr)) if include_new or (ablation_index is not None and i != ablation_index)]
        expr = [*base_expr, *(new_expr[i] for i in kept)]
        names = [*base_names, *(f"NEW_{i+1}" for i in kept), *(added_columns if include_new else [])]
        # Load identical raw rows for both groups. Extra fields can expand Qlib's
        # index even when they are missing; drop new columns only after loading.
        loader_expr = list(base_expr) + new_expr
        loader_names = list(base_names) + [f"NEW_{i+1}" for i in range(len(new_expr))]
        loader = QlibDataLoader(config={"feature":[loader_expr, loader_names], "label":[[label_expression(settings.label_horizon_days)],["LABEL0"]]})
        if frame is not None:
            loader = joined_loader(loader, frame, added_columns)
        processors = [] if include_new else [ControlFeatureSelector(len(new_expr) + len(added_columns), only=ablation_index)]
        processors.append(CandidateNumericValidity([f'NEW_{i+1}' for i in kept], *segments['train']))
        learn = [DropnaLabel()]
        rd_template = protocol and protocol.rd_agent_template
        rd_initial = rd_template and len(expr) == 20 and all(f['id'].startswith('rd-alpha20:') for f in baseline)
        if not rd_template or rd_initial:
            processors.extend([RobustZScoreNorm(*segments["train"], fields_group="feature"), Fillna(fields_group="feature")])
        if rd_template:
            from qlib.data.dataset.processor import CSRankNorm, CSZScoreNorm
            learn.append((CSRankNorm if rd_initial else CSZScoreNorm)(fields_group='label'))
        started = perf_counter()
        handler = DataHandlerLP(instruments=instruments, start_time=str(settings.train_start), end_time=str(data_end), data_loader=shared_loader or loader, infer_processors=processors, learn_processors=learn)
        dataset = DatasetH(handler=handler, segments=segments)
        if include_new and capture_validation and not inp.rank_ic_source and ablation_index is None:
            validation_days = D.calendar(start_time=str(settings.valid_start), end_time=str(settings.valid_end), freq='day')
            if len(validation_days) >= settings.label_horizon_days + 2:
                comparison_end = last_signal_day(validation_days, settings.label_horizon_days).date()
                raw = dataset.prepare(slice(str(settings.valid_start), str(comparison_end)),
                                      col_set='feature', data_key=DataHandlerLP.DK_R)
                relations = candidate_relations(raw, baseline, factors)
        emit("timing", group=group, stage="dataset", seconds=perf_counter()-started)
        if shared_loader is not None or os.environ.get('AUTOQUANT_AUDIT_PANELS') == '1':
            from app.integrations.qlib.research_cache import digest, panel_digest
            panels = {kind: panel_digest(handler.fetch(data_key=kind)) for kind in ('infer', 'learn')}
            emit('dataset_fingerprint', group=group, panels=panels)
        if shared_loader is not None and not include_new and protocol.device_type == 'cpu':
            cache_path = cache_root / (digest([key, panels]) + '.json')
            cached = completed_control(cache_path, tracking)
            if cached:
                group_results.append(cached['group'])
                sample_fingerprint = cached['label']
                emit('control_reused', group=group, recorder_id=cached['group']['recorder_id'])
                continue
        if rolling and group == 'control':
            import numpy as np
            split_names = {'train': '训练期', 'test': '评分期'}
            if settings.model != 'LinearModel':
                split_names['valid'] = '训练期内部早停区间'
            for segment, name in split_names.items():
                labels = dataset.prepare(segment, col_set='label', data_key=DataHandlerLP.DK_R)
                if not np.isfinite(labels.to_numpy()).any():
                    raise RollingSampleShortage(f'{name}缺少有效的前瞻收益标签')
        with R.start(experiment_name=experiment_name):
            recorder = R.get_recorder()
            emit("group", group=group, message="数据集已构建，开始训练")
            evals = {}
            if protocol:
                emit("fit_started", group=group)
            if settings.model == "LightGBM":
                import lightgbm as lgb
                from qlib.contrib.model.gbdt import LGBModel
                def progress(period=1, show_stdv=True):
                    def callback(env):
                        if env.iteration % 5 == 0 or env.iteration + 1 == settings.num_boost_round:
                            metrics = {f"{v[0]}_{v[1]}":float(v[2]) for v in (env.evaluation_result_list or []) if math.isfinite(float(v[2]))}
                            emit("progress", group=group, current=env.iteration+1, total=settings.num_boost_round, metrics=metrics)
                    callback.order = 10
                    return callback
                original = lgb.log_evaluation
                lgb.log_evaluation = progress
                try:
                    rd_parameters = dict(colsample_bytree=0.8879, subsample=0.8789,
                                         lambda_l1=205.6999, lambda_l2=580.9768) if rd_template else {}
                    if protocol and protocol.device_type == 'gpu':
                        rd_parameters.update(device_type='gpu', gpu_platform_id=protocol.gpu_platform_id,
                                             gpu_device_id=protocol.gpu_device_id, gpu_use_dp=protocol.gpu_use_dp)
                    model = LGBModel(loss="mse", max_depth=settings.max_depth, num_leaves=settings.num_leaves, learning_rate=settings.learning_rate, num_boost_round=settings.num_boost_round, early_stopping_rounds=settings.early_stopping_rounds, num_threads=threads, verbosity=-1, seed=seed, **rd_parameters)
                    started = perf_counter()
                    model.fit(dataset, evals_result=evals)
                    emit("timing", group=group, stage="fit", seconds=perf_counter()-started)
                finally: lgb.log_evaluation = original
                best = int(model.model.best_iteration)
            elif settings.model == "XGBoost":
                import xgboost as xgb
                from qlib.contrib.model.xgboost import XGBModel
                class Progress(xgb.callback.TrainingCallback):
                    def after_iteration(self, model, epoch, evals_log):
                        if epoch % 5 == 0 or epoch + 1 == settings.num_boost_round:
                            metrics = {f"{group_name}_{metric}":float(values[-1]) for group_name, item in evals_log.items() for metric, values in item.items() if math.isfinite(float(values[-1]))}
                            emit("progress", group=group, current=epoch+1, total=settings.num_boost_round, metrics=metrics)
                        return False
                model = XGBModel(objective="reg:squarederror", max_depth=settings.max_depth, learning_rate=settings.learning_rate, nthread=threads, seed=seed)
                model.fit(dataset, num_boost_round=settings.num_boost_round, early_stopping_rounds=settings.early_stopping_rounds, verbose_eval=False, evals_result=evals, callbacks=[Progress()])
                best = int(model.model.best_iteration) + 1
            elif settings.model == "LinearModel":
                import numpy as np
                import pandas as pd
                from app.integrations.qlib.models import create_tabular_model
                model = create_tabular_model(settings, len(names), seed=seed)
                model.fit(dataset)
                best = 0
                if inp.research_validation_only or capture_validation:
                    for split in ('train', 'valid'):
                        prediction = model.predict(dataset, segment=split)
                        labels = dataset.prepare(split, col_set='label', data_key=DataHandlerLP.DK_R).iloc[:, 0]
                        sample = pd.concat([prediction, labels], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
                        if not sample.empty:
                            evals[split] = float(((sample.iloc[:, 0] - sample.iloc[:, 1]) ** 2).mean())
                emit("log", group=group, message="线性模型训练完成")
            elif settings.model == "MLP":
                from app.integrations.qlib.models import create_tabular_model
                model = create_tabular_model(settings, len(names), seed=seed)
                model.fit(dataset, evals_result=evals)
                best = int(model.best_step or 0)
                emit("log", group=group, message=f"MLP 训练完成，最佳步数 {best}")
            else:
                raise ValueError(f"不支持的模型：{settings.model}")
            best_metrics = {}
            for split, history in evals.items():
                if isinstance(history, dict):
                    for metric, values in history.items():
                        if best > 0 and len(values) >= best and math.isfinite(float(values[best-1])): best_metrics[f"{split}_{metric}"] = float(values[best-1])
                elif settings.model == 'MLP' and isinstance(history, list) and history:
                    index = max(0, min(len(history) - 1, (best + settings.mlp_eval_steps - 1) // settings.mlp_eval_steps - 1))
                    if math.isfinite(float(history[index])): best_metrics[f"{split}_mse"] = float(history[index])
                elif isinstance(history, list) and best > 0 and len(history) >= best and math.isfinite(float(history[best-1])):
                    best_metrics[f"{split}_rmse"] = float(history[best-1])
                elif isinstance(history, float) and math.isfinite(history):
                    best_metrics[f"{split}_mse"] = history
            dataset_config = {"segments": segments, "features": expr, "feature_names": names,
                              "settings": settings.model_dump(mode="json"), "label_expression": label_expression(settings.label_horizon_days)}
            if include_new and external:
                dataset_config["external_features"] = external
            R.save_objects(**{"model.pkl": model, "dataset_config.pkl": dataset_config})
            started = perf_counter()
            if capture_validation:
                validation_scores = model.predict(dataset, segment='valid').to_frame('score')
                validation_labels = dataset.prepare('valid', col_set='label', data_key=DataHandlerLP.DK_R)
                recorder.save_objects(**{'validation_pred.pkl': validation_scores, 'validation_label.pkl': validation_labels})
            SignalRecord(model, dataset, recorder).generate()
            emit("timing", group=group, stage="predict_and_save", seconds=perf_counter()-started)
            label_data = recorder.load_object('label.pkl').iloc[:, 0]
            if inp.rank_ic_source:
                # SignalRecord has already predicted validation for this exact fitted model.
                validation_pred = recorder.load_object('pred.pkl').iloc[:, 0]
                train_pred = model.predict(dataset, segment='train')
                predictions['train'][group] = train_pred
                predictions['validation'][group] = validation_pred
                if group == 'control':
                    shared_labels = {
                        'train': dataset.prepare('train', col_set='label', data_key=DataHandlerLP.DK_R).iloc[:, 0],
                        'validation': label_data,
                    }
            fingerprint = label_fingerprint(label_data, settings.label_horizon_days)
            if sample_fingerprint is not None and sample_fingerprint != fingerprint:
                raise ValueError('两组的标签、日期或标的不同，不能比较')
            sample_fingerprint = fingerprint
            group_results.append({"group":group,"experiment_id":recorder.experiment_id,"recorder_id":recorder.id,"best_iteration":best,"best_metrics":best_metrics,"model_artifact":"model.pkl","dataset_config_artifact":"dataset_config.pkl","prediction_artifact":"pred.pkl","label_artifact":"label.pkl"})
            emit("group", group=group, message="训练完成" if settings.model == 'LinearModel' else f"训练完成，最佳{'步数' if settings.model == 'MLP' else '轮次'} {best}")
        if not include_new and cache_path is not None:
            publish_control(cache_path, tracking, group_results[-1], sample_fingerprint)
    if inp.rank_ic_source:
        rows = []
        for split, start, end, cutoff in [('train', settings.train_start, settings.train_end, segments['train'][1]),
                                          ('validation', settings.valid_start, settings.valid_end, valid_end)]:
            calendar = D.calendar(start_time=str(start), end_time=str(end), freq='day')
            rows.extend(daily_rank_ic(split, calendar, cutoff, **predictions[split], label=shared_labels[split]))
        source = {
            **inp.rank_ic_source.model_dump(), 'experiment_run_id': inp.run_id, 'iteration_id': inp.iteration_id,
            'recorders': {g['group']: {k: g[k] for k in ('experiment_id', 'recorder_id')} for g in group_results},
        }
        document = {'schema_version': 1, 'source': source, 'segments': segments,
                    'label_expression': label_expression(settings.label_horizon_days), 'label_group': 'control',
                    'minimum_valid_count': 2, 'rows': rows}
        # Attach to this attempt's B recorder; a retried experiment gets a fresh recorder.
        with TemporaryDirectory() as directory:
            path = Path(directory) / FILENAME
            path.write_text(json.dumps(document, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            recorder.log_artifact(str(path))
    emit("result", groups=group_results, tracking_uri=tracking.as_uri(), segments=segments,
         label_boundary_policy='native' if native_boundaries else 'purged', sample_fingerprint=sample_fingerprint,
         candidate_relations=relations)

if __name__ == "__main__":
    try: main()
    except RollingSampleShortage as exc:
        emit("error", reason="rolling_sample_shortage", message=str(exc))
        sys.exit(1)
    except InvalidFactorValues as exc:
        emit('error', reason='invalid_factor_values', message=str(exc))
        sys.exit(1)
    except Exception as exc:
        emit("error", message=f"{type(exc).__name__}: {str(exc)[:600]}")
        sys.exit(1)
