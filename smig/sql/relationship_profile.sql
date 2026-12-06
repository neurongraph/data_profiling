-- Runbook §8 (SQLite port): customer-account relationship profile
DROP TABLE IF EXISTS business_data_profiling.customer_account_profile_scenario;
CREATE TABLE business_data_profiling.customer_account_profile_scenario AS
SELECT r.relationship_id, r.customer_id, r.account_id, r.ownership_type, r.holder_role, r.holder_count, r.balance_attribution_share,
       cs.age_band, cs.income_band, c.employment_status, c.region, cs.customer_tenure_band, c.digital_engagement, c.credit_risk_band,
       a.product_type, a.product_subtype, a.account_status, a.account_tenure_band, a.balance_band, a.interest_rate_band, a.current_balance_gbp,
       round(a.current_balance_gbp * r.balance_attribution_share, 2) AS attributed_balance_gbp,
       a.average_monthly_balance_gbp, a.monthly_deposits_gbp, a.monthly_withdrawals_gbp, a.savings_behaviour, a.deposit_stability_band,
       a.transaction_count_12m, a.transaction_activity_band, a.currency_code, '2026-11-30' AS scenario_as_of, 'SIMULATED_SCENARIO' AS data_status
FROM business_data_profiling.segmentation_relationship_scenario r
JOIN business_data_profiling.segmentation_customer_scenario c ON r.customer_id = c.customer_id
JOIN business_data_profiling.customer_segmentation_scenario cs ON r.customer_id = cs.customer_id
JOIN business_data_profiling.segmentation_account_scenario a ON r.account_id = a.account_id;
