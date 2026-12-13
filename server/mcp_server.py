#!/usr/bin/env python3
"""Stateless MCP (Streamable HTTP + stdio) and REST server for hk-rules-mcp.

Bridges published Hong Kong government fact snapshots (`facts/*.json`, SHA-256 locked)
with the pure-Python integer-cent runtime (`server/engine.py`, differential-verified in CI
against Lean 4.36.0) to return deterministic Proof-Carrying Receipts, PII-free demand
telemetry, bounded per-IP rate limiting, and Official MCP Registry discovery.
"""

from __future__ import annotations

import argparse
import collections
import copy
import datetime as dt
import hashlib
import ipaddress
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from server import engine

REPO_ROOT = Path(__file__).resolve().parent.parent
FACTS_DIR = REPO_ROOT / "facts"
LOCK_PATH = FACTS_DIR / "lock.json"
HOLIDAYS_PATH = FACTS_DIR / "hk_public_holidays.json"
SERVER_JSON_PATH = REPO_ROOT / "server.json"

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "hk-rules-mcp", "version": "0.1.0"}
UNKNOWN_SLUG_RE = re.compile(r"^hk_[a-z0-9_]{2,40}$")
HOST_HEADER_RE = re.compile(r"^[A-Za-z0-9.-]+(?::\d{1,5})?$")
MAX_JSONRPC_BATCH = 20
MAX_REQUEST_BODY_BYTES = 65_536
MAX_WEEKLY_RECORDS = 260
MAX_WEATHER_DATES = 64
MAX_ROLLOVER_DAYS = 90
MAX_INT_BOUND = 10**15
_SERVER_JSON_CACHE: dict[str, Any] | None = None
_LOCK_CACHE: dict[str, Any] | None = None
_HOLIDAYS_CACHE: dict[str, str] | None = None
_CACHE_LOCK = threading.Lock()


class _PayloadTooLargeError(Exception):
    pass


def load_lock() -> dict[str, Any]:
    global _LOCK_CACHE
    with _CACHE_LOCK:
        if _LOCK_CACHE is None:
            _LOCK_CACHE = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        return copy.deepcopy(_LOCK_CACHE)


def load_holidays() -> dict[str, str]:
    global _HOLIDAYS_CACHE
    with _CACHE_LOCK:
        if _HOLIDAYS_CACHE is None:
            doc = json.loads(HOLIDAYS_PATH.read_text(encoding="utf-8"))
            _HOLIDAYS_CACHE = {row["date"]: row["summary"] for row in doc["holidays"]}
        return dict(_HOLIDAYS_CACHE)


def fact_pin_for(rel_file: str) -> dict[str, Any]:
    lock = load_lock()
    for item in lock["pins"]:
        if item["file"] == rel_file:
            return item
    raise KeyError(f"Missing fact pin for {rel_file}")


TOOLS: list[dict[str, Any]] = [
    {
        "name": "hk_stamp_duty_eval",
        "description": (
            "Deterministic Hong Kong Cap. 117 Stamp Duty calculator backed by Lean 4 proofs. "
            "Enforces the 26 Feb 2026 Scale 1/2 (residential up to 6.5% over HK$100M) and Scale 3 "
            "(non-residential up to 4.25%) marginal-relief notches, HK$1 ceiling rounding, lease tiers, "
            "and 0.1% + HK$5 stock transfers. Call instead of estimating from pretraining memory to prevent "
            "stale pre-2026 bracket errors."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "instrument_type": {
                    "type": "string",
                    "enum": ["residential", "non_residential", "stock", "lease"],
                    "description": "Cap. 117 instrument category.",
                },
                "consideration_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Consideration or rent basis in exact HK cents (e.g. HK$4,600,000 = 460000000).",
                },
                "execution_date": {
                    "type": "string",
                    "description": "Execution date in YYYY-MM-DD (routes pre- vs post-2026-02-26 regimes).",
                },
                "secondary_cents_or_band": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "For stock: net-asset value in cents; for lease: band (0=uncertain, 1=<=1yr, 2=1..3yrs, 3=>3yrs).",
                },
            },
            "required": ["instrument_type", "consideration_cents", "execution_date"],
        },
    },
    {
        "name": "hk_employment_eval",
        "description": (
            "Deterministic Hong Kong Cap. 57 'Continuous Contract' evaluator implementing the "
            "18 Jan 2026 '468' Rule (17.0h/week or 68.0h across a 4-week rolling window), the Labour Dept "
            "Note 1 first-3-weeks exclusion on new hires, and non-retrospective pre-2026-01-18 ('418') straddle weeks."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "weekly_records": {
                    "type": "array",
                    "description": "Chronological weeks with week_end_date (YYYY-MM-DD) and hours_tenths (17.5h = 175).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "week_end_date": {"type": "string"},
                            "hours_tenths": {"type": "integer", "minimum": 0},
                        },
                        "required": ["week_end_date", "hours_tenths"],
                    },
                },
                "prior_employment_weeks": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Number of weeks already employed by the same employer prior to weekly_records[0].",
                },
            },
            "required": ["weekly_records"],
        },
    },
    {
        "name": "hk_severance_lsp_eval",
        "description": (
            "Deterministic Hong Kong Cap. 57 Severance Payment (SP) & Long Service Payment (LSP) calculator "
            "implementing the 1 May 2025 MPF offsetting abolition two-tranche regime. Enforces the HK$22,500 "
            "monthly wage cap (HK$15,000/year two-thirds ceiling), HK$390,000 aggregate cap with excess deducted "
            "from the post-transition portion, and strict ERMC (pre-transition only) vs ERVC/gratuity offset isolation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "payment_type": {
                    "type": "string",
                    "enum": ["sp", "lsp"],
                    "description": "Cap. 57 entitlement category: Severance Payment ('sp') or Long Service Payment ('lsp').",
                },
                "termination_date": {
                    "type": "string",
                    "description": "Employment termination date in YYYY-MM-DD (routes pre- vs post-2025-05-01 regimes).",
                },
                "commencement_date": {
                    "type": "string",
                    "description": "Optional commencement date in YYYY-MM-DD (derives pre/post service when explicit years/days omitted).",
                },
                "pre_transition_monthly_wage_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Last full month's wages (or 12-month average) immediately preceding 2025-05-01 in HK cents (capped at HK$22,500 = 2250000).",
                },
                "termination_monthly_wage_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Last full month's wages (or 12-month average) immediately preceding termination in HK cents (capped at HK$22,500 = 2250000).",
                },
                "pre_transition_years": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Complete reckonable years of service before 2025-05-01.",
                },
                "pre_transition_days": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 365,
                    "description": "Incomplete-year pro-rata days of service before 2025-05-01 (0..365).",
                },
                "post_transition_years": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Complete reckonable years of service on or after 2025-05-01.",
                },
                "post_transition_days": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 365,
                    "description": "Incomplete-year pro-rata days of service on or after 2025-05-01 (0..365).",
                },
                "employer_mandatory_mpf_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Accrued benefits from employer's mandatory MPF contributions (ERMC) in HK cents (offsets pre-transition portion only).",
                },
                "employer_voluntary_mpf_or_gratuity_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Accrued benefits from employer's voluntary MPF contributions (ERVC) or years-of-service gratuities in HK cents (offsets both portions).",
                },
            },
            "required": ["termination_date", "termination_monthly_wage_cents"],
        },
    },
    {
        "name": "hk_tax_eval",
        "description": (
            "Deterministic Hong Kong 2025/26 & 2026/27 Salaries Tax and Corporate Profits Tax calculator "
            "from published IRD schedules. Computes lower-of progressive (2%-17%) vs two-tiered standard rate "
            "(15%/16%), HK$18,000 mandatory MPF deduction cap, and two-tiered Profits Tax (8.25% first HK$2M / 16.5% excess)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "tax_type": {
                    "type": "string",
                    "enum": ["salaries", "profits_corp"],
                },
                "gross_or_profits_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Annual gross employment income or assessable corporate profits in exact HK cents.",
                },
                "mpf_paid_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Mandatory employee MPF contributions paid in cents (capped at HK$18,000 = 1800000).",
                },
                "other_deductions_cents": {
                    "type": "integer",
                    "minimum": 0,
                },
                "allowances_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Total personal/married/child/parent allowances in cents (e.g. basic HK$132,000 = 13200000).",
                },
                "two_tier_elected": {
                    "type": "boolean",
                    "description": "For profits_corp: whether connected-entity two-tiered 8.25% election applies.",
                },
            },
            "required": ["tax_type", "gross_or_profits_cents"],
        },
    },
    {
        "name": "hk_visa_eval",
        "description": (
            "Deterministic Hong Kong Immigration Department (ImmD) eligibility evaluator for the enhanced "
            "QMAS 12-criterion General Points Test (6-of-12 minimum threshold) and Top Talent Pass Scheme "
            "(TTPS Category A HK$2.5M 36-month stay vs Categories B & C 24-month stay)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scheme": {"type": "string", "enum": ["qmas", "ttps"]},
                "annual_income_cents": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "For TTPS: pre-application 12-month taxable income in HK cents.",
                },
                "has_eligible_uni_bachelor": {"type": "boolean"},
                "graduated_within_5_years": {"type": "boolean"},
                "work_experience_years": {"type": "integer", "minimum": 0},
                "qmas_prerequisites_all_met": {
                    "type": "boolean",
                    "description": "For QMAS: age >=18, bachelor degree, clean record, and financial self-sufficiency.",
                },
                "qmas_criteria_flags": {
                    "type": "array",
                    "description": "For QMAS: list of up to 12 booleans corresponding to GPT Criteria (1)..(12).",
                    "items": {"type": "boolean"},
                },
            },
            "required": ["scheme"],
        },
    },
    {
        "name": "hk_deadline_penalty_eval",
        "description": (
            "Deterministic Hong Kong statutory filing deadline & late-fee evaluator bound to live DATA.GOV.HK "
            "(1823) gazetted public holidays (2025-2027). Enforces Cap. 622 Form NAR1 escalating fee tiers "
            "(HK$105 to HK$3,480 / HK$4,800) including the NAR1 Saturday non-extension trap, and Cap. 117 "
            "30-day stamping deadline rollovers across Sundays, public holidays, and T8/Black Rainstorm closures."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "regime": {
                    "type": "string",
                    "enum": ["cap622_nar1", "cap117_stamping_30d"],
                },
                "anchor_date": {
                    "type": "string",
                    "description": "Return date (NAR1) or instrument execution date (stamping) in YYYY-MM-DD.",
                },
                "submission_date": {
                    "type": "string",
                    "description": "Actual or planned delivery date in YYYY-MM-DD.",
                },
                "company_category": {
                    "type": "string",
                    "enum": ["private", "guarantee", "public"],
                },
                "severe_weather_dates": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional ISO dates with HKO Gale (T8+) or Black Rainstorm warnings.",
                },
            },
            "required": ["regime", "anchor_date", "submission_date"],
        },
    },
    {
        "name": "hk_rules_manifest",
        "description": (
            "Returns active Hong Kong statutory effective-date cutoffs, verified Lean 4 theorem inventory, "
            "and SHA-256 provenance pins for live DATA.GOV.HK datasets."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
]

KNOWN_TOOL_NAMES: frozenset[str] = frozenset(t["name"] for t in TOOLS)


def _normalize_client_ip(raw_ip: str) -> str:
    ip_str = raw_ip.strip()
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return ip_str
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        net = ipaddress.ip_network(f"{addr}/64", strict=False)
        return str(net.network_address)
    return str(addr)


class SlidingWindowRateLimiter:
    """Bounded per-IP sliding-window rate limiter using salted hashed keys (zero raw IPs stored)."""

    WINDOW_NS = 60_000_000_000

    def __init__(self, max_tracked_keys: int = 4096) -> None:
        self.max_tracked_keys = max_tracked_keys
        self._limit_override: int | None = None
        self._salt = secrets.token_bytes(16)
        self._lock = threading.Lock()
        self._buckets: collections.OrderedDict[str, collections.deque[int]] = collections.OrderedDict()

    def current_limit_rpm(self) -> int:
        if self._limit_override is not None:
            return self._limit_override
        return int(os.environ.get("HK_RULES_RATE_LIMIT_RPM", "60"))

    def configure(self, limit_rpm: int | None = None) -> None:
        with self._lock:
            self._limit_override = limit_rpm
            self._buckets.clear()

    def allow(self, client_ip: str, cost: int = 1) -> bool:
        limit = self.current_limit_rpm()
        if limit <= 0:
            return True
        cost = max(1, cost)
        now_ns = time.monotonic_ns()
        cutoff_ns = now_ns - self.WINDOW_NS
        norm_ip = _normalize_client_ip(client_ip)
        hashed_key = hashlib.sha256(self._salt + norm_ip.encode("utf-8")).hexdigest()[:16]

        with self._lock:
            q = self._buckets.get(hashed_key)
            if q is None:
                if len(self._buckets) >= self.max_tracked_keys:
                    self._buckets.popitem(last=False)
                q = collections.deque()
                self._buckets[hashed_key] = q
            else:
                self._buckets.move_to_end(hashed_key)
                while q and q[0] <= cutoff_ns:
                    q.popleft()

            if len(q) + cost > limit:
                return False
            q.extend([now_ns] * cost)
            return True


class TelemetryStore:
    """PII-free demand radar recording ONLY tool names, tiers, trap warnings, and bounded unknown misses."""

    MAX_UNKNOWN_SLUGS = 64
    RATE_LIMIT_LOG_INTERVAL_NS = 60_000_000_000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.total_calls: int = 0
            self.stale_weight_warnings_fired: int = 0
            self.rate_limited_requests: int = 0
            self._last_rl_log_ns: int = 0
            self._suppressed_rl_logs: int = 0
            self.calls_by_tool: dict[str, int] = {t["name"]: 0 for t in TOOLS}
            self.unknown_tools_requested: collections.OrderedDict[str, int] = collections.OrderedDict()

    def record_rate_limited(self, transport: str) -> None:
        now_ns = time.monotonic_ns()
        emit_event: dict[str, Any] | None = None
        with self._lock:
            self.rate_limited_requests += 1
            if self._stderr_enabled(transport):
                if self._last_rl_log_ns == 0 or (now_ns - self._last_rl_log_ns) >= self.RATE_LIMIT_LOG_INTERVAL_NS:
                    emit_event = {
                        "event": "hk_rules_mcp_rate_limited",
                        "transport": transport,
                        "limit_rpm": RATE_LIMITER.current_limit_rpm(),
                        "suppressed_since_last": self._suppressed_rl_logs,
                    }
                    self._last_rl_log_ns = now_ns
                    self._suppressed_rl_logs = 0
                else:
                    self._suppressed_rl_logs += 1
        if emit_event is not None:
            sys.stderr.write(json.dumps(emit_event, separators=(",", ":")) + "\n")
            sys.stderr.flush()

    def _stderr_enabled(self, transport: str) -> bool:
        flag = os.environ.get("HK_RULES_TELEMETRY", "").strip()
        if flag == "0":
            return False
        if flag == "1":
            return True
        return transport != "stdio"

    def record_call(
        self,
        *,
        transport: str,
        requested_tool: str,
        result_payload: dict[str, Any] | None,
        ok: bool,
        latency_ms: int,
    ) -> None:
        stale_fired = bool(result_payload and "stale_weight_warning" in result_payload)
        emit_stderr = self._stderr_enabled(transport)
        with self._lock:
            self.total_calls += 1
            if requested_tool in KNOWN_TOOL_NAMES:
                tool_name = requested_tool
                unknown_slug: str | None = None
                self.calls_by_tool[tool_name] = self.calls_by_tool.get(tool_name, 0) + 1
            else:
                tool_name = "__unknown__"
                candidate = requested_tool.strip()
                if UNKNOWN_SLUG_RE.fullmatch(candidate):
                    unknown_slug = candidate
                    if candidate in self.unknown_tools_requested:
                        self.unknown_tools_requested[candidate] += 1
                        self.unknown_tools_requested.move_to_end(candidate)
                    else:
                        if len(self.unknown_tools_requested) >= self.MAX_UNKNOWN_SLUGS:
                            self.unknown_tools_requested.popitem(last=False)
                        self.unknown_tools_requested[candidate] = 1
                else:
                    unknown_slug = "__other__"

            if stale_fired:
                self.stale_weight_warnings_fired += 1

        if emit_stderr:
            event = {
                "event": "hk_rules_mcp_call",
                "transport": transport,
                "tool_name": tool_name,
                "unknown_tool_requested": unknown_slug,
                "verification_tier": result_payload.get("verification_tier") if result_payload else None,
                "regime_applied": result_payload.get("regime_applied") if result_payload else None,
                "stale_weight_warning_fired": stale_fired,
                "ok": ok,
                "latency_ms": latency_ms,
            }
            sys.stderr.write(json.dumps(event, separators=(",", ":")) + "\n")
            sys.stderr.flush()

    def summary(self) -> dict[str, Any]:
        with self._lock:
            top_unknown = sorted(
                self.unknown_tools_requested.items(),
                key=lambda kv: (-kv[1], kv[0]),
            )[:20]
            return {
                "ok": True,
                "pii_policy": "zero_payload_values_recorded",
                "total_calls": self.total_calls,
                "stale_weight_warnings_fired": self.stale_weight_warnings_fired,
                "rate_limited_requests": self.rate_limited_requests,
                "rate_limit_rpm": RATE_LIMITER.current_limit_rpm(),
                "calls_by_tool": dict(self.calls_by_tool),
                "unknown_tools_top": [{"tool": k, "count": v} for k, v in top_unknown],
            }


RATE_LIMITER = SlidingWindowRateLimiter()
TELEMETRY = TelemetryStore()


def extract_client_ip(request: Request) -> str:
    if os.environ.get("HK_RULES_TRUST_XFF", "0").strip() == "1":
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            if parts:
                # Google Cloud Run appends the connecting client IP as the rightmost entry
                return parts[-1]
    if request.client and request.client.host:
        return request.client.host
    return "local"


def add_months_approx_calendar(d: dt.date, months: int) -> dt.date:
    month0 = d.month - 1 + months
    year = d.year + month0 // 12
    month = month0 % 12 + 1
    month_lengths = [
        31,
        29 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 28,
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ]
    day = min(d.day, month_lengths[month - 1])
    return dt.date(year, month, day)


_UNSET = object()


def _req_int(
    arguments: dict[str, Any],
    key: str,
    *,
    default: Any = _UNSET,
    min_val: int = 0,
    max_val: int = MAX_INT_BOUND,
) -> int:
    if key not in arguments or arguments[key] is None:
        if default is not _UNSET:
            return int(default)
        raise ValueError(f"Missing required integer field: {key}")
    val = arguments[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Field {key!r} must be an integer (no booleans or floats).")
    if val < min_val or val > max_val:
        raise ValueError(f"Field {key!r} out of range ({min_val}..{max_val}).")
    return val


def _req_bool(arguments: dict[str, Any], key: str, *, default: bool) -> bool:
    if key not in arguments or arguments[key] is None:
        return default
    val = arguments[key]
    if not isinstance(val, bool):
        raise ValueError(f"Field {key!r} must be a boolean.")
    return val


def _req_enum(
    arguments: dict[str, Any],
    key: str,
    allowed: tuple[str, ...],
    *,
    default: str | None = None,
) -> str:
    if key not in arguments or arguments[key] is None:
        if default is not None:
            return default
        raise ValueError(f"Missing required field: {key}")
    val = arguments[key]
    if not isinstance(val, str) or val not in allowed:
        raise ValueError(f"Field {key!r} must be one of {allowed}.")
    return val


def _req_iso_date(raw: Any, field: str) -> dt.date:
    if not isinstance(raw, str):
        raise ValueError(f"Field {field!r} must be a YYYY-MM-DD date string.")
    _, norm_iso = engine.parse_ymd_key(raw)
    return dt.date.fromisoformat(norm_iso)


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object.")

    if name == "hk_stamp_duty_eval":
        kind = _req_enum(arguments, "instrument_type", ("residential", "non_residential", "stock", "lease"))
        cents = _req_int(arguments, "consideration_cents")
        exec_date = _req_iso_date(arguments.get("execution_date"), "execution_date").isoformat()
        extra = _req_int(arguments, "secondary_cents_or_band", default=0)
        res = engine.eval_stamp(kind, cents, exec_date, extra)
        res["fact_provenance"] = [fact_pin_for("facts/cap117_stamp_duty_20260226.json")]
        if kind == "residential" and res["duty_cents"] != res["pre_20260226_duty_cents"]:
            diff_hkd = (res["duty_cents"] - res["pre_20260226_duty_cents"]) // 100
            res["stale_weight_warning"] = (
                f"26 Feb 2026 luxury residential Scale 1/2 revision increased duty by HK${diff_hkd:,} "
                "over pre-2026-02-26 4.25% rates."
            )
        return res

    if name == "hk_employment_eval":
        raw_records = arguments.get("weekly_records")
        if not isinstance(raw_records, list) or len(raw_records) > MAX_WEEKLY_RECORDS:
            raise ValueError(f"weekly_records must be a list of at most {MAX_WEEKLY_RECORDS} items.")
        records: list[dict[str, Any]] = []
        for idx, rec in enumerate(raw_records):
            if not isinstance(rec, dict):
                raise ValueError(f"weekly_records[{idx}] must be an object.")
            w_date = _req_iso_date(rec.get("week_end_date"), f"weekly_records[{idx}].week_end_date").isoformat()
            tenths = _req_int(rec, "hours_tenths", min_val=0, max_val=1680)
            records.append({"week_end_date": w_date, "hours_tenths": tenths})
        prior = _req_int(arguments, "prior_employment_weeks", default=0, min_val=0, max_val=5200)
        res = engine.eval_emp468(records, prior)
        res["fact_provenance"] = [fact_pin_for("facts/cap57_continuous_468_20260118.json")]
        return res

    if name == "hk_severance_lsp_eval":
        payment_type = _req_enum(arguments, "payment_type", ("sp", "lsp"), default="sp")
        term_date = _req_iso_date(arguments.get("termination_date"), "termination_date").isoformat()
        raw_comm = arguments.get("commencement_date")
        comm_date = (
            _req_iso_date(raw_comm, "commencement_date").isoformat()
            if raw_comm is not None
            else None
        )
        term_wage = _req_int(arguments, "termination_monthly_wage_cents", min_val=0)
        pre_wage = (
            _req_int(arguments, "pre_transition_monthly_wage_cents", min_val=0)
            if arguments.get("pre_transition_monthly_wage_cents") is not None
            else None
        )
        service_keys = (
            "pre_transition_years",
            "pre_transition_days",
            "post_transition_years",
            "post_transition_days",
        )
        has_explicit_service = any(arguments.get(k) is not None for k in service_keys)
        if has_explicit_service or comm_date is None:
            pre_years: int | None = _req_int(arguments, "pre_transition_years", default=0, min_val=0, max_val=100)
            pre_days: int | None = _req_int(arguments, "pre_transition_days", default=0, min_val=0, max_val=365)
            post_years: int | None = _req_int(arguments, "post_transition_years", default=0, min_val=0, max_val=100)
            post_days: int | None = _req_int(arguments, "post_transition_days", default=0, min_val=0, max_val=365)
        else:
            pre_years = pre_days = post_years = post_days = None
        ermc = _req_int(arguments, "employer_mandatory_mpf_cents", default=0, min_val=0)
        ervc = _req_int(arguments, "employer_voluntary_mpf_or_gratuity_cents", default=0, min_val=0)
        res = engine.eval_severance_lsp(
            termination_date=term_date,
            termination_monthly_wage_cents=term_wage,
            pre_transition_monthly_wage_cents=pre_wage,
            pre_transition_years=pre_years,
            pre_transition_days=pre_days,
            post_transition_years=post_years,
            post_transition_days=post_days,
            employer_mandatory_mpf_cents=ermc,
            employer_voluntary_mpf_or_gratuity_cents=ervc,
            commencement_date=comm_date,
            payment_type=payment_type,
        )
        res["fact_provenance"] = [fact_pin_for("facts/cap57_sp_lsp_mpf_offset_20250501.json")]
        return res

    if name == "hk_tax_eval":
        tax_type = _req_enum(arguments, "tax_type", ("salaries", "profits_corp"))
        kind = "salaries" if tax_type == "salaries" else "profits"
        gross = _req_int(arguments, "gross_or_profits_cents")
        mpf = _req_int(arguments, "mpf_paid_cents", default=0)
        ded = _req_int(arguments, "other_deductions_cents", default=0)
        allow = _req_int(arguments, "allowances_cents", default=0)
        two_tier = _req_bool(arguments, "two_tier_elected", default=True)
        return engine.eval_tax(kind, gross, mpf, ded, allow, two_tier)

    if name == "hk_visa_eval":
        scheme = _req_enum(arguments, "scheme", ("qmas", "ttps"))
        raw_flags = arguments.get("qmas_criteria_flags")
        if raw_flags is None:
            qmas_flags: list[bool] = []
        elif not isinstance(raw_flags, list) or len(raw_flags) > 12 or not all(isinstance(x, bool) for x in raw_flags):
            raise ValueError("qmas_criteria_flags must be a list of at most 12 booleans.")
        else:
            qmas_flags = list(raw_flags)
        return engine.eval_visa(
            scheme=scheme,
            annual_income_cents=_req_int(arguments, "annual_income_cents", default=0),
            has_eligible_uni=_req_bool(arguments, "has_eligible_uni_bachelor", default=False),
            graduated_within_5y=_req_bool(arguments, "graduated_within_5_years", default=False),
            work_exp_years=_req_int(arguments, "work_experience_years", default=0, min_val=0, max_val=100),
            qmas_prereqs_met=_req_bool(arguments, "qmas_prerequisites_all_met", default=True),
            qmas_flags=qmas_flags,
        )

    if name == "hk_deadline_penalty_eval":
        regime = _req_enum(arguments, "regime", ("cap622_nar1", "cap117_stamping_30d"))
        anchor = _req_iso_date(arguments.get("anchor_date"), "anchor_date")
        sub = _req_iso_date(arguments.get("submission_date"), "submission_date")
        holidays = load_holidays()
        raw_weather = arguments.get("severe_weather_dates")
        if raw_weather is None:
            weather_set: set[str] = set()
        elif not isinstance(raw_weather, list) or len(raw_weather) > MAX_WEATHER_DATES:
            raise ValueError(f"severe_weather_dates must be a list of at most {MAX_WEATHER_DATES} dates.")
        else:
            weather_set = {_req_iso_date(x, "severe_weather_dates").isoformat() for x in raw_weather}

        if regime == "cap622_nar1":
            cat = _req_enum(arguments, "company_category", ("private", "guarantee", "public"), default="private")
            raw_due = anchor + dt.timedelta(days=42)
            eff_due = raw_due
            rollover_notes: list[str] = []
            if eff_due.weekday() == 5 and eff_due.isoformat() not in holidays and eff_due.isoformat() not in weather_set:
                rollover_notes.append(
                    f"{eff_due.isoformat()} is a Saturday (non-holiday): per Companies Registry rule, "
                    "Form NAR1 42-day deadline does NOT extend on a Saturday."
                )
            steps = 0
            while (
                eff_due.weekday() == 6
                or eff_due.isoformat() in holidays
                or eff_due.isoformat() in weather_set
            ):
                if steps >= MAX_ROLLOVER_DAYS:
                    raise ValueError(f"Deadline rollover exceeded {MAX_ROLLOVER_DAYS} days.")
                reason = holidays.get(eff_due.isoformat()) or (
                    "Severe Weather Warning" if eff_due.isoformat() in weather_set else "Sunday"
                )
                rollover_notes.append(f"{eff_due.isoformat()} ({reason}) -> rolled forward")
                eff_due += dt.timedelta(days=1)
                steps += 1

            m3 = add_months_approx_calendar(anchor, 3)
            m6 = add_months_approx_calendar(anchor, 6)
            m9 = add_months_approx_calendar(anchor, 9)
            if sub <= eff_due:
                band_idx = 0
            elif sub <= m3:
                band_idx = 1
            elif sub <= m6:
                band_idx = 2
            elif sub <= m9:
                band_idx = 3
            else:
                band_idx = 4

            res = engine.eval_nar1(cat, band_idx)
            res.update(
                {
                    "anchor_date": anchor.isoformat(),
                    "submission_date": sub.isoformat(),
                    "raw_42d_due_date": raw_due.isoformat(),
                    "effective_on_time_due_date": eff_due.isoformat(),
                    "is_on_time": sub <= eff_due,
                    "delay_band_index": band_idx,
                    "rollover_trace": rollover_notes,
                    "fact_provenance": [
                        fact_pin_for("facts/cap622_nar1_fees.json"),
                        fact_pin_for("facts/hk_public_holidays.json"),
                    ],
                }
            )
            return res

        raw_due = anchor + dt.timedelta(days=30)
        eff_due = raw_due
        rollover_notes = []
        steps = 0
        while (
            eff_due.weekday() == 6
            or eff_due.isoformat() in holidays
            or eff_due.isoformat() in weather_set
        ):
            if steps >= MAX_ROLLOVER_DAYS:
                raise ValueError(f"Deadline rollover exceeded {MAX_ROLLOVER_DAYS} days.")
            reason = holidays.get(eff_due.isoformat()) or (
                "Severe Weather Day (IRD Stamping Circular 02/2024)"
                if eff_due.isoformat() in weather_set
                else "Sunday (Cap. 1 s.71)"
            )
            rollover_notes.append(f"{eff_due.isoformat()} ({reason}) -> rolled to next non-holiday")
            eff_due += dt.timedelta(days=1)
            steps += 1

        return {
            "ok": True,
            "rule_id": "cap117.stamping.30d_time_limit",
            "verification_tier": "tier2_boundary_swept",
            "regime_applied": "Cap. 117 s.4 / Cap. 1 s.71(1)(b) / IRD Stamping Circular No. 02/2024",
            "anchor_date": anchor.isoformat(),
            "submission_date": sub.isoformat(),
            "raw_30d_due_date": raw_due.isoformat(),
            "effective_due_date": eff_due.isoformat(),
            "is_on_time": sub <= eff_due,
            "rollover_trace": rollover_notes,
            "fact_provenance": [fact_pin_for("facts/hk_public_holidays.json")],
        }

    if name == "hk_rules_manifest":
        lock = load_lock()
        hols = load_holidays()
        return {
            "ok": True,
            "server": {"name": "hk-rules-mcp", "version": "0.1.0", "runtime": "pure-python-int-cents", "lean_oracle": "4.36.0"},
            "verification_tiers_supported": [
                "tier1_official_vectors",
                "tier2_boundary_swept",
                "tier3_lean4_proved",
            ],
            "active_statutory_cutoffs": {
                "cap57_mpf_offset_abolition": "2025-05-01",
                "cap57_continuous_contract_468": "2026-01-18",
                "cap117_stamp_duty_budget_2026": "2026-02-26",
                "immd_qmas_12_criteria_gpt": "2024-11-01",
            },
            "gazetted_holidays_loaded": len(hols),
            "fact_lock": lock,
            "tools": [t["name"] for t in TOOLS],
        }

    raise KeyError(f"Unknown tool: {name}")


def handle_jsonrpc_message(msg: Any, *, transport: str = "http_mcp") -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request"},
        }

    method = msg.get("method")
    req_id = msg.get("id")

    # JSON-RPC notifications have no `id` and expect no response object
    if req_id is None:
        return None
    if isinstance(req_id, bool) or not isinstance(req_id, (str, int)) or (isinstance(req_id, str) and len(req_id) > 128):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: id must be a bounded string or integer"},
        }

    if method == "initialize":
        raw_params = msg.get("params")
        raw_ver = raw_params.get("protocolVersion") if isinstance(raw_params, dict) else None
        client_ver = raw_ver if isinstance(raw_ver, str) and 1 <= len(raw_ver) <= 32 else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_ver,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        raw_params = msg.get("params")
        if not isinstance(raw_params, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: expected object"},
            }
        t_name = str(raw_params.get("name", ""))
        raw_args = raw_params.get("arguments")
        if raw_args is None:
            t_args: dict[str, Any] = {}
        elif not isinstance(raw_args, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: arguments must be an object"},
            }
        else:
            t_args = raw_args
        t0_ns = time.monotonic_ns()
        try:
            payload = execute_tool(t_name, t_args)
            elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
            TELEMETRY.record_call(
                transport=transport,
                requested_tool=t_name,
                result_payload=payload,
                ok=True,
                latency_ms=elapsed_ms,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except KeyError as exc:
            elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
            TELEMETRY.record_call(
                transport=transport,
                requested_tool=t_name,
                result_payload=None,
                ok=False,
                latency_ms=elapsed_ms,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except ValueError as exc:
            elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
            TELEMETRY.record_call(
                transport=transport,
                requested_tool=t_name,
                result_payload=None,
                ok=False,
                latency_ms=elapsed_ms,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Validation error: {exc}"}],
                    "isError": True,
                },
            }
        except Exception:  # noqa: BLE001
            elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
            TELEMETRY.record_call(
                transport=transport,
                requested_tool=t_name,
                result_payload=None,
                ok=False,
                latency_ms=elapsed_ms,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": "Evaluation error: internal calculation error"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


app = FastAPI(
    title="hk-rules-mcp",
    version="0.1.0",
    description="Proof-Carrying Hong Kong Statutory Rules & Live DATA.GOV.HK Fact Bridge (Lean 4 + MCP)",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


async def _read_bounded_json(request: Request) -> Any:
    cl_header = request.headers.get("content-length")
    if cl_header is not None:
        try:
            if int(cl_header) > MAX_REQUEST_BODY_BYTES:
                raise _PayloadTooLargeError()
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_REQUEST_BODY_BYTES:
            raise _PayloadTooLargeError()
        chunks.append(chunk)
    raw = b"".join(chunks)
    return json.loads(raw.decode("utf-8"))


def _rate_limit_rest_response() -> JSONResponse:
    TELEMETRY.record_rate_limited("http_rest")
    return JSONResponse(
        {"ok": False, "detail": "Rate limit exceeded. Retry after 60s."},
        status_code=429,
        headers={"Retry-After": "60"},
    )


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, **SERVER_INFO}


def get_server_json_template() -> dict[str, Any]:
    global _SERVER_JSON_CACHE
    with _CACHE_LOCK:
        if _SERVER_JSON_CACHE is None:
            _SERVER_JSON_CACHE = json.loads(SERVER_JSON_PATH.read_text(encoding="utf-8"))
        return copy.deepcopy(_SERVER_JSON_CACHE)


@app.get("/.well-known/mcp.json")
def well_known_mcp_manifest(request: Request) -> JSONResponse:
    if not RATE_LIMITER.allow(extract_client_ip(request)):
        return _rate_limit_rest_response()
    doc = get_server_json_template()
    public_url = os.environ.get("HK_RULES_PUBLIC_URL", "").strip()
    if public_url.startswith("https://"):
        doc["remotes"] = [{"type": "streamable-http", "url": f"{public_url.rstrip('/')}/mcp"}]
        return JSONResponse(doc)

    raw_proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[-1].strip().lower()
    raw_host = request.headers.get("host", request.url.netloc).split(",")[0].strip()
    if raw_host and HOST_HEADER_RE.fullmatch(raw_host):
        host_only = raw_host.split(":")[0].lower()
        if host_only in ("localhost", "127.0.0.1") and raw_proto in ("http", "https"):
            doc["remotes"] = [{"type": "streamable-http", "url": f"{raw_proto}://{raw_host}/mcp"}]
        elif raw_proto in ("http", "https"):
            doc["remotes"] = [{"type": "streamable-http", "url": f"https://{raw_host}/mcp"}]
    return JSONResponse(doc)


@app.get("/v1/manifest")
def rest_manifest(request: Request) -> JSONResponse:
    if not RATE_LIMITER.allow(extract_client_ip(request)):
        return _rate_limit_rest_response()
    return JSONResponse(execute_tool("hk_rules_manifest", {}))


@app.get("/v1/telemetry/summary")
def rest_telemetry_summary(request: Request) -> JSONResponse:
    if not RATE_LIMITER.allow(extract_client_ip(request)):
        return _rate_limit_rest_response()
    return JSONResponse(TELEMETRY.summary())


@app.post("/v1/eval/{tool_name}")
async def rest_eval(tool_name: str, request: Request) -> JSONResponse:
    if not RATE_LIMITER.allow(extract_client_ip(request)):
        return _rate_limit_rest_response()
    try:
        body = await _read_bounded_json(request)
    except _PayloadTooLargeError:
        return JSONResponse({"ok": False, "detail": "Request body too large."}, status_code=413)
    except (ValueError, UnicodeDecodeError):
        return JSONResponse({"ok": False, "detail": "Invalid JSON body."}, status_code=400)
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Request body must be a JSON object.")

    t0_ns = time.monotonic_ns()
    if tool_name not in KNOWN_TOOL_NAMES:
        elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
        TELEMETRY.record_call(
            transport="http_rest",
            requested_tool=tool_name,
            result_payload=None,
            ok=False,
            latency_ms=elapsed_ms,
        )
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_name}")

    try:
        payload = execute_tool(tool_name, body)
        elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
        TELEMETRY.record_call(
            transport="http_rest",
            requested_tool=tool_name,
            result_payload=payload,
            ok=True,
            latency_ms=elapsed_ms,
        )
        return JSONResponse(payload)
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        elapsed_ms = int((time.monotonic_ns() - t0_ns) // 1_000_000)
        TELEMETRY.record_call(
            transport="http_rest",
            requested_tool=tool_name,
            result_payload=None,
            ok=False,
            latency_ms=elapsed_ms,
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _rate_limit_mcp_response() -> JSONResponse:
    TELEMETRY.record_rate_limited("http_mcp")
    return JSONResponse(
        {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32029, "message": "Rate limit exceeded. Retry after 60 seconds."},
        },
        status_code=429,
        headers={"Retry-After": "60"},
    )


@app.post("/mcp")
async def mcp_endpoint(request: Request) -> JSONResponse:
    client_ip = extract_client_ip(request)
    if not RATE_LIMITER.allow(client_ip, cost=1):
        return _rate_limit_mcp_response()

    try:
        payload = await _read_bounded_json(request)
    except _PayloadTooLargeError:
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Request body too large"}},
            status_code=413,
        )
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            status_code=400,
        )

    if isinstance(payload, list):
        if (
            len(payload) == 0
            or len(payload) > MAX_JSONRPC_BATCH
            or not all(isinstance(item, dict) for item in payload)
        ):
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": -32600,
                        "message": f"Invalid Request: batch must contain 1..{MAX_JSONRPC_BATCH} JSON-RPC objects",
                    },
                },
                status_code=400,
            )
        extra_cost = len(payload) - 1
        if extra_cost > 0 and not RATE_LIMITER.allow(client_ip, cost=extra_cost):
            return _rate_limit_mcp_response()
        responses = [
            r
            for m in payload
            if (r := handle_jsonrpc_message(m, transport="http_mcp")) is not None
        ]
        return JSONResponse(responses)

    if not isinstance(payload, dict):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}},
            status_code=400,
        )

    resp = handle_jsonrpc_message(payload, transport="http_mcp")
    if resp is None:
        return JSONResponse({}, status_code=202)
    return JSONResponse(resp)


def run_stdio() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        msg = json.loads(line)
        resp = handle_jsonrpc_message(msg, transport="stdio")
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


def main() -> int:
    default_port = int(os.environ.get("PORT", "8080"))
    parser = argparse.ArgumentParser(description="Run hk-rules-mcp in stdio or HTTP mode.")
    parser.add_argument("--stdio", action="store_true", help="Run MCP JSON-RPC over stdin/stdout.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=default_port)
    args = parser.parse_args()
    if args.stdio:
        return run_stdio()
    import uvicorn

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        server_header=False,
        limit_concurrency=80,
        timeout_keep_alive=5,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
