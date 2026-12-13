/-
  Kernel axiom audit for HKRules exported statutory theorems.
  Verified during `scripts/check.sh` to ensure pure constructive Lean kernel proofs
  with zero unproven assumptions or non-kernel reductions.
-/

import HKRules

#print axioms HKRules.Kernel.Money.ceilToDollarCents_monotone
#print axioms HKRules.Kernel.Money.mulRatioCeilDollar_monotone
#print axioms HKRules.Rules.Cap117.StampDuty.scale2Post2026_whole_dollar
#print axioms HKRules.Rules.Cap117.StampDuty.legco_2026_brief_benchmarks
#print axioms HKRules.Rules.Cap117.StampDuty.scale2Post2026_all_12_handoffs_no_drop
#print axioms HKRules.Rules.Cap117.StampDuty.scale2Post2026_monotone
#print axioms HKRules.Rules.Cap117.StampDuty.scale3Post2026_monotone
#print axioms HKRules.Rules.Cap117.StampDuty.scale2_ge_scale3_post2026
#print axioms HKRules.Rules.Cap57.Continuous468.legacy18h_implies_post2026_17h
#print axioms HKRules.Rules.Cap57.Continuous468.note1_first_three_weeks_exclusion_trap
#print axioms HKRules.Rules.Cap57.Continuous468.rule468_rescues_week4_dip
#print axioms HKRules.Rules.Cap57.Continuous468.straddle_cutoff_jan_18_2026
#print axioms HKRules.Rules.Cap622.AnnualReturn.nar1_saturday_does_not_extend
#print axioms HKRules.Rules.Cap622.AnnualReturn.nar1_private_fee_monotone
#print axioms HKRules.Rules.IRD.Tax2026.salaries_tax_never_exceeds_standard_rate
#print axioms HKRules.Rules.IRD.Tax2026.corp_profits_two_tier_le_flat
#print axioms HKRules.Rules.ImmD.TalentVisas.qmas_score_bounded
#print axioms HKRules.Rules.ImmD.TalentVisas.ttps_catA_grants_36m_without_degree
#print axioms HKRules.Rules.Cap584.DepositProtection.dps_payout_le_statutory_limit
#print axioms HKRules.Rules.Cap584.DepositProtection.dps_payout_le_eligible_principal
#print axioms HKRules.Rules.Cap584.DepositProtection.dps_joint_equal_share_conservation
#print axioms HKRules.Rules.Cap584.DepositProtection.dps_payout_monotone_in_eligible
#print axioms HKRules.Rules.Cap584.DepositProtection.dps_over_60m_time_deposit_excluded
