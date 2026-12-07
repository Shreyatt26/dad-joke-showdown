# The Dad Joke Showdown

Do structured prompts make an LLM write funnier dad jokes than a plain prompt? This project tests that with two randomized A/B experiments, an LLM-as-judge, a blind human check and BigQuery analysis.

**Business Framing:** A content team wants to know whether a more elaborate prompt is worth shipping. This project answers that with an experiment instead of opinion.

**Skills Demonstrated:** SQL (BigQuery), Python, A/B test design, confidence intervals, Power BI (DAX, data modeling), data storytelling.

## Dashboard

**The decision** <img width="1121" height="641" alt="image" src="https://github.com/user-attachments/assets/0c89e79f-beee-47e2-b173-e92aa46f24bd" />
**Diagnostics** <img width="1121" height="641" alt="image" src="https://github.com/user-attachments/assets/b168f2b7-657a-4031-bd6f-e1a747847ed9" />
**Judge vs humans** <img width="1120" height="641" alt="image" src="https://github.com/user-attachments/assets/6d674d19-6a3e-4a5f-8432-4db110578457" />

[Interactive version](https://shreyatt26.github.io/dad-joke-showdown/)

**Result:** neither structured prompt beat the plain one.

| Experiment | Plain (A) | Treatment | Treatment minus A (95% CI) | Flagged rate | Decision |
|---|---|---|---|---|---|
| v1: pun template (B), n = 49 / 51 | 2.94 | 2.96 | +0.02 (−0.23 to +0.27) | 0% vs 0% | Don't ship |
| v2: few-shot (C), n = 50 / 50 | 2.96 | 3.08 | +0.12 (−0.14 to +0.38) | 0% vs 4% | Don't ship |

Primary metric: funniness, scored 1–5 by an LLM judge. A treatment ships only if the CI's lower bound is above 0 and the flagged rate is no more than 2 points worse. The judge agreed moderately with my blind ratings of 20 jokes (Pearson r = 0.46, 95% CI 0.02 to 0.75).

Full design, caveats and results are in [experiment_spec.md](experiment_spec.md). The v2 hypothesis and decision rule were written before any v2 data existed ([experiment_v2.md](experiment_v2.md)).

## How it works
1. **Topics:** 200 topics in 6 categories (`topics.csv`); a stratified 100-topic subset (`topics_100.csv`) is used in each experiment.
2. **Randomization:** each topic is assigned to a variant by a deterministic hash, `MOD(ABS(FARM_FINGERPRINT(CONCAT(item_id, salt))), 2)`, so reruns assign identically. The same function is reproduced in Python with `pyfarmhash` and matches BigQuery.
3. **Generation:** Gemini writes one joke per topic with that variant's prompt (temperature 0.8, model pinned in every row).
4. **Judging:** a second call, blind to the variant, scores funniness 1–5 and flags offensive or off-topic jokes.
5. **Analysis:** results load into BigQuery; `sql/analysis.sql` and `sql/analysis_v2.sql` compute the arm split, the treatment-minus-A difference with a 95% CI, guardrails, length bias and category cuts.

## Run it yourself
```bash
python3 -m venv .venv
.venv/bin/pip install google-genai pyfarmhash
cp .env.example .env          # then put your Gemini API key in .env (git-ignored)

# v1: plain vs pun template
.venv/bin/python run_experiment.py --topics topics_100.csv --model gemini-3.1-flash-lite

# v2: plain vs few-shot
.venv/bin/python run_experiment.py --topics topics_100.csv --out runs_v2.csv \
  --salt salt-v2 --treatment C --model gemini-3.1-flash-lite
```
The script retries failed calls with backoff, sleeps between calls to respect free-tier rate limits, and resumes from where it stopped if you rerun it. Use `--limit 5` for a quick smoke test.

To analyze in BigQuery, load `runs.csv` and `runs_v2.csv` into tables `jokes_ab.runs` and `jokes_ab.runs_v2`, then run the queries in `analysis.sql` and `analysis_v2.sql`.

## Files
| File | Purpose |
|---|---|
| `run_experiment.py` | Assigns variants, calls Gemini, judges, writes results |
| `topics.csv`, `topics_100.csv` | All 200 topics, and the 100-topic subset used |
| `runs.csv`, `runs_v2.csv` | Results for v1 and v2, one row per topic |
| `analysis.sql`, `analysis_v2.sql` | BigQuery analysis queries |
| `experiment_spec.md`, `experiment_v2.md` | Design, caveats, results, and the v2 pre-registration |
| `human_check.csv`, `human_check_key.csv` | The 20 blind human ratings, and the key |

## Limitations
- About 50 topics per arm, so only differences of roughly 0.56 points or more are detectable.
- The writer and the judge are the same model, so self-preference is possible and was not tested with a second judge.
- The judge compresses scores toward 3 and agrees only moderately with human ratings.
- The judge's flagged-content rate is probably a lower bound; it missed at least one joke I considered inappropriate.
- Category cuts are exploratory, with only 4–12 jokes per cell.

Data is synthetic topics and generated jokes only: no personal data.
