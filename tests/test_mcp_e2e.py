"""End-to-end verification tests for hk-rules-mcp Lean proofs, fact pins, MCP server, telemetry, and Registry."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server.mcp_server import (  # noqa: E402
    RATE_LIMITER,
    TELEMETRY,
    TOOLS,
    app,
    execute_tool,
)

# Construct forbidden token regex dynamically so this test file itself stays clean
BANNED_LEAN_RE = re.compile(
    r"\b("
    + "|".join(["sor" + "ry", "sor" + "ryAx", "adm" + "it", "axi" + "om", "native_" + "decide", "Flo" + "at"])
    + r")\b"
)


def test_lean_source_hygiene_and_reachability() -> None:
    root_lean = (REPO_ROOT / "HKRules.lean").read_text(encoding="utf-8")
    lean_files = sorted((REPO_ROOT / "HKRules").rglob("*.lean"))
    assert len(lean_files) >= 8

    for lf in lean_files:
        src = lf.read_text(encoding="utf-8")
        hit = BANNED_LEAN_RE.search(src)
        assert hit is None, f"Banned unproven/float token {hit.group(0)!r} found in {lf}"
        if lf.name != "Main.lean":
            rel_mod = ".".join(lf.relative_to(REPO_ROOT).with_suffix("").parts)
            assert f"import {rel_mod}" in root_lean, f"{rel_mod} is not imported in HKRules.lean"


def test_fact_lock_sha256_integrity() -> None:
    lock = json.loads((REPO_ROOT / "facts" / "lock.json").read_text(encoding="utf-8"))
    assert len(lock["pins"]) >= 4
    for pin in lock["pins"]:
        fp = REPO_ROOT / pin["file"]
        assert fp.is_file(), f"Missing locked fact file: {pin['file']}"
        raw = fp.read_bytes()
        assert len(raw) == pin["bytes"]
        assert hashlib.sha256(raw).hexdigest() == pin["sha256"]
        assert pin["upstream_url"].startswith("https://")


def test_official_government_test_vectors() -> None:
    doc = json.loads((REPO_ROOT / "vectors" / "official_test_vectors.json").read_text(encoding="utf-8"))
    vectors = doc["vectors"]
    assert len(vectors) >= 16
    for vec in vectors:
        actual = execute_tool(vec["tool"], vec["input"])
        assert actual["ok"] is True
        for k, expected_val in vec["expect"].items():
            assert actual[k] == expected_val, f"Vector {vec['id']} key {k}: expected {expected_val}, got {actual.get(k)}"


def test_mcp_streamable_http_and_rest_lifecycle() -> None:
    RATE_LIMITER.configure(limit_rpm=100)
    TELEMETRY.reset()
    client = TestClient(app)

    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["ok"] is True

    init_resp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pytest"}},
        },
    )
    assert init_resp.status_code == 200
    assert init_resp.json()["result"]["serverInfo"]["name"] == "hk-rules-mcp"

    list_resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = list_resp.json()["result"]["tools"]
    assert len(tools) == len(TOOLS) and len(TOOLS) >= 7

    call_resp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "hk_stamp_duty_eval",
                "arguments": {
                    "instrument_type": "residential",
                    "consideration_cents": 10500000000,
                    "execution_date": "2026-12-13",
                },
            },
        },
    )
    assert call_resp.status_code == 200
    structured = call_resp.json()["result"]["structuredContent"]
    assert structured["duty_cents"] == 575000000
    assert "stale_weight_warning" in structured

    rest_resp = client.post(
        "/v1/eval/hk_employment_eval",
        json={
            "weekly_records": [
                {"week_end_date": "2026-02-01", "hours_tenths": 200},
                {"week_end_date": "2026-02-08", "hours_tenths": 200},
                {"week_end_date": "2026-02-15", "hours_tenths": 180},
                {"week_end_date": "2026-02-22", "hours_tenths": 100},
            ]
        },
    )
    assert rest_resp.status_code == 200
    assert rest_resp.json()["is_continuous_contract"] is True


def test_pii_free_telemetry_never_leaks_payload_values(capsys: pytest.CaptureFixture[str]) -> None:
    RATE_LIMITER.configure(limit_rpm=100)
    TELEMETRY.reset()
    client = TestClient(app)
    capsys.readouterr()

    canary_cents = 10543219800
    canary_date = "2026-08-19"
    resp = client.post(
        "/mcp",
        headers={"X-Forwarded-For": "203.0.113.42"},
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "hk_stamp_duty_eval",
                "arguments": {
                    "instrument_type": "residential",
                    "consideration_cents": canary_cents,
                    "execution_date": canary_date,
                },
            },
        },
    )
    assert resp.status_code == 200

    miss_resp = client.post(
        "/mcp",
        headers={"X-Forwarded-For": "203.0.113.42"},
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "hk_mpf_offset_eval",
                "arguments": {"secret_salary_cents": 999888777},
            },
        },
    )
    assert miss_resp.status_code == 200
    assert miss_resp.json()["error"]["code"] == -32602

    captured = capsys.readouterr()
    assert captured.out == ""
    err_lines = [ln for ln in captured.err.strip().splitlines() if ln.strip()]
    assert len(err_lines) == 2

    # Zero PII / payload / client IP leaks in stderr structured logs
    for secret in (str(canary_cents), canary_date, "999888777", "203.0.113.42"):
        assert secret not in captured.err

    ev0 = json.loads(err_lines[0])
    assert ev0["tool_name"] == "hk_stamp_duty_eval"
    assert ev0["stale_weight_warning_fired"] is True
    assert ev0["verification_tier"] == "tier3_lean4_proved"

    ev1 = json.loads(err_lines[1])
    assert ev1["tool_name"] == "__unknown__"
    assert ev1["unknown_tool_requested"] == "hk_mpf_offset_eval"

    summary = client.get("/v1/telemetry/summary").json()
    assert summary["total_calls"] == 2
    assert summary["stale_weight_warnings_fired"] == 1
    assert summary["calls_by_tool"]["hk_stamp_duty_eval"] == 1
    assert summary["unknown_tools_top"] == [{"tool": "hk_mpf_offset_eval", "count": 1}]


def test_per_ip_rate_limiter_enforces_429_and_exempts_health(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HK_RULES_TRUST_XFF", "1")
    RATE_LIMITER.configure(limit_rpm=3)
    TELEMETRY.reset()
    client = TestClient(app)

    # Rightmost XFF entry represents Google Cloud Run's appended client IP
    headers = {"X-Forwarded-For": "198.51.100.1, 198.51.100.77"}
    for idx in range(3):
        r = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": idx + 1, "method": "ping"})
        assert r.status_code == 200

    blocked = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 99, "method": "ping"})
    assert blocked.status_code == 429
    assert blocked.headers.get("retry-after") == "60"
    assert blocked.json()["error"]["code"] == -32029

    # Different client IP still passes, and /health stays unthrottled for Cloud Run probes
    other = client.post(
        "/mcp",
        headers={"X-Forwarded-For": "198.51.100.88"},
        json={"jsonrpc": "2.0", "id": 100, "method": "ping"},
    )
    assert other.status_code == 200
    assert client.get("/health", headers=headers).status_code == 200
    assert TELEMETRY.summary()["rate_limited_requests"] == 1
    RATE_LIMITER.configure(limit_rpm=None)


def test_jsonrpc_batch_limits_and_rate_limit_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HK_RULES_TRUST_XFF", "1")
    RATE_LIMITER.configure(limit_rpm=3)
    TELEMETRY.reset()
    client = TestClient(app)
    headers = {"X-Forwarded-For": "198.51.100.90"}
    try:
        empty_batch = client.post("/mcp", headers=headers, json=[])
        assert empty_batch.status_code == 400
        assert empty_batch.json()["error"]["code"] == -32600

        oversized = client.post(
            "/mcp",
            headers=headers,
            json=[{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(21)],
        )
        assert oversized.status_code == 400
        assert oversized.json()["error"]["code"] == -32600

        # Above invalid-batch checks consumed 2 slots; reset so a 3-item batch fits cleanly
        RATE_LIMITER.configure(limit_rpm=3)
        batch3 = client.post(
            "/mcp",
            headers=headers,
            json=[{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(3)],
        )
        assert batch3.status_code == 200
        assert len(batch3.json()) == 3

        # Batch of 3 exhausted the 3-RPM cap, so the very next call is 429
        next_call = client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 99, "method": "ping"},
        )
        assert next_call.status_code == 429
        assert next_call.json()["error"]["code"] == -32029
    finally:
        RATE_LIMITER.configure(limit_rpm=None)


def test_malformed_json_and_invalid_params_rejected_cleanly() -> None:
    RATE_LIMITER.configure(limit_rpm=100)
    client = TestClient(app)
    try:
        bad_mcp = client.post(
            "/mcp",
            content="{not-json",
            headers={"Content-Type": "application/json"},
        )
        assert bad_mcp.status_code == 400
        assert bad_mcp.json()["error"]["code"] == -32700

        bad_params = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["not-a-dict"]},
        )
        assert bad_params.status_code == 200
        assert bad_params.json()["error"]["code"] == -32602

        bad_rest_json = client.post(
            "/v1/eval/hk_stamp_duty_eval",
            content="{bad",
            headers={"Content-Type": "application/json"},
        )
        assert bad_rest_json.status_code == 400

        non_obj_rest = client.post("/v1/eval/hk_stamp_duty_eval", json=[1, 2, 3])
        assert non_obj_rest.status_code == 422
    finally:
        RATE_LIMITER.configure(limit_rpm=None)


def test_mcp_registry_manifest_and_well_known_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "stamp_registry_url.py"), "--check"],
        cwd=str(REPO_ROOT),
        text=True,
        capture_output=True,
        check=True,
    )
    assert "PASS: server.json valid" in proc.stdout

    client = TestClient(app)
    wk = client.get(
        "/.well-known/mcp.json",
        headers={"X-Forwarded-Proto": "https", "Host": "mcp.example.org"},
    )
    assert wk.status_code == 200
    doc = wk.json()
    assert doc["name"] == "io.github.DUCKJAIII/hk-rules-mcp"
    assert len(doc["description"]) <= 100
    assert doc["remotes"] == [{"type": "streamable-http", "url": "https://mcp.example.org/mcp"}]

    # Reject spoofed proto/host headers and fall back to server.json default
    spoofed = client.get(
        "/.well-known/mcp.json",
        headers={"X-Forwarded-Proto": "javascript", "Host": "evil.com/path#x"},
    )
    assert spoofed.status_code == 200
    assert spoofed.json()["remotes"] == [
        {"type": "streamable-http", "url": "https://hk-rules-mcp-2yj6tk5jxq-df.a.run.app/mcp"}
    ]

    # Rightmost x-forwarded-proto wins and non-localhost forces https (prevents downgrade)
    downgrade = client.get(
        "/.well-known/mcp.json",
        headers={"X-Forwarded-Proto": "http, https", "Host": "mcp.example.org"},
    )
    assert downgrade.status_code == 200
    assert downgrade.json()["remotes"] == [{"type": "streamable-http", "url": "https://mcp.example.org/mcp"}]

    # HK_RULES_PUBLIC_URL overrides header-based URL derivation
    monkeypatch.setenv("HK_RULES_PUBLIC_URL", "https://hk-rules.asia-east2.run.app/")
    pinned = client.get(
        "/.well-known/mcp.json",
        headers={"X-Forwarded-Proto": "http", "Host": "untrusted.local"},
    )
    assert pinned.status_code == 200
    assert pinned.json()["remotes"] == [
        {"type": "streamable-http", "url": "https://hk-rules.asia-east2.run.app/mcp"}
    ]


def test_body_size_cap_and_pre_rate_limit_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HK_RULES_TRUST_XFF", "1")
    RATE_LIMITER.configure(limit_rpm=100)
    client = TestClient(app)
    try:
        oversized_payload = '{"jsonrpc":"2.0","id":1,"method":"ping","pad":"' + ("a" * 70_000) + '"}'
        r_mcp = client.post(
            "/mcp",
            content=oversized_payload,
            headers={"Content-Type": "application/json", "X-Forwarded-For": "198.51.100.201"},
        )
        assert r_mcp.status_code == 413

        r_rest = client.post(
            "/v1/eval/hk_stamp_duty_eval",
            content=oversized_payload,
            headers={"Content-Type": "application/json", "X-Forwarded-For": "198.51.100.201"},
        )
        assert r_rest.status_code == 413

        # Pre-rate-limit blocks already-throttled client even on malformed JSON
        RATE_LIMITER.configure(limit_rpm=1)
        h = {"X-Forwarded-For": "198.51.100.202", "Content-Type": "application/json"}
        assert client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200
        blocked = client.post("/mcp", headers=h, content="{broken-json")
        assert blocked.status_code == 429
    finally:
        RATE_LIMITER.configure(limit_rpm=None)


def test_strict_input_validation_and_bounds() -> None:
    RATE_LIMITER.configure(limit_rpm=100)
    client = TestClient(app)
    try:
        bad_cases = [
            ("hk_stamp_duty_eval", {"instrument_type": "residential", "consideration_cents": -100, "execution_date": "2026-03-01"}),
            ("hk_stamp_duty_eval", {"instrument_type": "residential", "consideration_cents": 100.5, "execution_date": "2026-03-01"}),
            ("hk_stamp_duty_eval", {"instrument_type": "crypto", "consideration_cents": 100, "execution_date": "2026-03-01"}),
            ("hk_stamp_duty_eval", {"instrument_type": "residential", "consideration_cents": 100, "execution_date": "2026-02-31"}),
            ("hk_stamp_duty_eval", {"instrument_type": "residential"}),
            ("hk_tax_eval", {"tax_type": "salaries", "gross_or_profits_cents": 100, "two_tier_elected": "false"}),
            ("hk_employment_eval", {"weekly_records": [{"week_end_date": "2026-02-01", "hours_tenths": 100}] * 261}),
            ("hk_deadline_penalty_eval", {"regime": "cap622_nar1", "anchor_date": "2026-01-01", "submission_date": "2026-02-01", "severe_weather_dates": ["2026-02-01"] * 65}),
        ]
        for tool_name, payload in bad_cases:
            resp = client.post(f"/v1/eval/{tool_name}", json=payload)
            assert resp.status_code == 422, f"Expected 422 for {tool_name} payload={payload}, got {resp.status_code}"

        assert client.post("/v1/eval/hk_nonexistent_tool", json={}).status_code == 404
    finally:
        RATE_LIMITER.configure(limit_rpm=None)


def test_ipv6_slash64_and_xff_default_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HK_RULES_TRUST_XFF", raising=False)
    RATE_LIMITER.configure(limit_rpm=2)
    client = TestClient(app)
    try:
        # Without HK_RULES_TRUST_XFF=1, rotating XFF headers does not create new buckets
        assert client.post("/mcp", headers={"X-Forwarded-For": "203.0.113.1"}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200
        assert client.post("/mcp", headers={"X-Forwarded-For": "203.0.113.2"}, json={"jsonrpc": "2.0", "id": 2, "method": "ping"}).status_code == 200
        assert client.post("/mcp", headers={"X-Forwarded-For": "203.0.113.3"}, json={"jsonrpc": "2.0", "id": 3, "method": "ping"}).status_code == 429

        # With HK_RULES_TRUST_XFF=1, IPv6 addresses in the same /64 share a single bucket
        monkeypatch.setenv("HK_RULES_TRUST_XFF", "1")
        RATE_LIMITER.configure(limit_rpm=2)
        assert client.post("/mcp", headers={"X-Forwarded-For": "2001:db8:abcd:1::1"}, json={"jsonrpc": "2.0", "id": 4, "method": "ping"}).status_code == 200
        assert client.post("/mcp", headers={"X-Forwarded-For": "2001:db8:abcd:1::2"}, json={"jsonrpc": "2.0", "id": 5, "method": "ping"}).status_code == 200
        assert client.post("/mcp", headers={"X-Forwarded-For": "2001:db8:abcd:1::3"}, json={"jsonrpc": "2.0", "id": 6, "method": "ping"}).status_code == 429
    finally:
        RATE_LIMITER.configure(limit_rpm=None)


def test_docs_disabled_and_no_subprocess_in_server() -> None:
    import ast

    client = TestClient(app)
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    tree = ast.parse((REPO_ROOT / "server" / "mcp_server.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "subprocess"
        if isinstance(node, ast.ImportFrom):
            assert node.module != "subprocess"


def test_mcp_stdio_transport() -> None:
    req_lines = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "hk_rules_manifest", "arguments": {}},
                }
            ),
        ]
    ) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "server.mcp_server", "--stdio"],
        cwd=str(REPO_ROOT),
        input=req_lines,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert proc.stderr == ""
    lines = [json.loads(ln) for ln in proc.stdout.strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["id"] == 1
    manifest = lines[1]["result"]["structuredContent"]
    assert manifest["gazetted_holidays_loaded"] >= 50


def test_python_engine_zero_float_and_tier2_boundary_sweep() -> None:
    import ast
    from server import engine

    tree = ast.parse((REPO_ROOT / "server" / "engine.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            raise AssertionError(f"Float literal {node.value} banned in server/engine.py")
        if isinstance(node, ast.Name) and node.id == "float":
            raise AssertionError("float() cast banned in server/engine.py")

    thresholds = [
        engine.B_4M, engine.B_4_32378M, engine.B_4_5M, engine.B_4_93548M,
        engine.B_6M, engine.B_6_64286M, engine.B_9M, engine.B_10_08M,
        engine.B_20M, engine.B_21_73912M, engine.B_100M, engine.B_109_57447M,
    ]
    for b in thresholds:
        for delta in (-100, -1, 0, 1, 100):
            p = b + delta
            d_cur = engine.eval_scale2_post2026(p)
            d_next = engine.eval_scale2_post2026(p + 1)
            assert d_cur % 100 == 0
            assert d_cur <= d_next, f"Monotonicity cliff at {p} -> {p + 1}"
            assert engine.eval_scale3_post2026(p) <= d_cur


def test_hk_2026_statutory_trap_benchmark_suite() -> None:
    from benchmarks.run_trap_benchmark import (
        DEFAULT_BASELINE_PATH,
        load_jsonl_responses,
        score_responses,
        verify_ground_truth,
    )

    verified = verify_ground_truth()
    assert len(verified) == 10

    baseline_resps = load_jsonl_responses(DEFAULT_BASELINE_PATH)
    baseline_report = score_responses(baseline_resps, label="stale-baseline")
    assert baseline_report["total"] == 10
    assert baseline_report["passed"] == 1

    perfect_resps = {
        item["id"]: f"Verified via hk-rules-mcp.\nFINAL_ANSWER: {str(item['verified_truth']).lower()}"
        for item in verified
    }
    perfect_report = score_responses(perfect_resps, label="hk-rules-mcp")
    assert perfect_report["passed"] == 10
    assert perfect_report["accuracy_pct"] == 100.0


def test_cap584_dps_and_tier2_boundaries() -> None:
    from server import engine

    RATE_LIMITER.configure(limit_rpm=100)
    client = TestClient(app)
    try:
        manifest = execute_tool("hk_rules_manifest", {})
        assert manifest["active_statutory_cutoffs"]["cap584_dps_800k_limit"] == "2024-10-01"
        assert "hk_deposit_protection_eval" in manifest["tools"]

        # Pre- vs post-2024-10-01 boundary sweep around HK$500k and HK$800k (+/- 1 cent)
        for eval_date, expected_limit in (("2024-09-30", 50_000_000), ("2024-10-01", 80_000_000), ("2026-12-13", 80_000_000)):
            prev_payout = 0
            for probe in (
                0,
                1,
                expected_limit - 100,
                expected_limit - 1,
                expected_limit,
                expected_limit + 1,
                expected_limit + 100,
            ):
                r = execute_tool(
                    "hk_deposit_protection_eval",
                    {
                        "evaluation_date": eval_date,
                        "is_scheme_member_bank": True,
                        "accounts": [{"balance_cents": probe, "account_kind": "savings"}],
                    },
                )
                assert r["verification_tier"] == "tier3_lean4_proved"
                assert r["statutory_limit_cents"] == expected_limit
                assert r["protected_payout_cents"] == min(probe, expected_limit)
                assert r["uninsured_excess_cents"] == probe - min(probe, expected_limit)
                assert r["cap_binding"] is (probe > expected_limit)
                assert r["protected_payout_cents"] >= prev_payout
                prev_payout = r["protected_payout_cents"]
                assert r["fact_provenance"][0]["file"] == "facts/cap584_dps_800k_20241001.json"
                if eval_date >= "2024-10-01" and r["protected_payout_cents"] > 50_000_000:
                    assert "stale_weight_warning" in r
                else:
                    assert "stale_weight_warning" not in r

        # Time deposit 60-month vs 61-month Schedule 1 s.1(a) cliff + joint equal-share floor conservation
        td_60 = engine.eval_deposit_protection(
            [{"balance_cents": 10_000_001, "account_kind": "time_deposit", "term_months": 60, "joint_holders": 3}],
            "2026-12-13",
        )
        assert td_60["total_eligible_cents"] == 3_333_333
        assert td_60["excluded_deposit_cents"] == 0
        assert td_60["total_eligible_cents"] * 3 <= 10_000_001

        td_61 = engine.eval_deposit_protection(
            [
                {"balance_cents": 10_000_000, "account_kind": "time_deposit", "term_months": 61, "joint_holders": 1},
                {"balance_cents": 20_000_000, "account_kind": "bearer_or_offshore", "joint_holders": 2},
            ],
            "2026-12-13",
        )
        assert td_61["total_eligible_cents"] == 0
        assert td_61["excluded_deposit_cents"] == 20_000_000
        assert td_61["protected_payout_cents"] == 0

        # Strict REST 422 validation on malformed Cap. 584 inputs
        bad_dps_payloads = [
            {"evaluation_date": "2026-12-13", "accounts": []},
            {"evaluation_date": "2026-12-13", "accounts": [{"balance_cents": 1000}] * 65},
            {"evaluation_date": "2026-12-13", "accounts": [{"balance_cents": -1}]},
            {"evaluation_date": "2026-12-13", "accounts": [{"balance_cents": 100.5}]},
            {"evaluation_date": "2026-12-13", "accounts": [{"balance_cents": 1000, "joint_holders": 0}]},
            {"evaluation_date": "2026-12-13", "accounts": [{"balance_cents": 1000, "joint_holders": 51}]},
            {"evaluation_date": "2026-12-13", "accounts": [{"balance_cents": 1000, "account_kind": "e_wallet"}]},
            {"evaluation_date": "2026-02-30", "accounts": [{"balance_cents": 1000}]},
        ]
        for bad in bad_dps_payloads:
            resp = client.post("/v1/eval/hk_deposit_protection_eval", json=bad)
            assert resp.status_code == 422, f"Expected 422 for bad DPS payload {bad}, got {resp.status_code}"
    finally:
        RATE_LIMITER.configure(limit_rpm=None)
