# FailureLens AI — Development Status

Tracks completed phases, verified tests, architectural decisions, and known limitations.

## Phase Completion Summary

| Phase | Scope | Status | Verification |
| --- | --- | --- | --- |
| **Phase 1** | Public website, custom user auth, local demo accounts, Admin & User dashboards, profile/notifications/audit | **Complete** | `accounts.tests`, `core.tests`, `dashboard.tests`, Playwright E2E |
| **Phase 2** | Standalone collector, enrollment tokens, WebSocket live telemetry, capture sessions, dataset versioning, causal preprocessing | **Complete** | `monitoring.tests`, `datasets.tests`, `preprocessing.tests`, `scripts.verify_phase2` |
| **Phase 3** | XGBoost (TreeSHAP), Random Forest, Logistic Regression, Threshold baseline, PyTorch LSTM Autoencoder, adaptive decision engine, single LangGraph Agent (18 tools), controlled action approvals & recovery checks | **Complete** | `ml_engine.tests`, `decision_engine.tests`, `actions.tests`, `scripts.verify_phase3`, `tests.test_model_bundle_release` |
| **Phase 4** | Interactive 20-node Three.js + GSAP 3D & 2D Live Pipeline, `/ws/pipeline/`, packet inspector, historical replay, preprocessing record tracer, SHAP/LSTM/Agent/Action visualizations, CI/CD & golden 3-fixture gate | **Complete** | `visualization.tests`, `tests.test_golden_pipeline`, `scripts.verify_phase4`, `scripts.staging_smoke_check`, Playwright 3D/2D E2E |

## Architectural Decisions

1. **Modular root-level Django apps**: Apps (`accounts`, `actions`, `ai_agent`, `audit`, `core`, `dashboard`, `datasets`, `decision_engine`, `devices`, `dl_engine`, `incidents`, `ml_engine`, `monitoring`, `notifications`, `preprocessing`, `visualization`) remain at repository root to preserve clean imports and existing migrations.
2. **Event-driven visualization**: Every live 3D/2D pipeline transition and packet is driven strictly by committed `PipelineEvent` and `AuditLog` database rows — no simulated loading sequences.
3. **Strict missing-sensor policy**: Hardware sensors unavailable on a host (e.g., `cpu_temp_c` or Windows PDH swap counters) remain omitted (`Unavailable` in UI, `fl_missing_<metric>` in preprocessing) and are never coerced to `0`.
4. **Two-tier CI**: PR checks validate the locked 3-fixture golden pipeline (`normal_reading`, `high_load_reading`, `missing_temperature`) and full Django/frontend build; `model-release.yml` trains, validates, loads, upgrades, and rolls back real ML/DL bundles.

## Known Hardware & Environment Limitations

- GPU/VRAM/temperature metrics and Windows Event Log counts depend on host hardware drivers and collector opt-in flags (`--processes`, `--event-counts`). Missing sensors explicitly report `Unavailable`.
- Windows environments with disabled PDH performance counters cannot read `psutil.swap_memory()`; `collector/sampler.py` treats swap metrics as omitted/unavailable in that state.
- Local Ollama summaries automatically defer if host available RAM drops below `768 MiB` or utilization reaches `94%`, leaving deterministic evidence reports intact.
- `deployment/` Docker/PostgreSQL/Nginx files and `.github/workflows/deploy.yml` are optional and disabled by default until a target host and `DEPLOY_ENABLED=true` are configured.
