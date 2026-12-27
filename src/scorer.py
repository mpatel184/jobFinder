import json
import os
import random
import re
import time

import httpx

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_JD_CHARS = 30_000  # guard against huge pages; normal JDs are 3-10k
MAX_SCORES = {"skills": 40, "experience": 30, "role": 20, "location": 10}
DEFAULT_WEIGHTS = {"skills": 40, "experience": 30, "role": 20, "location": 10}

# ---------------------------------------------------------------------------
# Rubric prompt
# ---------------------------------------------------------------------------
# Score is broken into four fixed categories so the model can't trade off
# one dimension against another in unpredictable ways. Python sums the parts.
#
#   skills match      0–40  (tech stack, tools, languages)
#   experience match  0–30  (seniority/years vs. candidate's level)
#   role type         0–20  (is primary function SWE / data / ML?)
#   location          0–10  (matches candidate's target locations?)
#
# Hard rules (experience > max_years, wrong role type) are enforced in Python
# after scoring; the prompt rules are guidance only for the sub-scores.
# ---------------------------------------------------------------------------
PROMPT = """\
You screen job postings for one candidate. Be strict, concise, and consistent.

CANDIDATE (JSON):
{profile}

JOB
Company: {company}
Title: {title}
Location: {location}
Description:
{description}

Score this job on FOUR separate rubric parts. Each part has a fixed maximum.
Return ONLY JSON with exactly these keys:

{{
  "skills":          <integer 0-40>,
  "skills_reason":   "<one sentence>",
  "experience":      <integer 0-30>,
  "experience_reason": "<one sentence>",
  "role":            <integer 0-20>,
  "role_reason":     "<one sentence>",
  "location":        <integer 0-10>,
  "location_reason": "<one sentence>",
  "gaps":            "<one sentence on the biggest gap, or empty string>",
  "min_years":       <minimum years of experience explicitly stated in the job text, or null>
}}

Rubric guidance
───────────────
skills (0-40)
  40 → candidate's tech stack is a strong match for every key requirement
  20 → partial match; some important skills are missing
   0 → almost no overlap

experience (0-30)
  30 → role is explicitly entry-level / 0-2 yrs, or no experience requirement stated
  15 → role asks for 2-4 yrs; candidate could stretch into it
   0 → role requires 4+ years of hands-on experience

role (0-20)
  20 → primary function is software engineering, backend/full-stack, data engineering, or ML/AI
  10 → adjacent role (e.g. data analyst, IT automation) with meaningful coding
   0 → primarily security, QA/testing, IT-ops, network, hardware, sales-engineering, or non-technical

location (0-10)
  10 → explicitly in India (country or Indian city), or remote explicitly open to India
   5 → location unclear, but no country restriction stated
   0 → requires being located in another country/region, or job text conflicts with the listed location

Rules
─────
• Use only facts stated in the job text.
• Do NOT give partial credit on "experience" for assuming the candidate will grow; score what the JD asks.
• Keep each *_reason to one sentence.\
"""


# ---------------------------------------------------------------------------
# HTTP helper
# ---------------------------------------------------------------------------

def _backoff_delay(attempt: int, base_wait: float = 4.0, cap: float = 20.0,
                   retry_after: str | None = None) -> float:
    """Compute exponential backoff with jitter, honoring Retry-After when present."""
    if retry_after:
        try:
            ra = float(retry_after)
            if ra > 0:
                return min(cap, ra) + random.uniform(0.25, 1.0)
        except ValueError:
            pass
    delay = min(cap, base_wait * (2 ** attempt))
    return delay + random.uniform(0.25, 1.5)


def _call(
    prompt: str,
    key: str,
    models: list[str],
    retries: int = 2,
    base_wait: float = 4.0,
) -> tuple[dict, str]:
    """Returns (parsed_json, model_name_that_succeeded)."""
    last_err = None
    for model in models:
        for attempt in range(retries + 1):
            try:
                r = httpx.post(
                    ENDPOINT.format(model=model),
                    headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "temperature": 0,
                            "responseMimeType": "application/json",
                        },
                    },
                    timeout=30,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = f"{model}: {type(exc).__name__}: {exc}"
                if attempt < retries:
                    time.sleep(_backoff_delay(attempt, base_wait))
                    continue
                break

            if r.status_code in RETRY_STATUS:
                last_err = f"{model}: HTTP {r.status_code}"
                if attempt < retries:
                    time.sleep(
                        _backoff_delay(
                            attempt,
                            base_wait,
                            retry_after=r.headers.get("Retry-After"),
                        )
                    )
                    continue
                break          # give up on this model, try the next one
            if r.status_code == 404:
                last_err = f"{model}: not found"
                break
            r.raise_for_status()

            try:
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                m = re.search(r"\{.*\}", text, re.S)
                if not m:
                    raise ValueError("no JSON object in response")
                return json.loads(m.group(0)), model
            except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
                last_err = f"{model}: invalid response ({exc})"
                if attempt < retries:
                    time.sleep(_backoff_delay(attempt, base_wait))
                    continue
                break
    raise RuntimeError(f"all models failed ({last_err})")


# ---------------------------------------------------------------------------
# Clamp helpers
# ---------------------------------------------------------------------------

def _clamp(val, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return lo


def _weighted_total(job, weights: dict | None = None) -> int:
    w = weights or DEFAULT_WEIGHTS
    vals = {k: max(0.0, float(w.get(k, DEFAULT_WEIGHTS[k]))) for k in MAX_SCORES}
    total_weight = sum(vals.values())
    if total_weight <= 0:
        return 0
    raw = (
        vals["skills"] * ((job.score_skills or 0) / MAX_SCORES["skills"])
        + vals["experience"] * ((job.score_experience or 0) / MAX_SCORES["experience"])
        + vals["role"] * ((job.score_role or 0) / MAX_SCORES["role"])
        + vals["location"] * ((job.score_location or 0) / MAX_SCORES["location"])
    )
    return round(100 * raw / total_weight)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def score_all(
    jobs: list,
    profile: dict,
    max_calls: int = 30,
    delay: float | None = None,
    max_years: int = 2,
    max_seconds: float | None = None,
    weights: dict | None = None,
):
    """Returns (scored_jobs, deferred_jobs).

    - Jobs without a description are skipped from scoring and deferred.
    - A job that fails to score is NEVER returned as unscored; it is logged and
      deferred so it can be retried on the next run.
    - After 3 consecutive failures or once max_seconds is reached, remaining jobs
      are deferred (not sent raw).
    - Over max_calls: extra jobs are deferred to the next run (not marked seen).
    """
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        print("ERROR: No GEMINI_API_KEY set; deferring all jobs so none are sent unscored")
        return [], list(jobs)

    if delay is None:
        delay = float(os.environ.get("GEMINI_DELAY", "6.5"))
    if max_seconds is None:
        max_seconds = float(os.environ.get("SCORE_TIMEOUT_SECONDS", "600"))

    # Model order is fixed; the first available model is used, falling back in order.
    models = [
        m.strip()
        for m in os.environ.get("GEMINI_MODEL", "gemini-3.5-flash").split(",")
        if m.strip()
    ]
    prof = json.dumps(profile, ensure_ascii=False)
    scored, deferred, failed_logs = [], [], []
    fails, calls = 0, 0
    started = time.monotonic()

    for idx, j in enumerate(jobs):
        if not (j.description or "").strip():
            failed_logs.append(f"{j.company} | {j.title} (missing description)")
            deferred.append(j)
            continue

        if fails >= 3:
            deferred.extend(jobs[idx:])
            break

        if calls >= max_calls:
            deferred.append(j)
            continue

        if max_seconds > 0 and (time.monotonic() - started) >= max_seconds:
            print(f"Scoring time budget reached ({int(max_seconds)}s); deferring {len(jobs) - idx} remaining jobs")
            deferred.extend(jobs[idx:])
            break

        calls += 1
        try:
            res, model_used = _call(
                PROMPT.format(
                    profile=prof,
                    company=j.company,
                    title=j.title,
                    location=j.location or "not stated",
                    description=j.description[:MAX_JD_CHARS],
                ),
                key,
                models,
            )

            # --- record which model scored this job ---
            j.scored_by = model_used

            # --- parse and clamp each sub-score ---
            j.score_skills     = _clamp(res.get("skills"),     0, 40)
            j.score_experience = _clamp(res.get("experience"), 0, 30)
            j.score_role       = _clamp(res.get("role"),       0, 20)
            j.score_location   = _clamp(res.get("location"),   0, 10)

            j.reason_skills     = str(res.get("skills_reason",     "")).strip()
            j.reason_experience = str(res.get("experience_reason", "")).strip()
            j.reason_role       = str(res.get("role_reason",       "")).strip()
            j.reason_location   = str(res.get("location_reason",   "")).strip()
            j.gaps              = str(res.get("gaps", "")).strip()

            # --- sum in Python, not in the prompt ---
            j.score = _weighted_total(j, weights)

            # --- hard rules applied in code, not delegated to the LLM ---
            yrs = res.get("min_years")
            if isinstance(yrs, (int, float)) and yrs > max_years:
                # Cap experience sub-score at 0 and recompute total
                j.score_experience = 0
                j.score = _weighted_total(j, weights)
                gap_note = f"Requires {int(yrs)}+ yrs experience (limit {max_years})"
                j.gaps = gap_note if not j.gaps else f"{gap_note}; {j.gaps}"

            if j.score_role == 0:
                # Role type is wrong; cap entire score at 29 (not a fit threshold)
                j.score = min(j.score, 29)

            if j.score_location == 0:
                # Location is outside India/incompatible; cap below the match threshold
                j.score = min(j.score, 29)

            fails = 0
            scored.append(j)
            if delay > 0 and idx + 1 < len(jobs) and calls < max_calls:
                time.sleep(delay)      # stay under free-tier requests per minute

        except Exception as e:
            fails += 1
            failed_logs.append(f"{j.company} | {j.title} ({e})")
            deferred.append(j)
            if fails >= 3:
                print("3 scoring failures in a row; deferring remaining jobs to next run")

    if failed_logs:
        print("\nSKIPPED / FAILED SCORING (deferred to next run, not sent):")
        for entry in failed_logs:
            print(f"  - {entry}")

    return scored, deferred
