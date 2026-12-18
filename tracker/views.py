from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import CheckpointForm, ProjectForm, StudentForm, check_team
from .github import GitHubError, get_commits
from .models import Membership, Project, Student
from .rules import progress, save_checks, submit


def dashboard(request):
    projects = Project.objects.prefetch_related("memberships__student", "checkpoints")
    rows, stalled, due = [], [], []
    now = timezone.now()
    for project in projects:
        row = {"project": project}
        try:
            report = progress(project, get_commits(project.repo_full_name), now)
            row.update(report)
            if report["stalled"]:
                stalled.append(project)
            if report["soon"]:
                due.append(project)
        except GitHubError as exc:
            row["error"] = str(exc)  # Unknown activity is different from zero activity.
        rows.append(row)
    return render(
        request,
        "tracker/dashboard.html",
        {
            "rows": rows,
            "stalled": stalled,
            "due": due,
            "first": min(stalled, key=lambda p: p.deadline, default=None),
            "students": Student.objects.count(),
        },
    )


def students(request):
    form = StudentForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Student registered.")
        return redirect("students")
    return render(
        request,
        "tracker/students.html",
        {
            "form": form,
            "students": Student.objects.all(),
        },
    )


def create_project(request):
    form = ProjectForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid() and form.verify_repository():
        try:
            with transaction.atomic():
                # Recheck after the network call, inside the SQLite write transaction.
                check_team(form.team)
                project = form.save()
                for index, student in enumerate(form.team):
                    role = Membership.Role.LEADER if index == 0 else Membership.Role.MEMBER
                    Membership.objects.create(project=project, student=student, role=role)
        except ValidationError as exc:
            form.add_error(None, exc)
        except IntegrityError:
            form.add_error(None, "Repository or team already registered. Check your choices.")
        else:
            messages.success(request, "Project created. GitHub confirmed a public repository.")
            return redirect("detail", pk=project.pk)
    return render(
        request,
        "tracker/create.html",
        {
            "form": form,
            "ready": Student.objects.count() >= 2,
        },
    )


def detail(request, pk):
    project = get_object_or_404(Project, pk=pk)
    context = {"project": project, "form": CheckpointForm(project)}
    try:
        context.update(progress(project, get_commits(project.repo_full_name)))
    except GitHubError as exc:
        context["error"] = str(exc)
    return render(request, "tracker/detail.html", context)


@require_POST
def update_project(request, pk, action):
    project = get_object_or_404(Project, pk=pk)
    if action not in ("checkpoint", "check", "submit"):
        return redirect("detail", pk=pk)
    try:
        # Finish all network calls before touching the database.
        commits = get_commits(project.repo_full_name)
    except GitHubError as exc:
        messages.error(request, f"{exc} No project or checkpoint status changed.")
        return redirect("detail", pk=pk)

    with transaction.atomic():
        project = get_object_or_404(Project.objects.select_for_update(), pk=pk)
        if project.status != Project.Status.ACTIVE:
            messages.error(request, "This project has already been submitted.")
            return redirect("detail", pk=pk)
        if action == "checkpoint":
            form = CheckpointForm(project, request.POST)
            if not form.is_valid():
                return render(
                    request,
                    "tracker/detail.html",
                    {
                        "project": project,
                        "form": form,
                        **progress(project, commits),
                    },
                )
            form.save()
        report = progress(project, commits)
        save_checks(report)

        if action == "submit":
            if submit(project, report):
                messages.success(
                    request, f"Submission recorded as {project.get_status_display()}."
                )
            else:
                messages.error(request, "Submission blocked. " + " ".join(report["problems"]))
        elif action == "checkpoint":
            messages.success(request, "Checkpoint added and evaluated.")
        else:
            messages.success(
                request, "Checkpoint results saved using the latest cached activity."
            )
    return redirect("detail", pk=pk)
