"""Persistent local factor sandbox. Research settings store independent snapshots."""
import json
import re
import sqlite3
from pathlib import Path
from uuid import uuid4
from app.integrations.qlib.expressions import validate_expression
from app.core.config import FACTOR_DB

FIELD = re.compile(r'\$[A-Za-z_][A-Za-z0-9_]*')
DB_PATH = FACTOR_DB


ALPHA158_DESCRIPTIONS = {
    'KMID': 'K线实体涨跌幅：收盘相对开盘的涨跌幅度，反映日内多空力量对比',
    'KLEN': '日内高低振幅：最高价与最低价之差占开盘价比例，衡量日内波动率',
    'KMID2': '实体占振幅比：K线实体长度占全天振幅的比例，衡量日内趋势纯粹度',
    'KUP': '上影线幅度：上影线长度占开盘价比例，反映日内上方抛压强度',
    'KUP2': '上影线占振幅比：上影线占全天振幅比例，衡量冲高回落程度',
    'KLOW': '下影线幅度：下影线长度占开盘价比例，反映日内下方承接支撑',
    'KLOW2': '下影线占振幅比：下影线占全天振幅比例，衡量探底回升强度',
    'KSFT': '收盘重心偏移：收盘价相对日内高低点中枢的偏移幅度',
    'KSFT2': '收盘日内位置：收盘价在全天高低区间中的相对强弱位置',
    'OPEN0': '开收比：当日开盘价与收盘价之比',
    'HIGH0': '高收比：当日最高价与收盘价之比',
    'LOW0': '低收比：当日最低价与收盘价之比',
}


def builtins():
    names = ['KMID','KLEN','KMID2','KUP','KUP2','KLOW','KLOW2','KSFT','KSFT2','OPEN0','HIGH0','LOW0']
    exprs = ['($close-$open)/$open','($high-$low)/$open','($close-$open)/($high-$low+1e-12)',
             '($high-Greater($open, $close))/$open','($high-Greater($open, $close))/($high-$low+1e-12)',
             '(Less($open, $close)-$low)/$open','(Less($open, $close)-$low)/($high-$low+1e-12)',
             '(2*$close-$high-$low)/$open','(2*$close-$high-$low)/($high-$low+1e-12)',
             '$open/$close','$high/$close','$low/$close']
    for op in ('ROC', 'MA'):
        for n in (5, 10, 20, 60):
            names.append(f'{op}{n}')
            exprs.append(f'Ref($close, {n})/$close' if op == 'ROC' else f'Mean($close, {n})/$close')
            ALPHA158_DESCRIPTIONS[f'{op}{n}'] = (
                f'{n}日价格变动率：{n}日前收盘价与当前收盘价之比，刻画{n}日动量与反转特征'
                if op == 'ROC' else
                f'{n}日均线偏离比：过去{n}日收盘均价与当前收盘价之比，衡量均线乖离程度'
            )
    return [{'id':'base:' + name, 'name':name, 'expression':expr,
             'required_fields':sorted({m.lower() for m in FIELD.findall(expr)}),
             'category':'base', 'asset_type':'shared',
             'description':ALPHA158_DESCRIPTIONS.get(name, 'Alpha158 基础量价因子'),
             'source':'Qlib Alpha158'}
            for name, expr in zip(names, exprs)]


def validate_factor(name, expression, required_fields, asset_type):
    if asset_type not in ('stock', 'future'): raise ValueError('无效的研究类型')
    name = name.strip()
    if not name or len(name) > 120: raise ValueError('因子名称须为 1 至 120 个字符')
    expression = validate_expression(expression.strip(), asset_type)
    fields = sorted({f.lower().strip() for f in required_fields})
    actual = sorted({m.lower() for m in FIELD.findall(expression)})
    if not fields or fields != actual: raise ValueError('声明字段必须与表达式中的字段完全一致')
    return name, expression, fields


class FactorLibrary:
    def __init__(self, path=DB_PATH): self.path = Path(path)
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute('CREATE TABLE IF NOT EXISTS factors (id TEXT PRIMARY KEY, asset_type TEXT NOT NULL, category TEXT NOT NULL, name TEXT NOT NULL, expression TEXT NOT NULL, fields TEXT NOT NULL, description TEXT NOT NULL, source TEXT NOT NULL, research_key TEXT UNIQUE)')
        if 'specification' not in {row[1] for row in db.execute('PRAGMA table_info(factors)')}:
            db.execute('ALTER TABLE factors ADD COLUMN specification TEXT')
        return db
    def list(self, asset_type):
        if asset_type not in ('stock', 'future'): raise ValueError('无效的研究类型')
        with self.connect() as db:
            rows = db.execute('SELECT id, name, expression, fields, category, asset_type, description, source, specification FROM factors WHERE asset_type=? ORDER BY rowid DESC', (asset_type,)).fetchall()
        keys = ('id','name','expression','required_fields','category','asset_type','description','source','specification')
        records = []
        for row in rows:
            item = dict(zip(keys, row)); item['required_fields'] = json.loads(item['required_fields']); item['specification'] = json.loads(item['specification']) if item['specification'] else None; records.append(item)
        return builtins() + records
    def add(self, *, asset_type, category, name, expression, required_fields, description='', source='', research_key=None, specification=None):
        if category not in ('manual', 'research'): raise ValueError('无效的因子类型')
        name, expression, fields = validate_factor(name, expression, required_fields, asset_type)
        if len(description) > 2000: raise ValueError('因子描述过长')
        record = (str(uuid4()), asset_type, category, name, expression, json.dumps(fields, ensure_ascii=False), description.strip(), source, research_key, json.dumps(specification, ensure_ascii=False) if specification else None)
        with self.connect() as db:
            if research_key:
                existing = db.execute('SELECT id FROM factors WHERE research_key=?', (research_key,)).fetchone()
                if existing: return existing[0]
            db.execute('INSERT OR IGNORE INTO factors (id,asset_type,category,name,expression,fields,description,source,research_key,specification) VALUES (?,?,?,?,?,?,?,?,?,?)', record)
            if research_key:
                return db.execute('SELECT id FROM factors WHERE research_key=?', (research_key,)).fetchone()[0]
        return record[0]
    def delete(self, factor_id):
        if factor_id.startswith('base:'): raise ValueError('基础因子不能从因子库中删除；可在实验设置中取消选择')
        with self.connect() as db:
            if db.execute('DELETE FROM factors WHERE id=?', (factor_id,)).rowcount != 1: raise KeyError('因子不存在')
    def resolve(self, asset_type, ids, previous=None):
        items = {item['id']:item for item in self.list(asset_type)}
        for item in previous or []:
            if item.get('id') not in items and item.get('asset_type') in (asset_type, 'shared'):
                items[item['id']] = item
        if ids is None: ids = [x['id'] for x in builtins()]
        if not ids or len(ids) > 200 or len(ids) != len(set(ids)): raise ValueError('对照组须选择 1 至 200 个不同因子')
        if any(factor_id not in items for factor_id in ids): raise ValueError('所选因子不存在或不属于当前市场，请重新选择')
        result = [items[factor_id] for factor_id in ids]
        for item in result: validate_factor(item['name'], item['expression'], item['required_fields'], asset_type)
        return result
