# Architecture and current integration points

The browser loads Django templates and same-origin static assets. Django routes public and account requests, authenticates against the custom user table and enforces role and object ownership. Session-authenticated DRF and Channels endpoints expose recent request activity from the database. The installed collector sends authenticated readings. Phase 3 performs approved-model inference and bounded investigations. Corrective actions use explicit owner approval.

| Module | Responsibilities |
| --- | --- |
| `config` | Environment, URL routing, WSGI and ASGI, database and mailer configuration |
| `core` | Public pages, contact messages, site context, error views and request IDs |
| `accounts` | Custom users, profile images, preferences, password workflows, role permissions, rate limits and session tracking |
| `dashboard` | Role navigation, aggregate counts, contact and user management |
| `devices` | User-owned registrations, enrollment and collector settings |
| `notifications`, `audit` | Recipient-scoped notifications and whitelisted request audit fields |
| `visualization` | Owner-scoped activity & pipeline REST feeds (`/api/v1/activity/`, `/api/v1/pipeline/events/`, `/api/v1/pipeline/export/`), WebSockets (`/ws/activity/`, `/ws/pipeline/`), 20-node 3D/2D live pipeline and replay views |
| `monitoring`, `datasets`, `preprocessing` | Real telemetry, versioned datasets and causal preprocessing |
| `ml_engine`, `dl_engine`, `decision_engine` | Model training, evaluation, signed registry and adaptive decisions |
| `ai_agent`, `incidents`, `actions` | Evidence investigations, incident review and controlled actions |
| `templates`, `static`, `frontend` | Public/auth/workspace templates, bundled assets and browser source |

## Current data and access

- `User` has durable role, activation and demo flags. Email and username have case-insensitive uniqueness constraints. Public registration assigns the User role. Role edits acquire database locks around the active administrator set and the changed account.
- `UserProfile` and `UserPreferences` are one-to-one with the account. Profile photos are decoded, bounded and re-encoded as JPEG before storage. Authenticated image delivery is scoped to the current owner.
- `ActiveSession` stores an opaque tracker, browser label, sign-in time and scheduled expiry. Logout removes its tracker. Password changes and deactivation invalidate previous tracked sessions. Browser closure ends a session-cookie login at the browser. Its tracker can remain until scheduled expiry.
- `ContactMessage` stores a validated submission and timestamp. Only platform administrators can view messages. `Notification` has a recipient, content, timestamps and an owner/read-state index.
- `DeviceRegistration` owns a UUID and user relationship. The user can retrieve only their own registrations. Administrators see total registrations in aggregate. Device credential and sampling controls are scoped to the owner.
- `AuditLog` stores the actor, event name, request UUID, status, duration and timestamp. Account security events are visible to administrators. The activity API and WebSocket expose only the current user's successful sign-ins and dashboard views.

## Authentication and visualization

The browser submits credentials to Django using a CSRF-protected POST. The identifier backend selects the matching account by email or username and uses Django's password hash checks. It then signs the account into a database session and the dashboard router resolves the role. A server-generated request ID is returned in the response header. Authentication success and dashboard entry each create their own event and elapsed duration. The diagram describes the authentication path. Individual internal stages are represented by the route graphic and share the measured request envelope.

`GET /api/v1/activity/` returns up to 20 records with `request_id`, `event`, `status`, `created_at`, `duration_ms` and `target` role. `/ws/activity/` validates origin and session before returning an `activity.snapshot`. Send `{"event":"activity.refresh"}` for a fresh snapshot. The server resolves ownership from the session and checks that it is current on each refresh. This request flow is separate from the public educational architecture model, whose packets illustrate proposed telemetry movement.

## Phase 3 and later database contracts

These names describe integration boundaries for later phases. New owners, dependencies and append-only records should be validated in the service layer and enforced with foreign keys where possible. Use UTC timestamps and scoped queries. Define retention for high-volume event tables before ingestion.

| Contract | Ownership and key fields | Integrity and lookup |
| --- | --- | --- |
| Telemetry sample | Device registration, source, sample ID, observed time, schema version, metric values and units | Unique device/source/sample ID. Index device and observed time. Resolve owner through device. |
| Dataset | Owner, purpose, source references, date range, schema version, immutable revision | Index owner and updated time. Maintain explicit lineage and access controls. |
| Processed data | Dataset revision, transformation version, source window, feature schema, artifact reference | Uniquely identify input revision plus transform and window. Keep raw and derived lineage. |
| Training job | Dataset revision, initiator, engine, parameters, state, queued/started/completed timestamps | Index owner and state. Make idempotency and status transitions explicit. |
| Model version | Job, task, metric summary, model artifact, feature schema, validation split, rollout state | Immutable artifact identity and version. Store access scope and evaluation provenance. |
| Prediction | Owner, device, approved model version, observation window, classification, confidence and creation time | Validate confidence range and scope every related object to the same owner or shared model grant. |
| Anomaly | Device, detector version, sample or window, severity and open/resolved times | Index device and observed time. Deduplicate detector decisions for the same window. |
| Incident | Owner, device, related predictions/anomalies, severity, status and timestamps | Index owner/status. Store immutable state transition events with actor references. |
| Agent investigation | Incident, owner, initiator, workflow version, state, evidence references and timestamps | Restrict evidence lookups by owner. Redact tool inputs and outputs before durable storage. |
| Tool execution | Investigation, allowlisted tool, initiator, status, timing and redacted result reference | Use a scoped execution identity, stable idempotency key and independent audit trail. |
| Action approval | Incident, device, proposed action, requester, reviewer, decision, expiry, applied status | Require explicit authorization for the owned device and separate approval from execution. |
| Pipeline event | Owner, pipeline/job ID, event ID, event type, stage, status, timestamp and duration | Version the event schema. Index owner and time. Allow only safe metadata in visualization feeds. |

The [Phase 2 data document](phase2-data.md) describes the implemented telemetry, dataset, preprocessing and event contracts. Phase 3 can start from processed versions, their fitted configurations and independent outcome measurements.
