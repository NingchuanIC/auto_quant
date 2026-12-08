"""Rebuild the eight vector figures from archived evidence and stage design."""
from collections import Counter
from datetime import datetime
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Patch, Rectangle
import numpy as np

from build_evidence import ARCHIVE, METHODS, REPORT, TASKS, read_json
from build_tables import DIAGNOSTICS, SHORT, metrics, rows

FIGURES = REPORT / "figures"
COLORS = ("#CDD2D5", "#A3ADB4", "#597A91", "#253D50")
MARKERS = ("o", "s", "^", "D")
HATCHES = ("", "//", "..", "xx")
INK = "#182A37"
BLUE = "#EDF3F7"
GRAY = "#F3F4F4"

plt.rcParams.update({
    "font.family": "DejaVu Serif", "font.size": 9, "text.color": INK,
    "axes.labelcolor": INK, "axes.edgecolor": "#596973",
    "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True,
    "grid.color": "#CCD2D5", "grid.linewidth": .55, "pdf.fonttype": 42,
    "legend.frameon": False, "savefig.facecolor": "white",
})


def save(fig, name):
    fig.savefig(FIGURES / f"{name}.pdf", bbox_inches="tight", pad_inches=.06,
                metadata={"Creator": "AutoQuant report (Matplotlib)", "CreationDate": None})
    plt.close(fig)


def canvas(height, ymax):
    fig, ax = plt.subplots(figsize=(7.2, height))
    fig.subplots_adjust(left=.025, right=.975, bottom=.04, top=.98)
    ax.set(xlim=(0, 10), ylim=(0, ymax))
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, title, *, agent=False, fill=None):
    fill = fill or (BLUE if agent else "white")
    ax.add_patch(Rectangle((x - w/2, y - h/2), w, h, edgecolor=INK,
                           facecolor=fill, linestyle="--" if agent else "-",
                           linewidth=.85, zorder=2))
    ax.text(x, y, title, ha="center", va="center", fontsize=9.4, zorder=3)


def path(ax, points, dashed=False):
    style = "--" if dashed else "-"
    if len(points) > 2:
        ax.plot(*zip(*points[:-1]), style, color="#455C6C", lw=.9, zorder=1)
    ax.add_patch(FancyArrowPatch(*points[-2:], color="#455C6C", linestyle=style,
                                arrowstyle="-|>", mutation_scale=10, linewidth=.95,
                                shrinkA=0, shrinkB=1, zorder=1))


def architecture():
    fig, ax = canvas(2.85, 4.0)
    ax.add_patch(Rectangle((.1, 2.98), 9.8, .92, facecolor=BLUE, edgecolor="none"))
    ax.add_patch(Rectangle((.1, .15), 9.8, 2.42, facecolor=GRAY, edgecolor="none"))
    ax.text(.31, 3.7, "LANGUAGE-MODEL DECISIONS", fontsize=8.1, weight="bold")
    ax.text(.31, 2.35, "PROGRAM EXECUTION AND STORAGE", fontsize=8.1, weight="bold")
    box(ax, 1.55, 3.3, 2.1, .45, "Brief and scope")
    box(ax, 5.0, 3.3, 2.45, .45, "Research Director", agent=True)
    box(ax, 8.42, 3.3, 2.04, .45, "Research skills")
    box(ax, 1.55, 1.62, 2.25, .66, "Qlib backend\nFit and evaluate")
    box(ax, 5.0, 1.62, 2.45, .66, "Research Runtime\nValidate and dispatch")
    box(ax, 8.42, 1.62, 2.35, .66, "Diagnostic tools\nTargeted checks")
    box(ax, 3.16, .59, 2.6, .58, "SessionStore\nTrace and artifacts")
    box(ax, 6.86, .59, 2.55, .58, "Factor library\nSelected checkpoint")
    for points in (
        [(2.6, 3.3), (3.77, 3.3)], [(7.4, 3.3), (6.23, 3.3)],
        [(4.75, 3.07), (4.75, 1.95)], [(5.25, 1.95), (5.25, 3.07)],
        [(3.77, 1.62), (2.68, 1.62)], [(6.23, 1.62), (7.24, 1.62)],
        [(4.05, 1.29), (4.05, .88)], [(5.95, 1.29), (5.95, .88)],
    ):
        path(ax, points)
    ax.text(4.58, 2.73, "Proposals", ha="right", va="center", fontsize=8.3)
    ax.text(5.42, 2.73, "Recorded evidence", va="center", fontsize=8.3)
    save(fig, "architecture")


def framework():
    fig, ax = canvas(3.78, 5.55)
    box(ax, 1.42, 4.77, 2.22, .61, "Research intent")
    box(ax, 5.00, 4.77, 2.85, .61, "Hypothesis and\nfactor construction", agent=True)
    box(ax, 8.58, 4.77, 2.26, .61, "Controlled\nexperiment")
    box(ax, 8.58, 3.49, 2.26, .61, "Experiment\nevidence")
    box(ax, 5.00, 3.49, 2.85, .61, "Reflection and\nresearch decision", agent=True)
    box(ax, 1.42, 3.49, 2.22, .61, "Selected\ndiagnostic")
    box(ax, 5.00, 2.15, 2.85, .61, "Formal admission\nand library update")
    box(ax, 8.58, 2.15, 2.26, .61, "Prior evidence\nand checkpoints")
    box(ax, 5.00, .57, 4.3, .62, "Frozen best library and research trace", fill=BLUE)
    for points in (
        [(2.53, 4.77), (3.575, 4.77)], [(6.425, 4.77), (7.45, 4.77)],
        [(8.58, 4.465), (8.58, 3.795)], [(7.45, 3.49), (6.425, 3.49)],
        [(4.77, 3.185), (4.77, 2.455)], [(6.425, 2.15), (7.45, 2.15)],
        [(5, 1.845), (5, .88)], [(8.58, 1.845), (8.58, .57), (7.15, .57)],
    ):
        path(ax, points)
    path(ax, [(3.575, 3.59), (2.53, 3.59)], dashed=True)
    path(ax, [(2.53, 3.38), (3.575, 3.38)], dashed=True)
    path(ax, [(3.575, 2.15), (2.95, 2.15), (2.95, 4.23), (4.11, 4.23), (4.11, 4.465)], dashed=True)
    ax.text(.33, 2.72, "Diagnostic chosen\nas needed", ha="left", va="center", fontsize=8.4)
    ax.text(.33, 1.74, "Accept or reject, then\nrevise if time permits", ha="left", va="center", fontsize=8.4)
    ax.text(5.16, 1.37, "Close at budget or feasibility limit", va="center", fontsize=8.4)
    ax.text(.3, 5.36, "Fixed data and protocol scope  /  30-minute research budget", fontsize=9.2)
    save(fig, "workflow")


def performance(x):
    fig, axs = plt.subplots(2, 1, figsize=(7.18, 4.24), sharex=True, sharey=True,
                            layout="constrained")
    positions = np.arange(len(TASKS))
    for ax, window in zip(axs, ("common", "holdout")):
        ax.set_title(window.title(), loc="left", fontsize=10)
        for k, method in enumerate(METHODS):
            values = [100*x[t, window, method]["ARR"] for t in TASKS]
            ax.bar(positions + (k-1.5)*.19, values, width=.18, label=SHORT[method],
                   color=COLORS[k], edgecolor=INK, linewidth=.5, hatch=HATCHES[k])
        ax.axhline(0, color=INK, lw=.7)
        ax.set(ylim=(-7.1, 10.7), yticks=(-5, 0, 5, 10))
        ax.grid(axis="y")
    axs[-1].set(xticks=positions, xticklabels=TASKS)
    fig.supylabel("Annualized excess return after costs (%)", fontsize=10)
    handles, labels = axs[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncols=4)
    save(fig, "returns")


def paired(x):
    fig, axs = plt.subplots(1, 2, figsize=(7.18, 3.16), sharey=True, sharex=True,
                            layout="constrained")
    for ax, window in zip(axs, ("common", "holdout")):
        ax.set_title(window.title(), fontsize=10)
        for k, method in enumerate(METHODS[:3]):
            diffs = [100*(x[t, window, METHODS[-1]]["ARR"]-x[t, window, method]["ARR"]) for t in TASKS]
            ax.scatter(diffs, np.arange(len(TASKS))+(k-1)*.247, marker=MARKERS[k],
                       edgecolors=INK, linewidths=.58, s=24, color=COLORS[k], label=SHORT[method])
        ax.axvline(0, color=INK, lw=.8)
        ax.set(yticks=range(8), yticklabels=TASKS, xlim=(-9.4, 9.4), xticks=(-8, -4, 0, 4, 8))
        ax.grid(axis="x")
    axs[0].invert_yaxis()
    fig.supxlabel("AutoQuant minus comparator ARR (percentage points)", fontsize=9)
    handles, labels = axs[1].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncols=3)
    save(fig, "paired")


def diagnostic_plot():
    values = Counter(r["stage"].removeprefix("stage.") for r in rows("tool_usage")
                     if r["status"] == "completed" and r["method"] == "autoquant")
    pairs = sorted(DIAGNOSTICS.items(), key=lambda v: values[v[0]])
    fig, ax = plt.subplots(figsize=(6.9, 3.05), layout="constrained")
    y = np.arange(len(pairs))
    counts = [values[key] for key, _ in pairs]
    ax.barh(y, counts, color=COLORS[-1], height=.56)
    for i, count in enumerate(counts):
        ax.text(count+.38, i, str(count), va="center", fontsize=9)
    ax.set(yticks=y, yticklabels=[label for _, label in pairs], xlim=(0, 30),
           xlabel="Completed diagnostic executions")
    ax.grid(axis="x")
    ax.tick_params(axis="y", length=0)
    save(fig, "tools")


def process_plots():
    cap = {(r["task_id"], r["method"]): r for r in rows("research_capability")}
    fig, axs = plt.subplots(1, 2, figsize=(7.18, 2.88), sharey=True, layout="constrained")
    y = np.arange(8)
    for ax, (column, title) in zip(axs, (("research_iterations", "Observed rounds"),
                                       ("effective_rounds", "Rounds with a decision"))):
        for k, (method, label, style) in enumerate((("autoquant", "AutoQuant", 3),
                                                    ("rd_agent", "RD-Agent", 2))):
            v = [int(cap[t, method][column]) for t in TASKS]
            ax.scatter(v, y+(k-.5)*.28, marker=MARKERS[style], color=COLORS[style],
                       edgecolors=INK, linewidths=.52, label=label, s=27)
        ax.set(yticks=y, yticklabels=TASKS, xlim=(1.5, 7.5), xticks=range(2, 8), title=title)
        ax.grid(axis="x")
    axs[0].invert_yaxis()
    handles, labels = axs[1].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncols=2)
    save(fig, "iterations")

    history = [r for r in rows("factor_library_history") if r["method"] == "autoquant"]
    size = {(r["task_id"], r["artifact_id"]): len(json.loads(r["treatment_factors"]))
            for r in history if r["artifact_id"] and r["treatment_factors"]}
    fig, axs = plt.subplots(2, 4, figsize=(7.18, 2.94), sharex=True, sharey=True,
                            layout="constrained")
    for ax, task in zip(axs.flat, TASKS):
        progress = [r for r in history if r["task_id"] == task and r["decision"]]
        changes = [(0, 20)]
        for row in progress:
            best = row["best_experiment_id"]
            selected_size = size[task, best] if best else 20
            changes.append((float(row["elapsed_seconds"])/60, selected_size))
        final_size = 20 + int(cap[task, "autoquant"]["final_added_factors"])
        assert changes[-1][1] == final_size
        changes.append((float(cap[task, "autoquant"]["elapsed_seconds"])/60, final_size))
        ax.step(*zip(*changes), where="post", color=COLORS[-1], lw=1.3)
        ax.scatter(*changes[-1], s=16, color=COLORS[-1], zorder=3)
        ax.axvline(30, color="#829099", lw=.6, ls="--")
        ax.set(title=task, xticks=(0, 15, 30), yticks=(20, 21, 22, 23),
               ylim=(19.75, 23.35), xlim=(0, 30.8))
        ax.grid(axis="y")
    fig.supxlabel("Minutes since session-budget start", fontsize=9)
    fig.supylabel("Total incumbent factors", fontsize=9)
    save(fig, "library")


def case_f005():
    history = [r for r in rows("factor_library_history")
               if r["task_id"] == "F005" and r["method"] == "autoquant" and r["decision"]]
    root = ARCHIVE / "archive/autoquant/F005/research/iterations/001"
    records = {i: read_json(root / f"{i:03d}/records.json")["artifact"] for i in range(1, 7)}

    def report(step, method):
        return next(a["content"] for a in records[step] if a["content"].get("method_id") == method)

    marginal = report(2, "marginal_contribution")["comparison"]["rank_ic_delta"]
    comparisons = report(3, "factor_correlation")["comparisons"]
    overlap = max(r["mean_daily_value_rank_correlation"] for r in comparisons)
    low, high = report(5, "statistical_significance")["ci95"]
    names = [
        ("Initial 5/60 volume feature", "Common Rank IC fell.\nTest a 20-session trend residual."),
        ("20-session seed residual", f"Validation rank gain {marginal:+.5f}.\nTest a shorter volume window."),
        ("Three-session volume mean", f"Value-rank overlap {overlap:.3f} with 5-day seed.\nDetrend the raw volume ratio."),
        ("Raw volume-ratio residual", "Common ARR rose as Common IC fell.\nTry a log ratio to compress spikes."),
        ("Log-volume ratio residual", f"Validation rank interval [{low:.5f}, {high:.5f}].\nTest EMA in place of detrending."),
        ("EMA of log-volume ratio", "No diagnostic completed for this version.\nExport the three accepted additions."),
    ]
    fig, ax = canvas(3.76, 7.22)
    ax.text(.06, 6.97, "Candidate", weight="bold")
    ax.text(3.02, 6.97, "Common IC", weight="bold")
    ax.text(4.66, 6.97, "Decision & size", weight="bold")
    ax.text(6.38, 6.97, "Evidence and follow-up", weight="bold")
    ax.hlines(6.76, .06, 9.99, lw=.9, color=INK)
    size = 20
    for i, (row, (name, followup)) in enumerate(zip(history, names), start=1):
        y = 6.78 - i
        evaluation = next(a for a in records[i] if a["id"] == row["evaluation_id"])
        scores = evaluation["content"]["metadata"]["benchmark_metrics"]
        control = scores["control"]["values"]["IC"]
        treatment = scores["experiment"]["values"]["IC"]
        accepted = row["decision"] == "ACCEPTED"
        if accepted:
            size += 1
        if i % 2:
            ax.add_patch(Rectangle((.06, y-.31), 9.93, .85, color=GRAY, zorder=0))
        ax.text(.16, y+.11, f"{i}.  {name}", va="center", fontsize=8.8)
        ax.text(3.04, y+.11, f"{control:.5f} → {treatment:.5f}", va="center", fontsize=8.15)
        ax.text(4.73, y+.11, f"{row['decision'].title()}\n{size} factors", va="center",
                fontsize=8.65, weight="bold" if accepted else "normal")
        ax.text(6.38, y+.11, followup, va="center", fontsize=8.1)
    ax.hlines(.35, .06, 9.99, lw=.9, color=INK)
    save(fig, "case_f005")


def timeline():
    iterations = rows("research_iterations")
    fig, axs = plt.subplots(1, 2, figsize=(7.18, 3.30), sharey=True, layout="constrained")
    for ax, (method, label, style) in zip(axs, (("autoquant", "AutoQuant", 3),
                                                ("rd_agent", "RD-Agent", 2))):
        for y, task in enumerate(TASKS):
            records = [r for r in iterations if r["task_id"] == task and r["method"] == method]
            start = min(datetime.fromisoformat(r["started_at"]) for r in records if r["started_at"])
            for row in records:
                if not row["started_at"] or not row["finished_at"]:
                    continue
                begin = (datetime.fromisoformat(row["started_at"]) - start).total_seconds()/60
                end = (datetime.fromisoformat(row["finished_at"]) - start).total_seconds()/60
                reported = row["status"] in ("PAIRED", "FEEDBACK_CHECKPOINT")
                ax.broken_barh([(begin, end-begin)], (y-.27, .54),
                               facecolors=COLORS[style] if reported else "white", edgecolors=INK,
                               linewidth=.45, hatch=None if reported else "//")
        ax.set(title=label, yticks=range(8), yticklabels=TASKS, xticks=range(0, 31, 5),
               xlim=(-.2, 30.4))
        ax.grid(axis="x")
    axs[0].invert_yaxis()
    fig.legend(handles=[Patch(color=COLORS[-1], label="Decision recorded"),
                        Patch(facecolor="white", edgecolor=INK, hatch="//", label="Other span")],
               ncols=2, loc="outside upper center")
    fig.supxlabel("Minutes since first timestamped round in each run", fontsize=9)
    save(fig, "timeline")


def main():
    FIGURES.mkdir(exist_ok=True)
    architecture()
    framework()
    x = metrics()
    performance(x)
    paired(x)
    diagnostic_plot()
    process_plots()
    case_f005()
    timeline()
    print("Wrote nine vector figures.")


if __name__ == "__main__":
    main()
