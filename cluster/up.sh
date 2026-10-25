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
  cilium status --wait --wait-duration 15m
fi
kubectl wait --for=condition=Ready nodes --all --timeout=180s

mkdir -p "$dir/../results"
{
  echo "mode=$mode"
  kind version
  kubectl version | grep Server
  if [ "$mode" = ebpf ]; then cilium version; fi
} > "$dir/../results/versions-$mode.txt"
