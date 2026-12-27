import re

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
         "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_NUM = r"(\d{1,2}|" + "|".join(WORDS) + r")"
# matches: "4+ years", "4-6 years", "3 to 5 yrs", "five years", "4 plus years"
_YEARS = re.compile(
    rf"\b{_NUM}\s*(?:\+|plus)?\s*(?:(?:-|–|—|to)\s*{_NUM}\s*)?\+?\s*(?:years?|yrs?)\b",
    re.I,
)


def _has(text: str, words: list[str]) -> bool:
    return any(re.search(rf"\b{re.escape(w.lower())}\b", text.lower()) for w in words)


def _to_int(s: str) -> int:
    s = s.lower()
    return WORDS[s] if s in WORDS else int(s)


def min_years_required(text: str):
    """Smallest years-of-experience figure mentioned near the word 'experience'.
    Returns None if the text states none."""
    found = []
    for m in _YEARS.finditer(text or ""):
        window = text[max(0, m.start() - 80): m.end() + 80].lower()
        if "experience" in window or "exp." in window:   # skips '10 years in business'
            found.append(_to_int(m.group(1)))
    return min(found) if found else None


# Matches uppercase two-letter US state/DC codes (e.g. "Remote, WA, US" or "Seattle, WA");
# excludes "IN" so an Indian shorthand isn't confused with Indiana unless paired with US.
_US_STATE = re.compile(
    r"(?:,|\s|-|\()(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IA|KS|KY|LA|ME|"
    r"MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|"
    r"UT|VT|VA|WA|WV|WI|WY|DC)(?:\b|\))"
)


def _location_passes(location: str, f: dict, title: str = "") -> bool:
    locs = f.get("locations", [])
    india_locs = [loc for loc in locs if loc.lower() != "remote"]
    if f.get("strict_location"):
        if not india_locs:
            return False
        return _has(f"{title} {location}", india_locs)
    if not location:
        return True
    if india_locs and _has(location, india_locs):
        return True
    excludes = f.get("location_exclude", [])
    if excludes and _has(location, excludes):
        return False
    if _US_STATE.search(location) or re.search(r"\bu\.s\b", location, re.I):
        return False
    return _has(location, locs)


def passes_header(title: str, location: str, f: dict) -> bool:
    """Fast pre-check using only title and location (before fetching descriptions)."""
    if _has(title, f["title_exclude"]):
        return False
    if not _has(title, f["title_include"]):
        return False
    if not _location_passes(location, f, title):
        return False
    return True


def passes(job, f: dict) -> bool:
    if not passes_header(job.title, job.location, f):
        return False
    max_years = f.get("max_years_required")
    if max_years is not None:
        yrs = min_years_required(f"{job.title}. {job.description}")
        if yrs is not None and yrs > max_years:
            return False
    return True
