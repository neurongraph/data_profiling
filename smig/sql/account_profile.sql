-- Runbook §6 (SQLite port): account-grain profile
DROP TABLE IF EXISTS business_data_profiling.account_segmentation_profile_scenario;
CREATE TABLE business_data_profiling.account_segmentation_profile_scenario AS
SELECT account_id, product_type, product_subtype, account_open_date, account_tenure_months, account_tenure_band, account_status,
       current_balance_gbp, average_monthly_balance_gbp, minimum_monthly_balance_gbp, balance_band, current_credit_exposure_gbp,
       interest_rate_pct, interest_rate_band, monthly_deposits_gbp, monthly_withdrawals_gbp, savings_behaviour, deposit_stability_band,
       transaction_count_12m, transaction_activity_band, digital_transactions_pct, last_activity_date, balance_trend, currency_code,
       scenario_as_of, data_status
FROM business_data_profiling.segmentation_account_scenario;
