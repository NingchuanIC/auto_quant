"""Score seed fidelity and final investment value independently."""

from statistics import mean

METRICS = ('IC', 'ICIR', 'Rank IC', 'Rank ICIR', 'ARR', 'IR', 'MDD', 'CR')


def deltas(treatment, control):
    if treatment is None or control is None:
        return {}
    return {key: treatment[key] - control[key] for key in METRICS
            if treatment.get(key) is not None and control.get(key) is not None}


def score(control, seed, final, *, status, selected_count, seed_accuracy=None):
    final_delta = deltas(final, control)
    return {
        'execution_status': status,
        'execution_success': status in ('COMPLETED', 'BUDGET_EXHAUSTED') and final is not None,
        'seed_accuracy': seed_accuracy,
        'alpha20': control,
        'seed': seed,
        'final': final,
        'seed_minus_alpha20': deltas(seed, control),
        'final_minus_alpha20': final_delta,
        'final_minus_seed': deltas(final, seed),
        'effective_discovery': bool(selected_count and final_delta['ARR'] > 0) if 'ARR' in final_delta else None,
    }


def paired_arr(results, left, right):
    """Pair by eligible task and integer random seed, counting all scheduled pairs."""
    pairs = {}
    for row in results:
        if (row['method'] in (left, right)
                and row['category'] not in ('invalid', 'redundancy_and_negative_controls')):
            key = (row['task_id'], row['random_seed'])
            methods = pairs.setdefault(key, {})
            if row['method'] in methods:
                raise ValueError(f'Duplicate method in paired result: {key}')
            methods[row['method']] = row
    differences = []
    for key, methods in sorted(pairs.items()):
        a, b = (methods.get(method, {}).get('holdout', {}).get('final_minus_alpha20', {}).get('ARR')
                for method in (left, right))
        if a is not None and b is not None:
            differences.append({'task_id': key[0], 'random_seed': key[1], 'delta_arr_difference': a - b})
    return {'scheduled_pairs': len(pairs), 'observed_pairs': len(differences),
            'mean_paired_delta_arr': mean(row['delta_arr_difference'] for row in differences) if differences else None,
            'pairs': differences}
