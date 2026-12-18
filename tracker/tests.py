"""Offline lab tests. All external requests here are simulated."""

from datetime import timedelta
from unittest.mock import Mock, patch

import requests
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .forms import CheckpointForm
from .github import Commit, GitHubError, get_commits, public_repo
from .models import Checkpoint, Membership, Project, Student
from .rules import progress


def response(data, status=200, more=False):
    return Mock(
        status_code=status, json=Mock(return_value=data), links={"next": {}} if more else {}
    )


def row(sha, login=None):
    return {
        "sha": sha,
        "author": {"login": login} if login else None,
        "commit": {"message": "Fix test", "author": {"date": "2026-05-01T10:00:00Z"}},
    }


@patch("tracker.github.requests.get")
class ApiTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_metadata_cached_by_name(self, http):
        http.return_value = response({"private": False, "full_name": "Team/Repo"})
        self.assertEqual(public_repo("team/repo"), "Team/Repo")
        self.assertEqual(public_repo("TEAM/REPO"), "Team/Repo")
        self.assertEqual(http.call_count, 1)

    def test_private_missing_and_rate_limited(self, http):
        for status in (200, 404, 403, 429, 500):
            http.return_value = response({"private": True}, status)
            with self.assertRaises(GitHubError):
                public_repo("team/repo")
        self.assertEqual(http.call_count, 5)

    def test_pagination_null_author_and_cache(self, http):
        http.side_effect = [
            response([row(str(i)) for i in range(100)], more=True),
            response([row("100", "Alice")]),
        ]
        commits = get_commits("team/repo")
        self.assertEqual(len(commits), 101)
        self.assertIsNone(commits[0].login)
        self.assertEqual(commits[-1].message, "Fix test")
        self.assertEqual(commits[-1].login, "Alice")
        self.assertEqual(commits, get_commits("TEAM/Repo"))
        self.assertEqual(http.call_count, 2)

    def test_no_partial_cache_on_later_failure(self, http):
        http.side_effect = [
            response([row("a")], more=True),
            response({}, 429),
            response([row("a"), row("b")]),
        ]
        with self.assertRaises(GitHubError):
            get_commits("team/repo")
        self.assertEqual(len(get_commits("team/repo")), 2)

    def test_empty_repository(self, http):
        http.return_value = response({"message": "Git Repository is empty."}, 409)
        self.assertEqual(get_commits("team/repo"), [])
        self.assertEqual(get_commits("team/repo"), [])
        self.assertEqual(http.call_count, 1)

    def test_bad_dates_and_timeout(self, http):
        http.side_effect = [response([{"commit": {}}]), requests.Timeout()]
        for _ in range(2):
            with self.assertRaises(GitHubError):
                get_commits("team/repo")


class TrackerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.now = timezone.localtime().replace(second=0, microsecond=0)
        self.deadline = self.now + timedelta(days=10)
        self.a, self.b, self.c = [
            Student.objects.create(name=name, roll_no=str(i), github_username=name)
            for i, name in enumerate(["Alice", "Bob", "Chris"], 1)
        ]
        self.payload = {
            "title": "Lab",
            "repo_full_name": "team/repo",
            "deadline": self.deadline.strftime("%Y-%m-%dT%H:%M"),
            "leader": self.a.pk,
            "member": self.b.pk,
        }

    def create(self, **fields):
        with patch("tracker.forms.public_repo", side_effect=lambda repo: repo):
            return self.client.post(reverse("create"), self.payload | fields)

    def project(self):
        self.assertEqual(self.create().status_code, 302)
        return Project.objects.get()

    def commits(self, a, b, unlinked=0):
        return [
            Commit(self.now, "test", name)
            for name in ["ALICE"] * a + ["Bob"] * b + [None] * unlinked
        ]

    def update(self, project, commits, action="submit", **fields):
        with patch("tracker.views.get_commits", return_value=commits):
            result = self.client.post(reverse("update", args=[project.pk, action]), fields)
        project.refresh_from_db()
        return result

    def test_create_team_of_three(self):
        self.assertEqual(self.create(third=self.c.pk).status_code, 302)
        self.assertEqual(Membership.objects.count(), 3)
        self.assertEqual(Membership.objects.filter(role="leader").count(), 1)

    def test_duplicate_student_or_missing_selection(self):
        for values in [
            {"leader": ""},
            {"member": ""},
            {"member": self.a.pk},
            {"third": self.b.pk},
        ]:
            self.assertEqual(self.create(**values).status_code, 200)
        self.assertFalse(Project.objects.exists())

    def test_cannot_reuse_student_until_submission(self):
        project = self.project()
        other = {"repo_full_name": "team/another", "member": self.c.pk}
        self.assertContains(self.create(**other), "already belongs")
        self.update(project, self.commits(5, 5))
        self.assertEqual(self.create(**other).status_code, 302)

    def test_repo_case_and_deadline(self):
        project = self.project()
        self.update(project, self.commits(5, 5))
        self.assertEqual(self.create(repo_full_name="TEAM/Repo").status_code, 200)
        self.assertEqual(
            self.create(repo_full_name="team/new", deadline="2000-01-01T00:00").status_code, 200
        )
        self.assertEqual(Project.objects.count(), 1)

    def test_reject_invalid_or_inaccessible_repo(self):
        with patch("tracker.github.requests.get", return_value=response({}, 404)) as http:
            for repo in ("bad", "owner/..", "https://github.com/a/b", "owner/unknown"):
                result = self.client.post(
                    reverse("create"), self.payload | {"repo_full_name": repo}
                )
                self.assertEqual(result.status_code, 200)
            self.assertEqual(http.call_count, 1)
        self.assertFalse(Project.objects.exists())
        self.assertFalse(Membership.objects.exists())

    def test_exactly_eighty_and_ten_commits_allowed(self):
        project = self.project()
        self.update(project, self.commits(8, 2))
        self.assertEqual(project.status, "submitted")

    def test_too_few_missing_member_or_over_eighty(self):
        project = self.project()
        for counts in [(4, 5), (0, 6, 4), (9, 1), (0, 0), (801, 200)]:
            self.update(project, self.commits(*counts))
            self.assertEqual(project.status, "active")

    def test_unlinked_and_other_author_in_denominator(self):
        project = self.project()
        commits = self.commits(5, 1, 3) + [Commit(self.now, "x", "Guest")]
        report = progress(project, commits)
        self.assertEqual([m["share"] for m in report["members"]], [50, 10])
        self.assertEqual(report["others"], 4)
        self.assertFalse(report["problems"])

    def test_late_uses_newest_author_time(self):
        project = self.project()
        project.deadline = self.now - timedelta(seconds=1)
        project.save()
        self.update(project, self.commits(5, 5))
        self.assertEqual(project.status, "late")

    def test_commit_at_deadline_is_on_time(self):
        project = self.project()
        project.deadline = self.now
        project.save()
        self.update(project, self.commits(5, 5))
        self.assertEqual(project.status, "submitted")

    def test_checkpoint_boundaries_and_save(self):
        project = self.project()
        first = self.now - timedelta(days=1)
        second = self.now + timedelta(days=2)
        commits = [Commit(first, "exactly at first", "Alice"), Commit(self.now, "later", "Bob")]
        for due, minimum in ((first, 1), (second, 2)):
            result = self.update(
                project,
                commits,
                "checkpoint",
                due_date=due.strftime("%Y-%m-%dT%H:%M"),
                min_commits_required=minimum,
            )
            self.assertEqual(result.status_code, 302)
        report = progress(project, commits, self.now)
        self.assertEqual([c["count"] for c in report["checks"]], [1, 1])
        self.assertEqual(len(report["soon"]), 1)
        self.assertEqual(
            list(project.checkpoints.values_list("is_passed", flat=True)), [True, False]
        )
        self.update(project, commits + [Commit(second, "exactly at second", "Bob")], "check")
        self.assertEqual(project.checkpoints.filter(is_passed=True).count(), 2)

    def test_checkpoint_sequence(self):
        project = self.project()
        Checkpoint.objects.create(project=project, due_date=self.now, min_commits_required=1)
        for due in [
            self.now,
            self.now - timedelta(days=1),
            self.deadline,
            self.deadline + timedelta(days=1),
        ]:
            form = CheckpointForm(project, {"due_date": due, "min_commits_required": 1})
            self.assertFalse(form.is_valid())

    def test_seven_day_and_three_day_windows(self):
        project = self.project()
        Checkpoint.objects.create(
            project=project, due_date=self.now + timedelta(days=3), min_commits_required=2
        )
        report = progress(project, [Commit(self.now - timedelta(days=7), "x", None)], self.now)
        self.assertEqual(report["week"], 1)
        self.assertEqual(len(report["soon"]), 1)
        self.assertTrue(progress(project, [])["stalled"])

    def test_dashboard_chooses_earliest_stalled(self):
        project = self.project()
        other = Project.objects.create(
            title="Earlier", repo_full_name="team/two", deadline=self.now + timedelta(days=2)
        )
        with patch("tracker.views.get_commits", return_value=[]):
            page = self.client.get(reverse("dashboard"))
            self.assertEqual(page.context["first"], other)
            self.assertEqual(page.context["stalled"], [other, project])
            self.assertContains(page, "No commits")

    def test_api_error_preserves_status_and_skips_alert(self):
        project = self.project()
        point = Checkpoint.objects.create(project=project, due_date=self.now, is_passed=True)
        with patch("tracker.github.requests.get", return_value=response({}, 429)):
            page = self.client.post(reverse("update", args=[project.pk, "submit"]), follow=True)
            self.assertContains(page, "No project or checkpoint status changed")
            self.assertIsNone(self.client.get(reverse("dashboard")).context["first"])
        project.refresh_from_db()
        point.refresh_from_db()
        self.assertTrue(point.is_passed)
        self.assertEqual(project.status, "active")

    def test_get_cannot_submit(self):
        project = self.project()
        self.assertEqual(
            self.client.get(reverse("update", args=[project.pk, "submit"])).status_code, 405
        )
