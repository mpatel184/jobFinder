import os
import smtplib
import socket
from email.message import EmailMessage


def send_digest(jobs, allow_unscored: bool = False):
    if not allow_unscored:
        unscored = [j for j in jobs if j.score is None]
        if unscored:
            print(f"WARNING: blocked {len(unscored)} unscored job(s) from notification:")
            for j in unscored:
                print(f"  - {j.company} | {j.title}")
            jobs = [j for j in jobs if j.score is not None]
        if not jobs:
            return

    n = len(jobs)
    subject = f"[{n} new job match{'es' if n != 1 else ''}] {jobs[0].title} @ {jobs[0].company}"
    if n > 1:
        subject += f" +{n - 1} more"

    blocks = []
    for j in jobs:
        head = f"[{j.score}/100] " if j.score is not None else ""
        lines = [f"{head}{j.title}", f"{j.company} | {j.location or 'location n/a'}"]

        # Sub-score breakdown if available
        if j.score_breakdown:
            lines.append(f"Score breakdown: {j.score_breakdown}")

        # Per-dimension reasons
        if j.reason_skills:
            lines.append(f"  Skills:     {j.reason_skills}")
        if j.reason_experience:
            lines.append(f"  Experience: {j.reason_experience}")
        if j.reason_role:
            lines.append(f"  Role:       {j.reason_role}")
        if j.reason_location:
            lines.append(f"  Location:   {j.reason_location}")

        if j.gaps:
            lines.append(f"Gap: {j.gaps}")
        if j.scored_by:
            lines.append(f"Model: {j.scored_by}")
        lines.append(j.url)
        blocks.append("\n".join(lines))

    sender = os.environ["EMAIL_FROM"]
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = os.environ.get("EMAIL_TO", sender)
    msg["Subject"] = subject
    msg.set_content("\n\n".join(blocks))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(sender, os.environ["EMAIL_APP_PASSWORD"])
            s.send_message(msg)
    except (socket.gaierror, OSError) as exc:
        raise RuntimeError(
            f"SMTP network error (no internet?): {exc}"
        ) from exc