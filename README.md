# Student Project Progress Tracker

CS-371L · Web Application Development · BSCS-5B · Paper E

This is a local Django lab app. It uses SQLite and the public GitHub REST API.
Use Python 3.12 for the tested setup. No GitHub token, admin account, or separate database service is needed.
The app has no login and uses local development settings. Keep it on localhost.

## Run on Windows in PowerShell

Extract the ZIP. In VS Code, open the directory containing manage.py and choose Terminal > New Terminal.
Run each command separately. Using the environment's Python directly avoids PowerShell activation issues.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

If the py launcher is missing, use python -m venv .venv for the first line.
Visit http://127.0.0.1:8000/ and leave the terminal running. Press Ctrl+C to stop.
To run again, use only the runserver line. Migrations are included.

## Run on Linux or macOS

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver
```

## Try a public example locally

1. Open Students. Save "Demo Lead", "DEMO-01", "matthewmccullough", then "Demo Member", "DEMO-02", "PeterBell".
2. Choose New project. Enter "Git workshop" and "githubtraining/hellogitworld". Set the deadline seven days ahead. Select Demo Lead as leader and Demo Member as team member. Leave the third selection blank.
3. Click Create project. It needs an internet connection. The data comes from the public repository and may change. These are demo identities only. Use your actual team and repository for your work.
4. Add a checkpoint tomorrow with a minimum of 10. Add a second one the day after tomorrow with a minimum of 1. Use the same local time for both.
5. Return to Dashboard to see the stalled and upcoming checkpoint alerts. Open the project and click Submit project last. This closes the project. A pending checkpoint is an alert, separate from the submission criteria.
6. To try rejection, use a different student pair and a small public repository with fewer than 10 commits. For a repeatable check, run the offline tests below.

## Check your work

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test
```

Tests use a separate temporary database and simulated GitHub responses for repeatable edge cases. The web app itself uses GitHub.
Use a small public repository. The first load fetches every page of its default branch and large histories may hit the unauthenticated API limit. If data is stale, wait ten minutes from the original fetch and reload. Use Save checkpoint results to persist a fresh evaluation.

## Read the code

- config/settings.py sets up the app, SQLite, Pakistan time, and the in-memory cache.
- tracker/models.py defines Student, Project, Membership, and Checkpoint.
- tracker/forms.py validates students, teams, repositories, deadlines, and checkpoint order.
- tracker/github.py reads repository metadata and all pages of commits.
- tracker/rules.py calculates the dashboard and decides whether to accept a submission.
- tracker/views.py connects the forms, API, rules, and database.
- config/urls.py and tracker/urls.py route page requests and POST actions.
- tracker/templates/tracker/ and tracker/static/tracker/ contain HTML and CSS.
- Explanation.pdf describes the required logic and assumptions.
