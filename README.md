# hk-rules-mcp

**Proof-carrying Hong Kong statutory rules and live government fact bridge in Lean 4 + Model Context Protocol (MCP).**

> **Disclaimer:** `hk-rules-mcp` is independent open-source software and is **not** affiliated with or endorsed by the HKSAR Government. Calculations are deterministic formalizations of published ordinances and government schedules for developer verification and AI-agent grounding, not legal or tax advice.

## Why This Exists

Existing Hong Kong open-data MCP servers are **read-only dataset pipes** — they fetch bus ETAs, restaurant snapshots, or raw ordinance text, leaving LLMs to perform fragile multi-bracket arithmetic and guess effective dates from stale pretraining weights.

`hk-rules-mcp` owns the missing **verified decision layer**:
- **Live Published Govt Facts (`facts/`)**: SHA-256-locked official snapshots, including **51 gazetted Hong Kong public holidays (`2025–2027`)** from `DATA.GOV.HK` / `1823.gov.hk` and published schedules from `GovHK`, `IRD`, `Labour Department`, `ImmD`, and `Companies Registry`.
- **Pure Lean 4.36.0 Statutory Kernel (`HKRules/`)**: Zero `Mathlib`, zero floating-point math, zero unproven assumptions, and full compilation in **under 3 seconds**. Every bracketed schedule carries machine-checked monotonicity and notch-continuity theorems.
- **Dual Agent Distribution (`MCP` + `GitHub Pages / llms.txt` + `Official MCP Registry`)**: A zero-dependency pure-Python integer-cent runtime (`server/engine.py`, differential-checked in CI against a 154 KB compiled Lean 4.36.0 binary) powers a **6-tool MCP & REST server** (`stdio` + Streamable HTTP `POST /mcp`) with PII-free demand telemetry and per-IP rate limiting, alongside pre-rendered **static HTML boundary tables + `llms.txt`** in `docs/`.

## HK 2026 Statutory Benchmark (`10/10` Verified vs. `1/10` Pre-2026 Baseline)

Reproducible 10-prompt evaluation suite ([`benchmarks/`](./benchmarks/README.md)) across post-2025/2026 Hong Kong statutory cutoffs and boundary rules:

| # | Statutory Scenario (`benchmarks/hk_2026_trap_prompts.json`) | `hk-rules-mcp` | Pre-2026 Baseline | Ungrounded LLM Failure Mode |
| :---: | :--- | :---: | :---: | :--- |
| 1 | **Cap. 117** `HK$105M` Residential (`2026-06-15`, `30%` relief notch) | `HK$5,750,000` | `HK$4,462,500` | Quotes pre-26-Feb-2026 `4.25%` cap (`-HK$1,287,500`) |
| 2 | **Cap. 117** `HK$110M` Non-Residential Scale 3 (`2026-09-01`) | `HK$4,675,000` | `HK$7,150,000` | Overgeneralizes residential `6.5%` to Scale 3 (`+HK$2,475,000`) |
| 3 | **Cap. 117** `HK$110,000,005` Residential `6.5%` ceiling rounding | `HK$7,150,001` | `HK$7,150,000` | Rounds `.325` down instead of statutory `HK$1` ceiling |
| 4 | **Cap. 117** `HK$4.6M` Residential `10%` marginal relief band | `HK$77,500` | `HK$103,500` | Applies obsolete flat `2.25%` (`+HK$26,000`) |
| 5 | **Cap. 57** `"468"` New-Hire `10h, 10h, 50h, 20h` (`90h` in first 4 wks) | `false` | `true` | Misses First Schedule **Note 1** first-3-weeks exclusion |
| 6 | **Cap. 57** `"468"` Week-4 dip `20h, 20h, 18h, 10h` (`68.0h` sum) | `true` | `false` | Rejects `10h` week under legacy `"418"` rule |
| 7 | **Cap. 57** `"468"` `17.5h × 4` straddling `2026-01-17` cutoff | `false` | `true` | Retroactively applies `17h` before `18 Jan 2026` |
| 8 | **Cap. 622K** Form `NAR1` Day 42 on non-holiday Saturday (`Filed Mon`) | `HK$870` | `HK$105` | Falsely extends Saturday 42nd day to Monday |
| 9 | **Cap. 622K** Form `NAR1` Day 42 on `25 Dec 2026` (`1823` holidays + Sun) | `HK$105` | `HK$105` | Exact match (`2026-12-28` rollover) |
| 10 | **ImmD** Enhanced `TTPS` Category A (`HK$2.8M` income, no degree) | `36 months` | `24 months` | Quotes pre-enhancement `24`-month initial stay |

```bash
# Verify all 10 receipts locally or live against the hosted Hong Kong (asia-east2) MCP endpoint
python3 benchmarks/run_trap_benchmark.py --verify-ground-truth
python3 benchmarks/run_trap_benchmark.py --verify-remote-mcp https://hk-rules-mcp-2yj6tk5jxq-df.a.run.app/mcp

# Score any raw LLM JSONL or OpenAI-compatible /chat/completions endpoint
python3 benchmarks/run_trap_benchmark.py --demo-baseline
```

## Verified `v0.1.0` Statutory Coverage

| MCP Tool | Statutory Domain & Post-2025/2026 Traps Protected | Kernel-Proved Invariants (`tests/Checks.lean`) |
| :--- | :--- | :--- |
| `hk_stamp_duty_eval` | **Cap. 117 Stamp Duty**: **26 Feb 2026** Scale 1/2 (residential up to `6.5%` above HK$100M + 6 marginal-relief notches) & Scale 3 (non-residential `4.25%` cap), lease tiers, and `0.1% + HK$5` stock transfers rounded up to HK$1 | `scale2Post2026_monotone`, `scale2Post2026_whole_dollar`, `scale2Post2026_all_12_handoffs_no_drop`, `legco_2026_brief_benchmarks` |
| `hk_employment_eval` | **Cap. 57 Continuous Contract**: **18 Jan 2026 `"468"` Rule** (`17.0h/wk` or `68.0h` 4-week rolling sum), Labour Dept Note 1 first-3-weeks new-hire exclusion, and non-retrospective `"418"` straddle weeks | `legacy18h_implies_post2026_17h`, `note1_first_three_weeks_exclusion_trap`, `rule468_rescues_week4_dip`, `straddle_cutoff_jan_18_2026` |
| `hk_tax_eval` | **IRD 2025/26 & 2026/27 Tax**: Salaries Tax lower-of progressive (`2%–17%`) vs. two-tier standard rate (`15%/16%`), `HK$18,000` MPF deduction cap, and Corporate Two-Tiered Profits Tax (`8.25%` first HK$2M / `16.5%` excess) | `salaries_tax_never_exceeds_standard_rate`, `salaries_progressive_monotone`, `corp_profits_two_tier_le_flat` |
| `hk_visa_eval` | **ImmD Talent Visas**: Enhanced **QMAS 12-criterion General Points Test** (`6-of-12` gate) and **TTPS** Category A (`HK$2.5M`, 36-month stay) vs. Categories B & C (24-month stay) | `qmas_score_bounded`, `ttps_catA_grants_36m_without_degree` |
| `hk_deadline_penalty_eval` | **Cap. 622 Form NAR1 & Cap. 117 Stamping Deadlines**: Escalating NAR1 late-fee tiers (`HK$105` to `HK$3,480` / `HK$4,800`), **Saturday non-extension trap**, and live `DATA.GOV.HK` holiday + T8/Black Rainstorm rollovers | `nar1_saturday_does_not_extend`, `nar1_private_fee_monotone`, `nar1_public_fee_monotone` |
| `hk_rules_manifest` | Active statutory effective-date cutoffs, theorem list, and `SHA-256` live government fact pins | Verified by `facts/lock.json` integrity gate |

## Quick Start

### 1. Fast Python Mode (Zero Lean Install — Ships Rules in 5 Minutes)

```bash
pip install -e ".[dev]"
./scripts/check.sh --fast
```

### 2. Full Lean 4.36.0 Kernel + Differential Parity Referee

```bash
./scripts/check.sh
```

### 3. Connect to Claude Code / Cursor / Codex / Gemini CLI (`Remote HTTP` or `stdio`)

Zero-install remote Streamable HTTP (`asia-east2` Hong Kong):

```json
{
  "mcpServers": {
    "hk-rules": {
      "type": "streamable-http",
      "url": "https://hk-rules-mcp-2yj6tk5jxq-df.a.run.app/mcp"
    }
  }
}
```

Or run locally over `stdio` in one line via `uvx` (zero network calls at runtime, SHA-256 government facts bundled in the wheel):

```json
{
  "mcpServers": {
    "hk-rules": {
      "command": "uvx",
      "args": ["hk-rules-mcp"]
    }
  }
}
```

From a local source checkout (`pip install -e .`), `hk-rules-mcp` (default `stdio`), `hk-rules-mcp --http`, and `python3 -m server.mcp_server --stdio` are all supported.

### 4. Zero-Burn Cloud Run (`asia-east2` Hong Kong) + GitHub Actions OIDC + Official MCP Registry

Deploy the hardened non-root container (`Dockerfile` / `Containerfile`) strictly inside Hong Kong (`asia-east2` Cloud Run + `asia-east2-docker.pkg.dev` Artifact Registry, zero cross-region build/storage egress) with `--min-instances=0`, `--max-instances=2`, `--cpu-throttling`, per-IP sliding-window rate limiting (`HK_RULES_RATE_LIMIT_RPM=60`), and PII-free structured demand telemetry (`GET /v1/telemetry/summary`, zero payload values logged):

```bash
# One-time HK GCP + Artifact Registry cleanup + GitHub OIDC bootstrap
GCP_PROJECT_ID="<your-gcp-project-id>" ./scripts/setup_gcp_hk.sh

# Manual deploy (builds & pushes directly to asia-east2 Artifact Registry)
GCP_PROJECT_ID="<your-gcp-project-id>" ./scripts/deploy_cloudrun_hk.sh --stamp

# Validate & publish to Official MCP Registry manually (or push a v* tag for OIDC CI release)
mcp-publisher login github
mcp-publisher validate && mcp-publisher publish
```

Once `GCP_PROJECT_ID`, `GCP_WIF_PROVIDER`, and `GCP_DEPLOY_SA` are set as GitHub repository variables, `.github/workflows/deploy-cloudrun-hk.yml` builds and deploys automatically to `asia-east2` on merges to `main`. Pushing a version tag (`git tag v0.1.0 && git push origin v0.1.0`) triggers `.github/workflows/release.yml` to verify version parity, smoke-test the isolated wheel, publish to **PyPI** via OIDC Trusted Publishing (`environment: pypi`), register both `uvx` and `streamable-http` endpoints in the **Official MCP Registry** via GitHub OIDC, and create the **GitHub Release**.

### 5. Free Static Hosting via GitHub Pages (`docs/`)

`docs/` contains pre-rendered HTML boundary tables, an interactive browser verifier, and `llms.txt` / `llms-full.txt` generated directly from the verified engine (`python3 scripts/emit_pages.py`). Enable for free on GitHub under **Settings → Pages → Build and deployment → Deploy from a branch (`main`, `/docs`)**.

## Contributing

We welcome volunteer open-source statutory rule and Lean 4 proof PRs under the MIT License! Read [AGENTS.md](./AGENTS.md) and pick any open `[Good First Issue]` or `[Help Wanted]` task on the issue tracker.

## License

MIT

<!-- mcp-name: io.github.DUCKJAIII/hk-rules-mcp -->
