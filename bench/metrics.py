"""Pure parsers for fortio JSON results and `docker stats` samples."""
import json
import re
from statistics import mean

_MIB = {"B": 1 / 2**20, "KiB": 1 / 2**10, "MiB": 1, "GiB": 2**10, "TiB": 2**20,
        "kB": 1e3 / 2**20, "MB": 1e6 / 2**20, "GB": 1e9 / 2**20}


def parse_fortio(d):
    pct = {p["Percentile"]: p["Value"] * 1000 for p in d["DurationHistogram"]["Percentiles"]}
    total = d["DurationHistogram"]["Count"]
    ok = d["RetCodes"].get("200", 0)
    return {
        "actual_qps": d["ActualQPS"],
        "requested_qps": d["RequestedQPS"],
        "requests": total,
        "p50_ms": pct[50],
        "p90_ms": pct[90],
        "p99_ms": pct[99],
        "error_rate": (total - ok) / total if total else 1.0,
    }


def _to_mib(s):
    m = re.fullmatch(r"([\d.]+)\s*([A-Za-z]+)", s.strip())
    if not m or m.group(2) not in _MIB:
        raise ValueError(f"unrecognised docker memory value: {s!r}")
    return float(m.group(1)) * _MIB[m.group(2)]


def parse_docker_stats_line(line):
    d = json.loads(line)
    return {
        "name": d["Name"],
        "cpu_pct": float(d["CPUPerc"].rstrip("%")),
        "mem_mib": _to_mib(d["MemUsage"].split("/")[0]),
    }


def summarize_stats(samples, nodes):
    by_node = {n: [s for s in samples if s["name"] == n] for n in nodes}
    missing = [n for n, v in by_node.items() if not v]
    if missing:
        raise ValueError(f"no docker stats samples for nodes: {missing}")
    return {
        "cpu_pct_total": sum(mean(s["cpu_pct"] for s in v) for v in by_node.values()),
        "mem_mib_total": sum(mean(s["mem_mib"] for s in v) for v in by_node.values()),
        "stats_samples": min(len(v) for v in by_node.values()),
    }
