"""User-visible and reflection evidence projected from one approved evaluation and diagnosis."""


def risk_evidence(evaluation_id, check, diagnosis, rolling=None):
    if rolling:
        return dict(status=rolling['status'], evaluation_id=evaluation_id, diagnosis_id=None,
                    walk_forward=rolling, conclusion=rolling['reason'], periods={}, interval=None,
                    triggers=[], gaps=[], findings=[], interpretation=None, next_step=None)
    check = check or {}
    diagnosis = diagnosis or {}
    source = check or diagnosis
    gaps = check.get('evidence_gaps', [])
    missing_daily = not source or any(gap['code'] == 'missing_daily_rank_ic' for gap in gaps)
    if missing_daily:
        status = 'unrecorded'
    elif diagnosis:
        status = 'diagnosed' if diagnosis['evidence_sufficient_for_interval'] else 'insufficient'
    else:
        status = 'routine' if check.get('status') == 'routine' else 'insufficient'
    interval = diagnosis.get('interval')
    triggers = source.get('triggers', [])
    conclusion = ''
    if diagnosis.get('reading') == 'includes_zero':
        gain = source['periods']['train']['mean_gain']
        threshold = source['thresholds']['positive_train_gain']
        conclusion = ('训练期改善明显，' if gain is not None and gain >= threshold else '') + '验证期尚未确认有正向增益。'
    return {
        'status': status, 'evaluation_id': evaluation_id, 'diagnosis_id': diagnosis.get('artifact_id'),
        'periods': source.get('periods', {}), 'interval': interval,
        'thresholds': source.get('thresholds'), 'absolute_gain_change': source.get('absolute_gain_change'),
        'triggers': [item['message'] for item in triggers], 'gaps': [item['message'] for item in gaps],
        'conclusion': conclusion, 'findings': diagnosis.get('findings', []),
        'interpretation': diagnosis.get('risk_interpretation'), 'next_step': diagnosis.get('next_step'),
    }
