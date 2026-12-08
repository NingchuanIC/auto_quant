"""Rebuild the report's vector figures from the archived tables and stage design."""
from collections import Counter
from datetime import datetime
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle
from matplotlib.ticker import MaxNLocator
import numpy as np

from build_evidence import METHODS, REPORT, TASKS
from build_tables import DIAGNOSTICS, SHORT, metrics, rows

FIGURES = REPORT / "figures"
COLORS = ("#B9C0C5", "#71818B", "#345772", "#182E3E")
MARKERS = ("o", "s", "^", "D")
HATCHES = ("", "//", "..", "xx")
INK = "#172937"

plt.rcParams.update({
    "font.family": "DejaVu Serif", "font.size": 9, "text.color": INK,
    "axes.labelcolor": INK, "axes.edgecolor": "#52636E",
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.axisbelow": True, "grid.color": "#CAD0D4", "grid.linewidth": .55,
    "pdf.fonttype": 42, "legend.frameon": False, "savefig.facecolor": "white",
})


def save(fig, name):
    fig.savefig(FIGURES / f"{name}.pdf", bbox_inches="tight", pad_inches=.04,
                metadata={"Creator": "AutoQuant report (Matplotlib)", "CreationDate": None})
    plt.close(fig)


def diagram(name, nodes, edges, footer=None, height=2.5):
    fig, ax = plt.subplots(figsize=(7.2, height))
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.axis("off")
    for x, y, w, h, label, agent in nodes:
        ax.add_patch(Rectangle((x-w/2, y-h/2), w, h, fill=True, linewidth=.8,
                               facecolor="#F5F7F8" if agent else "white", edgecolor=INK,
                               linestyle="--" if agent else "-", zorder=2))
        ax.text(x, y, label, va="center", ha="center", fontsize=9, zorder=3)
    for first, second, *style in edges:
        src, dst = nodes[first], nodes[second]
        mode = style[0] if style else "auto"
        bend = 0
        dx, dy = dst[0]-src[0], dst[1]-src[1]
        if mode == "return":
            start, end = (src[0], src[1]-src[3]/2), (dst[0], dst[1]-dst[3]/2)
            bend = -.09
        elif mode == "reverse":
            start, end = (src[0], src[1]+src[3]/2), (dst[0], dst[1]+dst[3]/2)
            bend = .09
        elif mode == "horizontal" or abs(dx) >= abs(dy) * 1.35:
            s = math.copysign(1, dx)
            start, end = (src[0]+s*src[2]/2, src[1]), (dst[0]-s*dst[2]/2, dst[1])
        else:
            s = math.copysign(1, dy)
            start, end = (src[0], src[1]+s*src[3]/2), (dst[0], dst[1]-s*dst[3]/2)
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=9,
                                    connectionstyle=f"arc3,rad={bend}", color="#435662",
                                    linewidth=.85, shrinkA=3, shrinkB=3, zorder=1))
    if footer:
        ax.text(.5, .02, footer, ha="center", va="bottom", fontsize=8, color="#435662")
    save(fig, name)


def system_diagrams():
    diagram("architecture", [
        (.13,.82,.22,.19,"Research brief\nand frozen scope",False),
        (.38,.82,.21,.19,"Research Director\nand skills",True),
        (.64,.82,.22,.19,"Research Runtime\nand stage registry",False),
        (.87,.82,.19,.19,"SessionStore\nand artifacts",False),
        (.13,.48,.22,.19,"Hypothesis and\nfactor specification",True),
        (.38,.48,.21,.19,"Preparation and\nexpression validation",False),
        (.64,.48,.22,.19,"Qlib fit and\nevaluation",False),
        (.87,.48,.20,.19,"Diagnostics and\nrecorded measures",False),
        (.87,.17,.20,.19,"Reflection and\nStageIteration",True),
        (.64,.17,.22,.19,"Budget, admission,\nand best checkpoint",False),
        (.38,.17,.21,.19,"Frozen library",False),
        (.13,.17,.22,.19,"Independent replay\nCommon and Holdout",False),
    ], [(0,1),(1,2),(2,3),(1,4),(4,5),(5,6),(6,7),(7,8),(6,9),(9,10),(10,11),(8,9)],
    height=2.8)

    diagram("systems", [
        (.13,.77,.22,.19,"AutoQuant\nDirector and skills",True),
        (.37,.77,.20,.19,"Registered stages\nand Qlib workers",False),
        (.62,.77,.22,.19,"IC gate and\nbest checkpoint",False),
        (.13,.37,.22,.19,"Guided native\nhypothesis proposal",True),
        (.37,.37,.20,.19,"CoSTEER and\nFactorRunner",True),
        (.62,.37,.22,.19,"Native Feedback\nand best-result trace",True),
        (.88,.57,.20,.23,"Frozen library\nand common replay\nprotocol",False),
    ], [(0,1),(1,2),(2,6,"horizontal"),(3,4),(4,5),(5,6,"horizontal"),
        (2,0,"reverse"),(5,3,"return")], height=2.35)

    diagram("workflow", [
        (.13,.77,.22,.24,"Hypothesis\nand formula",True),
        (.38,.77,.23,.24,"Freeze and fit\ncontrol / treatment",False),
        (.66,.77,.23,.24,"Evaluate saved\npredictions and trades",False),
        (.88,.44,.20,.24,"Targeted\nquantitative checks",False),
        (.62,.30,.22,.24,"Evidence-based\nreflection",True),
        (.34,.30,.23,.24,"StageIteration\nand factor lineage",False),
        (.11,.30,.19,.24,"Next hypothesis",True),
    ], [(0,1),(1,2),(2,3),(3,4),(4,5),(5,6),(6,0)], height=2.35)

    diagram("budget", [
        (.13,.75,.22,.21,"Start or resume\nfrozen clock",False),
        (.38,.75,.22,.21,"Propose stage\nfrom evidence",True),
        (.64,.75,.23,.21,"Check scope, time,\nand prior execution",False),
        (.88,.75,.20,.21,"Approve work\nthat fits",False),
        (.88,.36,.20,.22,"Score, diagnose,\nor recover",False),
        (.63,.36,.22,.22,"Persist outcome\nand incumbent",False),
        (.37,.36,.22,.22,"Try next stage or\naffordable diagnostic",True),
        (.12,.36,.20,.22,"Close and export\nbest library",False),
    ], [(0,1),(1,2),(2,3),(3,4),(4,5),(5,6),(6,1),(6,7)],
    "Scheduling and admission operate on verified evidence and the remaining wall time.", height=2.45)


def performance(x, window):
    fig, ax = plt.subplots(figsize=(7.12, 2.55), layout="constrained")
    positions = np.arange(len(TASKS))
    for k, method in enumerate(METHODS):
        values = [100*x[t, window, method]["ARR"] for t in TASKS]
        ax.bar(positions + (k-1.5)*.19, values, width=.18, label=SHORT[method],
               color=COLORS[k], edgecolor="#253843", linewidth=.5, hatch=HATCHES[k])
    ax.axhline(0,color=INK,lw=.7)
    ax.set(xticks=positions, xticklabels=TASKS, ylabel="Excess ARR after costs (%)", ylim=(-7.2,10.8))
    ax.grid(axis="y")
    ax.legend(loc="lower center", bbox_to_anchor=(.5,1.00), ncols=4)
    save(fig, window)


def paired(x):
    fig, axs = plt.subplots(1, 2, figsize=(7.1, 2.9), sharey=True, sharex=True, layout="constrained")
    for ax, window in zip(axs, ("common", "holdout")):
        ax.set_title(window.title(), fontsize=10)
        for k, method in enumerate(METHODS[:3]):
            data = [100*(x[t,window,METHODS[-1]]["ARR"]-x[t,window,method]["ARR"]) for t in TASKS]
            ax.scatter(data, np.arange(8)+(k-1)*.20, marker=MARKERS[k], edgecolors=INK,
                       linewidths=.55, s=24, color=COLORS[k], label=SHORT[method])
        ax.axvline(0, color=INK, lw=.8)
        ax.set(yticks=range(8), yticklabels=TASKS, xlim=(-9.4, 9.4), xticks=(-8,-4,0,4,8))
        ax.grid(axis="x")
    axs[0].invert_yaxis()
    fig.supxlabel("AutoQuant minus comparator ARR (percentage points)", fontsize=9)
    handles, labels = axs[1].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncols=3, fontsize=8)
    save(fig, "paired")


def diagnostic_plot():
    values = Counter(r["stage"].removeprefix("stage.") for r in rows("tool_usage")
                     if r["status"] == "completed" and r["method"] == "autoquant")
    pairs = sorted(DIAGNOSTICS.items(), key=lambda v: values[v[0]])
    fig, ax = plt.subplots(figsize=(7.15,2.78), layout="constrained")
    y = np.arange(len(pairs))
    counts = [values[key] for key,_ in pairs]
    ax.barh(y, counts, color=COLORS[2], height=.6)
    for i, count in enumerate(counts):
        ax.text(count+.38, i, str(count), va="center", fontsize=8)
    ax.set(yticks=y, yticklabels=[label for _,label in pairs], xlim=(0,30),
           xlabel="Completed registered diagnostic executions")
    ax.grid(axis="x")
    ax.tick_params(axis="y", length=0)
    save(fig, "tools")


def process_plots():
    cap = {(r["task_id"],r["method"]):r for r in rows("research_capability")}
    fig, axs = plt.subplots(1, 2, figsize=(7.1,2.36), sharey=True, layout="constrained")
    y = np.arange(8)
    for ax, (column,title) in zip(axs, (("research_iterations","Observed rounds"), ("effective_rounds","Effective rounds"))):
        for k, (method,label) in enumerate((("autoquant","AutoQuant"),("rd_agent","RD-Agent"))):
            v = [int(cap[t,method][column]) for t in TASKS]
            ax.scatter(v,y+(k-.5)*.23,marker=MARKERS[k+2],color=COLORS[k+2],label=label,s=28)
        ax.set(yticks=y,yticklabels=TASKS, xlim=(1.5,7.5), xticks=range(2,8), title=title)
        ax.grid(axis="x")
    axs[0].invert_yaxis()
    axs[1].legend(loc="upper left",fontsize=8)
    save(fig, "iterations")

    history = rows("factor_library_history")
    fig, axs = plt.subplots(2,4,figsize=(7.1,2.75),sharex=True,sharey=True,layout="constrained")
    for ax,t in zip(axs.flat,TASKS):
        r = [q for q in history if q["task_id"] == t and q["method"] == "autoquant" and q["decision"]]
        checkpoints = {}
        changes = [(0,20)]
        for row in r:
            if row["decision"] == "ACCEPTED":
                checkpoints[row["experiment_id"]] = changes[-1][1] + 1
            best = row["best_experiment_id"]
            # The baseline comes from the StageExperiment snapshot for this checkpoint.
            snap = next((s for s in history if s["task_id"]==t and s["method"]=="autoquant"
                         and s["artifact_id"] == best and s["treatment_factors"]), None)
            if snap:
                checkpoints[best] = len(__import__("json").loads(snap["treatment_factors"]))
            changes.append((float(row["elapsed_seconds"])/60, checkpoints.get(best,20)))
        changes.append((float(cap[t,"autoquant"]["elapsed_seconds"])/60,20+int(cap[t,"autoquant"]["final_added_factors"])))
        ax.step(*zip(*changes),where="post",color=COLORS[-1],lw=1.35)
        ax.scatter(*changes[-1],s=14,color=COLORS[-1],zorder=3)
        ax.set(title=t,xticks=(0,15,30),yticks=(20,21,22,23),ylim=(19.8,23.3),xlim=(0,30.3))
        ax.grid(axis="y")
    fig.supxlabel("Elapsed wall time (min)",fontsize=9)
    fig.supylabel("Incumbent factors",fontsize=9)
    save(fig,"library")

    r = [q for q in history if q["task_id"]=="F005" and q["method"]=="autoquant" and q["decision"]]
    fig, ax = plt.subplots(figsize=(7.1,2.23),layout="constrained")
    ax.step([int(q["round"]) for q in r], [float(q["best_score"]) for q in r],
            where="post", color=COLORS[-1], label="Incumbent Common IC")
    for state, marker, color in (("ACCEPTED","D",COLORS[-1]),("REJECTED","o",COLORS[1])):
        selected = [q for q in r if q["decision"]==state]
        ax.scatter([int(q["round"]) for q in selected], [float(q["score"]) for q in selected],
                   marker=marker,color=color,edgecolor=INK,lw=.55,label=f"{state.title()} treatment",zorder=3)
    ax.set(xlabel="F005 research round", ylabel="Common IC", xticks=range(1,7))
    ax.grid(axis="y")
    ax.legend(loc="lower left",fontsize=8)
    save(fig,"case_f005")


def timeline():
    iterations = rows("research_iterations")
    def stamp(s):
        try:
            return datetime.fromisoformat(s).timestamp()
        except (TypeError, ValueError):
            return None

    fig, axs = plt.subplots(1,2,figsize=(7.1,3.1),sharey=True,layout="constrained")
    for ax, (method, label) in zip(axs,(("autoquant","AutoQuant"),("rd_agent","RD-Agent"))):
        for y,t in enumerate(TASKS):
            task_rows = [r for r in iterations if r["task_id"]==t and r["method"]==method]
            start = min(stamp(r["started_at"]) for r in task_rows if stamp(r["started_at"]) is not None)
            for r in task_rows:
                first, last = stamp(r["started_at"]), stamp(r["finished_at"])
                if first is None or last is None:
                    continue
                begin, duration = (first-start)/60, (last-first)/60
                reported = r["status"] in ("PAIRED", "FEEDBACK_CHECKPOINT")
                ax.broken_barh([(begin,max(duration,.06))], (y-.27,.54),
                               facecolors=COLORS[2] if reported else "#E7EAEC", edgecolors=INK,
                               linewidth=.45, hatch=None if reported else "//")
        ax.set(title=label,yticks=range(8),yticklabels=TASKS,xticks=range(0,31,5),xlim=(-.2,30.4))
        ax.grid(axis="x")
    axs[0].invert_yaxis()
    fig.supxlabel("Minutes since first timestamped round in each run",fontsize=9)
    save(fig,"timeline")


def main():
    FIGURES.mkdir(exist_ok=True)
    system_diagrams()
    x = metrics()
    performance(x,"common")
    performance(x,"holdout")
    paired(x)
    diagnostic_plot()
    process_plots()
    timeline()
    print(f"Wrote {len(list(FIGURES.glob('*.pdf')))} vector figures.")


if __name__ == "__main__":
    main()
