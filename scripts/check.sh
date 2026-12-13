#!/bin/bash
set -euo pipefail
unset BASH_ENV

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

FAST_ONLY=0
if [ "${1:-}" = "--fast" ]; then
  FAST_ONLY=1
fi

if [ -d "$REPO_DIR/.cache/lean/bin" ]; then
  export PATH="$REPO_DIR/.cache/lean/bin:$PATH"
  export LD_LIBRARY_PATH="$REPO_DIR/.cache/lean/lib/lean:$REPO_DIR/.cache/lean/lib:${LD_LIBRARY_PATH:-}"
fi

T0="$(python3 -c 'import time; print(time.monotonic())')"

if [ "$FAST_ONLY" -eq 0 ]; then
  echo "[1/4] Lean 4.36.0 kernel build & axiom audit..."
  AXIOM_OUT="$(lake build HKRules Checks hk-rules 2>&1)"
  echo "$AXIOM_OUT"
  if echo "$AXIOM_OUT" | grep -E "sorryAx|ofReduceBool|ofReduceNat" >/dev/null; then
    echo "FAIL: Non-kernel or unproven axiom detected in Checks output" >&2
    exit 1
  fi
  export HK_RULES_REQUIRE_LEAN=1
else
  echo "[1/4] --fast mode: skipping Lean 4 build (running zero-Lean Python engine gates)..."
fi

echo "[2/4] Static GitHub Pages, llms.txt, MCP Registry server.json & 10-Prompt Benchmark check..."
python3 scripts/emit_pages.py --check
python3 scripts/stamp_registry_url.py --check
python3 benchmarks/run_trap_benchmark.py --verify-ground-truth

echo "[3/4] Zero-float AST audit, SHA-256 fact lock, telemetry PII check, rate limit & MCP E2E..."
pytest -q tests/test_mcp_e2e.py tests/test_pages_parity.py tests/test_distribution.py

echo "[4/4] Python-vs-Lean differential parity check..."
pytest -q tests/test_lean_parity.py

T1="$(python3 -c 'import time; print(time.monotonic())')"
python3 -c "print(f'ALL GATES PASSED in {float($T1) - float($T0):.2f}s (fast_only={$FAST_ONLY})')"
