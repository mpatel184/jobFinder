import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import httpx
import yaml

from src import main, matcher, notifier, scorer
from src.fetchers import phenom
from src.models import Job


def _make_job(**overrides) -> Job:
    defaults = dict(
        id="TestCo:1",
        company="TestCo",
        title="Software Engineer",
        location="Pune, India",
        url="https://example.com/jobs/1",
        description="Python backend engineer building ETL pipelines and APIs. 1 year experience.",
    )
    defaults.update(overrides)
    return Job(**defaults)


class MatcherLocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open("config/filters.yaml") as f:
            cls.filters = yaml.safe_load(f)

    def test_rejects_us_and_foreign_remote_locations(self):
        rejected = [
            "Remote, WA, US",
            "Remote - US",
            "Remote, USA",
            "Remote - United States",
            "Remote - U.S.",
            "Remote, CA",
            "Seattle, WA (Remote)",
            "Remote - UK",
            "Remote - Canada",
            "Remote - EMEA",
            "Remote, California",
            "Argentina - Remote",
            "Remote, Global",
            "Remote, APAC",
            "Remote",
            "APAC",
            "Anywhere",
            "",
        ]
        for loc in rejected:
            job = _make_job(location=loc)
            self.assertFalse(matcher.passes(job, self.filters), f"Expected reject for {loc!r}")

    def test_allows_india_and_india_eligible_remote(self):
        allowed = [
            "Pune, Mahārāshtra, India",
            "Bengaluru, Karnataka, India",
            "Hyderabad",
            "Remote, India",
            "India (Remote)",
            "Remote - India",
            "Remote India",
            "Remote, WA, US; Pune, India",
        ]
        for loc in allowed:
            job = _make_job(location=loc)
            self.assertTrue(matcher.passes(job, self.filters), f"Expected allow for {loc!r}")

    def test_allows_generic_location_when_title_explicitly_says_india(self):
        job = _make_job(title="Backend Software Engineer - India", location="Remote")
        self.assertTrue(matcher.passes(job, self.filters))
        job = _make_job(title="Backend Software Engineer", location="Remote")
        self.assertFalse(matcher.passes(job, self.filters))

    def test_non_strict_mode_still_allows_generic_remote(self):
        filters = {**self.filters, "strict_location": False}
        self.assertTrue(matcher._location_passes("Remote", filters))
        self.assertTrue(matcher._location_passes("Argentina - Remote", filters))


class ScorerRetryAndLeakTests(unittest.TestCase):
    def test_zero_location_score_caps_total_below_threshold(self):
        job = _make_job()
        payload = {
            "skills": 40, "skills_reason": "ok",
            "experience": 30, "experience_reason": "ok",
            "role": 20, "role_reason": "ok",
            "location": 0, "location_reason": "outside India",
            "gaps": "", "min_years": 1,
        }
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-3.1-flash-lite"}), \
             patch("src.scorer._call", return_value=(payload, "gemini-3.1-flash-lite")), \
             patch("src.scorer.time.sleep"):
            scored, deferred = scorer.score_all([job], profile={}, delay=0)
        self.assertEqual(len(scored), 1)
        self.assertEqual(deferred, [])
        self.assertLessEqual(scored[0].score, 29)

    def test_weighted_total_defaults_and_custom_weights(self):
        strong_role = _make_job(
            score_skills=20,
            score_experience=15,
            score_role=20,
            score_location=10,
        )
        self.assertEqual(scorer._weighted_total(strong_role), 65)
        self.assertEqual(
            scorer._weighted_total(
                strong_role,
                {"skills": 45, "experience": 35, "role": 10, "location": 10},
            ),
            60,
        )

        strong_skills = _make_job(
            score_skills=40,
            score_experience=0,
            score_role=0,
            score_location=0,
        )
        self.assertEqual(scorer._weighted_total(strong_skills), 40)
        self.assertEqual(
            scorer._weighted_total(
                strong_skills,
                {"skills": 50, "experience": 30, "role": 10, "location": 10},
            ),
            50,
        )

    def _ok_response(self, payload: dict) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {}
        resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]
        }
        return resp

    def _status_response(self, code: int, headers: dict | None = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = code
        resp.headers = headers or {}
        return resp

    def test_retries_429_and_timeout_then_succeeds(self):
        good_payload = {
            "skills": 32,
            "skills_reason": "Strong Python/ETL match.",
            "experience": 25,
            "experience_reason": "Matches 1 year experience.",
            "role": 20,
            "role_reason": "Backend/Data role.",
            "location": 10,
            "location_reason": "Pune.",
            "gaps": "",
            "min_years": 1,
        }
        side_effects = [
            self._status_response(429, {"Retry-After": "2"}),
            httpx.ReadTimeout("timed out"),
            self._ok_response(good_payload),
        ]
        with patch("src.scorer.httpx.post", side_effect=side_effects) as post_mock, \
             patch("src.scorer.time.sleep") as sleep_mock:
            res, model = scorer._call("prompt", "key", ["gemini-3.5-flash"], retries=3, base_wait=1.0)

        self.assertEqual(model, "gemini-3.5-flash")
        self.assertEqual(res["skills"], 32)
        self.assertEqual(post_mock.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)

    def test_no_unscored_jobs_returned_on_failures_or_missing_description(self):
        jobs = [
            _make_job(id="TestCo:no_desc", description="   "),
            _make_job(id="TestCo:fail_1"),
            _make_job(id="TestCo:fail_2"),
            _make_job(id="TestCo:fail_3"),
            _make_job(id="TestCo:after_3_fails"),
        ]
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-3.5-flash"}), \
             patch("src.scorer._call", side_effect=RuntimeError("429 exhausted")), \
             patch("src.scorer.time.sleep"):
            scored, deferred = scorer.score_all(jobs, profile={}, max_calls=10, delay=0)

        self.assertEqual(scored, [])
        self.assertEqual([j.id for j in deferred], [j.id for j in jobs])

    def test_missing_api_key_defers_all_without_unscored_leak(self):
        jobs = [_make_job(id="TestCo:1")]
        env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
        with patch.dict(os.environ, env, clear=True):
            scored, deferred = scorer.score_all(jobs, profile={})
        self.assertEqual(scored, [])
        self.assertEqual([j.id for j in deferred], ["TestCo:1"])

    def test_scoring_time_budget_defers_remaining_jobs(self):
        jobs = [_make_job(id="TestCo:1"), _make_job(id="TestCo:2")]
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-3.5-flash"}), \
             patch("src.scorer.time.monotonic", side_effect=[0.0, 0.0, 601.0]), \
             patch("src.scorer._call", return_value=({
                 "skills": 30, "skills_reason": "ok",
                 "experience": 25, "experience_reason": "ok",
                 "role": 20, "role_reason": "ok",
                 "location": 10, "location_reason": "ok",
                 "gaps": "", "min_years": 1,
             }, "gemini-3.5-flash")), \
             patch("src.scorer.time.sleep"):
            scored, deferred = scorer.score_all(jobs, profile={}, max_seconds=600, delay=0)
        self.assertEqual([j.id for j in scored], ["TestCo:1"])
        self.assertEqual([j.id for j in deferred], ["TestCo:2"])


class NotifierGuardTests(unittest.TestCase):
    def test_send_digest_blocks_unscored_jobs_by_default(self):
        unscored = _make_job(id="TestCo:raw")
        with patch("src.notifier.smtplib.SMTP_SSL") as smtp_mock:
            notifier.send_digest([unscored])
        smtp_mock.assert_not_called()

    def test_send_digest_drops_unscored_and_sends_scored_only(self):
        unscored = _make_job(id="TestCo:raw", title="Raw Job")
        scored = _make_job(
            id="TestCo:scored",
            title="Scored Job",
            score=78,
            score_skills=32,
            score_experience=22,
            score_role=16,
            score_location=8,
            reason_skills="Python/SQL fit.",
            reason_experience="1 yr.",
            reason_role="SWE.",
            reason_location="Pune.",
            scored_by="gemini-3.5-flash",
        )
        smtp_ctx = MagicMock()
        with patch.dict(os.environ, {
            "EMAIL_FROM": "from@example.com",
            "EMAIL_TO": "to@example.com",
            "EMAIL_APP_PASSWORD": "app-password",
        }), patch("src.notifier.smtplib.SMTP_SSL", return_value=smtp_ctx):
            notifier.send_digest([unscored, scored])

        sent_msg = smtp_ctx.__enter__.return_value.send_message.call_args[0][0]
        body = sent_msg.get_content()
        self.assertIn("[78/100] Scored Job", body)
        self.assertIn("Model: gemini-3.5-flash", body)
        self.assertNotIn("Raw Job", body)


class PhenomFetcherTests(unittest.TestCase):
    def test_phenom_fetch_paginates_and_fetches_details(self):
        html_page = (
            '<script>'
            'phApp.ddo = {"siteConfig":{"data":{"refNum":"MASRUS","siteType":"external","locale":"en_us","country":"us"}}};'
            'phApp.sessionParams = {"csrfToken":"tok-123"};'
            'phApp.pageId = "page11-ds";'
            '</script>'
        )
        search_page = {
            "refineSearch": {
                "totalHits": 1,
                "data": {
                    "jobs": [
                        {
                            "reqId": "R-999",
                            "jobSeqNo": "MASRUSR999EXTERNALENUS",
                            "title": "Software Engineer II",
                            "cityStateCountry": "Pune, Mahārāshtra, India",
                            "category": "Engineering",
                            "postedDate": "2026-10-01T00:00:00.000+0000",
                            "applyUrl": "https://mastercard.wd1.myworkdayjobs.com/CorporateCareers/job/Pune-India/SWE_R-999/apply",
                        }
                    ]
                },
            }
        }
        detail_resp = {
            "jobDetail": {
                "data": {
                    "job": {
                        "title": "Software Engineer II",
                        "description": "<p>Build scalable <b>Python</b> and data services.</p>",
                        "applyUrl": "https://mastercard.wd1.myworkdayjobs.com/CorporateCareers/job/Pune-India/SWE_R-999/apply",
                        "category": "Engineering",
                    }
                }
            }
        }

        get_resp = MagicMock()
        get_resp.text = html_page
        post_search = MagicMock()
        post_search.json.return_value = search_page
        post_detail = MagicMock()
        post_detail.json.return_value = detail_resp

        client_instance = MagicMock()
        client_instance.get.return_value = get_resp
        client_instance.post.side_effect = [post_search, post_detail]
        client_ctx = MagicMock()
        client_ctx.__enter__.return_value = client_instance

        with patch("src.fetchers.phenom.httpx.Client", return_value=client_ctx):
            jobs = phenom.fetch({
                "name": "Mastercard",
                "ats": "phenom",
                "url": "https://careers.mastercard.com/us/en/search-results",
                "country": "India",
                "categories": ["Engineering", "AI & Data"],
            })

        self.assertEqual(len(jobs), 1)
        j = jobs[0]
        self.assertEqual(j.id, "Mastercard:R-999")
        self.assertEqual(j.title, "Software Engineer II")
        self.assertEqual(j.location, "Pune, Mahārāshtra, India")
        self.assertIn("Build scalable Python and data services.", j.description)
        self.assertEqual(
            j.url,
            "https://mastercard.wd1.myworkdayjobs.com/CorporateCareers/job/Pune-India/SWE_R-999/apply",
        )


class MainCliTests(unittest.TestCase):
    def test_mark_seen_marks_all_jobs_and_skips_scoring_and_email(self):
        jobs = [_make_job(id="TestCo:1"), _make_job(id="TestCo:2")]
        with patch.object(main, "load_dotenv"), \
             patch.object(main, "load_yaml",
                          side_effect=[{"companies": [{"name": "TestCo", "ats": "ashby", "board": "x"}]},
                                       {"title_include": [], "title_exclude": [], "locations": []}]), \
             patch.object(main.store, "connect", return_value=MagicMock()), \
             patch.object(main.store, "seen_ids", return_value={"TestCo:1"}), \
             patch.object(main.store, "mark_seen") as mark_seen, \
             patch.object(main.store, "filter_new") as filter_new, \
             patch.dict(main.FETCHERS, {"ashby": lambda cfg: jobs}), \
             patch.object(main.scorer, "score_all") as score_all, \
             patch.object(main.notifier, "send_digest") as send_digest, \
             patch.object(sys, "argv", ["src.main", "--mark-seen"]):
            main.main()

        marked = mark_seen.call_args[0][1]
        self.assertEqual([j.id for j in marked], ["TestCo:1", "TestCo:2"])
        filter_new.assert_not_called()
        score_all.assert_not_called()
        send_digest.assert_not_called()


if __name__ == "__main__":
    unittest.main()

