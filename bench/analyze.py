"""Aggregate results/raw/<mode>/*.json into summary.csv, decision_matrix.md and charts/.

Usage: python -m bench.analyze [--root results]
"""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from bench.run import LOADS, SCALES

MODES = ("traditional", "ebpf")
THRESHOLD = 0.10       # relative median difference below this is a tie
MAX_ERROR_RATE = 0.01  # cells above this are invalid, not comparable
METRICS = {"p99_ms": True, "cpu_per_kqps": True, "mem_mib_total": True, "actual_qps": False}  # lower_is_better
LABELS = {"p99_ms": "Latency p99 (ms)", "cpu_per_kqps": "CPU % per 1k req/s",
          "mem_mib_total": "Node memory (MiB)", "actual_qps": "Throughput (req/s)"}


def metric(run, name):
    if name == "cpu_per_kqps":
        return run["cpu_pct_total"] / run["actual_qps"] * 1000 if run["actual_qps"] else float("inf")
    return run[name]


def load_runs(raw_dir):
    cells = {}
    for f in sorted(Path(raw_dir).glob("*/*.json")):
        r = json.loads(f.read_text())
        cells.setdefault((r["mode"], r["scale"], r["load"]), []).append(r)
    return cells


def winner(trad, ebpf, lower_is_better):
    mt, me = median(trad), median(ebpf)
    base = max(abs(mt), abs(me))
    if base == 0 or abs(mt - me) / base < THRESHOLD:
        return "tie"
    if max(trad) >= min(ebpf) and max(ebpf) >= min(trad):
        return "tie"  # repeat ranges overlap: difference is within noise
    return "ebpf" if (me < mt) == lower_is_better else "traditional"


def recommend(verdicts):
    e, t = "ebpf" in verdicts, "traditional" in verdicts
    if e and not t:
        return "eBPF"
    if t and not e:
        return "Traditional"
    if not e and not t:
        return "Either — traditional is sufficient"
    return "Trade-off"


def decide_cell(trad_runs, ebpf_runs):
    if not trad_runs or not ebpf_runs:
        return {**{m: "missing" for m in METRICS}, "recommendation": "Missing data"}
    if max(r["error_rate"] for r in trad_runs + ebpf_runs) > MAX_ERROR_RATE:
        return {**{m: "invalid" for m in METRICS}, "recommendation": "Invalid (error rate > 1%)"}
    v = {m: winner([metric(r, m) for r in trad_runs], [metric(r, m) for r in ebpf_runs], lower)
         for m, lower in METRICS.items()}
    return {**v, "recommendation": recommend(list(v.values()))}


def write_summary(cells, path):
    cols = ["p50_ms", "p99_ms", "actual_qps", "cpu_per_kqps", "mem_mib_total"]
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["mode", "scale", "load", "reps", *cols, "max_error_rate"])
        for (mode, scale, load), runs in sorted(cells.items()):
            w.writerow([mode, scale, load, len(runs),
                        *(round(median(metric(r, c) for r in runs), 3) for c in cols),
                        max(r["error_rate"] for r in runs)])


def write_matrix(cells, path):
    lines = ["| Scale | Load | " + " | ".join(LABELS[m] for m in METRICS) + " | Recommendation |",
             "|" + "---|" * (len(METRICS) + 3)]
    for scale in SCALES:
        for load in LOADS:
            d = decide_cell(cells.get(("traditional", scale, load), []),
                            cells.get(("ebpf", scale, load), []))
            lines.append(f"| {scale} | {load} | " + " | ".join(d[m] for m in METRICS)
                         + f" | {d['recommendation']} |")
    path.write_text("\n".join(lines) + "\n")


def write_charts(cells, outdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    outdir.mkdir(parents=True, exist_ok=True)
    keys = [(s, l) for s in SCALES for l in LOADS if any((m, s, l) in cells for m in MODES)]
    for name in METRICS:
        fig, ax = plt.subplots(figsize=(max(6, len(keys) * 0.9), 4))
        for i, mode in enumerate(MODES):
            ys = [median(metric(r, name) for r in cells[(mode, *k)]) if (mode, *k) in cells else 0
                  for k in keys]
            ax.bar([x + i * 0.4 for x in range(len(keys))], ys, width=0.4, label=mode)
        ax.set_xticks([x + 0.2 for x in range(len(keys))], [f"{s}\n{l}" for s, l in keys])
        ax.set_ylabel(LABELS[name])
        ax.legend()
        fig.tight_layout()
        fig.savefig(outdir / f"{name}.png", dpi=150)
        plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--root", default="results")
    root = Path(p.parse_args(argv).root)
    cells = load_runs(root / "raw")
    if not cells:
        raise SystemExit(f"no runs found under {root / 'raw'}")
    write_summary(cells, root / "summary.csv")
    write_matrix(cells, root / "decision_matrix.md")
    write_charts(cells, root / "charts")
    print((root / "decision_matrix.md").read_text())


if __name__ == "__main__":
    main()
