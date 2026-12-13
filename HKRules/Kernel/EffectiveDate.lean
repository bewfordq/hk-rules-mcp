/-
  HKRules.Kernel.EffectiveDate
  Deterministic ISO-8601 date representation and statutory regime cutoffs.
-/

namespace HKRules.Kernel.EffectiveDate

/-- Calendar date in Gregorian YYYY-MM-DD order. -/
structure YMD where
  year : Nat
  month : Nat
  day : Nat
  deriving Repr, DecidableEq

/-- Monotone integer date key `YYYYMMDD` for exact chronological ordering. -/
def YMD.toKey (d : YMD) : Nat :=
  d.year * 10000 + d.month * 100 + d.day

def YMD.le (a b : YMD) : Bool :=
  decide (a.toKey ≤ b.toKey)

private def pad2 (n : Nat) : String :=
  if n < 10 then s!"0{n}" else toString n

def YMD.toISO (d : YMD) : String :=
  s!"{d.year}-{pad2 d.month}-{pad2 d.day}"

/-- Parse `YYYY-MM-DD` into `Option YMD`. -/
def parseISO (s : String) : Option YMD :=
  match s.trimAscii.toString.splitOn "-" with
  | [yStr, mStr, dStr] =>
    match String.toNat? yStr, String.toNat? mStr, String.toNat? dStr with
    | some y, some m, some d =>
      if y ≥ 1900 && m ≥ 1 && m ≤ 12 && d ≥ 1 && d ≤ 31 then
        some { year := y, month := m, day := d }
      else
        none
    | _, _, _ => none
  | _ => none

/-- Employment (Amendment) Ordinance 2025 ("468" rule) effective cutoff: 18 January 2026. -/
def cap57Rule468Cutoff : YMD :=
  { year := 2026, month := 1, day := 18 }

/-- Stamp Duty (Amendment) 2026-27 Budget Scale 1/2 & Scale 3 cutoff: 26 February 2026. -/
def cap117Budget2026Cutoff : YMD :=
  { year := 2026, month := 2, day := 26 }

/-- Prior Stamp Duty HK$4M HK$100 band cutoff: 26 February 2025. -/
def cap117Budget2025Cutoff : YMD :=
  { year := 2025, month := 2, day := 26 }

theorem cutoff_order_2025_2026 :
    cap117Budget2025Cutoff.toKey < cap57Rule468Cutoff.toKey ∧
      cap57Rule468Cutoff.toKey < cap117Budget2026Cutoff.toKey := by
  decide

/-- Deposit Protection Scheme (Amendment) Ordinance 2024 HK$800,000 limit cutoff: 1 October 2024. -/
def cap584Dps800kCutoff : YMD :=
  { year := 2024, month := 10, day := 1 }

end HKRules.Kernel.EffectiveDate
