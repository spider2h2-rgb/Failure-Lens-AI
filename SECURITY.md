# Security Policy

## Supported Security Controls

FailureLens AI enforces defense-in-depth across web, WebSocket, collector, AI, and action layers:

- **Authentication & Sessions**: Django password hashing, CSRF protection, `HttpOnly` / `SameSite=Lax` cookies, active session tracking (`ActiveSession`), login rate limiting, and `ENABLE_DEMO_ACCOUNTS` strictly gated to `APP_ENV=local` and `DEBUG=true`.
- **Role & Ownership Isolation**: Separate `Admin` and `User` dashboards. Administrators manage platform-wide accounts, public datasets, and aggregate statistics without unrestricted access to private user device telemetry or device-changing actions. WebSocket consumers (`/ws/activity/`, `/ws/pipeline/`, `/ws/monitoring/<pk>/`) validate origin, session, and object ownership.
- **Collector Authentication**: Enrollment tokens are hashed and verified per device UUID with rotation and revocation support.
- **Model Artifact Integrity**: `ModelVersion` metadata is cryptographically signed and payloads are SHA-256 verified before deserialization; PyTorch weights load with `weights_only=True`.
- **AI Agent & Action Guardrails**: Single bounded LangGraph workflow using 18 allowlisted read-only tools; logs and tool outputs are sanitized printable data (never instructions). Device-changing actions require explicit owner approval and collector-side manifest/target identity revalidation.
- **Secret Redaction**: `PipelineEvent` previews filter strictly through `SAFE_FIELDS` and never record passwords, tokens, API keys, or session cookies.

## Reporting a Vulnerability

Do **not** open a public GitHub issue for security vulnerabilities.
Email **contact@failurelens.ai** (or use a private repository security advisory) with:
- Affected component/route
- Reproduction steps or proof of concept
- Expected vs. actual authorization/security behavior
