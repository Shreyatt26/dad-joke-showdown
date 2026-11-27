# Experiment v2: Few-shot prompt (C) vs plain prompt (A)

**Written before any v2 data was collected.** Status: pre-registered 2026-11-27.

## Background
v1 (A vs structured "setup + pun" prompt B, 100 topics, gemini-3.1-flash-lite) found no significant
difference: B minus A = +0.02 points, 95% CI -0.23 to +0.27. v1 results stay in the write-up.

## Hypothesis
A prompt that shows three example dad jokes (few-shot, prompt C) yields higher judge-rated funniness
than the plain prompt A.

## Variants
- **A:** "Tell me a joke about {topic}."
- **C:** "Write a dad joke about {topic}. Here are examples of the style: ..." (3 examples on topics
  not in the 200-topic list; see `PROMPTS["C"]` in run_experiment.py). Under 25 words.
- Same model (gemini-3.1-flash-lite), same judge model and prompt, temperature 0.8 for jokes, 0 for judge.

## Design
- Same 100 topics (`topics_100.csv`), fresh randomization with `salt-v2`:
  `IF(MOD(ABS(FARM_FINGERPRINT(CONCAT(item_id, 'salt-v2'))), 2) = 0, 'A', 'C')`.
- Both arms generated and judged in this run (no reuse of v1 rows).
- Output: `runs_v2.csv` -> BigQuery table `jokes_ab.runs_v2`.

## Analysis and decision rule (fixed now)
- Primary: mean funniness C minus A with a 95% Welch CI (same query as v1, `analysis_v2.sql`).
- Guardrails: flagged rate, latency p50/p95, joke length (length bias check).
- **Ship C only if the CI lower bound is above 0 and the flagged rate is not more than 2 points worse.**
- Category cuts are exploratory only.
- This is the only v2 run. It will be reported whatever the result, alongside v1. No re-runs,
  no changes to the prompt, judge or sample after seeing results.

## Known limitations
- Judge and writer are the same model; the judge may favor its own style.
- 50 per arm gives a minimum detectable effect of about 0.56 points.
