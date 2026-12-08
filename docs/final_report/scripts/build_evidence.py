"""Build the portable evidence index and preserve the archived result receipts."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import zipfile

REPORT = Path(__file__).resolve().parents[1]
ARCHIVE = Path(os.environ.get("AUTOQUANT_EVIDENCE_ROOT", REPORT.parent / "final_experiment")).resolve()
SUPP = REPORT / "supplementary"
DATA = SUPP / "data"
TASKS = tuple(f"F{i:03}" for i in range(1, 9))
WINDOWS = ("common", "holdout")
METHODS = ("Alpha20", "Alpha20 + Original Seed", "RD-Agent Guided", "AutoQuant Budget-Driven")
METRICS = ("IC", "ICIR", "Rank IC", "Rank ICIR", "ARR", "IR", "MDD", "CR")

csv.field_size_limit(32 * 1024 * 1024)


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def copy_file(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    for name in ("common_results.csv", "holdout_results.csv", "overall_results.csv",
                 "category_comparison.csv", "paired_comparison.csv", "research_capability.csv",
                 "research_iterations.csv", "statistical_summary.json"):
        copy_file(ARCHIVE / "tables" / name, DATA / name)

    manifest = read_json(ARCHIVE / "ARCHIVE_MANIFEST.json")
    index = {row["archive_path"]: row for row in manifest["files"] + manifest["derived_files"]}
    verified = 0
    for block in (manifest["files"], manifest["derived_files"]):
        for row in block:
            path = ARCHIVE / row["archive_path"]
            assert path.stat().st_size == row["size_bytes"], path
            assert digest(path) == row["sha256"], path
            verified += 1

    unique = {}
    for window in WINDOWS:
        for row in csv_rows(DATA / f"{window}_results.csv"):
            key = row["task_id"], window, row["method"]
            assert key not in unique
            source = row["source"]
            original = ARCHIVE / source
            receipt = read_json(original)
            assert receipt["status"] == "COMPLETED"
            values = receipt["metrics"]["values"]
            assert receipt["metrics"]["annualization_factor"] == 238
            assert all(abs(float(row[k]) - values[k]) < 2e-15 for k in METRICS), (key, original)
            assert abs(values["CR"] - values["ARR"] / abs(values["MDD"])) < 2e-15
            unique[key] = original
            copy_file(original, SUPP / "receipts" / source)
    assert len(unique) == 64

    # Normalized traces and analytical evidence travel together. The source
    # manifest maps omitted binary material to the original repository paths.
    selections = {"ARCHIVE_MANIFEST.json", "README.md", "FINAL_EXPERIMENT_REPORT.md"}
    for prefix in ("tasks/", "tables/", "archive/configuration/"):
        selections.update(name for name in index if name.startswith(prefix))
    for task in TASKS:
        for method in ("autoquant", "rd_agent"):
            base = f"archive/evaluation/{method}/{task}/"
            # Recorder code diffs can include task definitions from the full registry.
            selections.update(name for name in index if name.startswith(base)
                              and not name.endswith((".pkl", ".h5", ".parquet", ".bin", "/code_diff.txt")))
        home = f"archive/autoquant/{task}/research/"
        selections.update(name for name in index if name.startswith(home)
                          and ("/iterations/" in name or name.removeprefix(home) in {
                              "summary.json", "progress.csv", "factor_lineage.json", "experiment_batches.json",
                              "best_factor_library.json", "accepted_factors.json", "rejected_factors.json",
                              "config.yaml", "manifest.json", "report.md"}))
    selections.update(name for name in index if name.startswith("archive/baselines/")
                      and name.endswith(("/result.json", "/workflow.effective.yaml", "/label.json")))
    selections.update(name for name in index if name.startswith("archive/rd_agent/")
                      and name.endswith((".py", ".md")))
    volumes = {
        "research_evidence.zip": selections,
        "traces_F001_F004.zip": {name for name in index if name.startswith("traces/")
                                and Path(name).stem in TASKS[:4]},
        "traces_F005_F008.zip": {name for name in index if name.startswith("traces/")
                                and Path(name).stem in TASKS[4:]},
    }
    fingerprints = {}
    for output, members in volumes.items():
        path = SUPP / output
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as bundle:
            for member in sorted(members):
                bundle.write(ARCHIVE / member, member)
        with zipfile.ZipFile(path) as bundle:
            assert bundle.testzip() is None
            assert set(bundle.namelist()) == members
        fingerprints[output] = {"members": len(members), "sha256": digest(path)}

    write_json(SUPP / "verification.json", {
        "manifest_records_verified": verified,
        "independent_replay_rows_reconciled": len(unique),
        "raw_receipts_per_row": sorted({x.relative_to(ARCHIVE).as_posix() for x in unique.values()}),
        "portable_archives": fingerprints,
        "source_manifest_sha256": digest(ARCHIVE / "ARCHIVE_MANIFEST.json"),
    })
    print(f"Verified {verified:,} manifest entries and {len(unique)} independent metric rows. "
          f"Portable archives contain {sum(len(v) for v in volumes.values()):,} files.")


if __name__ == "__main__":
    main()
