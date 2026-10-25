"""Run the benchmark matrix against the current kind cluster.

Usage: python -m bench.run --mode traditional|ebpf [--duration 60s] [--repeats 3]
                           [--scales small,medium,large] [--loads low,medium,high,newconn]
"""
import argparse
import json
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from bench.metrics import parse_docker_stats_line, parse_fortio, summarize_stats

ROOT = Path(__file__).resolve().parent.parent
# name -> (backend replicas, extra Services pointing at backend). Extra Services inflate
# the iptables KUBE-SERVICES chain / Cilium service maps, the "increasing Pods" axis.
SCALES = {"small": (3, 0), "medium": (15, 250), "large": (30, 1000)}
LOADS = {
    "low": ["-qps", "100", "-c", "4"],
    "medium": ["-qps", "1000", "-c", "16"],
    "high": ["-qps", "0", "-c", "64"],
    "newconn": ["-qps", "400", "-c", "16", "-keepalive=false"],
}
TARGET = "http://frontend.default.svc.cluster.local/"
SETTLE_S = 30  # ponytail: fixed wait for iptables/eBPF maps to converge; poll datapath state if runs look noisy


def sh(*args, stdin=None):
    return subprocess.run(args, input=stdin, capture_output=True, text=True, check=True).stdout


def check_cluster(mode, context, clusters):
    if context != f"kind-{mode}":
        raise SystemExit(f"kubectl context is {context!r}, expected 'kind-{mode}'")
    if clusters != [mode]:
        raise SystemExit(f"expected exactly one kind cluster {mode!r}, found {clusters}")


def node_names(mode):
    return [f"{mode}-control-plane", f"{mode}-worker", f"{mode}-worker2"]


def dummy_services_yaml(n):
    return "---\n".join(
        f"apiVersion: v1\nkind: Service\nmetadata:\n  name: dummy-{i}\n  labels:\n    bench: dummy\n"
        f"spec:\n  selector:\n    app: backend\n  ports:\n    - port: 80\n      targetPort: 8080\n"
        for i in range(n)
    )


def apply_scale(replicas, dummies):
    sh("kubectl", "delete", "svc", "-l", "bench=dummy", "--wait=true")
    if dummies:
        sh("kubectl", "apply", "-f", "-", stdin=dummy_services_yaml(dummies))
    sh("kubectl", "scale", "deploy/backend", f"--replicas={replicas}")
    sh("kubectl", "rollout", "status", "deploy/backend", "--timeout=300s")
    time.sleep(SETTLE_S)


def sample_stats(names, stop, out):
    while not stop.is_set():
        for line in sh("docker", "stats", "--no-stream", "--format", "{{json .}}", *names).splitlines():
            out.append(parse_docker_stats_line(line))


def run_one(mode, scale, load, rep, duration, outdir):
    stop, samples = threading.Event(), []
    sampler = threading.Thread(target=sample_stats, args=(node_names(mode), stop, samples))
    sampler.start()
    try:
        raw = sh("kubectl", "exec", "fortio", "--", "/usr/bin/fortio", "load", *LOADS[load],
                 "-t", duration, "-json", "-", TARGET)
    finally:
        stop.set()
        sampler.join()
    result = {"mode": mode, "scale": scale, "load": load, "rep": rep,
              **parse_fortio(json.loads(raw)), **summarize_stats(samples, node_names(mode))}
    (outdir / f"{scale}-{load}-{rep}.json").write_text(json.dumps(result, indent=2))
    return result


def record_image_ids(results_dir, mode, raw):
    results_dir.mkdir(exist_ok=True)
    ids = sorted({l for l in raw.splitlines() if l.strip()})
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(results_dir / f"versions-{mode}.txt", "a") as f:
        f.write(f"# pod imageIDs (bench.run, {stamp})\n" + "".join(i + "\n" for i in ids))


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--mode", required=True, choices=["traditional", "ebpf"])
    p.add_argument("--duration", default="60s")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--scales", default=",".join(SCALES))
    p.add_argument("--loads", default=",".join(LOADS))
    p.add_argument("--out", default=str(ROOT / "results" / "raw"))
    a = p.parse_args(argv)

    check_cluster(a.mode, sh("kubectl", "config", "current-context").strip(),
                  sh("kind", "get", "clusters").split())
    sh("kubectl", "apply", "-f", str(ROOT / "workload" / "app.yaml"))
    sh("kubectl", "rollout", "status", "deploy/frontend", "--timeout=180s")
    sh("kubectl", "wait", "--for=condition=Ready", "pod/fortio", "--timeout=180s")
    record_image_ids(ROOT / "results", a.mode, sh(
        "kubectl", "get", "pods", "-o",
        'jsonpath={range .items[*]}{.status.containerStatuses[0].imageID}{"\\n"}{end}'))

    outdir = Path(a.out) / a.mode
    outdir.mkdir(parents=True, exist_ok=True)
    for scale in a.scales.split(","):
        apply_scale(*SCALES[scale])
        for load in a.loads.split(","):
            for rep in range(1, a.repeats + 1):
                r = run_one(a.mode, scale, load, rep, a.duration, outdir)
                print(f"{a.mode} {scale:6} {load:7} rep{rep}: p99={r['p99_ms']:.2f}ms "
                      f"qps={r['actual_qps']:.0f} cpu={r['cpu_pct_total']:.0f}% "
                      f"err={r['error_rate']:.2%}", flush=True)


if __name__ == "__main__":
    main()
