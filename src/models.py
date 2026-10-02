from dataclasses import dataclass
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
    score: Optional[int] = None
    reason: str = ""
    gaps: str = ""