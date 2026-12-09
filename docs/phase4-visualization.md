# Phase 4 — Live 3D Data Flow, Complete Integration & Verification

Phase 4 connects the genuine backend `PipelineEvent` stream and `AuditLog` entries from Phases 1–3 to an interactive Three.js + GSAP 3D and 2D pipeline explorer, dedicated ML/DL/Preprocessing/Agent/Action visualizations, complete Admin and User dashboard integration, and end-to-end tests.

## Live Intelligence Pipeline (`/dashboard/user/pipeline/`, `/dashboard/admin/pipeline/`)

- **20 interactive nodes**: `user`, `browser`, `laptop`, `remote_server`, `collector`, `network`, `django`, `auth`, `database`, `preprocessing`, `features`, `ml_engine`, `confidence`, `dl_network`, `decision_engine`, `ai_agent`, `tools`, `approval_center`, `action_executor`, `dashboard`.
- **Event-driven activation only**: Nodes and moving 3D data packets activate strictly when real `PipelineEvent` records are emitted by Django ingestion, preprocessing, training, adaptive inference (`ml.predicted`, `confidence.evaluated`, `dl.activated`, `dl.skipped`, `dl.inferred`, `temporal.anomaly`, `adaptive.decided`), LangGraph agent tool calls, or owner-approved action execution.
- **2D / 3D modes & controls**: Starts in lightweight 2D mode; switching to 3D lazy-loads `static/bundles/pipeline_3d.js` (Three.js + GSAP + OrbitControls with rotate, zoom, pan, reset camera, graphics quality Low/Balanced/High, speed 0.5x/1x/2x, pause/resume, fullscreen, and Disable Animations).
- **Live vs Historical Replay**: Live mode streams new events via `/ws/pipeline/` with exponential backoff reconnection and REST fallback (`/api/v1/pipeline/events/`). Replay mode lets users select any `correlation_id` trace and step or play chronologically through recorded timestamps and durations.
- **Packet & Component Inspector**: Clicking any node, active 3D packet, or timeline row displays `id`, `correlation_id`, `parent_event_id`, `device_id`, `source -> destination`, `stage`, `timestamp`, `status`, `duration_ms`, `model_version`, `error`, and allowlisted redacted `preview`.
- **Sanitized Export**: `GET /api/v1/pipeline/export/` downloads a scoped JSON report with secrets, credentials, and raw logs excluded.

## WebSocket & API Contracts

| Endpoint | Auth & Scope | Purpose |
| --- | --- | --- |
| `GET /api/v1/activity/` | Session-authenticated actor | Returns up to 20 account `AuditLog` entries (`authentication.succeeded`, `dashboard.opened`). |
| `/ws/activity/` | Origin + session validated | Sends `activity.snapshot` and handles `activity.refresh`. |
| `GET /api/v1/pipeline/events/` | Origin/session; User scoped to owned devices, Admin restricted from private device telemetry | Returns chronological `PipelineEvent` records (`device`, `correlation_id`, `after`, `limit`). |
| `GET /api/v1/pipeline/export/` | Same ownership scope | Downloads sanitized JSON trace report (`Cache-Control: private, no-store`). |
| `/ws/pipeline/` | Origin + session + device ownership validated | Sends `pipeline.snapshot`, pushes `pipeline.batch` every 2s when new events exist, handles `pipeline.refresh` and `pipeline.filter`. |

## Dedicated Intelligence Visualizations

- **Data Engineering (`templates/datasets/detail.html`)**: 9-stage preprocessing tracker with real missing/duplicate/outlier/feature counts plus `/dashboard/data/<pk>/v/<version>/trace/` before-and-after raw vs processed record inspection.
- **ML Evaluation & Confusion Matrix (`templates/intelligence/model.html`)**: ECharts held-out confusion matrix heatmap, latency percentiles, and conceptual 3D LSTM Autoencoder stage (`frontend/neural_3d.js`) parameterized by real model window, feature count, hidden units, and validation threshold.
- **Predictions & Explanations (`templates/intelligence/predictions.html`)**: 3-level adaptive decision strip (showing `Skipped` when LSTM/Agent was not needed), ECharts SHAP / replacement feature attribution bar chart, and ECharts normalized Original vs Reconstructed sequence overlay when LSTM ran.
- **AI Agent Tool Hub (`templates/intelligence/incident.html`)**: Clickable tool-call graph displaying each allowlisted tool's execution status and duration alongside its sanitized evidence payload.
- **Action Approval Lifecycle (`templates/intelligence/actions.html`)**: Lifecycle stepper that stops at `Awaiting User Approval` until authorized and renders `Rejected`, `Failed`, or `Expired` distinctly from `Executed` / `Observed`.

## Security & Performance Validation

- **Device Isolation**: Platform administrators cannot query `/api/v1/pipeline/events/?device=...` or `/ws/pipeline/?device=...` for private user devices (`403` / `4403`).
- **Redaction & Untrusted Data**: `monitoring/events.py` enforces an explicit `SAFE_FIELDS` allowlist and scalar sanitization; agent logs and tool outputs are truncated printable data and never treated as instructions.
- **Resource Protection**: `ai_agent/providers.py` defers local Ollama summary calls if host available RAM is below 768 MiB or utilization reaches 94%. Three.js scenes pause automatically when hidden or when animations are disabled.

## Hardware Limitations & Notes

- GPU, VRAM, temperature, and Windows Event Log counts depend on local hardware sensors and collector flags (`--include-processes`, vendor drivers). Missing sensors explicitly report `Unavailable`.
- Docker/PostgreSQL/Nginx files under `deployment/` are optional for non-local deployments; local verification uses SQLite and Daphne ASGI.
