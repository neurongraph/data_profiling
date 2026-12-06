-- Baseline source segmentation (delivery report): de-duplicated CUSNBR -> PARTY_ID join, CUSCAT x age band, cells n<10 suppressed.
-- One row per key: exact repeats (S16) collapse; a key carrying two different CUSCAT / DTEBIR values is excluded and counted
-- by the checks in smig.segmentation.validate_derived, never double counted here. Codes only: no label without a glossary.
DROP TABLE IF EXISTS business_data_profiling.customer_segment_summary;
CREATE TABLE business_data_profiling.customer_segment_summary AS
WITH cust AS (SELECT CUSNBR, min(CUSCAT) AS CUSCAT FROM customer_savings_source.baseline_ba000
              WHERE CUSNBR IS NOT NULL GROUP BY CUSNBR HAVING count(DISTINCT CUSCAT) = 1),
party AS (SELECT PARTY_ID, min(DTEBIR) AS DTEBIR FROM customer_savings_source.baseline_ba001
          WHERE PARTY_ID IS NOT NULL GROUP BY PARTY_ID HAVING count(DISTINCT DTEBIR) = 1),
j AS (SELECT c.CUSCAT, 2026 - p.DTEBIR / 10000 - CASE WHEN p.DTEBIR % 10000 > 1130 THEN 1 ELSE 0 END AS age   -- exact age at 2026-11-30
      FROM cust c JOIN party p ON p.PARTY_ID = c.CUSNBR),
g AS (SELECT CUSCAT AS customer_category_code,
             CASE WHEN age < 18 THEN 'UNDER_18' WHEN age <= 25 THEN '18_25' WHEN age <= 35 THEN '26_35' WHEN age <= 45 THEN '36_45'
                  WHEN age <= 60 THEN '46_60' WHEN age <= 75 THEN '61_75' ELSE 'OVER_75' END AS age_band, count(*) AS n
      FROM j GROUP BY 1, 2)
SELECT customer_category_code, age_band, CASE WHEN n < 10 THEN NULL ELSE n END AS customer_count, CASE WHEN n < 10 THEN 1 ELSE 0 END AS suppressed,
       '2026-11-30' AS scenario_as_of, 'SIMULATED_SCENARIO' AS data_status
FROM g;
