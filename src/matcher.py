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


def passes(job, f: dict) -> bool:
    if _has(job.title, f["title_exclude"]):
        return False
    if not _has(job.title, f["title_include"]):
        return False
    if job.location and not _has(job.location, f["locations"]):
        return False
    max_years = f.get("max_years_required")
    if max_years is not None:
        yrs = min_years_required(f"{job.title}. {job.description}")
        if yrs is not None and yrs > max_years:
            return False
    return True
