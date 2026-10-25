# eBPF vs Traditional Kubernetes Networking Under Varying Workloads

Cloud architecture case study: *when* does eBPF networking (Cilium, kube-proxy replacement)
beat traditional kube-proxy/iptables networking for Kubernetes microservices?

## Setup
- 3-node kind cluster per mode (control-plane, client worker, server worker), one at a time.
- Traditional: kindnet + kube-proxy iptables. eBPF: Cilium, kubeProxyReplacement=true.
- Workload: fortio -> frontend (nginx proxy) -> backend (nginx), each hop via ClusterIP.
- Loads: low 100 qps/c4, medium 1000 qps/c16, high max/c64, newconn 400 qps/c16 no keepalive.
- Scales: small 3 backends/0 extra Services, medium 15/250, large 30/1000.
- 60 s x 3 repeats per cell. Versions: see results/versions-*.txt (Cilium running image 1.20.1, Kubernetes server v1.37.0, kind v0.33.0).
- All 72 runs (36 per mode) completed with a 0.00 % error rate, so no cell is marked invalid.

## Reproduce
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cluster/up.sh traditional && .venv/bin/python -m bench.run --mode traditional
    cluster/up.sh ebpf && .venv/bin/python -m bench.run --mode ebpf
    .venv/bin/python -m bench.analyze

## Results
![p99 latency](results/charts/p99_ms.png)
![CPU per 1k req/s](results/charts/cpu_per_kqps.png)
![Throughput](results/charts/actual_qps.png)
![Node memory](results/charts/mem_mib_total.png)

Winner per metric (win = medians differ by >= 10 % and ranges over the 3 repeats do not overlap; otherwise "tie"):

| Scale | Load | Latency p99 (ms) | CPU % per 1k req/s | Node memory (MiB) | Throughput (req/s) | Recommendation |
|---|---|---|---|---|---|---|
| small | low | ebpf | tie | traditional | tie | Trade-off |
| small | medium | ebpf | tie | traditional | tie | Trade-off |
| small | high | tie | traditional | traditional | traditional | Traditional |
| small | newconn | ebpf | tie | traditional | tie | Trade-off |
| medium | low | ebpf | tie | traditional | tie | Trade-off |
| medium | medium | ebpf | ebpf | traditional | tie | Trade-off |
| medium | high | traditional | traditional | traditional | traditional | Traditional |
| medium | newconn | ebpf | ebpf | traditional | tie | Trade-off |
| large | low | tie | tie | traditional | tie | Traditional |
| large | medium | ebpf | ebpf | traditional | tie | Trade-off |
| large | high | traditional | traditional | traditional | traditional | Traditional |
| large | newconn | ebpf | ebpf | traditional | tie | Trade-off |

Per-cell medians are in `results/summary.csv`. Key numbers (traditional vs eBPF, medians):

| Cell | p99 ms | req/s | CPU % per 1k req/s | Memory MiB |
|---|---|---|---|---|
| small / low | 2.85 vs 2.47 | 100 vs 100 | 264.9 vs 298.7 | 1088 vs 2386 |
| small / medium | 2.96 vs 1.94 | 1000 vs 1000 | 43.1 vs 39.3 | 1113 vs 2393 |
| small / high | 2.49 vs 2.70 | 176,027 vs 157,061 | 3.04 vs 3.42 | 1146 vs 2497 |
| small / newconn | 7.82 vs 3.81 | 400 vs 400 | 100.0 vs 94.9 | 1139 vs 2492 |
| large / medium | 2.95 vs 1.90 | 1000 vs 1000 | 45.3 vs 40.4 | 2735 vs 3558 |
| large / high | 1.95 vs 2.27 | 164,801 vs 142,686 | 3.30 vs 3.83 | 2808 vs 3726 |
| large / newconn | 6.25 vs 2.98 | 400 vs 400 | 109.5 vs 96.6 | 2796 vs 3757 |

## Answers to the research gap (slide 5)
- **Low workload (100 qps):** p50 is identical (0.64 vs 0.63 ms small, 0.57 vs 0.57 ms large), and CPU per request and throughput are ties. p99 favours eBPF at small (2.85 vs 2.47 ms, -13 %) and medium (2.83 vs 1.95 ms, -31 %) scale but ties at large (1.79 vs 1.85 ms). Each run has only about 6,000 requests, so p99 rests on roughly 60 samples and is likely noisy; treat the low-load p99 edge as weak, scale-inconsistent evidence rather than a clear win. eBPF costs about 1.3 GiB more node memory (small).
- **Medium workload (1000 qps) and new connections:** eBPF is clearly better on tail latency. p99 is about 35 % lower at 1000 qps (e.g. 2.96 vs 1.94 ms small, 2.95 vs 1.90 ms large). With `newconn`, p99 is about 50 % lower (7.82 vs 3.81 ms small, 6.25 vs 2.98 ms large) and p50 is 3.17 vs 1.81 ms (small). CPU per 1k req/s is lower for eBPF at medium/large scale (e.g. 46.2 vs 38.2 at medium/medium), a tie at small scale.
- **High workload (max qps, c64):** traditional wins on throughput in all three scales: 176,027 vs 157,061 req/s (-10.8 % for eBPF, small), 177,295 vs 147,456 (-16.8 %, medium), 164,801 vs 142,686 (-13.4 %, large). p99 is a tie at small (2.49 vs 2.70 ms) and traditional is better at medium (1.87 vs 2.21 ms, eBPF +17.9 %) and large (1.95 vs 2.27 ms, eBPF +16.6 %). eBPF used more CPU per 1k req/s (3.42 vs 3.04 small) because it delivered fewer requests on the same saturated CPU.
- **Increasing Pods/Services (3 -> 30 backends, 0 -> 1000 extra Services):** within this range neither datapath showed latency degradation. p99 at 1000 qps stays near 2.9-3.0 ms (traditional) and 1.9 ms (eBPF) across scales; newconn p99 does not grow with Service count either (traditional 7.82, 6.16, 6.25 ms). Node memory grows with scale in both modes (low load: traditional 1088 -> 2667 MiB, eBPF 2386 -> 3537 MiB), and eBPF's memory gap to traditional narrows from about 1.3 GiB to about 0.9 GiB. The expected O(n) iptables rule-traversal penalty did not show up in latency (including newconn) at 1000 Services; it may need far more Services or many more Pods. Other metrics did change with scale, in both modes: peak (`high`) throughput fell from small to large by 6.4 % for traditional (176,027 -> 164,801 req/s) and 9.2 % for eBPF (157,061 -> 142,686 req/s), so that drop is not an iptables-specific penalty, and low-load CPU per 1k req/s rose (traditional 264.9 -> 328.0, eBPF 298.7 -> 335.8).

## Architecture decision matrix (slide 8, now evidence-based)
| Slide 8 row | Verdict | Evidence |
|---|---|---|
| Extremely low latency -> eBPF | Partly confirmed, partly contradicted | At low load p50 is identical (0.57-0.64 ms); the p99 edge for eBPF (small, medium scale; tie at large) is weak evidence given about 6,000 requests per run. At 1000 qps and newconn, eBPF p99 is 35-50 % lower (confirmed). At `high`, p99 is a tie at small and 17-18 % worse for eBPF at medium and large, which the matrix counts as traditional wins (contradicted). |
| Heavy traffic -> eBPF | Contradicted | At max load traditional delivers 12-20 % more req/s in every scale; eBPF is 10-17 % lower. |
| Small / low-load cluster -> Traditional may be sufficient | Mostly confirmed | Traditional uses about 1.3 GiB less memory; CPU per request ties at low load. But at small scale eBPF already gives lower p99 under medium load and newconn, so the latency argument for traditional does not hold. Only the resource argument holds in the data (simplicity was not measured). |
| Resource-constrained nodes -> eBPF may be advantageous | Contradicted (memory); mixed (CPU) | Traditional uses less memory in all 12 cells (eBPF uses 0.8-1.3 GiB more). The cause was not measured (only docker-stats node totals); the Cilium agent and eBPF maps are a hypothesis. CPU per request: at medium load eBPF is equal or better; at low load it is 2-13 % higher (counted as a tie); at `high` it is worse in all three scales (3.42 vs 3.04, 3.67 vs 3.10, 3.83 vs 3.30 % per 1k req/s, +12 to +18 %), reflecting its lower throughput on a saturated VM. |
| Workload-specific behavior -> Depends on benchmark | Confirmed | The matrix gives Traditional for `high` and for large/low, and Trade-off for the other eight cells (eBPF better on latency at medium load and newconn and, weakly, at low load in small/medium scale; worse on memory). No single datapath wins everywhere. |

Throughput at `low`, `medium` and `newconn` is rate-limited by the load generator, so it is a tie by construction; only `high` discriminates.

## Threats to validity
- kind on Docker Desktop: all nodes share one Linux VM; not a real multi-host cloud network.
- Node CPU comes from `docker stats` per node container; kernel softirq work may be attributed unevenly.
- Win rule: >= 10 % median difference AND non-overlapping ranges over 3 repeats; small effects read as ties.
- Frontend->backend uses keepalive; only `newconn` stresses per-connection service translation.
- The `high` load saturates the whole Docker VM (about 540 % of 600 % CPU in both modes), so CPU is capped there and throughput is the discriminating metric; CPU per kqps at `high` mostly restates throughput.
- Cilium was not version-pinned: the deployed version is whatever `results/versions-ebpf.txt` records (cilium-cli v0.20.1, default image v1.20.1; a newer stable v1.20.4 existed). Other versions may behave differently.
- Only 3 repeats per cell, 60 s each, on one laptop with an arm64 Docker Desktop VM. Results may not transfer to x86, bare metal or a real cloud.
- fortio histogram resolution is 1 ms (fortio's default `-r 0.001`; not stored in the committed JSON); percentiles are linearly interpolated within 1 ms buckets, so sub-millisecond differences (all p50s, and the low-load p99 edges at small/medium scale) are not resolvable. The medium-load and newconn p99 differences cross bucket boundaries and stand. A re-run could use `-r 0.0001`.
- Cilium's default install runs a `cilium-envoy` DaemonSet on all 3 nodes (see `results/up-ebpf.log`), which adds to eBPF node memory and is part of the memory gap.
- The two modes ran sequentially (traditional first, then eBPF), not interleaved, so slow drift in the laptop's thermal/background state is a possible confound.
- fortio runs inside the cluster on a separate node, so measurements include the client node's datapath as well as the server's.
