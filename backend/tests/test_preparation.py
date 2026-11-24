import pytest
from pydantic import ValidationError
from app.contracts.research import PreparationSettings, PreparationInput, DataRequirement
from app.contracts.base import ExecutionContext
from app.modules.hypothesis import HypothesisInput, MockHypothesis
from app.integrations.qlib.preparation import QlibPreparationBackend, canonical, metadata_kind, label_base, label_uses_default

def test_stock_demo_defaults_and_future_defaults_are_separate():
    stock = PreparationSettings()
    assert stock.market == 'test250' and stock.instrument_limit is None
    assert (str(stock.train_start), str(stock.train_end), str(stock.valid_start), str(stock.valid_end), str(stock.test_start), str(stock.test_end)) == (
        '2017-09-25', '2018-06-29', '2018-07-02', '2018-09-28', '2018-10-08', '2019-04-26')
    future = PreparationSettings(asset_type='future', market='main_dev')
    assert str(future.train_start) == '2008-01-01' and str(future.test_end) == '2020-08-01'
    assert metadata_kind('测试250股票池') == 'instruments'

def test_missing_stock_feature_files_reports_each_instrument(tmp_path):
    from app.integrations.qlib.preparation import missing_stock_feature_files
    (tmp_path / 'close.day').mkdir()
    (tmp_path / 'total_share.day').mkdir()
    for code in ('sh600000', 'sh600004'):
        (tmp_path / 'close.day' / (code + '.bin')).touch()
    (tmp_path / 'total_share.day' / 'sh600004.bin').touch()
    missing = missing_stock_feature_files(tmp_path, ['SH600000', 'SH600004', 'SH600005'], ['$close', '$total_share'])
    assert missing == {'$total_share': ['SH600000']}

@pytest.mark.asyncio
async def test_preparation_rejects_missing_stock_field_files_even_if_sample_has_values(monkeypatch, tmp_path):
    import pandas as pd
    import qlib
    import qlib.data
    from types import SimpleNamespace
    from app.integrations.qlib import preparation
    data_dir = tmp_path / 'qlib_cn'
    feature_root = tmp_path / 'features'
    (data_dir / 'calendars').mkdir(parents=True)
    (data_dir / 'instruments').mkdir()
    (data_dir / 'calendars' / 'day.txt').touch()
    (data_dir / 'instruments' / 'all.txt').touch()
    for field in ('open', 'high', 'low', 'close', 'volume', 'change', 'factor'):
        (feature_root / (field + '.day')).mkdir(parents=True)
        (feature_root / (field + '.day') / 'sh600004.bin').touch()
        if field != 'high': (feature_root / (field + '.day') / 'sh600000.bin').touch()
    monkeypatch.setattr(preparation, 'DATA_DIR', data_dir)
    monkeypatch.setattr(preparation, 'FEATURE_ROOT', feature_root)
    monkeypatch.setattr(qlib, 'init', lambda **kwargs: None)
    calendar = pd.to_datetime(['2008-01-01','2008-01-02','2008-01-03','2015-01-05','2015-01-06','2015-01-07','2017-01-03','2017-01-04','2017-01-05','2020-08-01'])
    def calendar_for(**kwargs):
        return calendar[(calendar >= kwargs.get('start_time', '1900-01-01')) & (calendar <= kwargs.get('end_time', '2100-01-01'))]
    fake_data = SimpleNamespace(calendar=calendar_for, instruments=lambda market: market,
        list_instruments=lambda *args, **kwargs: ['SH600000', 'SH600004'],
        features=lambda sample, fields, **kwargs: pd.DataFrame({f:[1.0] for f in fields}))
    monkeypatch.setattr(qlib.data, 'D', fake_data)
    ctx = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')
    hypothesis = await MockHypothesis().execute(HypothesisInput(research_request='test', iteration_id='i'), ctx)
    result = await QlibPreparationBackend(data_dir=data_dir).prepare(PreparationInput(hypothesis=hypothesis), ctx)
    assert result.status == 'FAILED'
    assert '$high 缺少 1 个标的' in result.data_detail
    assert 'SH600000' in result.data_detail

def test_dates_must_not_overlap():
    with pytest.raises(ValidationError):
        PreparationSettings(train_end='2016-01-01', valid_start='2015-01-01')

def test_one_day_label_name_from_workbench_hypothesis():
    name = '未来1日收益标签'
    assert label_uses_default(name, '从t+1收盘价至t+2收盘价的单日收益，用于验证股票收益排序；系统当前仅支持该标签口径。')
    assert label_uses_default(name + '(t+1收盘至t+2收盘)', '由收盘价派生')
    assert not label_uses_default(name, '从t日收盘至t+1收盘的收益')
    assert not label_uses_default('未来5日收益标签', '由收盘价派生')

def test_data_names_are_not_guessed():
    assert canonical('收盘价') == '$close'
    assert canonical('财务数据') == '财务数据'
    assert metadata_kind('股票池与交易日历') == 'instruments_and_calendar'
    assert metadata_kind('交易日历和股票池') == 'instruments_and_calendar'
    assert metadata_kind('期货合约池列表') == 'instruments'
    assert metadata_kind('期货合约池列表与交易日历') == 'instruments_and_calendar'
    assert metadata_kind('期货合约池列表与财务数据') is None
    assert metadata_kind('股票池与财务数据') is None
    assert metadata_kind('csi300成分股列表') == 'instruments'
    assert metadata_kind('csi500成分股名单') == 'instruments'
    assert metadata_kind('沪深 300 指数成分股名单') == 'instruments'
    assert metadata_kind('中证300成分股列表') is None
    assert label_uses_default('未来收益标签', 't+1收盘至t+2收盘的单日收益标签')
    assert not label_uses_default('未来收益标签', 't+1收盘至t+2收盘的单日收益为主标签，t+1至t+5的5日收益为稳健性检验标签')
    assert label_uses_default('未来收益标签', '例如未来 1 日、5 日或 20 日收益；持有期未指定，待确认')
    assert not label_uses_default('未来收益标签', '未来 5 日收益')
    assert not label_uses_default('未来收益标签', '次日开盘至收盘的收益')
    assert label_uses_default('未来收益标签（默认单日收益）', '由$close派生的t+1收盘至t+2收盘单日收益，用作评估标签；本系统当前仅支持该单日标签，不支持五日收益标签')
    assert not label_uses_default('未来收益标签（5日收益）', '由收盘价计算')
    assert not label_uses_default('未来收益标签（5日收益）', '持有期未指定，待确认')
    assert not label_uses_default('未来收益标签（默认单日收益）', '主标签为默认收益，但另外要求五日收益标签')
    assert not label_uses_default('未来收益标签', '要求未来5日收益，持有期未指定')
    assert not label_uses_default('未来收益标签', '持有期未指定，例如1日，但仍要求5日收益')
    assert not label_uses_default('未来收益标签', 't+1收盘至t+5收盘的收益')
    assert not label_uses_default('未来收益标签（财务数据）', '数据要求')
    assert label_uses_default('future_return_1d', '默认未来收益标签：t+1收盘至t+2收盘的单日收益，仅用于标签而非t时点特征；其他持有期未指定，当前系统不支持五日标签。')
    assert not label_uses_default('future_return_1d', 't日收盘至t+1收盘的一日收益')
    assert not label_uses_default('future_return_1d', 't+1收盘至t+2收盘的单日收益，并要求5日收益')
    assert not label_uses_default('future_return_5d', '默认收益')
    assert label_base('future_return_5d') == 'future return label'
    assert label_base('forward_return_t1_t2') == 'forward return label'
    assert label_uses_default('forward_return_t1_t2', '默认标签，t+1 收盘至 t+2 收盘的一日收益')
    assert not label_uses_default('forward_return_t1_t2', '另需未来五日收益标签')
    assert label_base('forward_return_t1_t5') is None
    assert label_uses_default('未来收益标签（t+1收盘至t+2收盘）', '用于评估因子预测能力的标签，按 close_{t+2}/close_{t+1}-1 构造；只作为评估标签，不得作为当前特征输入。当前系统默认仅支持该单日收益标签。')
    assert label_uses_default('未来收益标签（t+1 收盘至 t+2 收盘的单日收益）', '由收盘价计算')
    assert label_base('未来收益标签（t+1 收盘至 t+2 收盘的单日收益）') == '未来收益标签'
    assert not label_uses_default('未来收益标签（t+1 收盘至 t+5 收盘的五日收益）', '由收盘价计算')
    assert not label_uses_default('未来收益标签（t+1收盘至t+5收盘）', '由收盘价计算')
    assert not label_uses_default('未来收益标签（t+1收盘至t+2收盘）', '同时要求 t+1 收盘至 t+5 收盘的收益')
    assert not label_uses_default('未来收益标签（t+1收盘至t+2收盘）', '按 close_{t+5}/close_{t+1}-1 构造')

@pytest.mark.asyncio
async def test_unavailable_dependency_reports_incomplete(monkeypatch, tmp_path):
    # A missing library must not be represented as a successful download.
    import builtins
    real_import = builtins.__import__
    def fail_qlib(name, *args, **kwargs):
        if name.startswith('qlib'): raise ImportError('missing')
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', fail_qlib)
    ctx = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')
    hypothesis = await MockHypothesis().execute(HypothesisInput(research_request='test', iteration_id='i'), ctx)
    output = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=hypothesis), ctx)
    assert output.status == 'FAILED' and output.model_status == 'FAILED'
    assert len(output.factors) == 21 and all(f.status == 'MISSING' for f in output.factors)

@pytest.mark.asyncio
async def test_instrument_list_is_checked_as_global_requirement(monkeypatch, tmp_path):
    import pandas as pd
    import qlib
    import qlib.utils
    import qlib.data
    from types import SimpleNamespace
    monkeypatch.setattr(qlib, 'init', lambda **kwargs: None)
    monkeypatch.setattr(qlib.utils, 'exists_qlib_data', lambda path: True)
    calendar = pd.to_datetime(['2008-01-01','2008-01-02','2008-01-03','2015-01-05','2015-01-06','2015-01-07','2017-01-03','2017-01-04','2017-01-05','2020-08-01'])
    def calendar_for(**kwargs):
        return calendar[(calendar >= kwargs.get('start_time', '1900-01-01')) & (calendar <= kwargs.get('end_time', '2100-01-01'))]
    fake_data = SimpleNamespace(calendar=calendar_for, instruments=lambda market: market, list_instruments=lambda *args, **kwargs: ['SH600000'], features=lambda sample, fields, **kwargs: pd.DataFrame({f:[1.0] for f in fields}))
    monkeypatch.setattr(qlib.data, 'D', fake_data)
    ctx = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')
    h = await MockHypothesis().execute(HypothesisInput(research_request='test', iteration_id='i'), ctx)
    stock_settings = PreparationSettings(market='csi300', train_start='2008-01-01', train_end='2014-12-31', valid_start='2015-01-01', valid_end='2016-12-31', test_start='2017-01-01', test_end='2020-08-01')
    h.data_requirements = [DataRequirement(name=n, description='data', frequency='day', source='test') for n in ['$volume', '股票池列表']]
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY'
    h.data_requirements = [DataRequirement(name='csi300成分股列表', description='data', frequency='day', source='test')]
    second = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert second.status == 'READY' and second.requirements[0].kind == 'instruments'
    h.data_requirements[0].name = 'csi500成分股名单'
    mismatch = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert mismatch.status == 'FAILED' and '不一致' in mismatch.requirements[0].detail
    h.data_requirements = [DataRequirement(name=n, description='data', frequency='day', source='test') for n in ['$volume', '股票池列表']]
    assert [(x.name, x.kind, x.status) for x in out.requirements] == [('$volume', 'field', 'READY'), ('股票池列表', 'instruments', 'READY')]
    new = next(f for f in out.factors if f.category == '新因子')
    assert new.required_fields == ['$close']
    h.data_requirements.append(DataRequirement(name='未知数据', description='data', frequency='day', source='test'))
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'FAILED' and out.requirements[-1].status == 'MISSING'

    h.data_requirements = [DataRequirement(name='股票池与交易日历', description='可交易股票、停牌与涨跌停标记', frequency='day', source='test')]
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'instruments_and_calendar'
    assert '未核验独立标记' in out.requirements[0].detail
    fake_data.features = lambda sample, fields, **kwargs: pd.DataFrame({f:[float('nan') if f == '$change' else 1.0] for f in fields})
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'FAILED' and out.requirements[0].status == 'MISSING'
    fake_data.features = lambda sample, fields, **kwargs: pd.DataFrame({f:[1.0] for f in fields})
    h.data_requirements = [DataRequirement(name='未来收益标签', description='未来持有期未指定，待确认', frequency='day', source='由收盘价派生')]
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'label'
    assert 't+1' in out.requirements[0].detail and '默认' in out.requirements[0].detail
    h.data_requirements = [DataRequirement(name='未来收益标签（默认单日收益）', description='由$close派生的t+1收盘至t+2收盘单日收益，用作评估标签；本系统当前仅支持该单日标签，不支持五日收益标签', frequency='day', source='由收盘价派生')]
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'label'
    assert '$close' in out.required_data
    h.data_requirements[0].name = '未来收益标签（5日收益）'
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'FAILED' and out.requirements[0].kind == 'label'
    h.data_requirements[0].name = '未来收益标签'
    h.data_requirements[0].description = '未来 5 日收益'
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'FAILED' and out.requirements[0].status == 'MISSING'
    assert '不支持五日' in out.requirements[0].detail

    h.data_requirements = [DataRequirement(name='future_return_1d', description='默认未来收益标签：t+1收盘至t+2收盘的单日收益，仅用于标签而非t时点特征；其他持有期未指定，当前系统不支持五日标签。', frequency='day', source='由$close派生')]
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'label'
    h.data_requirements[0].name = 'forward_return_t1_t2'
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'label'
    assert '$close' in out.required_data and 'forward_return_t1_t2' not in out.required_data
    h.data_requirements[0].name = '未来收益标签（t+1 收盘至 t+2 收盘的单日收益）'
    h.data_requirements[0].description = '由收盘价计算'
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'label'
    assert '$close' in out.required_data and '未来收益标签（t+1 收盘至 t+2 收盘的单日收益）' not in out.required_data
    h.data_requirements[0].name = 'future_return_5d'
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'FAILED' and out.requirements[0].kind == 'label' and out.requirements[0].status == 'MISSING'

    h.data_requirements = [DataRequirement(name='未来收益标签（t+1收盘至t+2收盘）', description='用于评估因子预测能力的标签，按 close_{t+2}/close_{t+1}-1 构造；只作为评估标签，不得作为当前特征输入。当前系统默认仅支持该单日收益标签。', frequency='day', source='由$close派生')]
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'READY' and out.requirements[0].kind == 'label'
    h.data_requirements[0].name = '未来收益标签（t+1收盘至t+5收盘）'
    out = await QlibPreparationBackend(data_dir=tmp_path).prepare(PreparationInput(hypothesis=h, settings=stock_settings), ctx)
    assert out.status == 'FAILED' and out.requirements[0].kind == 'label' and out.requirements[0].status == 'MISSING'

    # A future contract-universe requirement must be checked as a pool, not a feature.
    import json
    from app.integrations.qlib import preparation, feature_catalog
    future = tmp_path / 'data_future'
    feature_root = future / 'features'
    feature_root.mkdir(parents=True)
    fields = ['open', 'high', 'low', 'close', 'volume', 'change', 'factor']
    (feature_root / 'catalog.json').write_text(json.dumps([{'name': name} for name in fields]), encoding='utf-8')
    for name in fields:
        directory = feature_root / (name + '.day')
        directory.mkdir()
        (directory / 'sample.bin').write_bytes(b'data')
    for file in ('calendars/day.txt', 'instruments/all.txt', 'instruments/main_dev.txt'):
        path = future / 'qlib_cn' / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('sample', encoding='utf-8')
    monkeypatch.setattr(preparation, 'FUTURE_DATA_ROOT', future)
    monkeypatch.setattr(preparation, 'FUTURE_FEATURE_ROOT', feature_root)
    monkeypatch.setattr(feature_catalog, 'FUTURE_FEATURE_ROOT', feature_root)
    h.data_requirements = [DataRequirement(name=n, description='data', frequency='day', source='test') for n in ['$close', '期货合约池列表']]
    settings = PreparationSettings(asset_type='future', market='main_dev')
    out = await QlibPreparationBackend().prepare(PreparationInput(hypothesis=h, settings=settings), ctx)
    assert out.status == 'READY'
    assert [(r.name, r.kind, r.status) for r in out.requirements] == [('$close', 'field', 'READY'), ('期货合约池列表', 'instruments', 'READY')]
    assert '期货池' in out.requirements[1].detail
