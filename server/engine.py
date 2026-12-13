"""Zero-Lean, zero-float pure-Python integer-cent runtime engine for hk-rules-mcp.

Allows new Hong Kong statutory rules and live DATA.GOV.HK adapters to ship in 5 minutes
at `tier1_official_vectors` / `tier2_boundary_swept`, while Gold-tier rules
(`tier3_lean4_proved`) are differential-tested in CI against the compiled Lean 4.36.0
kernel binary (`.lake/build/bin/hk-rules`).
"""

from __future__ import annotations

import datetime as dt
from typing import Any


def format_hkd(cents: int) -> str:
    dollars, rem = divmod(cents, 100)
    if rem == 0:
        return f"HK${dollars}"
    return f"HK${dollars}.{rem:02d}"


def ceil_div_dollar_cents(num: int, den: int) -> int:
    return ((num + (den - 1)) // den) * 100


def parse_ymd_key(iso_str: str) -> tuple[int, str]:
    if not isinstance(iso_str, str):
        raise ValueError("Date must be a YYYY-MM-DD string.")
    s = iso_str.strip()
    parts = s.split("-")
    if (
        len(parts) != 3
        or len(parts[0]) != 4
        or len(parts[1]) != 2
        or len(parts[2]) != 2
        or not all(p.isascii() and p.isdigit() for p in parts)
    ):
        raise ValueError(f"Invalid ISO date (expected YYYY-MM-DD): {iso_str!r}")
    y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    if not (1900 <= y <= 2100):
        raise ValueError(f"Date year out of supported range (1900..2100): {iso_str!r}")
    dt.date(y, m, d)
    return (y * 10000 + m * 100 + d, f"{y:04d}-{m:02d}-{d:02d}")


B_4M = 400_000_000
B_4_32378M = 432_378_000
B_4_5M = 450_000_000
B_4_93548M = 493_548_000
B_6M = 600_000_000
B_6_64286M = 664_286_000
B_9M = 900_000_000
B_10_08M = 1_008_000_000
B_20M = 2_000_000_000
B_21_73912M = 2_173_912_000
B_100M = 10_000_000_000
B_109_57447M = 10_957_447_000


def eval_scale2_post2026(p: int) -> int:
    if p <= B_4M:
        return 10_000
    if p <= B_4_32378M:
        return 10_000 + ceil_div_dollar_cents(p - B_4M, 500)
    if p <= B_4_5M:
        return ceil_div_dollar_cents(p * 3, 20_000)
    if p <= B_4_93548M:
        return 6_750_000 + ceil_div_dollar_cents(p - B_4_5M, 1_000)
    if p <= B_6M:
        return ceil_div_dollar_cents(p * 9, 40_000)
    if p <= B_6_64286M:
        return 13_500_000 + ceil_div_dollar_cents(p - B_6M, 1_000)
    if p <= B_9M:
        return ceil_div_dollar_cents(p * 3, 10_000)
    if p <= B_10_08M:
        return 27_000_000 + ceil_div_dollar_cents(p - B_9M, 1_000)
    if p <= B_20M:
        return ceil_div_dollar_cents(p * 3, 8_000)
    if p <= B_21_73912M:
        return 75_000_000 + ceil_div_dollar_cents(p - B_20M, 1_000)
    if p <= B_100M:
        return ceil_div_dollar_cents(p * 17, 40_000)
    if p <= B_109_57447M:
        return 425_000_000 + ceil_div_dollar_cents((p - B_100M) * 3, 1_000)
    return ceil_div_dollar_cents(p * 13, 20_000)


def eval_scale3_post2026(p: int) -> int:
    if p <= B_4M:
        return 10_000
    if p <= B_4_32378M:
        return 10_000 + ceil_div_dollar_cents(p - B_4M, 500)
    if p <= B_4_5M:
        return ceil_div_dollar_cents(p * 3, 20_000)
    if p <= B_4_93548M:
        return 6_750_000 + ceil_div_dollar_cents(p - B_4_5M, 1_000)
    if p <= B_6M:
        return ceil_div_dollar_cents(p * 9, 40_000)
    if p <= B_6_64286M:
        return 13_500_000 + ceil_div_dollar_cents(p - B_6M, 1_000)
    if p <= B_9M:
        return ceil_div_dollar_cents(p * 3, 10_000)
    if p <= B_10_08M:
        return 27_000_000 + ceil_div_dollar_cents(p - B_9M, 1_000)
    if p <= B_20M:
        return ceil_div_dollar_cents(p * 3, 8_000)
    if p <= B_21_73912M:
        return 75_000_000 + ceil_div_dollar_cents(p - B_20M, 1_000)
    return ceil_div_dollar_cents(p * 17, 40_000)


def describe_scale2_post2026_band(p: int) -> str:
    if p <= B_4M:
        return "Up to HK$4,000,000: fixed HK$100"
    if p <= B_4_32378M:
        return "Marginal relief HK$4,000,001 to HK$4,323,780: HK$100 + 20% of excess over HK$4,000,000"
    if p <= B_4_5M:
        return "HK$4,323,781 to HK$4,500,000: 1.5% rounded up to nearest HK$1"
    if p <= B_4_93548M:
        return "Marginal relief HK$4,500,001 to HK$4,935,480: HK$67,500 + 10% of excess over HK$4,500,000"
    if p <= B_6M:
        return "HK$4,935,481 to HK$6,000,000: 2.25% rounded up to nearest HK$1"
    if p <= B_6_64286M:
        return "Marginal relief HK$6,000,001 to HK$6,642,860: HK$135,000 + 10% of excess over HK$6,000,000"
    if p <= B_9M:
        return "HK$6,642,861 to HK$9,000,000: 3.0% rounded up to nearest HK$1"
    if p <= B_10_08M:
        return "Marginal relief HK$9,000,001 to HK$10,080,000: HK$270,000 + 10% of excess over HK$9,000,000"
    if p <= B_20M:
        return "HK$10,080,001 to HK$20,000,000: 3.75% rounded up to nearest HK$1"
    if p <= B_21_73912M:
        return "Marginal relief HK$20,000,001 to HK$21,739,120: HK$750,000 + 10% of excess over HK$20,000,000"
    if p <= B_100M:
        return "HK$21,739,121 to HK$100,000,000: 4.25% rounded up to nearest HK$1"
    if p <= B_109_57447M:
        return "Marginal relief HK$100,000,001 to HK$109,574,470: HK$4,250,000 + 30% of excess over HK$100,000,000"
    return "Above HK$109,574,470: 6.5% rounded up to nearest HK$1"


def eval_stamp(kind: str, cents: int, date_str: str, extra: int = 0) -> dict[str, Any]:
    if kind not in ("residential", "non_residential", "stock", "lease"):
        raise ValueError(f"Unsupported instrument_type: {kind!r}")
    if cents < 0 or extra < 0:
        raise ValueError("Consideration and secondary amounts must be non-negative.")
    d_key, d_iso = parse_ymd_key(date_str)
    is_post_2026 = d_key >= 20260226
    if kind == "residential":
        duty = eval_scale2_post2026(cents) if is_post_2026 else eval_scale3_post2026(cents)
        old_duty = eval_scale3_post2026(cents)
        regime = (
            "Cap. 117 First Schedule Part 1 of Scale 1 / Scale 2 (effective >= 2026-02-26)"
            if is_post_2026
            else "Cap. 117 First Schedule Scale 2 (2025-02-26 to 2026-02-25)"
        )
        band = (
            describe_scale2_post2026_band(cents)
            if is_post_2026
            else "Pre-2026-02-26 Scale 2 (capped at 4.25%)"
        )
        return {
            "ok": True,
            "rule_id": "cap117.avd.residential",
            "verification_tier": "tier3_lean4_proved",
            "effective_date_used": d_iso,
            "regime_applied": regime,
            "consideration_cents": cents,
            "duty_cents": duty,
            "duty_hkd": format_hkd(duty),
            "pre_20260226_duty_cents": old_duty,
            "band_explanation": band,
            "lean_theorems": [
                "HKRules.Rules.Cap117.StampDuty.scale2Post2026_monotone",
                "HKRules.Rules.Cap117.StampDuty.scale2Post2026_whole_dollar",
                "HKRules.Rules.Cap117.StampDuty.scale2Post2026_all_12_handoffs_no_drop",
            ],
        }
    if kind == "non_residential":
        duty = eval_scale3_post2026(cents)
        return {
            "ok": True,
            "rule_id": "cap117.avd.scale3_non_residential",
            "verification_tier": "tier3_lean4_proved",
            "effective_date_used": d_iso,
            "regime_applied": "Cap. 117 First Schedule Scale 3 (effective >= 2026-02-26)",
            "consideration_cents": cents,
            "duty_cents": duty,
            "duty_hkd": format_hkd(duty),
            "lean_theorems": [
                "HKRules.Rules.Cap117.StampDuty.scale3Post2026_monotone",
                "HKRules.Rules.Cap117.StampDuty.scale2_ge_scale3_post2026",
            ],
        }
    if kind == "stock":
        base = cents if cents >= extra else extra
        per_side = 0 if base == 0 else ceil_div_dollar_cents(base, 100_000)
        inst = 500
        tot = per_side + per_side + inst
        return {
            "ok": True,
            "rule_id": "cap117.head2.stock_transfer",
            "verification_tier": "tier3_lean4_proved",
            "effective_date_used": d_iso,
            "regime_applied": "Cap. 117 First Schedule Head 2 (0.1% bought + 0.1% sold rounded up to HK$1 + HK$5 transfer)",
            "tax_base_cents": base,
            "buyer_note_cents": per_side,
            "seller_note_cents": per_side,
            "instrument_cents": inst,
            "duty_cents": tot,
            "duty_hkd": format_hkd(tot),
            "lean_theorems": ["HKRules.Kernel.Money.mulRatioCeilDollar_whole_dollar"],
        }
    den_map = {0: 40_000, 1: 40_000, 2: 20_000}
    den = den_map.get(extra, 10_000)
    duty = 0 if cents == 0 else ceil_div_dollar_cents(cents, den)
    return {
        "ok": True,
        "rule_id": "cap117.head1.lease",
        "verification_tier": "tier3_lean4_proved",
        "effective_date_used": d_iso,
        "regime_applied": "Cap. 117 First Schedule Head 1(2) Lease Duty (0.25% / 0.5% / 1.0% rounded up to HK$1)",
        "rent_basis_cents": cents,
        "duty_cents": duty,
        "duty_hkd": format_hkd(duty),
        "lean_theorems": ["HKRules.Kernel.Money.mulRatioCeilDollar_whole_dollar"],
    }


def eval_emp468(weekly_records: list[dict[str, Any]], prior_weeks: int = 0) -> dict[str, Any]:
    if prior_weeks < 0:
        raise ValueError("prior_employment_weeks must be non-negative.")
    parsed: list[tuple[int, int]] = []
    for rec in weekly_records:
        k, _ = parse_ymd_key(str(rec["week_end_date"]))
        tenths = int(rec["hours_tenths"])
        if tenths < 0:
            raise ValueError("hours_tenths must be non-negative.")
        parsed.append((k, tenths))

    verdicts: list[bool] = []
    for idx, (d_key, tenths) in enumerate(parsed):
        if d_key < 20260118:
            verdicts.append(tenths >= 180)
        elif tenths >= 170:
            verdicts.append(True)
        elif prior_weeks + idx < 3 or idx < 3:
            verdicts.append(False)
        else:
            w_sum = (
                parsed[idx - 3][1]
                + parsed[idx - 2][1]
                + parsed[idx - 1][1]
                + tenths
            )
            verdicts.append(w_sum >= 680)

    cur = best = 0
    for ok in verdicts:
        if ok:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0

    leg_cur = leg_best = 0
    for _, tenths in parsed:
        if tenths >= 180:
            leg_cur += 1
            if leg_cur > leg_best:
                leg_best = leg_cur
        else:
            leg_cur = 0

    return {
        "ok": True,
        "rule_id": "cap57.continuous_contract.468",
        "verification_tier": "tier3_lean4_proved",
        "regime_applied": "Cap. 57 First Schedule ('468' Rule effective 2026-01-18; '418' prior)",
        "weeks_evaluated": len(parsed),
        "prior_employment_weeks": prior_weeks,
        "week_verdicts": verdicts,
        "longest_consecutive_streak": best,
        "current_consecutive_streak": cur,
        "is_continuous_contract": best >= 4,
        "legacy_418_would_qualify": leg_best >= 4,
        "lean_theorems": [
            "HKRules.Rules.Cap57.Continuous468.legacy18h_implies_post2026_17h",
            "HKRules.Rules.Cap57.Continuous468.note1_first_three_weeks_exclusion_trap",
            "HKRules.Rules.Cap57.Continuous468.rule468_rescues_week4_dip",
            "HKRules.Rules.Cap57.Continuous468.straddle_cutoff_jan_18_2026",
        ],
    }


SP_LSP_TRANSITION_DATE_KEY = 20250501
SP_LSP_MONTHLY_WAGE_CAP_CENTS = 2_250_000
SP_LSP_MAX_TOTAL_CENTS = 39_000_000
SP_LSP_DAYS_PER_YEAR = 365


def _anniversary_date(start: dt.date, years_to_add: int) -> dt.date:
    target_year = start.year + years_to_add
    is_leap = target_year % 4 == 0 and (target_year % 100 != 0 or target_year % 400 == 0)
    if start.month == 2 and start.day == 29 and not is_leap:
        return dt.date(target_year, 2, 28)
    return dt.date(target_year, start.month, start.day)


def _split_service_years_days(start: dt.date, end: dt.date) -> tuple[int, int]:
    if end <= start:
        return (0, 0)
    years = end.year - start.year
    anniv = _anniversary_date(start, years)
    if anniv > end:
        years -= 1
        anniv = _anniversary_date(start, years)
    rem_days = min((end - anniv).days, SP_LSP_DAYS_PER_YEAR)
    return (years, rem_days)


def _tranche_sp_lsp_cents(monthly_wage_cents: int, years: int, days: int) -> int:
    capped_wage = (
        monthly_wage_cents
        if monthly_wage_cents <= SP_LSP_MONTHLY_WAGE_CAP_CENTS
        else SP_LSP_MONTHLY_WAGE_CAP_CENTS
    )
    whole_years_cents = (capped_wage * 2 * years) // 3
    pro_rata_days_cents = (capped_wage * 2 * days) // (3 * SP_LSP_DAYS_PER_YEAR)
    return whole_years_cents + pro_rata_days_cents


def eval_severance_lsp(
    *,
    termination_date: str,
    termination_monthly_wage_cents: int,
    pre_transition_monthly_wage_cents: int | None = None,
    pre_transition_years: int | None = None,
    pre_transition_days: int | None = None,
    post_transition_years: int | None = None,
    post_transition_days: int | None = None,
    employer_mandatory_mpf_cents: int = 0,
    employer_voluntary_mpf_or_gratuity_cents: int = 0,
    commencement_date: str | None = None,
    payment_type: str = "sp",
) -> dict[str, Any]:
    if payment_type not in ("sp", "lsp"):
        raise ValueError(f"Unsupported payment_type: {payment_type!r}")
    term_key, term_iso = parse_ymd_key(termination_date)
    term_dt = dt.date.fromisoformat(term_iso)

    comm_key: int | None = None
    comm_iso: str | None = None
    comm_dt: dt.date | None = None
    if commencement_date is not None:
        comm_key, comm_iso = parse_ymd_key(commencement_date)
        comm_dt = dt.date.fromisoformat(comm_iso)
        if comm_key > term_key:
            raise ValueError("commencement_date cannot be after termination_date.")

    if (
        termination_monthly_wage_cents < 0
        or employer_mandatory_mpf_cents < 0
        or employer_voluntary_mpf_or_gratuity_cents < 0
    ):
        raise ValueError("Wage and MPF/gratuity amounts must be non-negative.")
    if pre_transition_monthly_wage_cents is not None and pre_transition_monthly_wage_cents < 0:
        raise ValueError("pre_transition_monthly_wage_cents must be non-negative.")

    if (
        comm_dt is not None
        and pre_transition_years is None
        and pre_transition_days is None
        and post_transition_years is None
        and post_transition_days is None
    ):
        transition_dt = dt.date(2025, 5, 1)
        if term_key < SP_LSP_TRANSITION_DATE_KEY:
            pre_y, pre_d = _split_service_years_days(comm_dt, term_dt)
            post_y, post_d = 0, 0
        elif comm_key is not None and comm_key >= SP_LSP_TRANSITION_DATE_KEY:
            pre_y, pre_d = 0, 0
            post_y, post_d = _split_service_years_days(comm_dt, term_dt)
        else:
            pre_y, pre_d = _split_service_years_days(comm_dt, transition_dt)
            post_y, post_d = _split_service_years_days(transition_dt, term_dt)
    else:
        pre_y = 0 if pre_transition_years is None else pre_transition_years
        pre_d = 0 if pre_transition_days is None else pre_transition_days
        post_y = 0 if post_transition_years is None else post_transition_years
        post_d = 0 if post_transition_days is None else post_transition_days

    if pre_y < 0 or post_y < 0:
        raise ValueError("Service years must be non-negative.")
    if not (0 <= pre_d <= SP_LSP_DAYS_PER_YEAR) or not (0 <= post_d <= SP_LSP_DAYS_PER_YEAR):
        raise ValueError("Incomplete-year pro-rata days must be in 0..365.")
    if term_key < SP_LSP_TRANSITION_DATE_KEY and (post_y > 0 or post_d > 0):
        raise ValueError("post_transition service must be 0 when termination_date < 2025-05-01.")
    if comm_key is not None and comm_key >= SP_LSP_TRANSITION_DATE_KEY and (pre_y > 0 or pre_d > 0):
        raise ValueError("pre_transition service must be 0 when commencement_date >= 2025-05-01.")

    if term_key < SP_LSP_TRANSITION_DATE_KEY:
        eff_pre_wage = (
            termination_monthly_wage_cents
            if pre_transition_monthly_wage_cents is None
            else pre_transition_monthly_wage_cents
        )
        raw_pre_cents = _tranche_sp_lsp_cents(eff_pre_wage, pre_y, pre_d)
        raw_post_cents = 0
        regime = "Cap. 57 SP/LSP Pre-1 May 2025 Full MPF-Offset Regime (termination < 2025-05-01)"
    elif pre_y == 0 and pre_d == 0:
        raw_pre_cents = 0
        raw_post_cents = _tranche_sp_lsp_cents(termination_monthly_wage_cents, post_y, post_d)
        regime = (
            "Cap. 57 SP/LSP Post-1 May 2025 MPF-Offset Abolition "
            "(post-transition tranche only; 0 ERMC offset)"
        )
    else:
        if pre_transition_monthly_wage_cents is None:
            raise ValueError(
                "pre_transition_monthly_wage_cents is required for pre-2025-05-01 service "
                "when termination_date >= 2025-05-01."
            )
        raw_pre_cents = _tranche_sp_lsp_cents(pre_transition_monthly_wage_cents, pre_y, pre_d)
        raw_post_cents = _tranche_sp_lsp_cents(termination_monthly_wage_cents, post_y, post_d)
        regime = (
            "Cap. 57 SP/LSP Post-1 May 2025 MPF-Offset Abolition "
            "(two-tranche straddle; HK$390,000 excess deducted from post-transition)"
        )

    cap_390k_applied = (raw_pre_cents + raw_post_cents) > SP_LSP_MAX_TOTAL_CENTS
    pre_capped_cents = min(raw_pre_cents, SP_LSP_MAX_TOTAL_CENTS)
    post_capped_cents = min(raw_post_cents, SP_LSP_MAX_TOTAL_CENTS - pre_capped_cents)
    total_sp_lsp_cents = pre_capped_cents + post_capped_cents

    ermc_offset_cents = min(pre_capped_cents, employer_mandatory_mpf_cents)
    ervc_offset_cents = min(
        total_sp_lsp_cents - ermc_offset_cents,
        employer_voluntary_mpf_or_gratuity_cents,
    )
    total_offset_cents = ermc_offset_cents + ervc_offset_cents
    net_employer_cash_payable_cents = total_sp_lsp_cents - total_offset_cents
    ermc_retained_by_employee_cents = employer_mandatory_mpf_cents - ermc_offset_cents

    res: dict[str, Any] = {
        "ok": True,
        "rule_id": "cap57.sp_lsp.mpf_offset_abolition",
        "verification_tier": "tier2_boundary_swept",
        "regime_applied": regime,
        "payment_type": payment_type,
        "termination_date": term_iso,
        "pre_transition_years": pre_y,
        "pre_transition_days": pre_d,
        "post_transition_years": post_y,
        "post_transition_days": post_d,
        "raw_pre_transition_cents": raw_pre_cents,
        "raw_post_transition_cents": raw_post_cents,
        "pre_transition_cents": pre_capped_cents,
        "post_transition_cents": post_capped_cents,
        "total_sp_lsp_cents": total_sp_lsp_cents,
        "total_sp_lsp_hkd": format_hkd(total_sp_lsp_cents),
        "cap_390k_applied": cap_390k_applied,
        "ermc_offset_cents": ermc_offset_cents,
        "ervc_offset_cents": ervc_offset_cents,
        "total_offset_cents": total_offset_cents,
        "net_employer_cash_payable_cents": net_employer_cash_payable_cents,
        "net_employer_cash_payable_hkd": format_hkd(net_employer_cash_payable_cents),
        "ermc_retained_by_employee_cents": ermc_retained_by_employee_cents,
    }
    if comm_iso is not None:
        res["commencement_date"] = comm_iso

    if post_capped_cents > 0 and employer_mandatory_mpf_cents > ermc_offset_cents:
        wrongly_offset_cents = min(post_capped_cents, employer_mandatory_mpf_cents - ermc_offset_cents)
        w_dollars, w_rem = divmod(wrongly_offset_cents, 100)
        w_hkd = f"HK${w_dollars:,}" if w_rem == 0 else f"HK${w_dollars:,}.{w_rem:02d}"
        res["stale_weight_warning"] = (
            f"1 May 2025 MPF-offset abolition prohibits offsetting post-transition SP/LSP with ERMC: "
            f"{w_hkd} of employer mandatory MPF contributions would have been wrongly offset "
            "under pre-2025-05-01 rules and must instead be retained in the employee's MPF account."
        )
    return res


def eval_tax(
    kind: str,
    gross: int,
    mpf: int = 0,
    ded: int = 0,
    allow: int = 0,
    two_tier: bool = True,
) -> dict[str, Any]:
    if kind not in ("salaries", "profits"):
        raise ValueError(f"Unsupported tax_type: {kind!r}")
    if gross < 0 or mpf < 0 or ded < 0 or allow < 0:
        raise ValueError("Tax income, deductions, MPF, and allowances must be non-negative.")
    if kind == "salaries":
        mpf_ded = mpf if mpf <= 1_800_000 else 1_800_000
        net_inc = max(0, gross - (mpf_ded + ded))
        nci = max(0, net_inc - allow)
        if nci <= 5_000_000:
            prog = (nci * 2) // 100
        elif nci <= 10_000_000:
            prog = 100_000 + ((nci - 5_000_000) * 6) // 100
        elif nci <= 15_000_000:
            prog = 400_000 + ((nci - 10_000_000) * 10) // 100
        elif nci <= 20_000_000:
            prog = 900_000 + ((nci - 15_000_000) * 14) // 100
        else:
            prog = 1_600_000 + ((nci - 20_000_000) * 17) // 100

        if net_inc <= 500_000_000:
            std = (net_inc * 15) // 100
        else:
            std = 75_000_000 + ((net_inc - 500_000_000) * 16) // 100

        payable = prog if prog <= std else std
        return {
            "ok": True,
            "rule_id": "ird.salaries_tax.2026_27",
            "verification_tier": "tier3_lean4_proved",
            "regime_applied": "IRD 2025/26 & 2026/27 Salaries Tax (lower of 2%-17% progressive vs 15%/16% standard)",
            "tax_payable_cents": payable,
            "tax_payable_hkd": format_hkd(payable),
            "progressive_cents": prog,
            "standard_rate_cents": std,
            "standard_rate_capped": std < prog,
            "lean_theorems": [
                "HKRules.Rules.IRD.Tax2026.salaries_tax_never_exceeds_standard_rate",
                "HKRules.Rules.IRD.Tax2026.salaries_progressive_monotone",
            ],
        }

    flat_tax = (gross * 165) // 1_000
    if not two_tier:
        tax = flat_tax
    elif gross <= 200_000_000:
        tax = (gross * 825) // 10_000
    else:
        tax = 16_500_000 + ((gross - 200_000_000) * 165) // 1_000
    return {
        "ok": True,
        "rule_id": "ird.profits_tax.corp_two_tier",
        "verification_tier": "tier3_lean4_proved",
        "regime_applied": "IRD Corporate Two-Tiered Profits Tax (8.25% first HK$2M / 16.5% excess)",
        "assessable_profits_cents": gross,
        "two_tier_elected": two_tier,
        "tax_payable_cents": tax,
        "tax_payable_hkd": format_hkd(tax),
        "two_tier_savings_cents": flat_tax - tax,
        "lean_theorems": ["HKRules.Rules.IRD.Tax2026.corp_profits_two_tier_le_flat"],
    }


def eval_nar1(company_category: str, band_idx: int) -> dict[str, Any]:
    if company_category not in ("private", "guarantee", "public"):
        raise ValueError(f"Unsupported company_category: {company_category!r}")
    if not (0 <= band_idx <= 4):
        raise ValueError(f"band_idx out of range 0..4: {band_idx!r}")
    if company_category == "public":
        tiers = [14_000, 120_000, 240_000, 360_000, 480_000]
    else:
        tiers = [10_500, 87_000, 174_000, 261_000, 348_000]
    fee = tiers[min(max(band_idx, 0), 4)]
    return {
        "ok": True,
        "rule_id": "cap622k.nar1.annual_return_fee",
        "verification_tier": "tier3_lean4_proved",
        "regime_applied": "Cap. 622 s.662 & Cap. 622K Form NAR1 escalating registration fee",
        "fee_cents": fee,
        "fee_hkd": format_hkd(fee),
        "saturday_deadline_extends": False,
        "lean_theorems": [
            "HKRules.Rules.Cap622.AnnualReturn.nar1_saturday_does_not_extend",
            "HKRules.Rules.Cap622.AnnualReturn.nar1_private_fee_monotone",
            "HKRules.Rules.Cap622.AnnualReturn.nar1_public_fee_monotone",
        ],
    }


def eval_visa(
    scheme: str,
    annual_income_cents: int = 0,
    has_eligible_uni: bool = False,
    graduated_within_5y: bool = False,
    work_exp_years: int = 0,
    qmas_prereqs_met: bool = True,
    qmas_flags: list[bool] | None = None,
) -> dict[str, Any]:
    if scheme not in ("qmas", "ttps"):
        raise ValueError(f"Unsupported visa scheme: {scheme!r}")
    if annual_income_cents < 0 or work_exp_years < 0:
        raise ValueError("annual_income_cents and work_experience_years must be non-negative.")
    if scheme == "ttps":
        if annual_income_cents >= 250_000_000:
            elig, cat, months = True, "Category A", 36
        elif has_eligible_uni and work_exp_years >= 3:
            elig, cat, months = True, "Category B", 24
        elif has_eligible_uni and graduated_within_5y:
            elig, cat, months = True, "Category C (annual quota applies)", 24
        else:
            elig, cat, months = False, "Ineligible", 0
        return {
            "ok": True,
            "rule_id": "immd.ttps.eligibility",
            "verification_tier": "tier3_lean4_proved",
            "regime_applied": "ImmD Top Talent Pass Scheme (Cat A HK$2.5M 36m / Cat B & C 24m)",
            "eligible": elig,
            "category": cat,
            "initial_stay_months": months,
            "lean_theorems": ["HKRules.Rules.ImmD.TalentVisas.ttps_catA_grants_36m_without_degree"],
        }

    flags = (qmas_flags or [])[:12]
    score = sum(1 for f in flags if f)
    elig = bool(qmas_prereqs_met and score >= 6)
    return {
        "ok": True,
        "rule_id": "immd.qmas.gpt12",
        "verification_tier": "tier3_lean4_proved",
        "regime_applied": "ImmD Enhanced QMAS General Points Test (6-of-12 criteria threshold)",
        "eligible": elig,
        "criteria_met": score,
        "criteria_required": 6,
        "lean_theorems": ["HKRules.Rules.ImmD.TalentVisas.qmas_score_bounded"],
    }


def emit_boundary_grid() -> list[dict[str, Any]]:
    prices_hkd = [
        3_000_000, 4_000_000, 4_200_000, 4_323_780, 4_500_000, 4_600_000, 4_935_480,
        6_000_000, 6_642_860, 9_000_000, 10_080_000, 20_000_000, 21_739_120,
        50_000_000, 100_000_000, 105_000_000, 109_574_470, 110_000_000,
    ]
    rows = []
    for hkd_val in prices_hkd:
        c = hkd_val * 100
        s2 = eval_scale2_post2026(c)
        s3 = eval_scale3_post2026(c)
        rows.append(
            {
                "price_hkd": hkd_val,
                "scale2_2026_hkd": s2 // 100,
                "scale3_or_pre2026_hkd": s3 // 100,
                "delta_2026_hkd": (s2 - s3) // 100,
                "band": describe_scale2_post2026_band(c),
            }
        )
    return rows
