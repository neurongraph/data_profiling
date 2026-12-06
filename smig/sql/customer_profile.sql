-- Runbook §7 (SQLite port): customer-grain profile.
-- floor(months_between(DATE '2026-11-30', d)) is ported as whole calendar months, less one when the end day-of-month is
-- earlier than the start day, except when both dates are month ends (Databricks then returns a whole number).
DROP TABLE IF EXISTS business_data_profiling.customer_segmentation_scenario;
CREATE TABLE business_data_profiling.customer_segmentation_scenario AS
WITH rel_account AS (
  SELECT r.customer_id, r.account_id, r.balance_attribution_share, a.product_type, a.current_balance_gbp, a.current_credit_exposure_gbp,
         a.average_monthly_balance_gbp, a.monthly_deposits_gbp, a.monthly_withdrawals_gbp, a.deposit_consistency_months,
         a.transaction_count_12m, a.interest_rate_pct
  FROM business_data_profiling.segmentation_relationship_scenario r
  JOIN business_data_profiling.segmentation_account_scenario a ON r.account_id = a.account_id),
holdings AS (
  SELECT customer_id,
    count(DISTINCT account_id) AS account_count,
    count(DISTINCT product_type) AS product_type_count,
    count(DISTINCT CASE WHEN product_type = 'SAVINGS' THEN account_id END) AS savings_account_count,
    round(coalesce(sum(CASE WHEN product_type = 'SAVINGS' THEN coalesce(current_balance_gbp, 0) * balance_attribution_share ELSE 0 END), 0), 2) AS attributed_savings_balance_gbp,
    round(coalesce(sum(CASE WHEN product_type = 'SAVINGS' THEN (coalesce(monthly_deposits_gbp, 0) - coalesce(monthly_withdrawals_gbp, 0)) * balance_attribution_share ELSE 0 END), 0), 2) AS monthly_net_savings_gbp,
    round(coalesce(sum(CASE WHEN product_type IN ('MORTGAGE','CREDIT_CARD','PERSONAL_LOAN') THEN coalesce(current_credit_exposure_gbp, 0) * balance_attribution_share ELSE 0 END), 0), 2) AS attributed_credit_exposure_gbp,
    round(coalesce(sum(CASE WHEN product_type = 'SAVINGS' THEN coalesce(average_monthly_balance_gbp, 0) * balance_attribution_share ELSE 0 END), 0), 2) AS avg_monthly_balance_gbp,
    round(coalesce(sum(CASE WHEN product_type = 'SAVINGS' THEN coalesce(monthly_deposits_gbp, 0) * balance_attribution_share ELSE 0 END), 0), 2) AS avg_monthly_deposit_gbp,
    round(avg(CASE WHEN product_type = 'SAVINGS' THEN deposit_consistency_months END), 2) AS avg_deposit_consistency_months,
    sum(transaction_count_12m) AS transaction_count_12m,
    sum(CASE WHEN product_type = 'SAVINGS' THEN transaction_count_12m ELSE 0 END) AS savings_transaction_count_12m
  FROM rel_account GROUP BY customer_id),
joint_counts AS (
  SELECT customer_id, count(DISTINCT account_id) AS joint_account_count
  FROM business_data_profiling.segmentation_relationship_scenario WHERE ownership_type = 'JOINT' GROUP BY customer_id),
monthly_customer AS (
  SELECT r.customer_id, h.month_offset, round(sum(h.closing_balance_gbp * r.balance_attribution_share), 2) AS attributed_balance_gbp
  FROM business_data_profiling.segmentation_relationship_scenario r
  JOIN business_data_profiling.segmentation_balance_history_scenario h ON r.account_id = h.account_id
  GROUP BY r.customer_id, h.month_offset),
trend AS (
  SELECT customer_id, max(CASE WHEN month_offset = 0 THEN attributed_balance_gbp END) AS latest_balance,
         max(CASE WHEN month_offset = 11 THEN attributed_balance_gbp END) AS prior_balance
  FROM monthly_customer GROUP BY customer_id),
base AS (
  SELECT c.customer_id, c.age_years, c.annual_income_gbp, c.employment_status, c.region, c.customer_onboard_date, c.digital_engagement,
         c.credit_risk_band, c.relationship_profitability_gbp, h.account_count, h.product_type_count, h.savings_account_count,
         coalesce(j.joint_account_count, 0) AS joint_account_count, h.attributed_savings_balance_gbp, h.monthly_net_savings_gbp,
         h.attributed_credit_exposure_gbp, h.avg_monthly_balance_gbp, h.avg_monthly_deposit_gbp, h.avg_deposit_consistency_months,
         h.transaction_count_12m, h.savings_transaction_count_12m, t.latest_balance, t.prior_balance,
         (2026 - CAST(strftime('%Y', c.customer_onboard_date) AS INTEGER)) * 12 + (11 - CAST(strftime('%m', c.customer_onboard_date) AS INTEGER))
           - CASE WHEN CAST(strftime('%d', c.customer_onboard_date) AS INTEGER) > 30                 -- start day later than end day (30) ...
                   AND strftime('%d', date(c.customer_onboard_date, '+1 day')) <> '01' THEN 1 ELSE 0 END  -- ... and not both month ends
           AS customer_tenure_months
  FROM business_data_profiling.segmentation_customer_scenario c
  LEFT JOIN holdings h ON c.customer_id = h.customer_id
  LEFT JOIN joint_counts j ON c.customer_id = j.customer_id
  LEFT JOIN trend t ON c.customer_id = t.customer_id)
SELECT customer_id, age_years,
  CASE WHEN age_years < 18 THEN 'UNDER_18' WHEN age_years <= 25 THEN '18_25' WHEN age_years <= 35 THEN '26_35' WHEN age_years <= 45 THEN '36_45'
       WHEN age_years <= 60 THEN '46_60' WHEN age_years <= 75 THEN '61_75' ELSE 'OVER_75' END AS age_band,
  annual_income_gbp,
  CASE WHEN annual_income_gbp < 25000 THEN 'LOW_LT_25K' WHEN annual_income_gbp < 40000 THEN 'LOWER_MIDDLE_25_40K' WHEN annual_income_gbp < 60000 THEN 'MIDDLE_40_60K'
       WHEN annual_income_gbp < 100000 THEN 'UPPER_MIDDLE_60_100K' WHEN annual_income_gbp < 150000 THEN 'HIGH_100_150K' ELSE 'AFFLUENT_150K_PLUS' END AS income_band,
  employment_status, region, customer_onboard_date, customer_tenure_months,
  CASE WHEN customer_tenure_months < 6 THEN 'LT_6M' WHEN customer_tenure_months < 12 THEN '6_12M' WHEN customer_tenure_months < 36 THEN '1_3Y'
       WHEN customer_tenure_months < 60 THEN '3_5Y' WHEN customer_tenure_months < 120 THEN '5_10Y' ELSE 'GT_10Y' END AS customer_tenure_band,
  digital_engagement, credit_risk_band, relationship_profitability_gbp,
  CASE WHEN relationship_profitability_gbp < 0 THEN 'NEGATIVE' WHEN relationship_profitability_gbp < 100 THEN 'LOW' WHEN relationship_profitability_gbp < 1000 THEN 'MEDIUM'
       WHEN relationship_profitability_gbp < 5000 THEN 'HIGH' ELSE 'STRATEGIC' END AS customer_value_band,
  account_count, product_type_count, savings_account_count, joint_account_count,
  CASE WHEN product_type_count <= 1 THEN 'SINGLE_PRODUCT' WHEN product_type_count <= 3 THEN '2_3_PRODUCTS' WHEN product_type_count <= 5 THEN '4_5_PRODUCTS'
       ELSE 'OVER_5_PRODUCTS' END AS product_holdings_band,
  attributed_savings_balance_gbp, avg_monthly_balance_gbp,
  CASE WHEN attributed_savings_balance_gbp = 0 THEN 'ZERO' WHEN attributed_savings_balance_gbp < 1000 THEN 'LT_1K' WHEN attributed_savings_balance_gbp < 5000 THEN '1K_5K'
       WHEN attributed_savings_balance_gbp < 25000 THEN '5K_25K' WHEN attributed_savings_balance_gbp < 100000 THEN '25K_100K' ELSE 'GT_100K' END AS savings_balance_band,
  avg_monthly_deposit_gbp, monthly_net_savings_gbp,
  CASE WHEN monthly_net_savings_gbp < 0 THEN 'NET_WITHDRAWER' WHEN monthly_net_savings_gbp = 0 THEN 'ZERO_CONTRIBUTION' WHEN monthly_net_savings_gbp < 250 THEN 'LT_250'
       WHEN monthly_net_savings_gbp < 1000 THEN '250_1K' ELSE 'GT_1K' END AS monthly_savings_contribution_band,
  CASE WHEN savings_account_count = 0 THEN 'NO_SAVINGS_ACCOUNT' WHEN savings_transaction_count_12m = 0 THEN 'DORMANT_SAVER'
       WHEN monthly_net_savings_gbp < 0 THEN 'NET_WITHDRAWER' WHEN avg_deposit_consistency_months >= 9 THEN 'REGULAR_SAVER' ELSE 'OCCASIONAL_SAVER' END AS savings_behaviour,
  CASE WHEN savings_account_count = 0 THEN 'NOT_APPLICABLE' WHEN avg_deposit_consistency_months >= 10 THEN 'STABLE'
       WHEN avg_deposit_consistency_months >= 6 THEN 'MODERATE' ELSE 'VARIABLE' END AS deposit_stability_band,
  transaction_count_12m, savings_transaction_count_12m,
  CASE WHEN transaction_count_12m = 0 THEN 'INACTIVE' WHEN transaction_count_12m <= 12 THEN 'LOW' WHEN transaction_count_12m <= 52 THEN 'MEDIUM'
       WHEN transaction_count_12m <= 260 THEN 'HIGH' ELSE 'VERY_HIGH' END AS transaction_activity_band,
  CASE WHEN savings_account_count = 0 THEN 'NOT_APPLICABLE' WHEN latest_balance > prior_balance * 1.10 THEN 'INCREASING'
       WHEN latest_balance < prior_balance * 0.90 THEN 'DECREASING' ELSE 'STABLE' END AS savings_balance_trend,
  attributed_credit_exposure_gbp, '2026-11-30' AS scenario_as_of, 'SIMULATED_SCENARIO' AS data_status
FROM base;
