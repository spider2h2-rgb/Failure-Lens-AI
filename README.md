# FailureLens AI

FailureLens AI is an adaptive predictive system intelligence and agentic investigation platform. The workspace includes role-based accounts, live device monitoring, genuine collection sessions, versioned datasets and preprocessing. See [Architecture and data contracts](docs/architecture.md) for the integration boundaries.

## Phase 2 monitoring and data

Run migrations after updating the dependencies. Start Django and run the optional background worker in a second terminal:

```powershell
.\.venv\Scripts\python.exe manage.py monitoring_worker
```

**Connect Device** provides an enrollment credential and downloadable collector. **Real-Time Monitoring** displays measurements with an owner-scoped WebSocket. **Data Collection** saves labeled recording intervals. Administrators manage attributed public datasets from **Dataset Management**. Users manage personal versions in **Personal Dataset**. The worker processes queued preprocessing jobs and maintains retention.

See the [collector setup and Ollama recording guide](docs/collector.md) and [dataset provenance, preprocessing and events](docs/phase2-data.md). The Google Borg 2011 machine-events source and its processed version are available in **Admin Dashboard → Dataset Management** in this workspace.

Run `.\.venv\Scripts\python.exe -m scripts.verify_phase2` for a real hardware smoke test using a separate SQLite database, local server and collector state under `.local-qa/`.

## Phase 3 model training and investigation

Install `requirements-ai.txt` and apply the database migrations. The [Phase 3 guide](docs/phase3-intelligence.md) covers separate worker lanes, genuine recording cohorts, training, model approval, device deployment, investigations, action review and measured QA results.

## Phase 4 live 3D pipeline and full integration

Rebuild bundled browser assets with `npm.cmd run build` if modifying `frontend/`, or use the prebuilt files in `static/bundles/`. See [Phase 4 visualization and testing](docs/phase4-visualization.md) for the 20-node Three.js/GSAP live pipeline, `/ws/pipeline/` WebSocket, packet inspector, historical replay, SHAP and LSTM reconstruction charts, preprocessing record tracer, and optional `deployment/` configs.

Run `.\.venv\Scripts\python.exe -m scripts.verify_phase4` for an isolated end-to-end Phase 3 + Phase 4 verification run under `.local-qa/`.

## CI/CD, Golden Pipeline Tests & Maintenance

FailureLens AI enforces a two-tier CI/CD gate (`.github/workflows/ci.yml` and `.github/workflows/model-release.yml`) anchored by three locked telemetry fixtures (`normal_reading`, `high_load_reading`, and `missing_temperature`) in `tests/fixtures/golden_readings.json`.

- **Telemetry data contract**: [docs/TELEMETRY_CONTRACT.md](docs/TELEMETRY_CONTRACT.md) — canonical field names, units, and strict no-zero-coercion rule for missing temperature/hardware sensors.
- **Maintenance & rollback runbook**: [docs/MAINTENANCE_AND_CICD.md](docs/MAINTENANCE_AND_CICD.md) — small-PR rules, locked dependencies (`requirements-lock.txt`), versioned bundle rollback, and DB migration backup/rollback steps.
- **Governance & status**: [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md)
- **Collector installers**: [Windows installer](collector/installers/install_windows.ps1), [Windows uninstaller](collector/installers/uninstall_windows.ps1), [Linux installer](collector/installers/install_linux.sh)
- **GitHub Actions workflows**: [ci.yml](.github/workflows/ci.yml) (Linux + Windows collector), [model-release.yml](.github/workflows/model-release.yml), [security.yml](.github/workflows/security.yml), [release.yml](.github/workflows/release.yml), [deploy.yml](.github/workflows/deploy.yml)
- **Tier 1 PR test (fixed readings → validation → prediction → dashboard)**: `.\.venv\Scripts\python.exe manage.py test tests.test_golden_pipeline --verbosity=2`
- **Tier 2 model release test (real trained bundles + SHA-256/signature + rollback)**: `.\.venv\Scripts\python.exe manage.py test tests.test_model_bundle_release --verbosity=2`
- **Staging smoke check**: `.\.venv\Scripts\python.exe -m scripts.staging_smoke_check --local`

## Run locally on Windows

Open PowerShell in this directory. Python 3.12 or newer is required. The bundled browser assets work without Node.js at runtime.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). The development server uses Daphne for HTTP and WebSockets. SQLite is the default database.

### Local demo accounts

Set `APP_ENV=local`, `DJANGO_DEBUG=true` and `ENABLE_DEMO_ACCOUNTS=true` in your local `.env`. Run the following command and restart the server if it was already open.

```powershell
.\.venv\Scripts\python.exe manage.py seed_demo_accounts
```

The sign-in page exposes both roles, clipboard buttons and shortcuts that perform normal authentication. Seeding is safe to repeat. For a regular administrator, use `manage.py createsuperuser`. Public registration always creates a User account. Demo identities can authenticate only while the explicit local configuration is active. Normal local password reset messages print in the server terminal.

### Verify the project

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py migrate --check
.\.venv\Scripts\python.exe manage.py test
```

Tests cover public routes, contact validation, sign-in, demo gating, password reset, permissions, session persistence, profile uploads, notifications and WebSockets. SQLite is migrated from scratch during the test run.

For the optional browser smoke test, start the seeded local server and run `npm.cmd ci` followed by `npm.cmd run test:browser`. The script uses installed Chrome. Set `FAILURELENS_BROWSER=msedge` in your shell to use Edge or `FAILURELENS_URL` to use another local port. It saves local screenshots under `.local-qa/`.

### Change frontend assets

Use Node.js 20 or newer if editing the Tailwind or JavaScript sources.

```powershell
npm.cmd ci
npm.cmd run build
```

Tailwind compiles templates into local CSS. esbuild generates browser modules in `static/bundles/`. Three.js and ECharts load when their respective views need them. The architecture explorer starts in 2D and offers an optional 3D view. All browser assets are served locally. Bundled dependency licenses are in [Third-party notices](static/bundles/THIRD_PARTY_NOTICES.txt).

## Routes

| Route | Access and purpose |
| --- | --- |
| `/`, `/about/`, `/features/`, `/how-it-works/` | Public website |
| `/architecture/`, `/documentation/`, `/contact/` | Explorer, documentation and validated contact form |
| `/privacy/`, `/terms/` | Privacy policy and terms |
| `/accounts/login/`, `/accounts/register/`, `/accounts/password/reset/` | Sign-in, registration and password recovery |
| `/accounts/profile/`, `/accounts/settings/`, `/accounts/password/change/` | Authenticated account management |
| `POST /accounts/logout/` | End the current browser session |
| `/dashboard/` | Redirects to the authenticated account's role |
| `/dashboard/admin/` | Admin overview and aggregate statistics |
| `/dashboard/admin/users/`, `/dashboard/admin/contact-messages/`, `/dashboard/admin/audit/` | Admin management |
| `/dashboard/user/`, `/dashboard/user/devices/`, `/dashboard/user/connect-device/` | User overview and owned registrations |
| `/notifications/` | Read and manage your own notifications |
| `/dashboard/activity/`, `GET /api/v1/activity/`, `/ws/activity/` | Authorized request activity |

The [architecture document](docs/architecture.md) lists future module responsibilities. Their role-specific links are visible inside each workspace.

## Configuration for non-local environments

Set `APP_ENV=production`, a strong `DJANGO_SECRET_KEY` and the comma-separated `DJANGO_ALLOWED_HOSTS`. Supply SMTP credentials and trusted origins as required. Production settings force HTTPS and secure cookies. Set `DJANGO_TRUST_PROXY_HTTPS=true` only when a trusted proxy overwrites the forwarded HTTPS header. Serve collected static files from your web server and keep `private_uploads/` outside public static directories.

For PostgreSQL, set the `POSTGRES_*` variables documented in `.env.example`, then run migrations on that database. The workspace uses Django's database-backed sessions and audit feed. WebSocket refreshes read committed database rows directly. Local QA uses SQLite, local email or the in-memory email test backend, and a development server.
