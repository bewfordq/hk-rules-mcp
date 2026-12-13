/-
  HKRules.Rules.Cap584.DepositProtection
  Deposit Protection Scheme Ordinance (Cap. 584, s.27 & Schedule 1) and
  Deposit Protection Scheme (Amendment) Ordinance 2024 (effective 1 October 2024):
  HK$800,000 per-depositor, per-Scheme-member-bank compensation limit,
  pre-2024-10-01 HK$500,000 historical limit routing, joint-account equal-share
  integer-cent attribution, and >60-month / structured / offshore exclusions.
-/

import HKRules.Kernel.Money
import HKRules.Kernel.EffectiveDate

namespace HKRules.Rules.Cap584.DepositProtection

open HKRules.Kernel.Money
open HKRules.Kernel.EffectiveDate

def dpsLimitPre20241001Cents : Cents := hkd 500000
def dpsLimitPost20241001Cents : Cents := hkd 800000
def dpsMaxTimeDepositMonths : Nat := 60

inductive AccountKind where
  | savings
  | current
  | timeDeposit
  | structuredDeposit
  | bearerOrOffshore
  deriving Repr, DecidableEq

structure AccountEntry where
  balanceCents : Cents
  kind : AccountKind := .savings
  termMonths : Nat := 0
  jointHolders : Nat := 1
  deriving Repr, DecidableEq

/-- Active statutory compensation ceiling per depositor per Scheme member bank on `evalDate`. -/
def statutoryLimitCents (evalDate : YMD) : Cents :=
  if YMD.le cap584Dps800kCutoff evalDate then
    dpsLimitPost20241001Cents
  else
    dpsLimitPre20241001Cents

/-- Cap. 584 Schedule 1 deposit product protection check (prior to bank membership check). -/
def isProductProtected (kind : AccountKind) (termMonths : Nat) : Bool :=
  match kind with
  | .savings => true
  | .current => true
  | .timeDeposit => decide (termMonths ≤ dpsMaxTimeDepositMonths)
  | .structuredDeposit => false
  | .bearerOrOffshore => false

/-- Normalize joint-holder denominator so total functions remain well-defined on `0`. -/
def normHolders (holders : Nat) : Nat :=
  if holders == 0 then 1 else holders

/-- Depositor's attributable share of an account under Cap. 584 s.27(2) equal-share presumption. -/
def evalAttributableShareCents (acc : AccountEntry) : Cents :=
  acc.balanceCents / normHolders acc.jointHolders

/-- Eligible protected principal contributed by a single account. -/
def evalAccountEligibleCents (isSchemeMemberBank : Bool) (acc : AccountEntry) : Cents :=
  if isSchemeMemberBank && isProductProtected acc.kind acc.termMonths then
    evalAttributableShareCents acc
  else
    0

/-- Excluded deposit share contributed by a single account. -/
def evalAccountExcludedCents (isSchemeMemberBank : Bool) (acc : AccountEntry) : Cents :=
  if isSchemeMemberBank && isProductProtected acc.kind acc.termMonths then
    0
  else
    evalAttributableShareCents acc

/-- Aggregate eligible deposit shares across all accounts held at the same institution. -/
def sumEligibleCents (isSchemeMemberBank : Bool) : List AccountEntry → Cents
  | [] => 0
  | acc :: rest =>
    evalAccountEligibleCents isSchemeMemberBank acc + sumEligibleCents isSchemeMemberBank rest

/-- Aggregate excluded deposit shares across all accounts held at the same institution. -/
def sumExcludedCents (isSchemeMemberBank : Bool) : List AccountEntry → Cents
  | [] => 0
  | acc :: rest =>
    evalAccountExcludedCents isSchemeMemberBank acc + sumExcludedCents isSchemeMemberBank rest

/-- Compute protected payout from aggregated eligible principal, membership flag, and evaluation date. -/
def evalPayoutFromEligible (isSchemeMemberBank : Bool) (evalDate : YMD) (totalEligibleCents : Cents) :
    Cents :=
  if !isSchemeMemberBank then
    0
  else
    let lim := statutoryLimitCents evalDate
    if totalEligibleCents ≤ lim then totalEligibleCents else lim

structure DpsEvalSummary where
  statutoryLimitCents : Cents
  totalEligibleCents : Cents
  excludedDepositCents : Cents
  protectedPayoutCents : Cents
  uninsuredExcessCents : Cents
  capBinding : Bool
  deriving Repr, DecidableEq

def evalDepositProtection (isSchemeMemberBank : Bool) (evalDate : YMD) (accounts : List AccountEntry) :
    DpsEvalSummary :=
  let lim := statutoryLimitCents evalDate
  let elig := sumEligibleCents isSchemeMemberBank accounts
  let excl := sumExcludedCents isSchemeMemberBank accounts
  let payout := evalPayoutFromEligible isSchemeMemberBank evalDate elig
  let uninsured := elig - payout
  let binding := isSchemeMemberBank && decide (elig > lim)
  {
    statutoryLimitCents := lim
    totalEligibleCents := elig
    excludedDepositCents := excl
    protectedPayoutCents := payout
    uninsuredExcessCents := uninsured
    capBinding := binding
  }

theorem statutoryLimitCents_le_800k (evalDate : YMD) :
    statutoryLimitCents evalDate ≤ dpsLimitPost20241001Cents := by
  unfold statutoryLimitCents dpsLimitPost20241001Cents dpsLimitPre20241001Cents hkd Cents
  cases YMD.le cap584Dps800kCutoff evalDate <;> decide

theorem dps_payout_le_statutory_limit
    (isSchemeMemberBank : Bool) (evalDate : YMD) (accounts : List AccountEntry) :
    (evalDepositProtection isSchemeMemberBank evalDate accounts).protectedPayoutCents ≤
      statutoryLimitCents evalDate ∧
    (evalDepositProtection isSchemeMemberBank evalDate accounts).protectedPayoutCents ≤
      dpsLimitPost20241001Cents := by
  have hLim : statutoryLimitCents evalDate ≤ dpsLimitPost20241001Cents :=
    statutoryLimitCents_le_800k evalDate
  unfold evalDepositProtection evalPayoutFromEligible
  cases isSchemeMemberBank
  · simp
  · dsimp
    by_cases h : sumEligibleCents true accounts ≤ statutoryLimitCents evalDate
    · simp only [h, ↓reduceIte]
      exact ⟨trivial, Nat.le_trans h hLim⟩
    · simp only [h, ↓reduceIte]
      exact ⟨Nat.le_refl _, hLim⟩

theorem dps_payout_le_eligible_principal
    (isSchemeMemberBank : Bool) (evalDate : YMD) (accounts : List AccountEntry) :
    let r := evalDepositProtection isSchemeMemberBank evalDate accounts
    r.protectedPayoutCents ≤ r.totalEligibleCents ∧
      (isSchemeMemberBank = true →
        r.protectedPayoutCents + r.uninsuredExcessCents = r.totalEligibleCents) := by
  unfold evalDepositProtection evalPayoutFromEligible
  cases isSchemeMemberBank
  · simp
  · dsimp
    by_cases h : sumEligibleCents true accounts ≤ statutoryLimitCents evalDate
    · simp only [h, ↓reduceIte]
      exact ⟨Nat.le_refl _, fun _ => by unfold Cents; omega⟩
    · have hge : statutoryLimitCents evalDate ≤ sumEligibleCents true accounts :=
        Nat.le_of_not_ge h
      simp only [h, ↓reduceIte]
      exact ⟨hge, fun _ => Nat.add_sub_of_le hge⟩

theorem dps_joint_equal_share_conservation (balance holders : Nat) :
    (balance / holders) * holders ≤ balance :=
  Nat.div_mul_le_self balance holders

theorem dps_payout_monotone_in_eligible
    (isSchemeMemberBank : Bool) (evalDate : YMD) {e1 e2 : Cents} (h : e1 ≤ e2) :
    evalPayoutFromEligible isSchemeMemberBank evalDate e1 ≤
      evalPayoutFromEligible isSchemeMemberBank evalDate e2 := by
  unfold evalPayoutFromEligible Cents at *
  cases isSchemeMemberBank
  · simp
  · dsimp
    by_cases h1 : e1 ≤ statutoryLimitCents evalDate <;>
      by_cases h2 : e2 ≤ statutoryLimitCents evalDate
    · simp only [h1, h2, ↓reduceIte]; exact h
    · simp only [h1, h2, ↓reduceIte]
    · exfalso; exact h1 (Nat.le_trans h h2)
    · simp only [h1, h2, ↓reduceIte]; exact Nat.le_refl _

theorem dps_over_60m_time_deposit_excluded
    (isSchemeMemberBank : Bool) (balanceCents termMonths jointHolders : Nat)
    (hTerm : termMonths > dpsMaxTimeDepositMonths) :
    evalAccountEligibleCents isSchemeMemberBank
      {
        balanceCents := balanceCents
        kind := .timeDeposit
        termMonths := termMonths
        jointHolders := jointHolders
      } = 0 := by
  have hNotLe : ¬(termMonths ≤ dpsMaxTimeDepositMonths) := by omega
  simp [evalAccountEligibleCents, isProductProtected, hNotLe]

end HKRules.Rules.Cap584.DepositProtection
