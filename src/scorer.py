import json
import os
import re
import time

import httpx

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {429, 500, 502, 503, 504}

PROMPT = """You screen job postings for one candidate. Be strict and honest.

CANDIDATE (JSON):
{profile}

JOB
Company: {company}
Title: {title}
Location: {location}
Description:
{description}

Score 0-100 how well this job fits the candidate:
- 80-100: strong fit in role type, skills and seniority; worth applying now
- 60-79: decent fit with some gaps
- 30-59: weak fit (wrong role type, or clearly needs more experience)
- 0-29: not a fit
Rules: the candidate is early-career. If the job needs 4+ years of experience, score below 40. If it is restricted to candidates in another country, score below 30. Use only facts in the job text.

Reply with ONLY JSON: {{"score": <integer>, "reason": "<one sentence on why it fits>", "gaps": "<one short sentence on the main gap, or empty>", "min_years": <minimum years of experience explicitly required, or null if not stated>}}"""


def _call(prompt: str, key: str, models: list[str], retries: int = 2) -> dict:
    last_err = None
    for model in models:
        wait = 5
        for attempt in range(retries + 1):
            r = httpx.post(
                ENDPOINT.format(model=model),
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2,
                                         "responseMimeType": "application/json"},
                },
                timeout=60,
            )
            if r.status_code in RETRY_STATUS:
                last_err = f"{model}: HTTP {r.status_code}"
                if attempt < retries:
                    time.sleep(wait)
                    wait *= 2
                    continue
                break                      # give up on this model, try the next one
            if r.status_code == 404:
                last_err = f"{model}: not found"
                break
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(re.search(r"\{.*\}", text, re.S).group(0))
    raise RuntimeError(f"all models failed ({last_err})")


def score_all(jobs: list, profile: dict, max_calls: int = 30, delay: float = 6.5, max_years: int = 2):
    """Returns (jobs_to_report, deferred_jobs).
    - A job that fails to score is sent unscored, and scoring continues.
    - After 3 failures in a row, the rest are sent unscored.
    - Over max_calls: extra jobs are deferred to the next run (not marked seen)."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        print("No GEMINI_API_KEY set: sending keyword matches without AI scoring")
        return jobs, []

    models = [m.strip() for m in
              os.environ.get("GEMINI_MODEL", "gemini-3.5-flash").split(",") if m.strip()]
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
            res = _call(PROMPT.format(
                profile=prof, company=j.company, title=j.title,
                location=j.location or "not stated",
                description=(j.description or "")[:6000]), key, models)
            j.score = int(res.get("score", 0))
            j.reason = str(res.get("reason", "")).strip()
            j.gaps = str(res.get("gaps", "")).strip()
            yrs = res.get("min_years")
            if isinstance(yrs, (int, float)) and yrs > max_years:
                j.score = min(j.score, 30)
                j.gaps = f"Needs {int(yrs)}+ years of experience"
            fails = 0
            time.sleep(delay)          # stay under free-tier requests per minute
        except Exception as e:
            fails += 1
            print(f"Scoring failed for {j.company} | {j.title}: {e}")
            if fails >= 3:
                print("3 failures in a row; sending the rest unscored")
        done.append(j)
    return done, deferred
