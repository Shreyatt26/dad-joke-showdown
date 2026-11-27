-- Analysis plan from experiment_spec.md section 7. Run each statement with:
--   bq query --use_legacy_sql=false < file   (or paste into the BigQuery console)
-- Table: jokes_ab.runs (one row per topic; variant assigned by FARM_FINGERPRINT hash).

-- 1. Sanity: arm split and error rates
SELECT variant, COUNT(*) AS n, COUNTIF(status != 'ok') AS errors
FROM jokes_ab.runs GROUP BY variant ORDER BY variant;

-- 2. Primary: mean funniness by arm, and B minus A with a 95% CI (Welch, t ~ 1.984 for df ~ 100)
WITH s AS (
  SELECT variant, COUNT(*) n, AVG(funniness) m, STDDEV_SAMP(funniness) sd
  FROM jokes_ab.runs WHERE status = 'ok' GROUP BY variant
), a AS (SELECT * FROM s WHERE variant = 'A'), b AS (SELECT * FROM s WHERE variant = 'B')
SELECT
  a.n AS n_a, b.n AS n_b,
  ROUND(a.m, 3) AS mean_a, ROUND(b.m, 3) AS mean_b,
  ROUND(b.m - a.m, 3) AS diff_b_minus_a,
  ROUND(SQRT(a.sd*a.sd/a.n + b.sd*b.sd/b.n), 3) AS se,
  ROUND(b.m - a.m - 1.984*SQRT(a.sd*a.sd/a.n + b.sd*b.sd/b.n), 3) AS ci_low,
  ROUND(b.m - a.m + 1.984*SQRT(a.sd*a.sd/a.n + b.sd*b.sd/b.n), 3) AS ci_high
FROM a, b;

-- 3. Guardrails and diagnostics: flagged rate, latency p50/p95, joke length
SELECT variant,
  ROUND(100*AVG(CAST(flagged AS INT64)), 1) AS flagged_pct,
  APPROX_QUANTILES(latency_ms, 100)[OFFSET(50)] AS latency_p50_ms,
  APPROX_QUANTILES(latency_ms, 100)[OFFSET(95)] AS latency_p95_ms,
  ROUND(AVG(joke_chars), 1) AS avg_joke_chars,
  ROUND(CORR(joke_chars, funniness), 3) AS corr_length_funniness
FROM jokes_ab.runs WHERE status = 'ok' GROUP BY variant ORDER BY variant;

-- 4. Exploratory only: mean funniness by category and arm
SELECT category,
  ROUND(AVG(IF(variant='A', funniness, NULL)), 2) AS mean_a,
  ROUND(AVG(IF(variant='B', funniness, NULL)), 2) AS mean_b,
  ROUND(AVG(IF(variant='B', funniness, NULL)) - AVG(IF(variant='A', funniness, NULL)), 2) AS b_minus_a,
  COUNTIF(variant='A') AS n_a, COUNTIF(variant='B') AS n_b
FROM jokes_ab.runs WHERE status = 'ok' GROUP BY category ORDER BY b_minus_a DESC;

-- 5. Score distribution by arm
SELECT variant, funniness, COUNT(*) AS n
FROM jokes_ab.runs WHERE status = 'ok' GROUP BY variant, funniness ORDER BY variant, funniness;

-- 6. Leaderboard: 5 funniest jokes (ties broken by shorter joke)
SELECT variant, topic, funniness, joke
FROM jokes_ab.runs WHERE status = 'ok' ORDER BY funniness DESC, joke_chars ASC LIMIT 5;
