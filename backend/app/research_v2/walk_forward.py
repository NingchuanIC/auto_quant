"""Three expanding training windows over one approved development calendar."""
from pydantic import BaseModel, ConfigDict, Field

from .basic_check import summarize


class RollingRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid', allow_inf_nan=False)
    min_train_gain: float = .02
    max_validation_gain: float = .005
    min_valid_days: int = Field(default=20, ge=1)
    min_shared_instruments: int = Field(default=5, ge=2)


def windows(calendar, settings):
    """Split the approved validation sessions into thirds, allocating remainder in order."""
    days = [str(day) for day in calendar if str(settings.train_start) <= str(day) <= str(settings.valid_end)]
    if days != sorted(set(days)):
        raise ValueError('交易日历含重复或乱序日期')
    train = [d for d in days if d <= str(settings.train_end)]
    valid = [d for d in days if d >= str(settings.valid_start)]
    if len(days) != len(train) + len(valid):
        return [], '训练期与验证期之间含未获批交易日，无法连续扩展训练窗口。'
    purge = getattr(settings, 'label_horizon_days', 1) + 1
    if len(train) <= purge or len(valid) < 3 * (purge + 1):
        return [], (f'训练期有 {len(train)} 个交易日，评分期共 {len(valid)} 个交易日，'
                    f'每窗需保留 {purge} 个交易日以覆盖收益标签。')
    folds = []
    size, extra = divmod(len(valid), 3)
    for i in range(3):
        n = size + int(i < extra)
        scoring, valid = valid[:n], valid[n:]
        folds.append(dict(number=i + 1, train_start=train[0], train_end=train[-1],
                          score_start=scoring[0], score_end=scoring[-1],
                          train_label_end=train[-purge-1], score_label_end=scoring[-purge-1],
                          train_capacity=len(train)-purge, score_capacity=n-purge))
        train += scoring
    return folds, ''


def score(fold, rows, rule):
    train, valid = [summarize(rows, split, rule) for split in ('train', 'validation')]
    for period in (train, valid):
        if period['valid_days']:
            period['mean_gain'] = period['mean_rank_ic_b'] - period['mean_rank_ic_a']
    enough = min(train['valid_days'], valid['valid_days']) >= rule.min_valid_days
    hit = train['mean_gain'] >= rule.min_train_gain and valid['mean_gain'] <= rule.max_validation_gain if enough else None
    return dict(**fold, train=train, validation=valid, hit=hit)


def decision(folds, rule, missing=''):
    eligible = [w for w in folds if w.get('hit') is not None]
    hits = [w for w in eligible if w['hit']]
    if len(eligible) != 3 or len(folds) != 3:
        status = 'insufficient'
        details = [(f"第 {w['number']} 窗口训练/评分有效日 {w['train']['valid_days']}/{w['validation']['valid_days']}，"
                    f"每期至少 {rule.min_valid_days} 日。{w.get('gap', '')}") for w in folds if w.get('hit') is None]
        reason = missing or '；'.join(details) or f'仅有 {len(eligible)} 个有效窗口，需要 3 个。'
    else:
        status = 'stopped' if len(hits) >= 2 else 'passed'
        reason = f'3 个有效窗口中有 {len(hits)} 个命中停止规则'
        if hits:
            reason += '，' + '，'.join(f"第 {w['number']} 窗口的增益从训练期 {w['train']['mean_gain']:+.3f} 到评分期 {w['validation']['mean_gain']:+.3f}" for w in hits)
        reason += '。'
    return dict(status=status, reason=reason, windows=folds, valid_windows=len(eligible),
                hits=len(hits), thresholds={**rule.model_dump(), 'required_windows': 3, 'required_hits': 2})
