import json

from bench.analyze import decide_cell, main, recommend, winner


def run(mode, scale="small", load="low", rep=1, **kw):
    r = {"mode": mode, "scale": scale, "load": load, "rep": rep, "actual_qps": 100.0,
         "requested_qps": "100", "requests": 6000, "p50_ms": 1.0, "p90_ms": 1.5,
         "p99_ms": 2.0, "error_rate": 0.0, "cpu_pct_total": 50.0,
         "mem_mib_total": 1000.0, "stats_samples": 20}
    return {**r, **kw}


def test_winner_lower_is_better():
    assert winner([10, 11, 12], [5, 6, 7], lower_is_better=True) == "ebpf"
    assert winner([5, 6, 7], [10, 11, 12], lower_is_better=True) == "traditional"


def test_winner_higher_is_better():
    assert winner([100, 101], [200, 201], lower_is_better=False) == "ebpf"


def test_winner_small_difference_is_tie():
    assert winner([100, 100], [95, 95], lower_is_better=True) == "tie"


def test_winner_overlap_is_tie():
    # medians differ by 50% but one noisy repeat makes the ranges overlap
    assert winner([10, 10, 3], [5, 5, 5], lower_is_better=True) == "tie"


def test_winner_zero_is_tie():
    assert winner([0, 0], [0, 0], lower_is_better=True) == "tie"


def test_recommend():
    assert recommend(["ebpf", "tie"]) == "eBPF"
    assert recommend(["traditional", "tie"]) == "Traditional"
    assert recommend(["tie", "tie"]) == "Either — traditional is sufficient"
    assert recommend(["ebpf", "traditional"]) == "Trade-off"


def test_decide_cell_ebpf_wins_latency():
    t = [run("traditional", p99_ms=v) for v in (10, 11, 12)]
    e = [run("ebpf", p99_ms=v) for v in (5, 6, 7)]
    d = decide_cell(t, e)
    assert d["p99_ms"] == "ebpf"
    assert d["cpu_per_kqps"] == "tie"
    assert d["recommendation"] == "eBPF"


def test_decide_cell_invalid_on_errors():
    d = decide_cell([run("traditional", error_rate=0.05)], [run("ebpf")])
    assert d["recommendation"].startswith("Invalid")
    assert d["p99_ms"] == "invalid"


def test_decide_cell_missing():
    d = decide_cell([run("traditional")], [])
    assert d["recommendation"] == "Missing data"


def test_main_writes_outputs(tmp_path):
    for mode, p99 in (("traditional", 10.0), ("ebpf", 5.0)):
        d = tmp_path / "raw" / mode
        d.mkdir(parents=True)
        for rep in (1, 2, 3):
            (d / f"small-low-{rep}.json").write_text(
                json.dumps(run(mode, rep=rep, p99_ms=p99 + rep * 0.1)))
    main(["--root", str(tmp_path)])
    matrix = (tmp_path / "decision_matrix.md").read_text()
    assert "| small | low | ebpf |" in matrix
    assert "| small | high |" in matrix and "Missing data" in matrix
    csv = (tmp_path / "summary.csv").read_text().splitlines()
    assert csv[0].startswith("mode,scale,load,reps")
    assert len(csv) == 3
    for m in ("p99_ms", "cpu_per_kqps", "actual_qps", "mem_mib_total"):
        assert (tmp_path / "charts" / f"{m}.png").stat().st_size > 0
