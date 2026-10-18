import json
import os
import re
import time

import httpx

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_JD_CHARS = 30_000  # guard against huge pages; normal JDs are 3-10k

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
  10 → explicitly in one of the candidate's target locations, or remote-friendly
   5 → may be eligible but unclear
   0 → restricted to another country or region

Rules
─────
• Use only facts stated in the job text.
• Do NOT give partial credit on "experience" for assuming the candidate will grow; score what the JD asks.
• Keep each *_reason to one sentence.\
"""


# ---------------------------------------------------------------------------
# HTTP helper
# ---------------------------------------------------------------------------

def _call(prompt: str, key: str, models: list[str], retries: int = 2) -> tuple[dict, str]:
    """Returns (parsed_json, model_name_that_succeeded)."""
    last_err = None
    for model in models:
        wait = 5
        for attempt in range(retries + 1):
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
                timeout=60,
            )
            if r.status_code in RETRY_STATUS:
                last_err = f"{model}: HTTP {r.status_code}"
                if attempt < retries:
                    time.sleep(wait)
                    wait *= 2
                    continue
                break          # give up on this model, try the next one
            if r.status_code == 404:
                last_err = f"{model}: not found"
                break
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(re.search(r"\{.*\}", text, re.S).group(0)), model
    raise RuntimeError(f"all models failed ({last_err})")


# ---------------------------------------------------------------------------
# Clamp helpers
# ---------------------------------------------------------------------------

def _clamp(val, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return lo


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def score_all(
    jobs: list,
    profile: dict,
    max_calls: int = 30,
    delay: float = 6.5,
    max_years: int = 2,
):
    """Returns (jobs_to_report, deferred_jobs).

    - A job that fails to score is sent unscored, and scoring continues.
    - After 3 failures in a row, the rest are sent unscored.
    - Over max_calls: extra jobs are deferred to the next run (not marked seen).
    """
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        print("No GEMINI_API_KEY set: sending keyword matches without AI scoring")
        return jobs, []

    # Model order is fixed; the first available model is used, falling back in order.
    models = [
        m.strip()
        for m in os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").split(",")
        if m.strip()
    ]
    prof = json.dumps(profile, ensure_ascii=False)
    done, deferred, fails = [], [], 0

    for i, j in enumerate(jobs):
        if fails >= 3:
            done.append(j)
            continue
        if i >= max_calls:
            deferred.append(j)
            continue
        try:
            res, model_used = _call(
                PROMPT.format(
                    profile=prof,
                    company=j.company,
                    title=j.title,
                    location=j.location or "not stated",
                    description=(j.description or "")[:MAX_JD_CHARS],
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
            j.score = j.score_skills + j.score_experience + j.score_role + j.score_location

            # --- hard rules applied in code, not delegated to the LLM ---
            yrs = res.get("min_years")
            if isinstance(yrs, (int, float)) and yrs > max_years:
                # Cap experience sub-score at 0 and recompute total
                j.score_experience = 0
                j.score = j.score_skills + j.score_experience + j.score_role + j.score_location
                gap_note = f"Requires {int(yrs)}+ yrs experience (limit {max_years})"
                j.gaps = gap_note if not j.gaps else f"{gap_note}; {j.gaps}"

            if j.score_role == 0:
                # Role type is wrong; cap entire score at 29 (not a fit threshold)
                j.score = min(j.score, 29)

            fails = 0
            time.sleep(delay)      # stay under free-tier requests per minute

        except Exception as e:
            fails += 1
            print(f"Scoring failed for {j.company} | {j.title}: {e}")
            if fails >= 3:
                print("3 failures in a row; sending the rest unscored")
        done.append(j)
    return done, deferred
