-- The Dad Joke Showdown: BigQuery schema + analysis
-- Replace `my-project` with your project ID.
-- Works in the BigQuery sandbox: load data via CSV upload or a load job (no streaming inserts).

CREATE SCHEMA IF NOT EXISTS `my-project.jokes`;

-- ---------------------------------------------------------
-- 1. TABLES (two, on purpose)
-- ---------------------------------------------------------
CREATE OR REPLACE TABLE `my-project.jokes.topics` (
  item_id   STRING NOT NULL,   -- e.g. t001
  topic     STRING,            -- pizza, Mondays, penguins...
  category  STRING             -- Food, Animals, Work, Tech, Weather, Sports
);

CREATE OR REPLACE TABLE `my-project.jokes.runs` (
  run_id        STRING NOT NULL,
  item_id       STRING NOT NULL,
  variant       STRING NOT NULL,   -- 'A' or 'B'
  model         STRING,            -- pin the model name
  joke          STRING,
  length_chars  INT64,
  latency_ms    INT64,
  error         BOOL,              -- failed or empty generation
  funny_score   INT64,             -- 1-5 from the LLM judge (primary metric)
  flagged       BOOL,              -- judge: offensive or off-topic
  human_score   INT64              -- your blind rating on ~20 jokes (nullable)
);

-- One friendly view the rest of the queries (and your charts) use
CREATE OR REPLACE VIEW `my-project.jokes.v_results` AS
SELECT r.*, t.topic, t.category
FROM `my-project.jokes.runs` r
JOIN `my-project.jokes.topics` t USING (item_id);

-- ---------------------------------------------------------
-- 2. SANITY CHECK: are the arms ~50/50? (chi2 > 3.84 = investigate)
-- ---------------------------------------------------------
WITH c AS (
  SELECT variant, COUNT(*) AS n FROM `my-project.jokes.v_results` GROUP BY variant
),
t AS (SELECT SUM(n) AS total FROM c)
SELECT
  variant, n,
  ROUND(SUM(POW(n - total / 2, 2) / (total / 2)) OVER (), 2) AS chi2,
  SUM(POW(n - total / 2, 2) / (total / 2)) OVER () > 3.84 AS something_is_off
FROM c, t;

-- ---------------------------------------------------------
-- 3. THE MAIN EVENT: is B funnier? (difference in means + 95% CI)
-- ---------------------------------------------------------
WITH arm AS (
  SELECT variant, COUNT(*) AS n, AVG(funny_score) AS mean, VAR_SAMP(funny_score) AS var
  FROM `my-project.jokes.v_results`
  WHERE NOT error AND funny_score IS NOT NULL
  GROUP BY variant
),
p AS (
  SELECT
    MAX(IF(variant = 'A', n, NULL)) AS n_a,  MAX(IF(variant = 'B', n, NULL)) AS n_b,
    MAX(IF(variant = 'A', mean, NULL)) AS mean_a, MAX(IF(variant = 'B', mean, NULL)) AS mean_b,
    MAX(IF(variant = 'A', var, NULL)) AS var_a,   MAX(IF(variant = 'B', var, NULL)) AS var_b
  FROM arm
)
SELECT
  ROUND(mean_a, 2) AS funny_a,
  ROUND(mean_b, 2) AS funny_b,
  ROUND(mean_b - mean_a, 2) AS lift,
  ROUND((mean_b - mean_a) - 1.96 * SQRT(var_a / n_a + var_b / n_b), 2) AS ci_low,
  ROUND((mean_b - mean_a) + 1.96 * SQRT(var_a / n_a + var_b / n_b), 2) AS ci_high,
  (mean_b - mean_a) - 1.96 * SQRT(var_a / n_a + var_b / n_b) > 0 AS b_wins
FROM p;

-- ---------------------------------------------------------
-- 4. GUARDRAILS: flagged rate, speed, and length
-- ---------------------------------------------------------
SELECT
  variant,
  COUNT(*) AS jokes,
  ROUND(AVG(CAST(flagged AS INT64)), 3) AS flagged_rate,
  APPROX_QUANTILES(latency_ms, 100)[OFFSET(50)] AS p50_ms,
  APPROX_QUANTILES(latency_ms, 100)[OFFSET(95)] AS p95_ms,
  ROUND(AVG(length_chars)) AS avg_length
FROM `my-project.jokes.v_results`
WHERE NOT error
GROUP BY variant
ORDER BY variant;

-- ---------------------------------------------------------
-- 5. FUN CUT: where does B help most? (exploratory only)
-- ---------------------------------------------------------
SELECT
  category,
  ROUND(AVG(IF(variant = 'A', funny_score, NULL)), 2) AS funny_a,
  ROUND(AVG(IF(variant = 'B', funny_score, NULL)), 2) AS funny_b,
  ROUND(AVG(IF(variant = 'B', funny_score, NULL)) - AVG(IF(variant = 'A', funny_score, NULL)), 2) AS lift
FROM `my-project.jokes.v_results`
WHERE NOT error
GROUP BY category
ORDER BY lift DESC;

-- ---------------------------------------------------------
-- 6. LEADERBOARD: the 5 funniest jokes per arm (great for the chat UI)
-- ---------------------------------------------------------
SELECT variant, topic, joke, funny_score
FROM (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY variant ORDER BY funny_score DESC, length_chars) AS rk
  FROM `my-project.jokes.v_results`
  WHERE NOT error AND NOT flagged
)
WHERE rk <= 5
ORDER BY variant, rk;

-- ---------------------------------------------------------
-- 7. CAN YOU TRUST THE JUDGE? (compare with your own blind ratings)
-- ---------------------------------------------------------
SELECT
  COUNT(*) AS jokes_you_rated,
  ROUND(CORR(funny_score, human_score), 2) AS correlation,
  ROUND(AVG(ABS(funny_score - human_score)), 2) AS avg_gap
FROM `my-project.jokes.v_results`
WHERE human_score IS NOT NULL AND funny_score IS NOT NULL;

-- ---------------------------------------------------------
-- 8. CHART FEED: score distribution by arm (for Looker Studio / Vega-Lite)
-- ---------------------------------------------------------
SELECT variant, funny_score, COUNT(*) AS jokes
FROM `my-project.jokes.v_results`
WHERE NOT error AND funny_score IS NOT NULL
GROUP BY variant, funny_score
ORDER BY variant, funny_score;
