import json
from pathlib import Path

import pytest

from bench.metrics import parse_docker_stats_line, parse_fortio, summarize_stats

FIX = Path(__file__).parent / "fixtures"


def test_parse_fortio_latency_in_ms():
    r = parse_fortio(json.loads((FIX / "fortio_sample.json").read_text()))
    assert r["p50_ms"] == pytest.approx(1.2)
    assert r["p90_ms"] == pytest.approx(2.0)
    assert r["p99_ms"] == pytest.approx(5.1)
    assert r["actual_qps"] == 99.5
    assert r["requests"] == 100


def test_parse_fortio_counts_non_200_as_errors():
    r = parse_fortio(json.loads((FIX / "fortio_sample.json").read_text()))
    assert r["error_rate"] == pytest.approx(0.10)


def test_parse_fortio_zero_requests():
    d = {"RequestedQPS": "max", "ActualQPS": 0, "RetCodes": {},
         "DurationHistogram": {"Count": 0, "Percentiles": [
             {"Percentile": p, "Value": 0} for p in (50, 75, 90, 99, 99.9)]}}
    assert parse_fortio(d)["error_rate"] == 1.0


def test_parse_fortio_real_capture():
    r = parse_fortio(json.loads((FIX / "fortio_real.json").read_text()))
    assert r["requests"] > 0
    assert r["error_rate"] == 0
    assert 0 < r["p50_ms"] <= r["p99_ms"]


def test_parse_docker_stats_line():
    line = ('{"Name":"ebpf-worker","CPUPerc":"12.34%",'
            '"MemUsage":"1.5GiB / 7.654GiB","NetIO":"1kB / 2kB"}')
    assert parse_docker_stats_line(line) == {
        "name": "ebpf-worker", "cpu_pct": 12.34, "mem_mib": 1536.0}


def test_parse_docker_stats_line_mib_and_kib():
    assert parse_docker_stats_line(
        '{"Name":"a","CPUPerc":"0.00%","MemUsage":"512MiB / 8GiB"}')["mem_mib"] == 512.0
    assert parse_docker_stats_line(
        '{"Name":"a","CPUPerc":"0.00%","MemUsage":"2048KiB / 8GiB"}')["mem_mib"] == 2.0


def test_summarize_stats_sums_per_node_means():
    samples = [
        {"name": "a", "cpu_pct": 10.0, "mem_mib": 100.0},
        {"name": "a", "cpu_pct": 30.0, "mem_mib": 300.0},
        {"name": "b", "cpu_pct": 5.0, "mem_mib": 50.0},
    ]
    assert summarize_stats(samples, ["a", "b"]) == {
        "cpu_pct_total": 25.0, "mem_mib_total": 250.0, "stats_samples": 1}


def test_summarize_stats_requires_every_node():
    with pytest.raises(ValueError, match="b"):
        summarize_stats([{"name": "a", "cpu_pct": 1.0, "mem_mib": 1.0}], ["a", "b"])
    with pytest.raises(ValueError):
        summarize_stats([], ["a"])
