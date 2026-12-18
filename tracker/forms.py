from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .github import GitHubError, public_repo
from .models import Checkpoint, Membership, Project, Student


def date_input():
    return forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"})


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = ["name", "roll_no", "github_username"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Student name"}),
            "roll_no": forms.TextInput(attrs={"placeholder": "e.g. CS-101"}),
            "github_username": forms.TextInput(attrs={"placeholder": "Login without @"}),
        }

    def clean_github_username(self):
        login = self.cleaned_data["github_username"]
        if Student.objects.filter(github_username__iexact=login).exists():
            raise ValidationError("This GitHub account is already registered.")
        return login

    def clean_roll_no(self):
        roll = self.cleaned_data["roll_no"]
        if Student.objects.filter(roll_no__iexact=roll).exists():
            raise ValidationError("This roll number is already registered.")
        return roll


def check_team(team):
    if len(team) not in (2, 3) or len(set(team)) != len(team):
        raise ValidationError("Choose two or three different students.")
    busy = Membership.objects.filter(student__in=team, project__status=Project.Status.ACTIVE)
    if busy.exists():
        raise ValidationError(f"{busy.first().student} already belongs to an active project.")


class ProjectForm(forms.ModelForm):
    # Exactly one leader is selected. Each other selection gets the member role.
    leader = forms.ModelChoiceField(Student.objects.all())
    member = forms.ModelChoiceField(Student.objects.all(), label="Team member")
    third = forms.ModelChoiceField(
        Student.objects.all(), label="Third student (optional)", required=False
    )

    class Meta:
        model = Project
        fields = ["title", "repo_full_name", "deadline"]
        widgets = {
            "deadline": date_input(),
            "repo_full_name": forms.TextInput(attrs={"placeholder": "owner/repo"}),
        }
        help_texts = {"deadline": "Pakistan time (PKT). Choose a future date and time."}

    def clean_deadline(self):
        deadline = self.cleaned_data["deadline"]
        if deadline < timezone.now():
            raise ValidationError("The deadline cannot be in the past.")
        return deadline

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        self.team = [data["leader"], data["member"]]
        if data.get("third"):
            self.team.append(data["third"])
        check_team(self.team)
        return data

    def verify_repository(self):
        # Run only after Django has validated the owner/repo format.
        repo = self.cleaned_data["repo_full_name"]
        try:
            name = public_repo(repo)
        except GitHubError as exc:
            self.add_error("repo_full_name", str(exc))
            return False
        if Project.objects.filter(repo_full_name__iexact=name).exists():
            self.add_error("repo_full_name", "This repository is already registered.")
            return False
        self.instance.repo_full_name = name
        return True


class CheckpointForm(forms.ModelForm):
    class Meta:
        model = Checkpoint
        fields = ["due_date", "min_commits_required"]
        widgets = {"due_date": date_input()}

    def __init__(self, project, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.project = project

    def clean_due_date(self):
        due = self.cleaned_data["due_date"]
        project = self.instance.project
        previous = project.checkpoints.last()
        if project.deadline < timezone.now():
            raise ValidationError("The project deadline has already passed.")
        if due >= project.deadline:
            raise ValidationError("Choose a time before the project deadline.")
        if previous and due <= previous.due_date:
            raise ValidationError("Choose a time after the last checkpoint.")
        return due
