# eBPF vs Traditional Kubernetes Networking — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run one microservices workload over traditional (kube-proxy iptables) and eBPF (Cilium, kube-proxy replacement) Kubernetes networking. Test it across load levels and cluster scales, and produce data plus a workload-aware decision matrix that says *when* eBPF is the better choice.

**Architecture:** Two throwaway kind clusters share the same 3-node layout (control-plane, `bench=client` worker, `bench=server` worker) and differ only in their datapath. Only one cluster runs at a time. A fortio pod on the client node drives HTTP load through a 2-hop service chain (`frontend` nginx → `backend` nginx) on the server node. A Python runner loops over scale × load × repeat, samples node CPU/memory with `docker stats` and writes one JSON per run. An analyzer turns the raw runs into `summary.csv`, charts and `decision_matrix.md`.

**Tech Stack:** Docker Desktop (arm64 macOS), kind, kubectl, cilium-cli, nginx:1.27-alpine, fortio, Python 3.14 (stdlib + matplotlib + pytest).

**Spec:** `eBPF_Kubernetes_CloudArchitecture (1).pptx` (repo root, 10 slides). Key slides: 3 (latency/CPU/scalability problem), 5 (research gap: low/medium/high workload and increasing pods), 6 (6-step methodology), 7 (metrics: latency, throughput, CPU, memory, scalability), 8 (decision matrix), 9 (Level 2 = workload-aware; Level 3 = selection framework).

**Slide → deliverable map:**

| Deck | Delivered by |
|---|---|
| Slide 6 step 1: provision small K8s env | Task 1 |
| Step 2: microservices workload | Task 2 |
| Step 3: traditional & eBPF networking | Task 1 |
| Step 4: controlled traffic | Task 4 (`LOADS`) |
| Step 5: collect metrics | Tasks 3–4 |
| Step 6: compare & analyze | Task 5 |
| Slide 5: low/medium/high load, increasing pods | Task 4 (`LOADS` × `SCALES`) |
| Slide 8 / slide 9 Level 3: decision matrix | Task 5 (`decision_matrix.md`), Task 6 (README findings) |

## Global Constraints

- Traditional = kind default CNI (kindnet) + `kubeProxyMode: iptables`. eBPF = Cilium with `kubeProxyReplacement=true`, `kubeProxyMode: none`, no kindnet.
- Both clusters use the same node layout, workload manifests, load profiles, durations and repeats. The datapath is the only difference.
- Exactly one kind cluster runs during any benchmark. `cluster/up.sh` deletes all others, and `bench/run.py` refuses to run otherwise.
- Metrics per run: p50/p90/p99 latency (ms), achieved throughput (req/s), error rate, total node CPU %, total node memory (MiB).
- Load profiles: `low` 100 qps/c4, `medium` 1000 qps/c16, `high` max qps/c64, `newconn` 400 qps/c16 without keepalive. Scales: `small` 3 backends/0 extra Services, `medium` 15/250, `large` 30/1000. Default: 60 s per run, 3 repeats.
- A metric counts as a win only when the medians differ by ≥ 10 % **and** the ranges across repeats do not overlap. A cell where either mode has an error rate > 1 % is marked invalid.
- Tool and image versions are recorded to `results/versions-<mode>.txt`.
- Python deps: `matplotlib`, `pytest` only. Always run from the repo root with `python -m ...`.
- Local only. No cloud spend.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Failed requests counted as fast successes.** Under high load, fortio can record 503s or socket errors (`RetCodes` `-1`), which look like low latency. Expected: those requests show up in `error_rate`, and such cells are marked invalid rather than won. Tests: Task 3 `test_parse_fortio_counts_non_200_as_errors`, Task 5 `test_decide_cell_invalid_on_errors`.
2. **A run that sent zero requests.** Expected: `error_rate == 1.0`, not a division error or 0. Test: Task 3 `test_parse_fortio_zero_requests`.
3. **Stats sampler missed a node, or collected nothing.** Expected: a clear `ValueError`, not silently low CPU. Test: Task 3 `test_summarize_stats_requires_every_node`.
4. **Benchmark run against the wrong cluster, or with both clusters up and sharing CPU.** Expected: the runner exits before sending any load. Test: Task 4 `test_check_cluster_*`.
5. **Noisy repeats, or one mode missing for a cell.** Expected: overlapping ranges count as a tie, and a missing mode gives a "Missing data" row, not a `KeyError`. Tests: Task 5 `test_winner_overlap_is_tie`, `test_decide_cell_missing`.

---

## File Structure

```
.gitignore
requirements.txt
README.md                      # Task 6: how to reproduce + findings
cluster/kind-traditional.yaml  # kindnet + kube-proxy iptables
cluster/kind-ebpf.yaml         # no CNI, no kube-proxy (Cilium installs)
cluster/up.sh                  # up.sh traditional|ebpf — one cluster at a time
workload/app.yaml              # backend + frontend nginx, fortio client pod
bench/__init__.py
bench/metrics.py               # pure parsing: fortio JSON, docker stats lines
bench/run.py                   # orchestration: scale, load, sample, write raw JSON
bench/analyze.py               # raw JSON → summary.csv, decision_matrix.md, charts/
tests/fixtures/fortio_sample.json
tests/test_metrics.py
tests/test_run.py
tests/test_analyze.py
results/                       # committed outputs (Task 6)
```

---

### Task 1: Repo bootstrap and the two clusters

**Files:**
- Create: `.gitignore`, `requirements.txt`, `cluster/kind-traditional.yaml`, `cluster/kind-ebpf.yaml`, `cluster/up.sh`

**Interfaces:**
- Consumes: nothing
- Produces: `cluster/up.sh traditional|ebpf`. After it runs, exactly one kind cluster named `<mode>` exists, the kubectl context is `kind-<mode>`, nodes `<mode>-control-plane`, `<mode>-worker` (label `bench=client`) and `<mode>-worker2` (label `bench=server`) are Ready, and `results/versions-<mode>.txt` is written.

**Prerequisite:** Docker Desktop must be running with at least 6 CPUs and 8 GB memory (Settings → Resources). Check: `docker info --format '{{.NCPU}} {{.MemTotal}}'`.

- [ ] **Step 1: Init repo and install tooling**

```bash
cd /Users/azuredrive/Documents/CodingProjects/cloud-arch-design-proj
git init
brew install kind cilium-cli
kind version && cilium version --client
```

- [ ] **Step 2: Write `.gitignore` and `requirements.txt`, create venv**

`.gitignore`:
```
.venv/
__pycache__/
.pytest_cache/
```

`requirements.txt`:
```
matplotlib>=3.9
pytest>=8
```

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

- [ ] **Step 3: Write `cluster/kind-traditional.yaml`**

```yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: traditional
networking:
  kubeProxyMode: iptables
nodes:
  - role: control-plane
  - role: worker
    labels:
      bench: client
  - role: worker
    labels:
      bench: server
```

- [ ] **Step 4: Write `cluster/kind-ebpf.yaml`**

```yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: ebpf
networking:
  disableDefaultCNI: true
  kubeProxyMode: none
nodes:
  - role: control-plane
  - role: worker
    labels:
      bench: client
  - role: worker
    labels:
      bench: server
```

- [ ] **Step 5: Write `cluster/up.sh`** (then `chmod +x cluster/up.sh`)

```bash
#!/usr/bin/env bash
# Usage: cluster/up.sh traditional|ebpf
# Deletes every other kind cluster first so the two datapaths never share Docker's CPU.
set -euo pipefail
mode="${1:?usage: up.sh traditional|ebpf}"
case "$mode" in traditional|ebpf) ;; *) echo "unknown mode: $mode" >&2; exit 1 ;; esac
dir="$(cd "$(dirname "$0")" && pwd)"

for c in $(kind get clusters 2>/dev/null); do kind delete cluster --name "$c"; done

if [ "$mode" = traditional ]; then
  kind create cluster --config "$dir/kind-traditional.yaml" --wait 180s
else
  # No CNI yet, so nodes stay NotReady until Cilium is up; don't --wait here.
  kind create cluster --config "$dir/kind-ebpf.yaml"
  cilium install \
    --set kubeProxyReplacement=true \
    --set k8sServiceHost=ebpf-control-plane \
    --set k8sServicePort=6443
  cilium status --wait
fi
kubectl wait --for=condition=Ready nodes --all --timeout=180s

mkdir -p "$dir/../results"
{
  echo "mode=$mode"
  kind version
  kubectl version | grep Server
  if [ "$mode" = ebpf ]; then cilium version; fi
} > "$dir/../results/versions-$mode.txt"
```

- [ ] **Step 6: Verify the traditional cluster**

```bash
cluster/up.sh traditional
kubectl get nodes -L bench
kubectl -n kube-system get cm kube-proxy -o yaml | grep 'mode:'
```
Expected: 3 nodes Ready, `bench` label `client` on `traditional-worker` and `server` on `traditional-worker2`. The `mode:` line reads `mode: iptables`.

- [ ] **Step 7: Verify the eBPF cluster**

```bash
cluster/up.sh ebpf
kind get clusters
kubectl -n kube-system get ds kube-proxy
kubectl -n kube-system exec ds/cilium -- cilium-dbg status | grep KubeProxyReplacement
```
Expected: `kind get clusters` prints only `ebpf`. The `kube-proxy` DaemonSet is `NotFound`. Status shows `KubeProxyReplacement: True`.

- [ ] **Step 8: Commit**

```bash
git add .gitignore requirements.txt cluster/ "eBPF_Kubernetes_CloudArchitecture (1).pptx" docs/
git commit -m "feat: kind clusters for traditional (iptables) and eBPF (Cilium KPR) networking

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```
(`results/versions-*.txt` is committed in Task 6 with the rest of the results.)

---

### Task 2: Microservices workload and load client

**Files:**
- Create: `workload/app.yaml`

**Interfaces:**
- Consumes: a running cluster from `cluster/up.sh` (nodes labelled `bench=client` / `bench=server`)
- Produces: Deployment `backend` (Service `backend:80` → 8080), Deployment `frontend` (Service `frontend:80` → 8080; proxies to `backend`), Pod `fortio` on the client node. Load target: `http://frontend.default.svc.cluster.local/`. Fortio binary path in the pod: `/usr/bin/fortio`.

- [ ] **Step 1: Write `workload/app.yaml`**

```yaml
# Two-hop service chain: fortio (client node) -> frontend -> backend (server node).
# Every hop goes through a ClusterIP Service, so both hops use the datapath under test.
apiVersion: v1
kind: ConfigMap
metadata:
  name: backend-nginx
data:
  nginx.conf: |
    worker_processes 1;
    events { worker_connections 4096; }
    http {
      access_log off;
      server { listen 8080; location / { return 200 "ok\n"; } }
    }
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: frontend-nginx
data:
  nginx.conf: |
    worker_processes 2;
    events { worker_connections 4096; }
    http {
      access_log off;
      # keepalive upstream: without it nginx opens a new connection per request and
      # runs out of ephemeral ports (TIME_WAIT) long before the datapath is the bottleneck.
      upstream backend { server backend.default.svc.cluster.local:80; keepalive 64; }
      server {
        listen 8080;
        location / {
          proxy_pass http://backend;
          proxy_http_version 1.1;
          proxy_set_header Connection "";
        }
      }
    }
---
apiVersion: v1
kind: Service
metadata:
  name: backend
spec:
  selector:
    app: backend
  ports:
    - port: 80
      targetPort: 8080
---
apiVersion: v1
kind: Service
metadata:
  name: frontend
spec:
  selector:
    app: frontend
  ports:
    - port: 80
      targetPort: 8080
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: backend
spec:
  replicas: 3
  selector:
    matchLabels:
      app: backend
  template:
    metadata:
      labels:
        app: backend
    spec:
      nodeSelector:
        bench: server
      containers:
        - name: nginx
          image: nginx:1.27-alpine
          ports:
            - containerPort: 8080
          resources:
            requests: {cpu: 10m, memory: 16Mi}
          volumeMounts:
            - name: conf
              mountPath: /etc/nginx/nginx.conf
              subPath: nginx.conf
      volumes:
        - name: conf
          configMap:
            name: backend-nginx
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: frontend
spec:
  replicas: 2
  selector:
    matchLabels:
      app: frontend
  template:
    metadata:
      labels:
        app: frontend
    spec:
      nodeSelector:
        bench: server
      containers:
        - name: nginx
          image: nginx:1.27-alpine
          ports:
            - containerPort: 8080
          volumeMounts:
            - name: conf
              mountPath: /etc/nginx/nginx.conf
              subPath: nginx.conf
      volumes:
        - name: conf
          configMap:
            name: frontend-nginx
---
apiVersion: v1
kind: Pod
metadata:
  name: fortio
  labels:
    app: fortio
spec:
  nodeSelector:
    bench: client
  containers:
    - name: fortio
      image: fortio/fortio:latest
```

- [ ] **Step 2: Deploy and smoke-test on the current cluster (ebpf, from Task 1)**

```bash
kubectl apply -f workload/app.yaml
kubectl rollout status deploy/backend --timeout=180s && kubectl rollout status deploy/frontend --timeout=180s
kubectl wait --for=condition=Ready pod/fortio --timeout=180s
kubectl get pods -o wide
kubectl exec fortio -- /usr/bin/fortio curl http://frontend.default.svc.cluster.local/
```
Expected: `fortio` runs on `ebpf-worker`, and `backend`/`frontend` run on `ebpf-worker2`. The curl prints `HTTP/1.1 200 OK` and body `ok`.

- [ ] **Step 3: Repeat on the traditional cluster**

```bash
cluster/up.sh traditional
kubectl apply -f workload/app.yaml
kubectl rollout status deploy/backend --timeout=180s && kubectl rollout status deploy/frontend --timeout=180s
kubectl wait --for=condition=Ready pod/fortio --timeout=180s
kubectl exec fortio -- /usr/bin/fortio curl http://frontend.default.svc.cluster.local/
```
Expected: the same `200 OK` / `ok`.

- [ ] **Step 4: Capture a real fortio JSON for Task 3's fixture check**

```bash
mkdir -p tests/fixtures
kubectl exec fortio -- /usr/bin/fortio load -qps 50 -c 2 -t 3s -json - http://frontend.default.svc.cluster.local/ > tests/fixtures/fortio_real.json
python3 -c "import json; d=json.load(open('tests/fixtures/fortio_real.json')); print(d['ActualQPS'], d['RetCodes'], [p['Percentile'] for p in d['DurationHistogram']['Percentiles']])"
```
Expected: something like `49.9 {'200': 150} [50, 75, 90, 99, 99.9]`. If a key is missing, stop and report the real key names. Task 3's parser depends on them.

- [ ] **Step 5: Commit**

```bash
git add workload/app.yaml tests/fixtures/fortio_real.json
git commit -m "feat: two-hop nginx service chain and fortio client

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Metric parsing (`bench/metrics.py`)

**Files:**
- Create: `bench/__init__.py` (empty), `bench/metrics.py`, `tests/fixtures/fortio_sample.json`, `tests/test_metrics.py`

**Interfaces:**
- Consumes: fortio JSON shape (keys `ActualQPS`, `RequestedQPS`, `RetCodes`, `DurationHistogram.Count`, `DurationHistogram.Percentiles[].{Percentile,Value}` with values in seconds); `docker stats --format '{{json .}}'` lines; `tests/fixtures/fortio_real.json` from Task 2.
- Produces:
  - `parse_fortio(d: dict) -> dict` with keys `actual_qps: float`, `requested_qps: str`, `requests: int`, `p50_ms`, `p90_ms`, `p99_ms: float`, `error_rate: float`
  - `parse_docker_stats_line(line: str) -> dict` with keys `name: str`, `cpu_pct: float`, `mem_mib: float`
  - `summarize_stats(samples: list[dict], nodes: list[str]) -> dict` with keys `cpu_pct_total: float`, `mem_mib_total: float`, `stats_samples: int`. Raises `ValueError` if any node in `nodes` has no samples.

- [ ] **Step 1: Write the fixture `tests/fixtures/fortio_sample.json`**

```json
{
  "RequestedQPS": "100",
  "ActualQPS": 99.5,
  "RetCodes": {"200": 90, "503": 6, "-1": 4},
  "DurationHistogram": {
    "Count": 100,
    "Percentiles": [
      {"Percentile": 50, "Value": 0.0012},
      {"Percentile": 75, "Value": 0.0015},
      {"Percentile": 90, "Value": 0.002},
      {"Percentile": 99, "Value": 0.0051},
      {"Percentile": 99.9, "Value": 0.009}
    ]
  }
}
```

- [ ] **Step 2: Write the failing tests `tests/test_metrics.py`**

```python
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
```

- [ ] **Step 3: Run tests, confirm they fail**

Run: `.venv/bin/python -m pytest tests/test_metrics.py -v`
Expected: collection error `ModuleNotFoundError: No module named 'bench.metrics'`.

- [ ] **Step 4: Implement `bench/metrics.py`** (and create an empty `bench/__init__.py`)

```python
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
```

- [ ] **Step 5: Run tests, confirm they pass**

Run: `.venv/bin/python -m pytest tests/test_metrics.py -v`
Expected: 8 passed.

- [ ] **Step 6: Commit**

```bash
git add bench/__init__.py bench/metrics.py tests/test_metrics.py tests/fixtures/fortio_sample.json
git commit -m "feat: parse fortio results and docker stats samples

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Benchmark runner (`bench/run.py`)

**Files:**
- Create: `bench/run.py`, `tests/test_run.py`

**Interfaces:**
- Consumes: `parse_fortio`, `parse_docker_stats_line`, `summarize_stats` from `bench.metrics` (Task 3); `workload/app.yaml` names (Task 2); cluster/node naming from `cluster/up.sh` (Task 1).
- Produces:
  - Module constants `SCALES: dict[str, tuple[int, int]]` (name → (backend replicas, extra Services)) and `LOADS: dict[str, list[str]]` (name → fortio args), both in run order. Task 5 imports these to order its output.
  - `check_cluster(mode: str, context: str, clusters: list[str]) -> None` (raises `SystemExit`)
  - `dummy_services_yaml(n: int) -> str`
  - CLI `python -m bench.run --mode traditional|ebpf [--duration 60s] [--repeats 3] [--scales small,medium,large] [--loads low,medium,high,newconn] [--out results/raw]`
  - One file per run, `results/raw/<mode>/<scale>-<load>-<rep>.json`, containing `mode, scale, load, rep` plus every key from `parse_fortio` and `summarize_stats`.

- [ ] **Step 1: Write the failing tests `tests/test_run.py`**

```python
import pytest

from bench.run import LOADS, SCALES, check_cluster, dummy_services_yaml


def test_check_cluster_ok():
    check_cluster("ebpf", "kind-ebpf", ["ebpf"])


def test_check_cluster_wrong_context():
    with pytest.raises(SystemExit, match="kind-ebpf"):
        check_cluster("ebpf", "kind-traditional", ["ebpf"])


def test_check_cluster_two_clusters_up():
    with pytest.raises(SystemExit, match="exactly one"):
        check_cluster("ebpf", "kind-ebpf", ["ebpf", "traditional"])


def test_dummy_services_select_backend():
    y = dummy_services_yaml(3)
    assert y.count("kind: Service") == 3
    assert y.count("app: backend") == 3
    assert y.count("bench: dummy") == 3
    assert "name: dummy-2" in y
    assert dummy_services_yaml(0) == ""


def test_matrix_matches_spec():
    assert list(SCALES) == ["small", "medium", "large"]
    assert list(LOADS) == ["low", "medium", "high", "newconn"]
```

- [ ] **Step 2: Run tests, confirm they fail**

Run: `.venv/bin/python -m pytest tests/test_run.py -v`
Expected: `ModuleNotFoundError: No module named 'bench.run'`.

- [ ] **Step 3: Implement `bench/run.py`**

```python
"""Run the benchmark matrix against the current kind cluster.

Usage: python -m bench.run --mode traditional|ebpf [--duration 60s] [--repeats 3]
                           [--scales small,medium,large] [--loads low,medium,high,newconn]
"""
import argparse
import json
import subprocess
import threading
import time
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
    with open(ROOT / "results" / f"versions-{a.mode}.txt", "a") as f:
        f.write(sh("kubectl", "get", "pods", "-o",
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
```

- [ ] **Step 4: Run tests, confirm they pass**

Run: `.venv/bin/python -m pytest tests/ -v`
Expected: all tests pass (8 from Task 3 + 5 here).

- [ ] **Step 5: Smoke run on the live cluster (whichever is up)**

```bash
mode=$(kind get clusters)
.venv/bin/python -m bench.run --mode "$mode" --duration 5s --repeats 1 \
  --scales small --loads low,newconn --out /tmp/bench-smoke
ls /tmp/bench-smoke/$mode && cat /tmp/bench-smoke/$mode/small-low-1.json
```
Expected: 2 progress lines with `err=0.00%`. The JSON has `p99_ms`, `cpu_pct_total > 0`, `mem_mib_total > 0` and `stats_samples >= 1`. If `stats_samples` is 0 or the run raises `ValueError`, check `docker stats` access before going on.

- [ ] **Step 6: Commit**

```bash
git add bench/run.py tests/test_run.py
git commit -m "feat: benchmark runner over scale x load x repeat matrix

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Analysis and decision matrix (`bench/analyze.py`)

**Files:**
- Create: `bench/analyze.py`, `tests/test_analyze.py`

**Interfaces:**
- Consumes: raw run JSON files from Task 4 (`results/raw/<mode>/*.json`, keys listed there); `SCALES`, `LOADS` from `bench.run`.
- Produces:
  - `winner(trad: list[float], ebpf: list[float], lower_is_better: bool) -> "ebpf" | "traditional" | "tie"`
  - `decide_cell(trad_runs: list[dict], ebpf_runs: list[dict]) -> dict` with keys `p99_ms`, `cpu_per_kqps`, `mem_mib_total`, `actual_qps`, `recommendation`
  - CLI `python -m bench.analyze [--root results]`, which writes `results/summary.csv`, `results/decision_matrix.md` and `results/charts/{p99_ms,cpu_per_kqps,actual_qps,mem_mib_total}.png`

- [ ] **Step 1: Write the failing tests `tests/test_analyze.py`**

```python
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
```

- [ ] **Step 2: Run tests, confirm they fail**

Run: `.venv/bin/python -m pytest tests/test_analyze.py -v`
Expected: `ModuleNotFoundError: No module named 'bench.analyze'`.

- [ ] **Step 3: Implement `bench/analyze.py`**

```python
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
```

- [ ] **Step 4: Run tests, confirm they pass**

Run: `.venv/bin/python -m pytest tests/ -v`
Expected: all tests pass (8 + 5 + 10).

- [ ] **Step 5: Run the analyzer on Task 4's smoke output**

```bash
.venv/bin/python -m bench.analyze --root /tmp/bench-smoke
```
Expected: a matrix is printed. `small/low` and `small/newconn` show "Missing data" because only one mode was smoke-tested, and nothing crashes.

- [ ] **Step 6: Commit**

```bash
git add bench/analyze.py tests/test_analyze.py
git commit -m "feat: aggregate runs into summary, charts and workload-aware decision matrix

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Full experiment and write-up

Long-running: each mode takes about 45 min (3 scales × 4 loads × 3 repeats × ~65 s, plus settle time). Run each `bench.run` in the background and keep the laptop awake (`caffeinate -dims`). Close other heavy apps, because Docker Desktop CPU is the measurement surface.

**Files:**
- Create: `README.md`, `results/` (raw JSON, `summary.csv`, `decision_matrix.md`, `charts/`, `versions-*.txt`)

**Interfaces:**
- Consumes: `cluster/up.sh` (Task 1), `python -m bench.run` (Task 4), `python -m bench.analyze` (Task 5)
- Produces: committed results and a README that answers slide 5's questions and slide 8's matrix with data.

- [ ] **Step 1: Traditional run**

```bash
cluster/up.sh traditional
caffeinate -dims .venv/bin/python -m bench.run --mode traditional 2>&1 | tee results/run-traditional.log
```
Expected: 36 progress lines. Any `err=` above 1 % will show up as "Invalid" in the matrix; note it in the README rather than hiding it.

- [ ] **Step 2: eBPF run**

```bash
cluster/up.sh ebpf
caffeinate -dims .venv/bin/python -m bench.run --mode ebpf 2>&1 | tee results/run-ebpf.log
```
Expected: 36 progress lines.

- [ ] **Step 3: Analyze**

```bash
.venv/bin/python -m bench.analyze
ls results/raw/traditional | wc -l; ls results/raw/ebpf | wc -l
```
Expected: 36 and 36 files. `results/decision_matrix.md` has 12 rows and no "Missing data".

- [ ] **Step 4: Write `README.md`**

Use exactly these sections. The findings text comes from `results/decision_matrix.md` and `results/summary.csv`. Quote the numbers, and don't overclaim beyond them.

```markdown
# eBPF vs Traditional Kubernetes Networking Under Varying Workloads

Cloud architecture case study: *when* does eBPF networking (Cilium, kube-proxy replacement)
beat traditional kube-proxy/iptables networking for Kubernetes microservices?

## Setup
- 3-node kind cluster per mode (control-plane, client worker, server worker), one at a time.
- Traditional: kindnet + kube-proxy iptables. eBPF: Cilium, kubeProxyReplacement=true.
- Workload: fortio → frontend (nginx proxy) → backend (nginx), each hop via ClusterIP.
- Loads: low 100 qps/c4, medium 1000 qps/c16, high max/c64, newconn 400 qps/c16 no keepalive.
- Scales: small 3 backends/0 extra Services, medium 15/250, large 30/1000.
- 60 s × 3 repeats per cell. Versions: see results/versions-*.txt.

## Reproduce
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cluster/up.sh traditional && .venv/bin/python -m bench.run --mode traditional
    cluster/up.sh ebpf && .venv/bin/python -m bench.run --mode ebpf
    .venv/bin/python -m bench.analyze

## Results
<embed results/charts/p99_ms.png, cpu_per_kqps.png, actual_qps.png, mem_mib_total.png>
<paste results/decision_matrix.md>

## Answers to the research gap (slide 5)
One line each for low / medium / high workload and increasing Pods, with the measured numbers.

## Architecture decision matrix (slide 8, now evidence-based)
Slide 8's rows next to what the data supports: confirmed, contradicted, or inconclusive.

## Threats to validity
- kind on Docker Desktop: all nodes share one Linux VM; not a real multi-host cloud network.
- Node CPU comes from `docker stats` per node container; kernel softirq work may be attributed unevenly.
- Win rule: ≥10 % median difference AND non-overlapping ranges over 3 repeats; small effects read as ties.
- Frontend→backend uses keepalive; only `newconn` stresses per-connection service translation.
```

- [ ] **Step 5: Commit**

```bash
git add README.md results/
git commit -m "docs: full benchmark results and evidence-based decision matrix

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 6: Tear down**

```bash
for c in $(kind get clusters); do kind delete cluster --name "$c"; done
```
