# Contributing to FailureLens AI

Thank you for contributing. Follow these guidelines to keep the telemetry, ML/DL, and visualization pipeline reliable.

## Pull Request Workflow
1. Create a small, single-purpose branch from `main` (`fix/<scope>` or `feat/<scope>`).
2. Do not combine dashboard UI edits, dependency updates, and model retraining in the same PR.
3. Preserve canonical telemetry field names, units, and the strict missing-sensor rule in [docs/TELEMETRY_CONTRACT.md](docs/TELEMETRY_CONTRACT.md) (never coerce missing temperatures to `0`).
4. Fill out the checklist in `.github/pull_request_template.md`.
5. Merge to `main` only when all required CI checks pass.

## Local Verification Commands

```powershell
# Django system & migration checks
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

# Tier 1: Locked 3-fixture golden pipeline gate
.\.venv\Scripts\python.exe manage.py test tests.test_golden_pipeline --verbosity=2

# Tier 2: Real model bundle train, load, predict & rollback gate
.\.venv\Scripts\python.exe manage.py test tests.test_model_bundle_release --verbosity=2

# Full test suite & local staging smoke check
.\.venv\Scripts\python.exe manage.py test --verbosity=2
.\.venv\Scripts\python.exe -m scripts.staging_smoke_check --local
```

If editing `frontend/` JS or Tailwind CSS:
```powershell
npm.cmd ci
npm.cmd run build
```
