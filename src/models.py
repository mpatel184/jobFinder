from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Job:
    id: str
    company: str
    title: str
    location: str
    url: str
    description: str
    department: str = ""
    remote: bool = False
    posted_at: str = ""
    # Overall score (computed by summing sub-scores in scorer.py)
    score: Optional[int] = None
    # Rubric sub-scores (max: skills 40, experience 30, role 20, location 10)
    score_skills: Optional[int] = None
    score_experience: Optional[int] = None
    score_role: Optional[int] = None
    score_location: Optional[int] = None
    # Per-sub-score one-line reasons from the model
    reason_skills: str = ""
    reason_experience: str = ""
    reason_role: str = ""
    reason_location: str = ""
    # Gap summary (hard-rule override or model-supplied)
    gaps: str = ""
    # Which Gemini model produced this score
    scored_by: str = ""

    @property
    def score_breakdown(self) -> str:
        """Full-name breakdown string, e.g. 'skills=32/40  experience=20/30  role=18/20  location=8/10'."""
        parts = []
        if self.score_skills is not None:
            parts.append(f"skills={self.score_skills}/40")
        if self.score_experience is not None:
            parts.append(f"experience={self.score_experience}/30")
        if self.score_role is not None:
            parts.append(f"role={self.score_role}/20")
        if self.score_location is not None:
            parts.append(f"location={self.score_location}/10")
        return "  ".join(parts)