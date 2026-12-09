# Maintenance & CI/CD Engineering Rules

FailureLens AI follows five strict operational rules so every change keeps the entire telemetry-to-dashboard pipeline intact.

## 1. Small Branch, One Change Per PR
- Never mix dashboard UI edits, dependency bumps, and model retraining in the same Pull Request.
- Open a focused branch (`git checkout -b fix/<scope>` or `feat/<scope>`), submit a PR using `.github/pull_request_template.md`, and merge to `main` only when CI is green.
- **Recommended GitHub Branch Protection (`main`)**:
  - Require pull request reviews before merging.
  - Require status checks to pass before merging (`django-golden-ci`, `frontend-build-ci`, and `real-model-bundle-release` when AI/model files change).
  - Restrict force pushes and deletions on `main`.

## 2. Fixed Data Format & Missing-Sensor Integrity
- Canonical field names, units, and valid ranges live in `collector/schema.py` and [docs/TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md).
- **Missing sensors (especially `cpu_temp_c`, `gpu_temp_c`, `hardware_temp_c`) must never be coerced to `0`.** Omitted keys stay omitted in `TelemetryReading`, become `fl_missing_<metric>` in preprocessing, and display `Unavailable` in dashboards.
- The 3 locked golden regression fixtures live in [tests/fixtures/golden_readings.json](../tests/fixtures/golden_readings.json):
  1. `normal_reading`
  2. `high_load_reading`
  3. `missing_temperature`

## 3. Two Separate Automated Test Tiers
1. **Tier 1 — Every PR (`ci.yml` → `tests/test_golden_pipeline.py`)**:
   - Sends the 3 locked golden readings through `/api/v1/devices/<pk>/telemetry/`, validation, `evaluate_one()` decision engine, incident/notification triggers, `/api/v1/monitoring/devices/<pk>/`, `/api/v1/pipeline/events/`, and User dashboard HTML views.
   - Run locally:
     ```powershell
     .\.venv\Scripts\python.exe manage.py test tests.test_golden_pipeline --verbosity=2
     ```
2. **Tier 2 — Model Releases & AI Changes (`model-release.yml` → `tests/test_model_bundle_release.py`)**:
   - Trains real Random Forest (`v1`), XGBoost (`v2`), and PyTorch LSTM Autoencoder bundles, verifies SHA-256 + cryptographic signatures, loads real serialized bundles (`load_model()`), scores the golden readings with TreeSHAP/attributions, upgrades `v1 -> v2`, and executes `rollback=True` back to `v1` to confirm rollback works end-to-end.
   - Run locally:
     ```powershell
     .\.venv\Scripts\python.exe manage.py test tests.test_model_bundle_release --verbosity=2
     ```

## 4. Locked Versions & Bundle Rollback
- Runtime dependencies are pinned in `requirements-lock.txt` alongside `requirements.txt` and `requirements-ai.txt`.
- Treat each deployed `ModelVersion` (algorithm artifact + `feature_schema` + `fit` + `evaluation` + `checksum` + `signature`) as an immutable versioned bundle. If a newly deployed model underperforms, roll back immediately from **Device Intelligence** (`operation=rollback`), which restores `previous_ml` / `previous_dl`.

## 5. Staging Check & Database Migration Backup/Rollback Plan
- Before deploying any release to production, run the staging smoke check:
  ```powershell
  .\.venv\Scripts\python.exe -m scripts.staging_smoke_check --local
  # Or against a staging URL:
  .\.venv\Scripts\python.exe -m scripts.staging_smoke_check --url https://staging.example.com --email <user> --password <pass>
  ```
- **Database Migration Backup & Rollback**:
  - **SQLite**: copy `db.sqlite3` (`Copy-Item db.sqlite3 "db.sqlite3.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"`) before `manage.py migrate`. Roll back by restoring the snapshot.
  - **PostgreSQL**: capture a dump (`pg_dump -Fc "$POSTGRES_DB" > backup.dump`) before running `manage.py migrate`. If a migration needs rollback, run `manage.py migrate <app_label> <previous_migration_name>` or restore from `backup.dump`.
