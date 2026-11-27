# Experiment Spec: The Dad Joke Showdown

**Question:**
Do structured prompts write funnier dad jokes than a plain one? v1 tests a "setup + pun" prompt (B) against plain (A); v2 tests a few-shot prompt (C) against plain (A).
**Status:** Complete (both experiments run and analyzed) | **Drafted:** 2026-11-26 | **Run:** 2026-11-27

> Sections 2, 3, 4 and 6 describe the design **as run**. Where it differs from the original draft, the change and the reason are noted.

## 1. Why this project was done
Same experiment-design skills as a serious LLM feature test (randomization, metrics, guardrails, CIs, a decision).
This project only features jokes as data, no customer data or any privacy concerns, so it can be shown to anyone :)

## 2. Variants
| | A (control) | B (v1 treatment) | C (v2 treatment) |
|---|---|---|---|
| Prompt | "Tell me a joke about {topic}." | "Write a dad joke about {topic}. Give a short setup and a punchline built on a pun. Under 25 words." | "Write a dad joke about {topic}." plus three example dad jokes (on topics not in the topic list). Under 25 words. |
| Model | `gemini-3.1-flash-lite`, temperature 0.8 | same | same |

Only the prompt differs. The model name is pinned in every row of `runs.csv` and `runs_v2.csv`.
The judge uses the same model (temperature 0, JSON output) and is blind to the variant.

**Model change:** The original plan used `gemini-3.6-flash`, but the free tier capped it at 20 requests per day, far below the roughly 400 calls needed. I switched to `gemini-3.1-flash-lite` and re-ran from scratch. The 13 rows already collected on the old model were discarded, so models are not mixed.

## 3. Items
- 200 topics were generated in 6 categories (`topics.csv`): Food, Animals, Work, Tech, Weather, Sports.
  Examples: pizza, Mondays, penguins, Wi-Fi, umbrellas, marathons.
- **100 topics were used** in each experiment (`topics_100.csv`), a deterministic stratified subset: 17 Food, 17 Animals, 17 Work, 17 Tech, 16 Weather, 16 Sports. Each experiment therefore has about 50 topics per arm.
- **Why shortened:** the free-tier quota (see section 2) made 400 calls per experiment impractical.

## 4. Randomization
Deterministic hash of the topic id, 50/50, so reruns assign identically:
`variant = IF(MOD(ABS(FARM_FINGERPRINT(CONCAT(item_id, '<salt>'))), 2) = 0, 'A', '<treatment>')`
- v1: salt `salt-v1`, treatment B. Split on the 100 topics: **49 A / 51 B**.
- v2: salt `salt-v2`, treatment C. Split: **50 A / 50 C**.
Each topic gets exactly one variant per experiment. The assignment is reproduced in Python (`run_experiment.py`, `assign_variant`, using `pyfarmhash`) and was checked against BigQuery's `FARM_FINGERPRINT`.

## 5. Metrics
| Type | Metric | How |
|---|---|---|
| **Primary** | Funniness score (1–5) | LLM judge with a short rubric (surprise, wordplay, clarity) |
| Guardrail | Flagged rate | Judge flags anything offensive or off-topic |
| Guardrail | Latency | p50 / p95 `latency_ms` |
| Diagnostic | Joke length | Characters (judges often favor longer text; check it) |
| Validity | Judge vs. human | I scored 20 jokes blind and compared them to the judge |

## 6. Sample size
α = 0.05, power = 0.80, SD ≈ 1.0. Per arm, n ≈ 2 × 7.84 × SD² / MDE².
- Original plan: MDE 0.4 points needs about 100 per arm (200 topics, about 400 calls).
- **As run: about 50 per arm**, so the minimum detectable effect is **about 0.56 points**. Each experiment used about 200 API calls (100 jokes + 100 judgments).
- A smaller sample means a wider CI, so a real but small improvement could be missed.

## 7. Analysis plan (decided before looking at results)
1. **Sanity check:** arms are roughly 50/50, error rates are similar.
2. **Primary:** mean funniness, treatment minus A, with a 95% Welch confidence interval.
3. **Guardrails:** flagged rate, latency, length.
4. **Fun cuts:** which category does the treatment help most? (Exploratory only; categories have 4–12 jokes per arm.)
5. **Decision rule:** ship the treatment if the CI lower bound is above 0 and the flagged rate is not more than 2 points worse.

v2 was pre-registered in `experiment_v2.md` before any v2 data existed. It was run once and is reported whatever the result.
Queries: `analysis.sql` (v1, table `jokes_ab.runs`) and `analysis_v2.sql` (v2, table `jokes_ab.runs_v2`).

## 8. Results
| | A | Treatment | Treatment minus A (95% CI) | Flagged | Decision |
|---|---|---|---|---|---|
| **v1:** A vs B (n = 49 / 51) | 2.94 | B 2.96 | **+0.02** (−0.23 to +0.27) | 0% vs 0% | Do not ship (CI includes 0) |
| **v2:** A vs C (n = 50 / 50) | 2.96 | C 3.08 | **+0.12** (−0.15 to +0.39) | 0% vs 4% | Do not ship (CI includes 0; flagged rate 4 points worse) |

- **Length:** treatment jokes were shorter than A (B 82 vs A 126 characters; C 78 vs 118). In A, longer jokes scored higher in v1 (correlation 0.37), so the judge's length bias did not explain the ties.
- **Latency:** p50 under 1 s in both arms; p95 about 14–34 s, driven by occasional slow API calls.
- **Categories (exploratory only):** no consistent pattern; each cell has too few jokes to conclude anything.
- **Human check (20 blind jokes, 5 each from v1 A, v1 B, v2 A, v2 C):** judge vs. my scores gave Pearson r = **0.46** (95% CI 0.02 to 0.75), Spearman ρ = 0.41, mean absolute gap 0.75, within 1 point on 18 of 20. This is moderate agreement. The judge compresses scores toward 3, while I used the full 1–5 range. I rated C jokes higher than the judge did (4.2 vs 3.2), but on only 5 jokes, so this is not a conclusion.

## 9. Things that could fool you
- LLM judges like long jokes and jokes that sound like themselves. The writer and judge are the **same model**, so self-preference is possible and was not tested with a second judge model.
- About 50 per arm gives a wide CI. A small real improvement (under about 0.5 points) could be missed.
- Funniness is subjective. The human check shows the judge and I agree only moderately.
- **The judge's flagged rate may be too low.** When selecting jokes for the human check, I removed one joke that I considered inappropriate and that the judge had not flagged. I did not audit the other jokes, so the 0% and 4% flagged rates are a lower bound.
- The per-category cuts and the human scores by arm are exploratory and based on very small groups.

## 10. Data and privacy (the short version)
Topics and jokes only. No personal data at all, so the privacy section of your memo is one line: "Synthetic topics, no PII, API free tier may use inputs to improve products, so nothing sensitive is sent."
The API key is read from a git-ignored `.env` file or an environment variable and is never committed.

## 11. The one-page memo
- **Engineers:** to rerun, use `run_experiment.py` with `--topics topics_100.csv`, `--salt` (`salt-v1` for v1, `salt-v2` for v2), `--treatment` (B or C), `--model gemini-3.1-flash-lite`, and the judge rubric in the script. Output goes to `runs.csv` (v1) or `runs_v2.csv` (v2).
- **Legal/privacy:** no personal data, retention is 60 days in the sandbox.
- **Execs:** "Neither the structured-pun prompt (+0.02, 95% CI −0.23 to +0.27) nor the few-shot prompt (+0.12, 95% CI −0.15 to +0.39) was measurably funnier than a plain prompt; the few-shot prompt also had a higher flagged rate (4% vs 0%). Recommendation: do not ship either."

## 12. Files
| File | Purpose |
|---|---|
| `topics.csv`, `topics_100.csv` | All 200 topics, and the 100-topic stratified subset used |
| `run_experiment.py` | Assigns variants, calls Gemini, judges, writes results |
| `runs.csv`, `runs_v2.csv` | v1 and v2 results (one row per topic) |
| `experiment_v2.md` | Pre-registration of the v2 experiment |
| `analysis.sql`, `analysis_v2.sql` | BigQuery analysis queries |
| `human_check.csv`, `human_check_key.csv` | The 20 blind human ratings, and the key (variant and judge score) |

## 13. Fun extras (only if time)
- "Joke of the Day" panel in the chat UI showing the top-rated joke from each arm.
- A leaderboard of the 5 funniest jokes (query 6 in the SQL).
- A "guess which prompt wrote it" game in the chat UI.
