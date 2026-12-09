# Changelog

All notable changes to FailureLens AI are documented in this file.

## [0.4.1] — 2026-12-10
### Added
- Standalone `logistic_regression` baseline classifier in `ml_engine` with safe joblib loading and attribution support.
- Windows and Linux collector installation scripts (`collector/installers/install_windows.ps1`, `uninstall_windows.ps1`, `install_linux.sh`).
- `pyproject.toml` (Ruff configuration), `DEVELOPMENT_STATUS.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, and `.github/ISSUE_TEMPLATE/` forms.
- Security audit (`security.yml`), tagged release (`release.yml`), guarded deployment (`deploy.yml`), and Windows collector CI job (`windows-collector-ci` in `ci.yml`).

## [0.4.0] — 2026-12-10
### Added
- Phase 4 interactive 20-node Three.js + GSAP 3D & 2D Live Intelligence Pipeline (`/ws/pipeline/`, `/api/v1/pipeline/events/`, `/api/v1/pipeline/export/`), Packet Inspector, and Historical Replay.
- Dedicated visualizations for 9-stage Preprocessing + Record Trace (`/dashboard/data/<pk>/v/<v>/trace/`), Confusion Matrix heatmaps, SHAP feature attribution charts, conceptual 3D LSTM Autoencoder stage + reconstruction sequence charts, AI Agent tool-call hub, and Action lifecycle steppers.
- Full dashboard integration replacing remaining placeholders (`system-health`, `reports`, `logs`, `decision-engine`, `performance`, `recommendations`, `actions`).
- Locked 3-fixture golden pipeline suite (`tests/fixtures/golden_readings.json`, `tests/test_golden_pipeline.py`), real model bundle release/rollback tests (`tests/test_model_bundle_release.py`), `requirements-lock.txt`, `scripts/staging_smoke_check.py`, and GitHub Actions (`ci.yml`, `model-release.yml`).

## [0.3.0] — Phase 3
### Added
- ML & DL background training pipelines (`xgboost`, `random_forest`, `threshold`, `lstm`), leakage-free chronological session splits, TreeSHAP explanations, signed artifact registry, adaptive 8-state decision engine, single LangGraph Agent with 18 allowlisted tools, and owner-approved corrective actions with recovery verification.

## [0.2.0] — Phase 2
### Added
- Standalone cross-platform `collector` package, device enrollment credentials with rotation/revocation, live WebSocket telemetry, collection sessions, versioned datasets, and causal preprocessing/feature engineering.

## [0.1.0] — Phase 1
### Added
- Public website, custom user authentication, local-only demo accounts, role-scoped Admin/User dashboards, profile management, notifications, and audit logging.
