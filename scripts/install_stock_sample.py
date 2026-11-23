"""Install the pinned Qlib A-share daily sample and an AutoQuant-compatible development pool."""
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/SunsetWolf/qlib_dataset/releases/download/v2/qlib_data_cn_1d_latest.zip"
SHA256 = "8a323fec32e1bd0c1662c1fc753ad033f190523e450936e63c9509796ea32e41"
FIELDS = {
    "open": "复权开盘价", "high": "复权最高价", "low": "复权最低价", "close": "复权收盘价",
    "volume": "复权成交量", "factor": "复权因子", "change": "日涨跌幅",
}
COVERAGE = ("2017-07-03", "2019-04-26")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def complete_window(root, code, start, end):
    for field in FIELDS:
        path = root / "features" / f"{field}.day" / f"{code.lower()}.bin"
        if not path.is_file():
            return False
        raw = np.fromfile(path, dtype="<f4")
        if len(raw) < 2 or not np.isfinite(raw[0]) or raw[0] != int(raw[0]):
            return False
        left = 1 + start - int(raw[0])
        values = raw[left:left + end - start + 1]
        if left < 1 or len(values) != end - start + 1 or not np.isfinite(values).all():
            return False
        if field != "change" and (values <= 0).any():
            return False
    return True


def build_pool(root):
    calendar = (root / "qlib_cn/calendars/day.txt").read_text().splitlines()
    start, end = (calendar.index(day) for day in COVERAGE)
    directory = root / "qlib_cn/instruments"
    candidates = set()
    for line in (directory / "all.txt").read_text().splitlines():
        code, first, last = line.split()
        if re.fullmatch(r"SH6\d{5}|SZ[03]\d{5}", code) and first <= COVERAGE[0] and last >= COVERAGE[1]:
            candidates.add(code)
    # Sorting a stable hash spreads the sample across stock codes without using returns.
    order = sorted(candidates, key=lambda code: hashlib.sha256(code.encode("ascii")).digest())
    selected = []
    for code in order:
        if complete_window(root, code, start, end):
            selected.append(code)
            if len(selected) == 250:
                break
    if len(selected) != 250:
        raise ValueError(f"Only {len(selected)} instruments have complete coverage")
    selected.sort()
    (directory / "test250.txt").write_text(
        "".join(f"{code}\t{COVERAGE[0]}\t{COVERAGE[1]}\n" for code in selected), encoding="utf-8")
    write_json(directory / "test250_manifest.json", {
        "name": "Qlib A 股日线开发样本 250", "asset_type": "stock", "source": SOURCE, "source_sha256": SHA256,
        "selection": "覆盖期内七项行情字段完整，按股票代码的 SHA-256 排序取前 250 只。",
        "coverage_start": COVERAGE[0], "coverage_end": COVERAGE[1], "trading_days": end - start + 1,
        "defaults": {"train_start": "2017-09-25", "train_end": "2018-06-29", "valid_start": "2018-07-02",
                     "valid_end": "2018-09-28", "test_start": "2018-10-08", "test_end": "2019-04-26"},
        "field_names": list(FIELDS), "instruments": [{"instrument": code} for code in selected],
        "limitations": ["按事后数据完整性选股，存在存续和完整性偏差。与组内原始 16 字段开发池的成分可能不同。"],
    })


def convert(archive, root):
    for field in FIELDS:
        (root / "features" / f"{field}.day").mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        for filename in ("calendars/day.txt", "instruments/all.txt", "instruments/csi300.txt", "instruments/csi500.txt"):
            dest = root / "qlib_cn" / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(filename))
        for item in z.infolist():
            match = re.fullmatch(r"features/((?:sh|sz)\d{6})/([a-z]+)\.day\.bin", item.filename)
            if match and match[2] in FIELDS:
                (root / "features" / f"{match[2]}.day" / f"{match[1]}.bin").write_bytes(z.read(item))
    catalog = [{"name": field, "aliases": [label if field == "factor" else label.removeprefix("复权")], "description": label,
                "source": "Qlib A 股日线样本"} for field, label in FIELDS.items()]
    write_json(root / "features/catalog.json", catalog)
    (root / "features/FEATURES.md").write_text(
        "# A 股日线样本\n\n" + "\n".join(f"- ${name} {label}" for name, label in FIELDS.items())
        + "\n\n价格和成交量采用上游复权口径。未来价格仅用于构建收益标签。\n", encoding="utf-8")
    build_pool(root)


def main():
    sys.path.insert(0, str(REPO / "backend"))
    from app.core.config import STOCK_DATA_ROOT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use an already downloaded copy of the pinned ZIP")
    parser.add_argument("--target", type=Path, default=STOCK_DATA_ROOT, help="Destination stock directory")
    args = parser.parse_args()
    target = args.target.resolve()
    if target.exists():
        parser.exit(1, f"Stock directory already exists: {target}\n")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".stock-import-") as tmp:
        archive = args.archive
        if archive is None:
            archive = Path(tmp) / "source.zip"
            print(f"Downloading {SOURCE}", flush=True)
            with urllib.request.urlopen(SOURCE, timeout=90) as src, archive.open("wb") as out:
                shutil.copyfileobj(src, out)
        with archive.open("rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        if digest != SHA256:
            raise ValueError(f"Source SHA-256 mismatch: {digest}")
        root = Path(tmp) / "stock"
        convert(archive, root)
        root.rename(target)
    print(f"Installed {target} (7 daily fields, test250 covers {' to '.join(COVERAGE)})")


if __name__ == "__main__":
    main()
