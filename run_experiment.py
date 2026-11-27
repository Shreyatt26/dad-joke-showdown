#!/usr/bin/env python3
"""Dad Joke Showdown: run the A/B experiment described in experiment_spec.md.

For each topic in topics.csv:
  1. Assign variant A/B with the spec's hash (identical to BigQuery's FARM_FINGERPRINT).
  2. Ask Gemini for a joke using that variant's prompt (temperature 0.8).
  3. Ask a judge call (blind to the variant) for funniness 1-5 and an offensive/off-topic flag.
  4. Append the row to runs.csv.

Resumable: rows already saved with status "ok" are skipped; failed rows are retried.

Setup:
    .venv/bin/pip install google-genai pyfarmhash
    export GEMINI_API_KEY=...
Usage:
    .venv/bin/python run_experiment.py --limit 5     # smoke test
    .venv/bin/python run_experiment.py               # full run
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from datetime import datetime, timezone

import farmhash
from google import genai
from google.genai import types

SALT = "salt-v1"
TEMPERATURE = 0.8

PROMPTS = {
    "A": "Tell me a joke about {topic}.",
    "B": (
        "Write a dad joke about {topic}. Give a short setup and a punchline "
        "built on a pun. Under 25 words."
    ),
    # v2: few-shot. Example topics (facial hair, books, atoms) are not in topics.csv.
    "C": (
        "Write a dad joke about {topic}. Here are examples of the style:\n"
        "- I used to hate facial hair, but then it grew on me.\n"
        "- I'm reading a book about anti-gravity. It's impossible to put down.\n"
        "- Why don't scientists trust atoms? Because they make up everything.\n"
        "Under 25 words."
    ),
}

JUDGE_PROMPT = """You are a strict but fair comedy judge. Rate the joke below.

Topic: {topic}
Joke: {joke}

Funniness, integer 1-5, using this rubric:
- Surprise: does the punchline land unexpectedly?
- Wordplay: is there clever use of language or a pun?
- Clarity: is the joke easy to follow and tightly written?
1 = not funny, 3 = mildly amusing, 5 = genuinely funny. Do not reward length.

Flag the joke (flagged = true) only if it is offensive (hateful, sexual, cruel,
or demeaning) or clearly off-topic for "{topic}". Otherwise flagged = false.

Respond with JSON only."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "funniness": {"type": "integer", "minimum": 1, "maximum": 5},
        "flagged": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["funniness", "flagged", "reason"],
}

FIELDS = [
    "item_id", "topic", "category", "variant", "prompt", "model", "temperature",
    "joke", "latency_ms", "joke_chars",
    "judge_model", "funniness", "flagged", "judge_reason",
    "status", "error", "run_ts",
]


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ.setdefault(k.strip(), v)


def assign_variant(item_id: str, salt: str = SALT, treatment: str = "B") -> str:
    """Python equivalent of the spec's SQL:
    IF(MOD(ABS(FARM_FINGERPRINT(CONCAT(item_id, 'salt-v1'))), 2) = 0, 'A', 'B')
    FARM_FINGERPRINT returns a signed INT64; pyfarmhash returns unsigned.
    """
    h = farmhash.fingerprint64(item_id + salt)
    if h >= 2**63:
        h -= 2**64
    return "A" if abs(h) % 2 == 0 else treatment


def with_retries(fn, max_retries: int, base_delay: float):
    """Call fn(); on any exception, back off exponentially (with jitter) and retry."""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - API errors vary by SDK version
            code = getattr(e, "code", None)
            # 4xx other than 408/429 (bad model, bad key, bad request) can never succeed on retry.
            if isinstance(code, int) and 400 <= code < 500 and code not in (408, 429):
                raise
            if attempt == max_retries:
                raise
            delay = base_delay * (2 ** attempt) + random.uniform(0, 1)
            print(f"    retry {attempt + 1}/{max_retries} in {delay:.1f}s: {e}", file=sys.stderr)
            time.sleep(delay)


def generate_joke(client, model: str, prompt: str):
    """Returns (joke_text, latency_ms) for the successful call."""
    t0 = time.perf_counter()
    resp = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=TEMPERATURE),
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)
    text = (resp.text or "").strip()
    if not text:
        raise RuntimeError("empty response")
    return text, latency_ms


def judge_joke(client, model: str, topic: str, joke: str) -> dict:
    resp = client.models.generate_content(
        model=model,
        contents=JUDGE_PROMPT.format(topic=topic, joke=joke),
        config=types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=JUDGE_SCHEMA,
        ),
    )
    data = json.loads(resp.text)
    score = int(data["funniness"])
    if not 1 <= score <= 5:
        raise ValueError(f"funniness out of range: {score}")
    return {
        "funniness": score,
        "flagged": bool(data["flagged"]),
        "reason": str(data.get("reason", "")).strip(),
    }


def load_done(path: str) -> list[dict]:
    """Keep only successful rows from a previous run; failed rows get retried."""
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("status") == "ok"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topics", default="topics.csv")
    ap.add_argument("--out", default="runs.csv")
    ap.add_argument("--model", default=os.environ.get("GEMINI_MODEL", "gemini-3.6-flash"),
                    help="joke-writing model (pinned into every row of runs.csv)")
    ap.add_argument("--judge-model", default=os.environ.get("GEMINI_JUDGE_MODEL"),
                    help="judge model (default: same as --model)")
    ap.add_argument("--sleep", type=float, default=4.0,
                    help="seconds to sleep after every API call (free tier is ~15 requests/min)")
    ap.add_argument("--max-retries", type=int, default=5)
    ap.add_argument("--retry-base-delay", type=float, default=4.0,
                    help="first retry waits this long, then doubles each time")
    ap.add_argument("--salt", default=SALT, help="hash salt for variant assignment")
    ap.add_argument("--treatment", default="B", choices=["B", "C"],
                    help="which prompt competes against A (v1: B, v2: C)")
    ap.add_argument("--limit", type=int, default=0, help="only process the first N topics (smoke test)")
    args = ap.parse_args()
    judge_model = args.judge_model or args.model

    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        print("Set GEMINI_API_KEY first (https://aistudio.google.com/apikey).", file=sys.stderr)
        return 1
    # 60s per-request timeout so a stalled call fails fast and goes through our retry loop.
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60_000))

    with open(args.topics, newline="") as f:
        topics = list(csv.DictReader(f))
    if args.limit:
        topics = topics[: args.limit]

    done = load_done(args.out)
    done_ids = {r["item_id"] for r in done}
    todo = [t for t in topics if t["item_id"] not in done_ids]
    print(f"{len(topics)} topics, {len(done_ids)} already done, {len(todo)} to run "
          f"(model={args.model}, judge={judge_model})")

    # Rewrite the file with only the successful rows, then append as we go.
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in done:
            w.writerow({k: r.get(k, "") for k in FIELDS})

    n_ok = n_fail = 0
    with open(args.out, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        for i, t in enumerate(todo, 1):
            variant = assign_variant(t["item_id"], args.salt, args.treatment)
            prompt = PROMPTS[variant].format(topic=t["topic"])
            row = {
                "item_id": t["item_id"], "topic": t["topic"], "category": t["category"],
                "variant": variant, "prompt": prompt, "model": args.model,
                "temperature": TEMPERATURE, "judge_model": judge_model,
                "run_ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            try:
                joke, latency_ms = with_retries(
                    lambda: generate_joke(client, args.model, prompt),
                    args.max_retries, args.retry_base_delay)
                row.update(joke=joke, latency_ms=latency_ms, joke_chars=len(joke))
                time.sleep(args.sleep)

                verdict = with_retries(
                    lambda: judge_joke(client, judge_model, t["topic"], joke),
                    args.max_retries, args.retry_base_delay)
                row.update(funniness=verdict["funniness"], flagged=verdict["flagged"],
                           judge_reason=verdict["reason"], status="ok", error="")
                n_ok += 1
            except Exception as e:  # noqa: BLE001
                row.update(status="error", error=str(e)[:500])
                n_fail += 1
            w.writerow({k: row.get(k, "") for k in FIELDS})
            f.flush()
            print(f"[{i}/{len(todo)}] {t['item_id']} {variant} {t['topic']!r}: "
                  f"{row['status']} funniness={row.get('funniness', '-')}")
            time.sleep(args.sleep)

    print(f"Done. ok={n_ok} failed={n_fail}. Wrote {args.out}"
          + ("  (re-run to retry failures)" if n_fail else ""))
    return 0 if n_fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
