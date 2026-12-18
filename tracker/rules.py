"""Business rules shared by the dashboard and the project page."""

from collections import Counter
from datetime import timedelta

from django.utils import timezone

from .models import Project


def progress(project, commits, now=None):
    now = now or timezone.now()
    total = len(commits)
    last = max((c.date for c in commits), default=None)
    week = sum(now - timedelta(days=7) <= c.date <= now for c in commits)
    by_login = Counter(c.login.lower() for c in commits if c.login)
    members, problems = [], []
    if total < 10:
        problems.append(f"At least 10 commits are required. Found {total}.")

    for link in project.memberships.all():
        student = link.student
        count = by_login[student.github_username.lower()]
        share = 100 * count / total if total else 0
        members.append(
            {
                "student": student,
                "role": link.get_role_display(),
                "count": count,
                "share": share,
            }
        )
        if count == 0:
            problems.append(f"{student.name} needs at least one linked commit.")
        # Use exact counts. A rounded display value of 80.0 can hide a violation.
        if count * 100 > total * 80:
            problems.append(f"{student.name} made more than 80% of all commits.")

    checks = []
    previous = None
    for point in project.checkpoints.all():  # Ordered by due_date in the model
        count = sum(
            (previous is None or c.date > previous) and c.date <= point.due_date
            for c in commits
        )
        passed = count >= point.min_commits_required
        soon = not passed and now <= point.due_date <= now + timedelta(days=3)
        checks.append({"point": point, "count": count, "passed": passed, "soon": soon})
        previous = point.due_date

    return {
        "total": total,
        "last": last,
        "week": week,
        "stalled": week == 0,
        "members": members,
        "others": total - sum(m["count"] for m in members),
        "checks": checks,
        "soon": [c for c in checks if c["soon"]],
        "problems": problems,
        "recent": commits[:5],
    }


def save_checks(report):
    for result in report["checks"]:
        point = result["point"]
        if point.is_passed != result["passed"]:
            point.is_passed = result["passed"]
            point.save(update_fields=["is_passed"])


def submit(project, report):
    if report["problems"]:
        return False
    if report["last"] > project.deadline:
        project.status = Project.Status.LATE
    else:
        project.status = Project.Status.SUBMITTED
    project.save(update_fields=["status"])
    return True
