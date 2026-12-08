"""Generate the report's tabular evidence from frozen experiment receipts."""
from collections import Counter
import csv
import json
from statistics import mean, median
import math

import numpy as np

from build_evidence import ARCHIVE, METHODS, METRICS, REPORT, TASKS, WINDOWS, csv_rows, read_json

TABLES = REPORT / "tables"
AQ, RD = METHODS[3], METHODS[2]
SHORT = dict(zip(METHODS, ("Alpha20", "Original Seed", "RD-Agent", "AutoQuant")))
DIAGNOSTICS = {
    "marginal_contribution": "Marginal contribution",
    "statistical_significance": "Statistical significance",
    "factor_correlation": "Factor correlation",
    "orthogonalization": "Orthogonalization",
    "risk_exposure": "Risk exposure",
    "robustness": "Robustness",
    "ablation": "Ablation",
    "neutralization": "Neutralization",
    "parameter_sensitivity": "Parameter sensitivity",
    "walk_forward": "Walk-forward",
}
SCOPES = {"all_8": TASKS, "price_and_momentum": TASKS[:4], "volume_and_liquidity": TASKS[4:]}
COMPARISONS = (
    ("AutoQuant − Alpha20", AQ, METHODS[0]),
    ("AutoQuant − Original Seed", AQ, METHODS[1]),
    ("AutoQuant − RD-Agent", AQ, RD),
    ("RD-Agent − Alpha20", RD, METHODS[0]),
    ("RD-Agent − Original Seed", RD, METHODS[1]),
)
ESCAPES = dict(zip(r"\{}&%$#_^~", (
    r"\textbackslash{}", r"\{", r"\}", r"\&", r"\%", r"\$", r"\#", r"\_", r"\^{}", r"\textasciitilde{}"
)))


def tex(value):
    return "".join(ESCAPES.get(c, c) for c in str(value))


def output(name, content):
    (TABLES / f"{name}.tex").write_text(content + "\n", encoding="utf-8")


def rows(name):
    return csv_rows(ARCHIVE / "tables" / f"{name}.csv")


def metrics():
    result = {}
    for window in WINDOWS:
        for row in rows(f"{window}_results"):
            key = row["task_id"], window, row["method"]
            receipt = read_json(ARCHIVE / row["source"])
            assert key not in result and receipt["status"] == "COMPLETED"
            metrics = receipt["metrics"]
            assert metrics["annualization_factor"] == 238 and metrics["risk_analysis_mode"] == "sum"
            values = metrics["values"]
            assert all(math.isclose(values[m], float(row[m]), rel_tol=0, abs_tol=2e-15) for m in METRICS)
            assert math.isclose(values["CR"], values["ARR"] / abs(values["MDD"]), rel_tol=0, abs_tol=2e-15)
            result[key] = values
    assert len(result) == 64
    return result


def value(x, metric="IC", decimals=None):
    if x in (None, "", "NOT_RECORDED"):
        return r"\NR"
    x = float(x)
    if metric in ("ARR", "MDD"):
        x *= 100
    digits = decimals if decimals is not None else 2 if metric in ("ARR", "MDD") else 4
    return f"{x:.{digits}f}"


def tab(header, body, spec, small=False):
    columns = spec.removeprefix('@{}').removesuffix('@{}')
    spec = '@{}' + ' '.join({'d': 'S[table-format=-2.4]', 'p': 'S[table-format=-2.2]',
                              'q': 'S[table-format=+2.3]', 'f': 'S[table-format=1.5]'}.get(c, c)
                            for c in columns) + '@{}'
    numeric = 'dpqf'
    header = [r"\multicolumn{1}{c}{" + label + "}" if col in numeric else label
              for label, col in zip(header, columns)]
    lines = [r"\begin{tabular}{" + spec + "}", r"\toprule", " & ".join(header) + r" \\",
             r"\midrule"]
    for row in body:
        if row and len(row) == len(columns):
            row = ["{" + item + "}" if col in numeric and item == r"\NR" else item
                   for item, col in zip(row, columns)]
        lines.append(r"\addlinespace[2pt]" if row is None else " & ".join(map(str, row)) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return (r"\small" + "\n" if small else "") + "\n".join(lines)


def bootstrap(deltas):
    x = np.asarray(deltas)
    sample = np.random.default_rng(42).choice(x, size=(10000, len(x)), replace=True).mean(axis=1)
    return np.quantile(sample, [0.025, 0.975])


def aggregate(x):
    by_scope = {}
    archived = {(d["kind"], d["scope"], d["window"], d["method"], d["metric"]): d
                for d in rows("overall_results") + rows("category_comparison")}
    published_pairs = {(d["task_id"], d["window"], d["comparison"]): d for d in rows("paired_comparison")}
    bootstrap_draws_verified = 0
    for scope, tasks in SCOPES.items():
        for w in WINDOWS:
            for arm in METHODS:
                for metric in METRICS:
                    v = [x[t, w, arm][metric] for t in tasks]
                    ref = archived["level", scope, w, arm, metric]
                    assert int(ref["n"]) == len(v)
                    assert math.isclose(mean(v), float(ref["mean"]), abs_tol=2e-14)
                    assert math.isclose(median(v), float(ref["median"]), abs_tol=2e-14)
            for name, left, right in COMPARISONS:
                for metric in METRICS:
                    diffs = [x[t, w, left][metric] - x[t, w, right][metric] for t in tasks]
                    assert all(math.isclose(d, float(published_pairs[t, w, name][metric]), abs_tol=2e-14)
                               for t, d in zip(tasks, diffs))
                    ref = archived["paired_difference", scope, w, name, metric]
                    wins, losses = sum(d > 1e-12 for d in diffs), sum(d < -1e-12 for d in diffs)
                    ties = len(diffs) - wins - losses
                    lo, hi = bootstrap(diffs)
                    assert math.isclose(mean(diffs), float(ref["mean"]), abs_tol=2e-14)
                    assert math.isclose(median(diffs), float(ref["median"]), abs_tol=2e-14)
                    assert (wins, losses, ties) == tuple(int(ref[k]) for k in ("wins", "losses", "ties"))
                    assert math.isclose(lo, float(ref["bootstrap_95_ci_low"]), abs_tol=2e-14), (ref, lo)
                    assert math.isclose(hi, float(ref["bootstrap_95_ci_high"]), abs_tol=2e-14), (ref, hi)
                    bootstrap_draws_verified += 1
                    if metric == "ARR":
                        by_scope[scope, w, name] = (mean(diffs), median(diffs), wins, losses, ties, lo, hi)
    print(f"Recomputed {bootstrap_draws_verified} paired bootstrap intervals, with matching counts and means.")
    return by_scope


def performance(x, pairs):
    hdr = ["Window / method", "IC", "ICIR", "Rank IC", "Rank ICIR", "ARR", "IR", "MDD", "CR"]
    body = []
    for window in WINDOWS:
        if body:
            body.append(None)
        body.append([r"\multicolumn{9}{l}{\textit{" + window.title() + "}}"])
        for method in METHODS:
            body.append([SHORT[method], *[value(mean(x[t, window, method][m] for t in TASKS), m)
                                          for m in METRICS]])
    output("overall", tab(hdr, body, "@{}lddddpdpd@{}", True))

    body = []
    for w in WINDOWS:
        if body:
            body.append(None)
        for name, left, right in COMPARISONS:
            avg, med, win, loss, tie, low, high = pairs["all_8", w, name]
            label = " -- ".join((SHORT[left], SHORT[right]))
            body.append([w.title(), label, f"{100*avg:+.3f}", f"{100*med:+.3f}", f"{win}/{loss}/{tie}",
                         f"{win/len(TASKS):.1%}".replace("%", r"\%"), f"$[{100*low:.3f}, {100*high:.3f}]$"])
    output("pairs", tab(["Window", "Comparison", "Mean", "Median", "W/L/T", "Win rate", "95\\% interval"],
                        body, "@{}llqqrrr@{}", True))

    group_names = ["Price/momentum", "Volume/liquidity"]
    body = []
    for w in WINDOWS:
        for group, (scope, tasks) in zip(group_names, list(SCOPES.items())[1:]):
            result = [mean(x[t, w, method]["ARR"] for t in tasks) * 100 for method in METHODS]
            delta = pairs[scope, w, "AutoQuant − RD-Agent"]
            a, _, wins, losing, ties, low, high = delta
            body.append([w.title(), group, *[f"{x:.2f}" for x in result], f"{a*100:+.2f}",
                         f"{wins}/{losing}/{ties}", f"$[{low*100:.2f}, {high*100:.2f}]$"])
    output("categories", tab(["Window", "Category", "A20", "Seed", "RD", "AQ", "AQ--RD", "W/L/T", "95\\% interval"],
                             body, "@{}llppppprr@{}", True))

    for w in WINDOWS:
        body = []
        for task in TASKS:
            if body:
                body.append(None)
            for i, arm in enumerate(METHODS):
                body.append([task if i == 0 else "", SHORT[arm], *[value(x[task, w, arm][m], m) for m in METRICS]])
        output(w, tab(["Task", "Method", *hdr[1:]], body, "@{}llddddpdpd@{}", True))


def classify_rd_receipts(receipts):
    baseline = []
    treatment = []
    for row in receipts:
        if row['method'] != RD_KEY:
            continue
        source = ARCHIVE / row['source']
        saved = json.loads(row['metrics'])
        with source.open(encoding='utf-8-sig', newline='') as stream:
            raw = {key: float(val) for key, val in list(csv.reader(stream))[1:]}
        assert raw == saved, source
        variants = sorted(source.parent.glob('benchmark-conf*.yaml'))
        names = {path.name for path in variants}
        if names == {'benchmark-conf_baseline.yaml'}:
            assert row['round'] == 'NOT_RECORDED'
            baseline.append({**row, 'classification': 'native_baseline',
                             'workflow_source': variants[0].relative_to(ARCHIVE).as_posix()})
        else:
            assert names == {'benchmark-conf_combined_factors.yaml'} and row['round'].isdigit(), source
            treatment.append(row)
    assert len(baseline) == 16 and len(treatment) == 37
    assert len({(ARCHIVE / row['source']).read_bytes() for row in baseline}) == 1
    return baseline, treatment


RD_KEY = 'rd_agent'


def process():
    usage = rows("tool_usage")
    counts = Counter((r["task_id"], r["stage"].removeprefix("stage."), r["status"]) for r in usage
                     if r["method"] == "autoquant" and r["stage"].removeprefix("stage.") in DIAGNOSTICS)
    body = [[label, *[counts[t, stage, "completed"] for t in TASKS],
             sum(counts[t, stage, "completed"] for t in TASKS),
             sum(counts[t, stage, "canceled"] + counts[t, stage, "failed"] for t in TASKS)]
            for stage, label in DIAGNOSTICS.items()]
    assert sum(r[-2] for r in body) == 70
    output("tool_by_task", tab(["Diagnostic", *TASKS, "Done", "Other"], body, "@{}lrrrrrrrrrr@{}", True))

    capability = {(r["task_id"], r["method"]): r for r in rows("research_capability")}
    table_cols = ["research_iterations", "effective_rounds", "candidate_factors",
                  "model_fit_or_qrun_attempts", "successful_train_experiments", "rd_workflow_metric_receipts",
                  "paired_evaluations", "accepted", "rejected", "final_added_factors"]
    body = []
    for task in TASKS:
        for method, label in (("autoquant", "AQ"), ("rd_agent", "RD")):
            r = capability[task, method]
            body.append([task if label == "AQ" else "", label,
                         *[r[c] if r[c] != "NOT_RECORDED" else r"\NR" for c in table_cols]])
    output("process", tab(["Task", "Agent", "Obs.", "Eff.", "Cand.", "Starts", "Train", "Work.", "Pair",
                           "Acc.", "Rej.", "+Lib."], body, "@{}llrrrrrrrrrr@{}", True))

    iterations = rows("research_iterations")
    scores = rows("factor_library_history")
    receipts = rows("experiment_metrics")
    inputs = rows("candidate_factors")
    baseline, rd_treatments = classify_rd_receipts(receipts)
    with (REPORT / 'supplementary/data/rd_native_baseline_workspaces.csv').open(
            'w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(baseline[0]))
        writer.writeheader()
        writer.writerows(baseline)
    b = json.loads(baseline[0]['metrics'])
    baseline_counts = Counter(row['task_id'] for row in baseline)
    output('rd_baselines', tab(['IC', 'Rank IC', 'ARR', *TASKS, 'Total'],
        [[value(b['IC']), value(b['Rank IC']), value(b['1day.excess_return_with_cost.annualized_return'], 'ARR'),
          *[baseline_counts[t] for t in TASKS], sum(baseline_counts.values())]], '@{}ddprrrrrrrrr@{}', True))
    for t in TASKS:
        aq_rounds = [r for r in iterations if r["task_id"] == t and r["method"] == "autoquant"]
        rd_rounds = [r for r in iterations if r["task_id"] == t and r["method"] == "rd_agent"]
        aq_scores = [r for r in scores if r["task_id"] == t and r["method"] == "autoquant" and r["decision"]]
        candidates = [r for r in inputs if r["task_id"] == t and r["method"] == "autoquant"]
        rd_result = [r for r in rd_treatments if r["task_id"] == t]
        root = ARCHIVE / "archive/autoquant" / t / "research/iterations"
        evaluation = {}
        for path in sorted(root.rglob("records.json")):
            for artifact in read_json(path).get("artifact", []):
                if artifact["type"] == "StageEvaluation":
                    evaluation[artifact["id"]] = artifact["content"]["metadata"].get("benchmark_metrics", {})
        body = []
        for r in aq_rounds:
            seq = r["round"]
            hits = [s for s in aq_scores if s["round"] == seq]
            diag = sum(1 for q in usage if q["task_id"] == t and q["round"] == seq and q["status"] == "completed"
                       and q["stage"].removeprefix("stage.") in DIAGNOSTICS)
            h = [r["generated_candidates"], r["completed_train_experiments"], r["completed_evaluations"],
                 diag, r["reflection"]]
            for i, score in enumerate(hits or [{}]):
                entry = [seq, *h] if i == 0 else [""] * 6
                control = None
                if score:
                    pair = evaluation[score["evaluation_id"]]
                    control = pair["control"]["values"]["IC"]
                    treatment = pair["experiment"]["values"]["IC"]
                    assert math.isclose(treatment, float(score["current_ic"]), abs_tol=2e-14)
                    assert (treatment >= 0 and treatment > control) == (score["decision"] == "ACCEPTED")
                body.append([*entry, value(control, decimals=5), value(score.get("current_ic"), decimals=5),
                             value(score.get("current_rank_ic")),
                             value(score.get("current_arr"), "ARR"), score.get("decision", "Unscored").title()])
        output(f"{t}_aq", tab(["Round", "Cand.", "Train", "Eval.", "Diag.", "Refl.", "A IC", "B IC",
                               "B Rank IC", "B ARR", "Decision"], body, "@{}rrrrrrffdpl@{}", True))

        body = []
        for round_ in rd_rounds:
            seq = round_["round"]
            decision = {"[true]": "Replace", "[false]": "Retain", "[]": r"\NR"}.get(
                round_["native_feedback_decision"], tex(round_["native_feedback_decision"]))
            entries = [r for r in rd_result if r["round"] == seq]
            if not entries:
                body.append([seq, round_["generated_candidates"] or r"\NR", r"\NR", r"\NR", r"\NR", decision])
            for i, r in enumerate(entries):
                m = json.loads(r["metrics"])
                body.append([seq if i == 0 else "", (round_["generated_candidates"] or r"\NR") if i == 0 else "",
                             value(m.get("IC")), value(m.get("Rank IC")),
                             value(m.get("1day.excess_return_with_cost.annualized_return"), "ARR"),
                             decision if i == 0 else ""])
        output(f"{t}_rd", tab(["Loop", "Cand.", "IC", "Rank IC", "ARR", "Feedback"],
                               body, "@{}rrddpl@{}", True))
        assert len(candidates) == int(capability[t, "autoquant"]["candidate_factors"])


def main():
    TABLES.mkdir(exist_ok=True)
    data = metrics()
    performance(data, aggregate(data))
    process()


if __name__ == "__main__":
    main()
