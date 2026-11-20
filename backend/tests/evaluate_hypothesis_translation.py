"""Opt-in live translation evaluation; reads the API key from the environment.

Run from backend: python tests/evaluate_hypothesis_translation.py
Only the natural-language input is sent to the provider. Numerical agreement on
synthetic data is a screening tool, not a mathematical equivalence proof.
"""
import asyncio
import argparse
import getpass
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd

from app.contracts.base import ExecutionContext
from app.core.events import InMemoryEventBus
from app.integrations.qlib.expressions import validate_expression
from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekProvider
from app.modules.hypothesis.contracts import HypothesisInput
from app.modules.hypothesis.llm import LLMHypothesis


def cases(path=None):
    text = (path or Path(__file__).with_name('qlib_30_advanced_factor_test_cases.txt')).read_text(encoding='utf-8-sig')
    pattern = r'(?m)^(\d+) \| ([^\n]+)\n类型：[^\n]+\n自然语言：([^\n]+)\n目标表达式：([^\n]+)'
    result = [(int(n), name, request, target) for n, name, request, target in re.findall(pattern, text)]
    if len(result) != 30:
        raise ValueError(f'Expected 30 cases, found {len(result)}')
    return result


def compare(actual, target, *, edge=False, include_edge=True):
    """Compare values and missingness on varied synthetic series, not real data."""
    validate_expression(actual)
    validate_expression(target)
    rng = np.random.default_rng(921)
    n = 600
    close = np.exp(np.cumsum(rng.normal(0, .04, n))) * 20
    raw = {name: pd.Series(np.exp(rng.normal(1, .7, n))) for name in
           ('turnover_rate', 'volume_ratio', 'volume', 'pe', 'pb', 'ps', 'dv_ratio',
            'total_share', 'free_share', 'float_share', 'factor', 'change')}
    raw.update(close=pd.Series(close), high=pd.Series(close * rng.uniform(1, 1.15, n)),
               low=pd.Series(close * rng.uniform(.85, 1, n)), open=pd.Series(close * rng.uniform(.9, 1.1, n)))
    raw['factor'] = pd.Series(np.cumprod(1 + rng.choice([0., .00005, .02], n, p=[.88, .08, .04])))
    # A negative plateau exercises explicit positivity gates, including the
    # current-and-prior-day check; a ratio-only gate would otherwise pass.
    raw['factor'].iloc[300:330] *= -1
    raw['change'] = pd.Series(rng.normal(0, 2, n))
    # Force a volume regime shift so distinct price/volume WMA conditions do
    # not accidentally agree for every sampled observation.
    raw['volume'].iloc[300:320] *= 0.001
    if edge:
        # Constant sequences exercise zero-volatility guards and expose
        # 0 * NaN, missing thresholds and denominator assumptions.
        raw['change'].iloc[250:400] = 0.0
        raw['close'].iloc[420:570] = 30.0
        raw['volume'].iloc[250:400] = 10.0
        raw['high'] = pd.Series(np.maximum.reduce([raw['high'], raw['open'], raw['close']]))
        raw['low'] = pd.Series(np.minimum.reduce([raw['low'], raw['open'], raw['close']]))
    for field in ('pe', 'pb', 'ps', 'dv_ratio', 'volume_ratio'):
        raw[field].iloc[rng.choice(n, 40, replace=False)] *= -1
        raw[field].iloc[rng.choice(n, 12, replace=False)] = 0.0
    def series(x):
        return x if isinstance(x, pd.Series) else pd.Series(np.full(n, x))
    def roll(x, w): return series(x).rolling(int(w), min_periods=1)
    def reg(x, w, kind):
        def f(y):
            if len(y) < 2: return np.nan
            t = np.arange(len(y)); slope = np.polyfit(t, y, 1)[0]
            if kind == 'Slope': return slope
            fitted = y.mean() + slope * (t - t.mean())
            if kind == 'Resi': return y[-1] - fitted[-1]
            return 1 - ((y - fitted)**2).sum() / (((y-y.mean())**2).sum() + 1e-30)
        return roll(x, w).apply(f, raw=True)
    env = {'Ref': lambda x, w: series(x).shift(int(w)), 'Mean': lambda x,w: roll(x,w).mean(),
           'Sum': lambda x,w: roll(x,w).sum(), 'Std': lambda x,w: roll(x,w).std(),
           'Var': lambda x,w: roll(x,w).var(), 'Skew': lambda x,w: roll(x,w).skew(),
           'Kurt': lambda x,w: roll(x,w).kurt(), 'Max': lambda x,w: roll(x,w).max(),
           'Min': lambda x,w: roll(x,w).min(), 'Quantile': lambda x,w,q: roll(x,w).quantile(q),
           'Rank': lambda x,w: roll(x,w).rank(pct=True),
           'IdxMax': lambda x,w: roll(x,w).apply(lambda a: np.argmax(a)+1, raw=True),
           'IdxMin': lambda x,w: roll(x,w).apply(lambda a: np.argmin(a)+1, raw=True),
           'EMA': lambda x,w: series(x).ewm(span=w, min_periods=1).mean(),
           # Match the installed Qlib implementation, including its extra mean.
           'WMA': lambda x,w: roll(x,w).apply(lambda a: np.mean(a*np.arange(1,len(a)+1)/sum(range(1,len(a)+1))), raw=True),
           'Corr': lambda x,y,w: roll(x,w).corr(series(y)), 'Cov': lambda x,y,w: roll(x,w).cov(series(y)),
           'If': lambda c,a,b: pd.Series(np.where(c,a,b)), 'Abs': np.abs, 'Log': np.log,
           'Sign': np.sign, 'Greater': np.maximum, 'Less': np.minimum,
           'Gt': np.greater, 'Ge': np.greater_equal, 'Lt': np.less, 'Le': np.less_equal,
           'Eq': np.equal, 'Ne': np.not_equal, 'And': np.logical_and, 'Or': np.logical_or,
           'Not': np.logical_not, 'Power': np.power, 'Add': np.add, 'Sub': np.subtract,
           'Mul': np.multiply, 'Div': np.divide, 'Delta': lambda x,w: series(x)-series(x).shift(int(w)),
           'Med': lambda x,w: roll(x,w).median()}
    for op in ('Slope', 'Rsquare', 'Resi'):
        env[op] = lambda x, w, op=op: reg(x, w, op)
    env.update({'f_'+k: v for k,v in raw.items()})
    def evaluate(expression):
        expression = re.sub(r'\$([a-zA-Z_][a-zA-Z0-9_]*)', r'f_\1', expression)
        with np.errstate(all='ignore'):
            return np.asarray(series(eval(expression, {'__builtins__': {}}, env)), dtype=float)[200:]
    a, b = evaluate(actual), evaluate(target)
    matches = bool(np.allclose(a, b, rtol=1e-7, atol=1e-9, equal_nan=True))
    return matches and (edge or not include_edge or compare(actual, target, edge=True))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', type=Path)
    options = parser.parse_args()
    key = os.environ.get('RESEARCH_TRANSLATION_KEY') or getpass.getpass('DeepSeek API key (hidden): ').strip()
    if not key:
        raise SystemExit('DeepSeek API key required.')
    limit = asyncio.Semaphore(8)
    async def run(case):
        number, name, text, target = case
        async with limit:
            module = LLMHypothesis(LLMGateway(DeepSeekProvider(key), InMemoryEventBus()))
            expression = None
            try:
                result = await module.execute(HypothesisInput(research_request=text, iteration_id='iteration-1'),
                                              ExecutionContext(run_id=f'eval-{number}', iteration_id='iteration-1', correlation_id='eval'))
                factors = result.factor_specifications
                if len(factors) != 1: return {'id': number, 'name': name, 'result': 'factor_count', 'count': len(factors)}
                expression = factors[0].qlib_expression
                match = await asyncio.to_thread(compare, expression, target)
                return {'id': number, 'name': name, 'result': 'matches_sampled_values' if match else 'mismatch', 'expression': expression}
            except Exception as exc:
                return {'id': number, 'name': name, 'result': 'error', 'error': str(exc)[:300], 'expression': expression}
    results = []
    for task in asyncio.as_completed([run(case) for case in cases(options.cases)]):
        result = await task
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    matches = sum(r['result'] == 'matches_sampled_values' for r in results)
    print('MATCHES', matches, '/ 30', flush=True)
    if matches < 20:
        raise SystemExit(1)


if __name__ == '__main__': asyncio.run(main())
