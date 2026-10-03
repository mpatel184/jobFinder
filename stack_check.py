import re
import sys
from collections import Counter

import yaml

from src import matcher
from src.main import FETCHERS

name = sys.argv[1]
cfgs = yaml.safe_load(open("config/companies.yaml"))["companies"]
cfg = [c for c in cfgs if c["name"].lower() == name.lower()][0]
f = yaml.safe_load(open("config/filters.yaml"))
jobs = FETCHERS[cfg["ats"]](cfg)
print(f"{len(jobs)} jobs fetched for {cfg['name']}")

print("\nLOCATIONS:", Counter(j.location for j in jobs).most_common(6))
print("\nPASS YOUR FILTERS:")
for j in jobs:
    if matcher.passes(j, f):
        print("  ", j.title, "|", j.location)

techs = ["python", "java", "scala", "golang", "c++", "typescript", "react", "django",
         "flask", "fastapi", "sql", "postgres", "mongodb", "redis", "kafka", "airflow",
         "spark", "dbt", "docker", "kubernetes", "aws", "azure", "gcp", "llm", "rag"]
cnt = Counter(t for j in jobs for t in techs
              if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", j.description, re.I))
print(f"\nTECH MENTIONS (jobs out of {len(jobs)}):")
for t, n in cnt.most_common():
    print(f"  {t:11} {n}")
print("\nAverage description length:", sum(len(j.description) for j in jobs) // max(len(jobs), 1))
