import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os

import yaml
from dotenv import load_dotenv

from src import matcher, notifier, scorer, store
from src.fetchers import ashby, avature, eightfold, greenhouse, kula, lever, phenom, rippling, smartrecruiters, trakstar, workday

FETCHERS = {
    "greenhouse": greenhouse.fetch,
    "ashby": ashby.fetch,
    "avature": avature.fetch,
    "eightfold": eightfold.fetch,
    "lever": lever.fetch,
    "workday": workday.fetch,
    "kula": kula.fetch,
    "trakstar": trakstar.fetch,
    "smartrecruiters": smartrecruiters.fetch,
    "rippling": rippling.fetch,
    "phenom": phenom.fetch,
}


def load_yaml(path):
    with open(path) as f:
        return yaml.safe_load(f)


def main():
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="print matches; send no email and save nothing")
    mode.add_argument("--mark-seen", action="store_true",
                      help="mark all currently open postings as seen and exit "
                           "(no scoring, no email)")
    ap.add_argument("--no-ai", action="store_true",
                    help="skip AI scoring (keyword filter only)")
    args = ap.parse_args()

    load_dotenv(override=True)
    companies = load_yaml("config/companies.yaml")["companies"]
    filters = load_yaml("config/filters.yaml")
    conn = store.connect()
    seen = store.seen_ids(conn)

    def _run_company(c):
        fetch = FETCHERS.get(c["ats"])
        if not fetch:
            return c, None, f"- {c['name']}: no fetcher for '{c['ats']}'"
        try:
            cfg = {**c, "_filters": filters, "_seen_ids": seen}
            jobs = fetch(cfg)
            return c, jobs, f"{c['name']}: {len(jobs)} jobs"
        except Exception as e:
            return c, [], f"{c['name']}: ERROR {e}"   # one failure must not stop the run

    all_jobs = []
    with ThreadPoolExecutor(max_workers=min(8, max(len(companies), 1))) as pool:
        for _, jobs, msg in pool.map(_run_company, companies):
            print(msg)
            if jobs:
                all_jobs += jobs

    if args.mark_seen:
        new_count = sum(1 for j in all_jobs if j.id not in seen)
        store.mark_seen(conn, all_jobs)
        print(f"\nMarked {new_count} new posting(s) as seen "
              f"({len(all_jobs)} current total); no scoring, no email.")
        return

    new_jobs = store.filter_new(conn, all_jobs)
    candidates = [j for j in new_jobs if matcher.passes(j, filters)]
    print(f"\n{len(all_jobs)} fetched, {len(new_jobs)} new, {len(candidates)} pass keyword filter")

    deferred = []
    if candidates and not args.no_ai:
        with open("config/profile.json") as f:
            profile = json.load(f)
        candidates, deferred = scorer.score_all(
            candidates, profile, max_years=filters.get("max_years_required", 2),
            weights=filters.get("scoring_weights"))

    min_score = int(os.environ.get("MIN_SCORE", "65"))
    if args.no_ai:
        matches = list(candidates)
        rejected = []
    else:
        unscored = [j for j in candidates if j.score is None]
        if unscored:
            deferred.extend(unscored)
        scored_candidates = [j for j in candidates if j.score is not None]
        matches = [j for j in scored_candidates if j.score >= min_score]
        matches.sort(key=lambda j: -j.score)
        rejected = [j for j in scored_candidates if j.score < min_score]
    print(f"{len(matches)} match (score >= {min_score}), {len(rejected)} scored lower, "
          f"{len(deferred)} deferred to next run")

    if args.dry_run:
        print("\nMATCHES")
        for j in matches:
            s = "--" if j.score is None else j.score
            model_tag = f"  [{j.scored_by}]" if j.scored_by else ""
            print(f"  {s:>3} | {j.company} | {j.title} | {j.location}{model_tag}")
            if j.score_breakdown:
                print(f"        {j.score_breakdown}")
            if j.reason_skills:
                print(f"        Skills:     {j.reason_skills}")
            if j.reason_experience:
                print(f"        Experience: {j.reason_experience}")
            if j.reason_role:
                print(f"        Role:       {j.reason_role}")
            if j.reason_location:
                print(f"        Location:   {j.reason_location}")
            if j.gaps:
                print(f"        Gap: {j.gaps}")
        if rejected:
            print("\nBELOW THRESHOLD (for tuning)")
            for j in sorted(rejected, key=lambda j: -j.score):
                model_tag = f"  [{j.scored_by}]" if j.scored_by else ""
                print(f"  {j.score:>3} | {j.company} | {j.title}{model_tag}")
                if j.score_breakdown:
                    print(f"        {j.score_breakdown}")
                if j.gaps:
                    print(f"        Gap: {j.gaps}")
        return

    if matches:
        try:
            notifier.send_digest(matches, allow_unscored=args.no_ai)
            print("Email sent.")
        except RuntimeError as exc:
            print(f"WARNING: email not sent — {exc}")
            print("Jobs will still be marked seen to avoid re-processing.")
    deferred_ids = {j.id for j in deferred}
    store.mark_seen(conn, [j for j in new_jobs if j.id not in deferred_ids])


if __name__ == "__main__":
    main()