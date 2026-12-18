from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower

username = RegexValidator(
    r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?\Z",
    "Enter a GitHub login without the @ sign or URL.",
)
repository = RegexValidator(
    r"^[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/(?!\.{1,2}\Z)[a-zA-Z0-9_.-]{1,100}\Z",
    "Use owner/repo, for example githubtraining/hellogitworld.",
)


class Student(models.Model):
    name = models.CharField(max_length=100)
    roll_no = models.CharField("Roll number", max_length=32, unique=True)
    github_username = models.CharField(
        "GitHub username", max_length=39, validators=[username], unique=True
    )

    class Meta:
        ordering = ["name", "roll_no"]
        constraints = [
            models.UniqueConstraint(Lower("github_username"), name="unique_login_ci"),
            models.UniqueConstraint(Lower("roll_no"), name="unique_roll_ci"),
        ]

    def __str__(self):
        return f"{self.name} ({self.roll_no})"


class Project(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUBMITTED = "submitted", "Submitted"
        LATE = "late", "Late"

    title = models.CharField(max_length=150)
    repo_full_name = models.CharField(
        "Public repository", max_length=140, validators=[repository], unique=True
    )
    deadline = models.DateTimeField()
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.ACTIVE, editable=False
    )

    class Meta:
        ordering = ["deadline", "pk"]
        constraints = [
            models.UniqueConstraint(Lower("repo_full_name"), name="unique_repo_ci"),
        ]

    def __str__(self):
        return self.title


class Membership(models.Model):
    class Role(models.TextChoices):
        LEADER = "leader", "Leader"
        MEMBER = "member", "Member"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="memberships")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=6, choices=Role.choices, default=Role.MEMBER)

    class Meta:
        ordering = ["role", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["project", "student"], name="once_per_team"),
            models.UniqueConstraint(
                fields=["project"], condition=models.Q(role="leader"), name="one_leader"
            ),
        ]


class Checkpoint(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="checkpoints")
    due_date = models.DateTimeField("Due date")
    min_commits_required = models.PositiveIntegerField(
        "Minimum commits",
        validators=[MinValueValidator(1)],
        default=1,
    )
    is_passed = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ["due_date"]
        constraints = [
            models.UniqueConstraint(fields=["project", "due_date"], name="unique_due_date"),
        ]
