"""Differential parity oracle comparing pure-Python `server/engine.py` against compiled Lean 4 `hk-rules`.

- On fast Python-only runs (`--fast` / laptops without Lean installed), skips cleanly unless
  `HK_RULES_REQUIRE_LEAN=1` is set.
- Whenever `.lake/build/bin/hk-rules` is present (and in the Lean CI job), asserts 100% cent-for-cent
  and boolean-for-boolean equivalence across all Tier-3 (`tier3_lean4_proved`) rules!
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server import engine  # noqa: E402


def resolve_binary() -> Path:
    override = os.environ.get("HK_RULES_BIN", "").strip()
    if override:
        p = Path(override)
        if p.is_file():
            return p
    candidate = REPO_ROOT / ".lake" / "build" / "bin" / "hk-rules"
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(
        f"Compiled Lean binary not found at {candidate}. Run `lake build` first."
    )


def invoke_lean(args: list[str]) -> dict[str, Any]:
    binary = resolve_binary()
    proc = subprocess.run(
        [str(binary), *args],
        check=True,
        text=True,
        capture_output=True,
        timeout=10,
    )
    return json.loads(proc.stdout)


def _has_lean_binary() -> bool:
    try:
        resolve_binary()
        return True
    except FileNotFoundError:
        if os.environ.get("HK_RULES_REQUIRE_LEAN") == "1":
            raise
        return False


pytestmark = pytest.mark.skipif(
    not _has_lean_binary(),
    reason="Lean binary not built (fast Python-only mode); set HK_RULES_REQUIRE_LEAN=1 in Lean CI.",
)


def test_cap117_python_vs_lean_differential_parity() -> None:
    lean_grid = invoke_lean(["sample-grid"])["stamp_duty_grid"]
    py_grid = engine.emit_boundary_grid()
    assert py_grid == lean_grid

    probe_cents = [
        0, 100, 400_000_000, 400_000_001, 432_378_000, 432_378_001,
        460_000_000, 493_548_000, 664_286_000, 1_008_000_000,
        2_173_912_000, 10_000_000_000, 10_500_000_000, 10_957_447_000, 11_000_000_000,
    ]
    for c in probe_cents:
        for kind in ("residential", "non_residential", "stock", "lease"):
            py_res = engine.eval_stamp(kind, c, "2026-12-13", 2)
            ln_res = invoke_lean(["stamp", kind, str(c), "2026-12-13", "2"])
            assert py_res["duty_cents"] == ln_res["duty_cents"], f"Mismatch on {kind}@{c}"


def test_cap57_468_python_vs_lean_differential_parity() -> None:
    schedules = [
        ([("2026-02-01", 200), ("2026-02-08", 200), ("2026-02-15", 180), ("2026-02-22", 100)], 0),
        ([("2026-02-01", 100), ("2026-02-08", 100), ("2026-02-15", 500), ("2026-02-22", 200)], 0),
        ([("2026-02-01", 100), ("2026-02-08", 100), ("2026-02-15", 500), ("2026-02-22", 200)], 3),
        ([("2026-01-17", 175), ("2026-01-18", 175)], 0),
    ]
    for pairs, prior in schedules:
        recs = [{"week_end_date": d, "hours_tenths": t} for d, t in pairs]
        spec = ",".join(f"{d}:{t}" for d, t in pairs)
        py_res = engine.eval_emp468(recs, prior)
        ln_res = invoke_lean(["emp468", spec, str(prior)])
        assert py_res["week_verdicts"] == ln_res["week_verdicts"]
        assert py_res["is_continuous_contract"] == ln_res["is_continuous_contract"]


def test_tax_nar1_visa_python_vs_lean_differential_parity() -> None:
    for inc in (20_000_000, 60_000_000, 150_000_000, 800_000_000):
        py_s = engine.eval_tax("salaries", inc, 1_800_000, 0, 13_200_000, True)
        ln_s = invoke_lean(["tax", "salaries", str(inc), "1800000", "0", "13200000", "1"])
        assert py_s["tax_payable_cents"] == ln_s["tax_payable_cents"]

        py_p = engine.eval_tax("profits", inc, two_tier=True)
        ln_p = invoke_lean(["tax", "profits", str(inc), "0", "0", "0", "1"])
        assert py_p["tax_payable_cents"] == ln_p["tax_payable_cents"]

    for cat in ("private", "guarantee", "public"):
        for b in range(5):
            assert engine.eval_nar1(cat, b)["fee_cents"] == invoke_lean(["nar1", cat, str(b)])["fee_cents"]

    assert engine.eval_visa("ttps", annual_income_cents=250_000_000)["initial_stay_months"] == invoke_lean(
        ["visa", "ttps", "250000000", "0", "0", "0"]
    )["initial_stay_months"]


def test_cap584_dps_python_vs_lean_differential_parity() -> None:
    scenarios: list[tuple[bool, str, list[dict[str, Any]]]] = [
        # HKMA/HKDPB personal + 2-holder joint combination exceeding HK$800,000 cap
        (
            True,
            "2026-12-13",
            [
                {"balance_cents": 60_000_000, "account_kind": "savings", "term_months": 0, "joint_holders": 1},
                {"balance_cents": 60_000_000, "account_kind": "current", "term_months": 0, "joint_holders": 2},
            ],
        ),
        # >60m time deposit + structured deposit + bearer/offshore excluded vs <=60m time deposit protected
        (
            True,
            "2024-10-01",
            [
                {"balance_cents": 40_000_000, "account_kind": "time_deposit", "term_months": 60, "joint_holders": 1},
                {"balance_cents": 50_000_000, "account_kind": "time_deposit", "term_months": 61, "joint_holders": 1},
                {"balance_cents": 30_000_000, "account_kind": "structured_deposit", "term_months": 0, "joint_holders": 1},
                {"balance_cents": 20_000_000, "account_kind": "bearer_or_offshore", "term_months": 0, "joint_holders": 2},
            ],
        ),
        # Odd-cent joint division across 3 and 7 holders (floor-cent conservation)
        (
            True,
            "2026-12-13",
            [
                {"balance_cents": 100_000_001, "account_kind": "savings", "term_months": 0, "joint_holders": 3},
                {"balance_cents": 100_000_003, "account_kind": "time_deposit", "term_months": 12, "joint_holders": 7},
            ],
        ),
        # Non-Scheme-member institution (restricted licence bank / DTC)
        (
            False,
            "2026-12-13",
            [
                {"balance_cents": 50_000_000, "account_kind": "savings", "term_months": 0, "joint_holders": 1},
                {"balance_cents": 40_000_000, "account_kind": "structured_deposit", "term_months": 0, "joint_holders": 2},
            ],
        ),
        (
            False,
            "2024-09-30",
            [
                {"balance_cents": 30_000_000, "account_kind": "current", "term_months": 0, "joint_holders": 1},
            ],
        ),
    ]

    # Boundary sweeps around HK$500,000 +/- 1 cent and HK$800,000 +/- 1 cent across pre/post 2024-10-01
    for eval_date in ("2024-09-30", "2024-10-01", "2026-12-13"):
        for bal in (
            0,
            1,
            49_999_999,
            50_000_000,
            50_000_001,
            79_999_999,
            80_000_000,
            80_000_001,
        ):
            scenarios.append(
                (
                    True,
                    eval_date,
                    [{"balance_cents": bal, "account_kind": "savings", "term_months": 0, "joint_holders": 1}],
                )
            )

    parity_keys = (
        "rule_id",
        "regime_applied",
        "evaluation_date",
        "is_scheme_member_bank",
        "statutory_limit_cents",
        "statutory_limit_hkd",
        "total_eligible_cents",
        "excluded_deposit_cents",
        "protected_payout_cents",
        "protected_payout_hkd",
        "uninsured_excess_cents",
        "cap_binding",
        "lean_theorems",
    )

    for is_member, eval_date, accounts in scenarios:
        py_res = engine.eval_deposit_protection(accounts, eval_date, is_scheme_member_bank=is_member)
        spec = ",".join(
            f"{a['balance_cents']}:{a['account_kind']}:{a['term_months']}:{a['joint_holders']}"
            for a in accounts
        )
        ln_res = invoke_lean(["dps", "1" if is_member else "0", eval_date, spec])
        for k in parity_keys:
            assert py_res[k] == ln_res[k], f"Mismatch on {k} for ({is_member}, {eval_date}, {accounts}): {py_res[k]} != {ln_res[k]}"
