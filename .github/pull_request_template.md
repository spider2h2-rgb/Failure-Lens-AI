## Change Summary
- **Single focused change type** (check one):
  - [ ] Dashboard / UI
  - [ ] Collector / Telemetry
  - [ ] Model / Preprocessing / Decision Engine
  - [ ] Dependency / CI / Docs

## Mandatory Engineering Checklist
- [ ] **Small branch, one change**: Dashboard edits, dependency updates, and model retraining are NOT mixed in this PR.
- [ ] **Data format & missing sensors**: Canonical field names/units in `collector/schema.py` and [docs/TELEMETRY_CONTRACT.md](docs/TELEMETRY_CONTRACT.md) are preserved; missing temperature (`cpu_temp_c` / `gpu_temp_c`) is never coerced to `0`.
- [ ] **Tier 1 PR Golden Pipeline**: `python manage.py test tests.test_golden_pipeline` passed locally (`normal_reading`, `high_load_reading`, `missing_temperature`).
- [ ] **Tier 2 Real Model Release** *(if AI/model/preprocessing touched)*: `python manage.py test tests.test_model_bundle_release` passed locally with real artifact load & rollback.
- [ ] **Versioned dependencies & bundles**: `requirements-lock.txt` updated if dependencies changed; model/preprocessing/feature schema rollback verified.
- [ ] **Staging & Migration safety**: `python -m scripts.staging_smoke_check --local` passed. If migrations are included, DB backup & rollback command is noted below:
  - Migration backup / rollback note: `N/A (no schema changes)` or `<paste rollback command>`
