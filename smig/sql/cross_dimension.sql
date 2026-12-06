-- Runbook §9 (SQLite port): eight cross-dimensional combinations
DROP TABLE IF EXISTS business_data_profiling.cross_dimension_profile_scenario;
CREATE TABLE business_data_profiling.cross_dimension_profile_scenario AS
WITH c AS (SELECT * FROM business_data_profiling.customer_segmentation_scenario),
combos AS (
  SELECT 'AGE_X_INCOME_X_SAVINGS_BALANCE' AS combination, 'CUSTOMER' AS grain, 'AGE' AS dim1, age_band AS band1, 'INCOME' AS dim2, income_band AS band2,
         'SAVINGS_BALANCE' AS dim3, savings_balance_band AS band3, count(*) AS entity_count, round(avg(attributed_savings_balance_gbp), 2) AS metric_value,
         'AVG_ATTRIBUTED_SAVINGS_BALANCE_GBP' AS metric
  FROM c GROUP BY age_band, income_band, savings_balance_band
  UNION ALL
  SELECT 'INCOME_X_MONTHLY_SAVINGS_CONTRIBUTION', 'CUSTOMER', 'INCOME', income_band, 'MONTHLY_SAVINGS_CONTRIBUTION', monthly_savings_contribution_band, '', '',
         count(*), round(avg(monthly_net_savings_gbp), 2), 'AVG_MONTHLY_NET_SAVINGS_GBP'
  FROM c GROUP BY income_band, monthly_savings_contribution_band
  UNION ALL
  SELECT 'TENURE_X_BALANCE_TREND', 'CUSTOMER', 'CUSTOMER_TENURE', customer_tenure_band, 'BALANCE_TREND', savings_balance_trend, '', '',
         count(*), round(avg(attributed_savings_balance_gbp), 2), 'AVG_ATTRIBUTED_SAVINGS_BALANCE_GBP'
  FROM c GROUP BY customer_tenure_band, savings_balance_trend
  UNION ALL
  SELECT 'BALANCE_X_PRODUCT_X_INTEREST_RATE', 'ACCOUNT', 'SAVINGS_BALANCE', balance_band, 'PRODUCT', product_type, 'INTEREST_RATE', interest_rate_band,
         count(*), round(avg(current_balance_gbp), 2), 'AVG_ACCOUNT_BALANCE_GBP'
  FROM business_data_profiling.segmentation_account_scenario WHERE product_type = 'SAVINGS' GROUP BY balance_band, product_type, interest_rate_band
  UNION ALL
  SELECT 'AGE_X_DIGITAL_ENGAGEMENT', 'CUSTOMER', 'AGE', age_band, 'DIGITAL_ENGAGEMENT', digital_engagement, '', '',
         count(*), round(avg(attributed_savings_balance_gbp), 2), 'AVG_ATTRIBUTED_SAVINGS_BALANCE_GBP'
  FROM c GROUP BY age_band, digital_engagement
  UNION ALL
  SELECT 'PRODUCT_HOLDINGS_X_CREDIT_RISK', 'CUSTOMER', 'PRODUCT_HOLDINGS', product_holdings_band, 'CREDIT_RISK', credit_risk_band, '', '',
         count(*), round(avg(attributed_credit_exposure_gbp), 2), 'AVG_ATTRIBUTED_CREDIT_EXPOSURE_GBP'
  FROM c GROUP BY product_holdings_band, credit_risk_band
  UNION ALL
  SELECT 'REGION_X_INCOME_X_SAVINGS_BALANCE', 'CUSTOMER', 'REGION', region, 'INCOME', income_band, 'SAVINGS_BALANCE', savings_balance_band,
         count(*), round(avg(attributed_savings_balance_gbp), 2), 'AVG_ATTRIBUTED_SAVINGS_BALANCE_GBP'
  FROM c GROUP BY region, income_band, savings_balance_band
  UNION ALL
  SELECT 'DEPOSIT_STABILITY_X_BALANCE', 'CUSTOMER', 'DEPOSIT_STABILITY', deposit_stability_band, 'SAVINGS_BALANCE', savings_balance_band, '', '',
         count(*), round(avg(attributed_savings_balance_gbp), 2), 'AVG_ATTRIBUTED_SAVINGS_BALANCE_GBP'
  FROM c GROUP BY deposit_stability_band, savings_balance_band)
SELECT combination, grain, dim1 AS dimension_1, band1 AS band_1, dim2 AS dimension_2, band2 AS band_2, dim3 AS dimension_3, band3 AS band_3,
       entity_count, metric_value AS mean_metric_value, metric AS metric_name, '2026-11-30' AS scenario_as_of, 'SIMULATED_SCENARIO' AS data_status
FROM combos;
