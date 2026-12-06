-- Baseline source segmentation (delivery report): deduplicated CUSNBR -> PARTY_ID join, CUSCAT x age band, cells n<10 suppressed
DROP TABLE IF EXISTS business_data_profiling.customer_segment_summary;
CREATE TABLE business_data_profiling.customer_segment_summary AS
WITH cust AS (SELECT DISTINCT CUSNBR, CUSCAT FROM customer_savings_source.baseline_ba000),
party AS (SELECT DISTINCT PARTY_ID, DTEBIR FROM customer_savings_source.baseline_ba001),
j AS (SELECT c.CUSCAT,
             CAST((julianday('2026-11-30') - julianday(substr(p.DTEBIR,1,4)||'-'||substr(p.DTEBIR,5,2)||'-'||substr(p.DTEBIR,7,2))) / 365.25 AS INTEGER) AS age
      FROM cust c JOIN party p ON p.PARTY_ID = c.CUSNBR),
g AS (SELECT CUSCAT AS customer_category_code,
             CASE WHEN age < 18 THEN 'UNDER_18' WHEN age <= 25 THEN '18_25' WHEN age <= 35 THEN '26_35' WHEN age <= 45 THEN '36_45'
                  WHEN age <= 60 THEN '46_60' WHEN age <= 75 THEN '61_75' ELSE 'OVER_75' END AS age_band, count(*) AS n
      FROM j GROUP BY 1, 2)
SELECT customer_category_code, age_band, CASE WHEN n < 10 THEN NULL ELSE n END AS customer_count, CASE WHEN n < 10 THEN 1 ELSE 0 END AS suppressed,
       '2026-11-30' AS scenario_as_of, 'SIMULATED_SCENARIO' AS data_status
FROM g;
