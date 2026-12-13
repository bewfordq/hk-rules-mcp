/-
  HKRules.Main
  Native CLI interface (`lake exe hk-rules`) invoked by:
  1. The stateless MCP / HTTP server (`hk-rules stamp|emp468|tax|nar1|visa|dps ...`)
  2. The static GitHub Pages & `llms.txt` emitter (`hk-rules sample-grid`)
  3. The 5-gate CI referee (`hk-rules version`)
-/

import HKRules

open HKRules.Kernel.Money
open HKRules.Kernel.EffectiveDate
open HKRules.Kernel.Json
open HKRules.Rules.Cap117.StampDuty
open HKRules.Rules.Cap57.Continuous468
open HKRules.Rules.Cap622.AnnualReturn
open HKRules.Rules.IRD.Tax2026
open HKRules.Rules.ImmD.TalentVisas
open HKRules.Rules.Cap584.DepositProtection

private def evalStampCli (kind : String) (cents : Nat) (dateStr : String) (extraNat : Nat) : String :=
  let d := (parseISO dateStr).getD cap117Budget2026Cutoff
  let isPost2026 := YMD.le cap117Budget2026Cutoff d
  if kind == "residential" then
    let duty := if isPost2026 then evalScale2Post2026 cents else evalScale3Post2026 cents
    let oldDuty := evalScale3Post2026 cents
    let regime :=
      if isPost2026 then
        "Cap. 117 First Schedule Part 1 of Scale 1 / Scale 2 (effective >= 2026-02-26)"
      else
        "Cap. 117 First Schedule Scale 2 (2025-02-26 to 2026-02-25)"
    let band := if isPost2026 then describeScale2Post2026Band cents else "Pre-2026-02-26 Scale 2 (capped at 4.25%)"
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "cap117.avd.residential"),
      ("effective_date_used", jStr d.toISO),
      ("regime_applied", jStr regime),
      ("consideration_cents", jNat cents),
      ("duty_cents", jNat duty),
      ("duty_hkd", jStr (formatHKD duty)),
      ("pre_20260226_duty_cents", jNat oldDuty),
      ("band_explanation", jStr band),
      ("lean_theorems", jArr [
        jStr "HKRules.Rules.Cap117.StampDuty.scale2Post2026_monotone",
        jStr "HKRules.Rules.Cap117.StampDuty.scale2Post2026_whole_dollar",
        jStr "HKRules.Rules.Cap117.StampDuty.scale2Post2026_all_12_handoffs_no_drop"
      ])
    ]
  else if kind == "non_residential" then
    let duty := evalScale3Post2026 cents
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "cap117.avd.scale3_non_residential"),
      ("effective_date_used", jStr d.toISO),
      ("regime_applied", jStr "Cap. 117 First Schedule Scale 3 (effective >= 2026-02-26)"),
      ("consideration_cents", jNat cents),
      ("duty_cents", jNat duty),
      ("duty_hkd", jStr (formatHKD duty)),
      ("lean_theorems", jArr [
        jStr "HKRules.Rules.Cap117.StampDuty.scale3Post2026_monotone",
        jStr "HKRules.Rules.Cap117.StampDuty.scale2_ge_scale3_post2026"
      ])
    ]
  else if kind == "stock" then
    let br := evalStockTransfer cents extraNat true
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "cap117.head2.stock_transfer"),
      ("effective_date_used", jStr d.toISO),
      ("regime_applied", jStr "Cap. 117 First Schedule Head 2 (0.1% bought + 0.1% sold rounded up to HK$1 + HK$5 transfer)"),
      ("tax_base_cents", jNat br.taxBaseCents),
      ("buyer_note_cents", jNat br.buyerNoteCents),
      ("seller_note_cents", jNat br.sellerNoteCents),
      ("instrument_cents", jNat br.instrumentCents),
      ("duty_cents", jNat br.totalCents),
      ("duty_hkd", jStr (formatHKD br.totalCents)),
      ("lean_theorems", jArr [jStr "HKRules.Kernel.Money.mulRatioCeilDollar_whole_dollar"])
    ]
  else
    let band :=
      match extraNat with
      | 0 => LeaseTermBand.uncertain
      | 1 => LeaseTermBand.upTo1Year
      | 2 => LeaseTermBand.over1To3Years
      | _ => LeaseTermBand.over3Years
    let duty := evalLeaseDuty band cents 0 0
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "cap117.head1.lease"),
      ("effective_date_used", jStr d.toISO),
      ("regime_applied", jStr "Cap. 117 First Schedule Head 1(2) Lease Duty (0.25% / 0.5% / 1.0% rounded up to HK$1)"),
      ("rent_basis_cents", jNat cents),
      ("duty_cents", jNat duty),
      ("duty_hkd", jStr (formatHKD duty)),
      ("lean_theorems", jArr [jStr "HKRules.Kernel.Money.mulRatioCeilDollar_whole_dollar"])
    ]

private def parseWeekPair (tok : String) : Option WeekRecord :=
  match tok.splitOn ":" with
  | [dStr, tStr] =>
    match parseISO dStr, String.toNat? tStr with
    | some d, some t => some { weekEndDate := d, tenths := t }
    | _, _ => none
  | _ => none

private def eval468Cli (spec : String) (priorWeeks : Nat) : String :=
  let trimmed := spec.trimAscii.toString
  let parts := if trimmed.isEmpty then [] else trimmed.splitOn ","
  let recs := parts.filterMap parseWeekPair
  let summary := evaluateSchedule recs priorWeeks
  let legacy := evaluateLegacy418 recs
  jObj [
    ("ok", jBool true),
    ("rule_id", jStr "cap57.continuous_contract.468"),
    ("regime_applied", jStr "Cap. 57 First Schedule ('468' Rule effective 2026-01-18; '418' prior)"),
    ("weeks_evaluated", jNat recs.length),
    ("prior_employment_weeks", jNat priorWeeks),
    ("week_verdicts", jArr (summary.weekVerdicts.map jBool)),
    ("longest_consecutive_streak", jNat summary.longestConsecutiveStreak),
    ("current_consecutive_streak", jNat summary.currentConsecutiveStreak),
    ("is_continuous_contract", jBool summary.isContinuousContract),
    ("legacy_418_would_qualify", jBool legacy),
    ("lean_theorems", jArr [
      jStr "HKRules.Rules.Cap57.Continuous468.legacy18h_implies_post2026_17h",
      jStr "HKRules.Rules.Cap57.Continuous468.note1_first_three_weeks_exclusion_trap",
      jStr "HKRules.Rules.Cap57.Continuous468.rule468_rescues_week4_dip",
      jStr "HKRules.Rules.Cap57.Continuous468.straddle_cutoff_jan_18_2026"
    ])
  ]

private def evalTaxCli (kind : String) (gross mpf ded allow : Nat) (twoTier : Bool) : String :=
  if kind == "salaries" then
    let (payable, prog, std) := evalSalariesTaxPayableCents gross mpf ded allow
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "ird.salaries_tax.2026_27"),
      ("regime_applied", jStr "IRD 2025/26 & 2026/27 Salaries Tax (lower of 2%-17% progressive vs 15%/16% standard)"),
      ("tax_payable_cents", jNat payable),
      ("tax_payable_hkd", jStr (formatHKD payable)),
      ("progressive_cents", jNat prog),
      ("standard_rate_cents", jNat std),
      ("standard_rate_capped", jBool (std < prog)),
      ("lean_theorems", jArr [
        jStr "HKRules.Rules.IRD.Tax2026.salaries_tax_never_exceeds_standard_rate",
        jStr "HKRules.Rules.IRD.Tax2026.salaries_progressive_monotone"
      ])
    ]
  else
    let tax := evalCorpProfitsTaxCents gross twoTier
    let flatTax := evalCorpProfitsTaxCents gross false
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "ird.profits_tax.corp_two_tier"),
      ("regime_applied", jStr "IRD Corporate Two-Tiered Profits Tax (8.25% first HK$2M / 16.5% excess)"),
      ("assessable_profits_cents", jNat gross),
      ("two_tier_elected", jBool twoTier),
      ("tax_payable_cents", jNat tax),
      ("tax_payable_hkd", jStr (formatHKD tax)),
      ("two_tier_savings_cents", jNat (flatTax - tax)),
      ("lean_theorems", jArr [jStr "HKRules.Rules.IRD.Tax2026.corp_profits_two_tier_le_flat"])
    ]

private def evalNar1Cli (catStr : String) (bandIdx : Nat) : String :=
  let cat :=
    if catStr == "public" then CompanyCategory.publicWithShareCapital
    else if catStr == "guarantee" then CompanyCategory.companyLimitedByGuarantee
    else CompanyCategory.privateWithShareCapital
  let band :=
    match bandIdx with
    | 0 => DeliveryBand.within42Days
    | 1 => DeliveryBand.over42DaysTo3Months
    | 2 => DeliveryBand.over3MonthsTo6Months
    | 3 => DeliveryBand.over6MonthsTo9Months
    | _ => DeliveryBand.over9Months
  let fee := evalNar1FeeCents cat band
  jObj [
    ("ok", jBool true),
    ("rule_id", jStr "cap622k.nar1.annual_return_fee"),
    ("regime_applied", jStr "Cap. 622 s.662 & Cap. 622K Form NAR1 escalating registration fee"),
    ("fee_cents", jNat fee),
    ("fee_hkd", jStr (formatHKD fee)),
    ("saturday_deadline_extends", jBool false),
    ("lean_theorems", jArr [
      jStr "HKRules.Rules.Cap622.AnnualReturn.nar1_saturday_does_not_extend",
      jStr "HKRules.Rules.Cap622.AnnualReturn.nar1_private_fee_monotone",
      jStr "HKRules.Rules.Cap622.AnnualReturn.nar1_public_fee_monotone"
    ])
  ]

private def evalVisaCli (scheme : String) (a b c d : Nat) : String :=
  if scheme == "ttps" then
    let out := evalTtps a (b == 1) (c == 1) d
    let (elig, catName, months) :=
      match out with
      | .categoryA_36Months => (true, "Category A", 36)
      | .categoryB_24Months => (true, "Category B", 24)
      | .categoryC_24MonthsQuotaSubject => (true, "Category C (annual quota applies)", 24)
      | .ineligible => (false, "Ineligible", 0)
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "immd.ttps.eligibility"),
      ("regime_applied", jStr "ImmD Top Talent Pass Scheme (Cat A HK$2.5M 36m / Cat B & C 24m)"),
      ("eligible", jBool elig),
      ("category", jStr catName),
      ("initial_stay_months", jNat months),
      ("lean_theorems", jArr [jStr "HKRules.Rules.ImmD.TalentVisas.ttps_catA_grants_36m_without_degree"])
    ]
  else
    let bit (mask k : Nat) : Bool := ((mask >>> k) &&& 1) == 1
    let q : QmasCriteria12 := {
      c1_age18To50 := bit b 0
      c2_eligibleTopUniversityMasterOrDoctor := bit b 1
      c3_eligibleTopUniversityStemFocus := bit b 2
      c4_twoLanguagesProficientWrittenAndSpoken := bit b 3
      c5_englishProficientWrittenAndSpoken := bit b 4
      c6_fiveYearsGraduateExperience := bit b 5
      c7_threeYearsMncOrListedExperience := bit b 6
      c8_threeYearsDesignatedSectorTechFinanceTrade := bit b 7
      c9_twoYearsInternationalExperience := bit b 8
      c10_annualIncomeAtLeast1MHKD := bit b 9
      c11_ownsBusinessProfitAtLeast5MHKD := bit b 10
      c12_ownsListedCompany := bit b 11
    }
    let (elig, score) := evalQmasEligible (bit a 0) (bit a 1) (bit a 2) (bit a 3) q
    jObj [
      ("ok", jBool true),
      ("rule_id", jStr "immd.qmas.gpt12"),
      ("regime_applied", jStr "ImmD Enhanced QMAS General Points Test (6-of-12 criteria threshold)"),
      ("eligible", jBool elig),
      ("criteria_met", jNat score),
      ("criteria_required", jNat 6),
      ("lean_theorems", jArr [jStr "HKRules.Rules.ImmD.TalentVisas.qmas_score_bounded"])
    ]

private def parseAccountKind (s : String) : AccountKind :=
  if s == "current" then .current
  else if s == "time_deposit" then .timeDeposit
  else if s == "structured_deposit" then .structuredDeposit
  else if s == "bearer_or_offshore" then .bearerOrOffshore
  else .savings

private def parseDpsAccount (tok : String) : Option AccountEntry :=
  match tok.splitOn ":" with
  | [balStr, kindStr, termStr, holdersStr] =>
    match String.toNat? balStr, String.toNat? termStr, String.toNat? holdersStr with
    | some bal, some term, some holders =>
      some {
        balanceCents := bal
        kind := parseAccountKind kindStr
        termMonths := term
        jointHolders := holders
      }
    | _, _, _ => none
  | _ => none

private def evalDpsCli (memberStr : String) (dateStr : String) (spec : String) : String :=
  let isMember := memberStr == "1"
  let d := (parseISO dateStr).getD cap584Dps800kCutoff
  let isPost2024 := YMD.le cap584Dps800kCutoff d
  let trimmed := spec.trimAscii.toString
  let parts := if trimmed.isEmpty || trimmed == "none" then [] else trimmed.splitOn ","
  let accounts := parts.filterMap parseDpsAccount
  let summary := evalDepositProtection isMember d accounts
  let regime :=
    if isPost2024 then
      "Cap. 584 Deposit Protection Scheme (Amendment) Ordinance 2024 (HK$800,000 limit effective >= 2024-10-01)"
    else
      "Cap. 584 Deposit Protection Scheme Ordinance (pre-2024-10-01 HK$500,000 historical limit)"
  jObj [
    ("ok", jBool true),
    ("rule_id", jStr "cap584.dps.per_bank_compensation"),
    ("regime_applied", jStr regime),
    ("evaluation_date", jStr d.toISO),
    ("is_scheme_member_bank", jBool isMember),
    ("statutory_limit_cents", jNat summary.statutoryLimitCents),
    ("statutory_limit_hkd", jStr (formatHKD summary.statutoryLimitCents)),
    ("total_eligible_cents", jNat summary.totalEligibleCents),
    ("excluded_deposit_cents", jNat summary.excludedDepositCents),
    ("protected_payout_cents", jNat summary.protectedPayoutCents),
    ("protected_payout_hkd", jStr (formatHKD summary.protectedPayoutCents)),
    ("uninsured_excess_cents", jNat summary.uninsuredExcessCents),
    ("cap_binding", jBool summary.capBinding),
    ("lean_theorems", jArr [
      jStr "HKRules.Rules.Cap584.DepositProtection.dps_payout_le_statutory_limit",
      jStr "HKRules.Rules.Cap584.DepositProtection.dps_payout_le_eligible_principal",
      jStr "HKRules.Rules.Cap584.DepositProtection.dps_joint_equal_share_conservation",
      jStr "HKRules.Rules.Cap584.DepositProtection.dps_payout_monotone_in_eligible",
      jStr "HKRules.Rules.Cap584.DepositProtection.dps_over_60m_time_deposit_excluded"
    ])
  ]

private def emitBoundaryGrid : String :=
  let pricesHKD : List Nat := [
    3000000, 4000000, 4200000, 4323780, 4500000, 4600000, 4935480,
    6000000, 6642860, 9000000, 10080000, 20000000, 21739120,
    50000000, 100000000, 105000000, 109574470, 110000000
  ]
  let rows := pricesHKD.map (fun hkdVal =>
    let c := hkd hkdVal
    let s2 := evalScale2Post2026 c
    let s3 := evalScale3Post2026 c
    jObj [
      ("price_hkd", jNat hkdVal),
      ("scale2_2026_hkd", jNat (s2 / 100)),
      ("scale3_or_pre2026_hkd", jNat (s3 / 100)),
      ("delta_2026_hkd", jNat ((s2 - s3) / 100)),
      ("band", jStr (describeScale2Post2026Band c))
    ])
  jObj [("stamp_duty_grid", jArr rows)]

def main (args : List String) : IO UInt32 := do
  match args with
  | ["stamp", kind, centsStr, dateStr, extraStr] =>
    let cents := (String.toNat? centsStr).getD 0
    let extra := (String.toNat? extraStr).getD 0
    IO.println (evalStampCli kind cents dateStr extra)
    return 0
  | ["emp468", spec, priorStr] =>
    let prior := (String.toNat? priorStr).getD 0
    IO.println (eval468Cli spec prior)
    return 0
  | ["tax", kind, gStr, mStr, dStr, aStr, twoTierStr] =>
    IO.println (evalTaxCli kind ((String.toNat? gStr).getD 0) ((String.toNat? mStr).getD 0) ((String.toNat? dStr).getD 0) ((String.toNat? aStr).getD 0) (twoTierStr == "1"))
    return 0
  | ["nar1", catStr, bandStr] =>
    IO.println (evalNar1Cli catStr ((String.toNat? bandStr).getD 0))
    return 0
  | ["visa", scheme, aStr, bStr, cStr, dStr] =>
    IO.println (evalVisaCli scheme ((String.toNat? aStr).getD 0) ((String.toNat? bStr).getD 0) ((String.toNat? cStr).getD 0) ((String.toNat? dStr).getD 0))
    return 0
  | ["dps", memberStr, dateStr, spec] =>
    IO.println (evalDpsCli memberStr dateStr spec)
    return 0
  | ["sample-grid"] =>
    IO.println emitBoundaryGrid
    return 0
  | ["version"] =>
    IO.println "{\"name\": \"hk-rules-mcp\", \"version\": \"0.1.0\", \"lean\": \"4.36.0\"}"
    return 0
  | _ =>
    IO.eprintln "Usage: hk-rules <stamp|emp468|tax|nar1|visa|dps|sample-grid|version> ..."
    return 1
