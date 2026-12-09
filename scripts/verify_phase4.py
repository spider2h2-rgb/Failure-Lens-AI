"""Isolated Phase 4 end-to-end verification using real hardware telemetry and pipeline events."""

import json
import os
from pathlib import Path
from time import perf_counter, sleep
from uuid import uuid4

import psutil

ROOT = Path(__file__).resolve().parents[1]


def run():
    base = (ROOT / ".local-qa").resolve()
    workspace = (base / f"phase4-{uuid4().hex[:10]}").resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings",
        FAILURELENS_SQLITE_PATH=str(workspace / "qa.sqlite3"),
        APP_ENV="local",
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        FAILURELENS_AI_PROVIDER="ollama",
        FAILURELENS_AI_URL="http://127.0.0.1:1",
        FAILURELENS_AI_MODEL="qa-unavailable",
    )
    import django
    django.setup()
    import pandas as pd
    from django.core.management import call_command
    from django.test import Client
    from django.utils import timezone

    from accounts.models import User
    from actions.models import ActionProposal
    from actions.services import decide_action, propose
    from ai_agent.models import AgentPreferences, Investigation
    from ai_agent.worker import investigate_one
    from collector.sampler import Sampler
    from collector.schema import UNITS
    from datasets.models import Dataset
    from datasets.services import store_version
    from decision_engine.deployment import approve, deploy
    from decision_engine.inference import evaluate_one
    from decision_engine.models import Prediction
    from devices.credentials import issue, secret_for
    from devices.models import DeviceRegistration
    from incidents.models import Incident
    from ml_engine.specs import config_for
    from ml_engine.training import enqueue, train_one
    from monitoring.models import PipelineEvent
    from monitoring.services import ingest
    from preprocessing.services import enqueue as enqueue_prep, run_one as run_prep

    call_command("migrate", verbosity=0, interactive=False)
    owner = User.objects.create_user("phase4_qa", "phase4-qa@example.test", "Phase4-Verify-981")
    device = DeviceRegistration(owner=owner, label="Phase 4 QA Laptop", interval_seconds=2)
    nonce = issue(device)
    device.save()
    secret = secret_for(device.pk, nonce)

    sampler = Sampler()
    sampler.sample(wait_for_sensors=True)
    rows = []
    try:
        for session in range(3):
            for idx in range(16):
                raw = sampler.sample()
                rows.append({
                    "session_id": f"p4-s-{session}",
                    "device_id": str(device.pk),
                    "observed_at": timezone.now().isoformat(),
                    "workload": "active" if idx >= 8 else "idle",
                    "normal_flag": "normal",
                    "cpu_pct": raw["cpu_pct"],
                    "ram_pct": raw["ram_pct"],
                })
                sleep(0.35)
        frame = pd.DataFrame(rows)
        ds = Dataset.objects.create(owner=owner, scope="personal", device=device, name="Phase 4 QA Hardware")
        v_ctx = store_version(None, ds, frame, label="workload")
        v_norm = store_version(None, ds, frame, label="normal_flag")

        # Run preprocessing job to verify record trace
        class FakeRequest:
            user = owner
            request_id = uuid4()
            started_at = perf_counter()

        prep_job = enqueue_prep(FakeRequest(), v_ctx, {
            "timestamp": "observed_at", "timestamp_unit": "iso", "entity": "session_id",
            "label": "workload", "numeric": ["cpu_pct", "ram_pct"], "align_seconds": 0,
            "gap_seconds": 5, "missing": "none", "scale": True, "window": 3, "train_fraction": 0.7,
        })
        assert run_prep()
        prep_job.refresh_from_db()
        assert prep_job.status == "succeeded", prep_job.error

        cfg = config_for({
            "metrics": ["cpu_pct", "ram_pct"], "cadence_seconds": 1, "gap_seconds": 5, "window": 3,
            "positive": "active", "horizon_seconds": 0, "verified": True, "trees": 15, "epochs": 2,
        })
        ml_job = enqueue(owner, v_ctx, algorithm="xgboost", task="normal_workload", config=cfg | {"label": "workload"})
        assert train_one(resource_check=False)
        ml_job.refresh_from_db()
        assert ml_job.state == "completed", ml_job.error

        dl_job = enqueue(owner, v_norm, algorithm="lstm", task="normal_anomaly",
                         config=cfg | {"label": "normal_flag", "positive": "normal"})
        assert train_one(resource_check=False)
        dl_job.refresh_from_db()
        assert dl_job.state == "completed", dl_job.error

        ml_model = ml_job.model_version
        dl_model = dl_job.model_version
        approve(owner, ml_model)
        approve(owner, dl_model)
        ml_model.refresh_from_db()
        dl_model.refresh_from_db()
        deploy(owner, device, "ml", ml_model)
        deploy(owner, device, "dl", dl_model)

        stream = uuid4()
        samples = []
        for seq in range(1, 5):
            raw = sampler.sample()
            sel = {k: raw[k] for k in ("cpu_pct", "ram_pct", "ram_available_bytes", "ram_total_bytes", "swap_used_bytes") if k in raw}
            samples.append({
                "schema_version": 1, "stream_id": stream, "sequence": seq, "observed_at": timezone.now(),
                "metrics": sel, "available": sorted(sel), "units": {k: UNITS[k] for k in sel},
            })
            sleep(0.35)
        ingest(device.pk, secret, samples, uuid4(), perf_counter())
        assert evaluate_one()
        pred = Prediction.objects.filter(device=device).first()
        assert pred is not None

        AgentPreferences.objects.update_or_create(user=owner, defaults={"enabled": True, "provider_summary": True})
        incident = Incident.objects.create(device=device, prediction=pred, condition="Phase 4 QA Check", severity="Observe")
        inv = Investigation.objects.create(incident=incident)
        assert investigate_one()
        inv.refresh_from_db()
        assert inv.status == "completed"

        p_rej = propose(device, "notice", {}, investigation=inv)
        decide_action(owner, p_rej.pk, False)
        p_rej.refresh_from_db()
        assert p_rej.status == "rejected"

        client = Client()
        client.force_login(owner)
        events_resp = client.get(f"/api/v1/pipeline/events/?device={device.pk}")
        assert events_resp.status_code == 200
        events_data = events_resp.json()
        assert events_data["events"]
        export_resp = client.get(f"/api/v1/pipeline/export/?device={device.pk}")
        assert export_resp.status_code == 200
        trace_resp = client.get(f"/dashboard/data/{ds.pk}/v/{v_ctx.version}/trace/?job={prep_job.pk}&row=0")
        assert trace_resp.status_code == 200
        assert "raw" in trace_resp.json() and "generated_features" in trace_resp.json()

        proc = psutil.Process()
        print(json.dumps({
            "pipeline_events": PipelineEvent.objects.filter(owner=owner).count(),
            "api_events_returned": len(events_data["events"]),
            "correlations": len(events_data["correlations"]),
            "prediction_state": pred.state,
            "ml_status": pred.ml_status,
            "dl_status": pred.dl_status,
            "dl_sequence_len": len(pred.anomaly.get("original_sequence", [])),
            "agent_tools": len(inv.report.get("activities", [])),
            "rejected_action_status": p_rej.status,
            "rss_mib": round(proc.memory_info().rss / 1048576, 2),
            "workspace": str(workspace.relative_to(ROOT)),
        }, indent=2))
    finally:
        sampler.close()


if __name__ == "__main__":
    run()
