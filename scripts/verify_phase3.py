"""Train and exercise Phase 3 with real measurements in an isolated test database."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from threading import Event, Thread
from time import monotonic, perf_counter, sleep
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def warm_workload(stop):
    block = b"FailureLens workload check" * 160
    while not stop.is_set():
        end = monotonic() + .025
        while monotonic() < end:
            hashlib.sha256(block).digest()
        stop.wait(.1)


def run(reuse=None):
    base = (ROOT / ".local-qa").resolve()
    workspace = (base / (reuse or f"phase3-{uuid4().hex[:10]}")).resolve()
    if workspace.parent != base or not workspace.name.startswith("phase3-"):
        raise ValueError("Choose a Phase 3 QA workspace under .local-qa.")
    if reuse and not (workspace / "qa.sqlite3").is_file():
        raise ValueError("The selected QA workspace has no database.")
    workspace.mkdir(parents=True, exist_ok=bool(reuse))
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings",
        FAILURELENS_SQLITE_PATH=str(workspace / "qa.sqlite3"),
        APP_ENV="local",
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        FAILURELENS_AI_PROVIDER="ollama", FAILURELENS_AI_URL="http://127.0.0.1:1", FAILURELENS_AI_MODEL="qa-unavailable",
    )
    import django
    django.setup()
    import pandas as pd

    from django.core.management import call_command
    from django.utils import timezone

    from accounts.models import User
    from actions.models import ActionProposal
    from actions.services import decide_action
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

    call_command("migrate", verbosity=0, interactive=False)
    if reuse:
        user = User.objects.get(username="phase3_qa")
        device = user.devices.get()
    else:
        user = User.objects.create_user("phase3_qa", "phase3-qa@example.test", "Local-Predictor-QA-932")
        device = DeviceRegistration(owner=user, label="Windows Phase 3 hardware QA", interval_seconds=2)
    nonce = issue(device)
    device.save()
    secret = secret_for(device.pk, nonce)
    sampler = Sampler()
    # Prime counters, vendor diagnostics and optional native libraries outside the study sessions.
    sampler.sample(wait_for_sensors=True)
    rows = []
    try:
        for session in range(0 if reuse else 3):
            for workload in ("idle", "bounded_compute"):
                stop = Event()
                thread = Thread(target=warm_workload, args=(stop,), daemon=True) if workload != "idle" else None
                if thread:
                    thread.start()
                try:
                    next_sample = monotonic()
                    for _ in range(14):
                        sleep(max(0, next_sample - monotonic()))
                        observed = timezone.now()
                        raw = sampler.sample()
                        rows.append({
                            "session_id": f"separate-run-{session + 1}", "device_id": str(device.pk),
                            "observed_at": observed.isoformat(), "workload_class": workload, "normal_review": "reviewed_normal",
                            "cpu_pct": raw["cpu_pct"], "ram_pct": raw["ram_pct"],
                        })
                        next_sample += 1
                finally:
                    if thread:
                        stop.set()
                        thread.join(timeout=2)
            print(f"Recorded independent observed session {session + 1} of 3.", flush=True)
        frame = pd.DataFrame(rows)
        shared = config_for({
            "metrics": ["cpu_pct", "ram_pct"], "cadence_seconds": 1, "gap_seconds": 2, "window": 3,
            "positive": "bounded_compute", "horizon_seconds": 0, "verified": True, "trees": 30, "epochs": 4,
        })
        if reuse:
            dataset = Dataset.objects.get(owner=user, name="Observed Phase 3 QA workloads")
            context_version = dataset.versions.get(label_column="workload_class")
            normal_version = dataset.versions.get(label_column="normal_review")
        else:
            dataset = Dataset.objects.create(owner=user, scope="personal", device=device, name="Observed Phase 3 QA workloads")
            context_version = store_version(None, dataset, frame, label="workload_class",
                                            provenance={"notes": "Measured CPU and RAM during isolated idle and low-duty-cycle computation on this device."})
            normal_version = store_version(None, dataset, frame, label="normal_review",
                                           provenance={"notes": "Both test workloads were normal operation. No failure labels were assigned."})
        jobs = [
            enqueue(user, context_version, algorithm=algorithm, task="normal_workload",
                    config=shared | {"label": "workload_class"})
            for algorithm in ("xgboost", "random_forest", "threshold")
        ]
        # Process three per-user queue entries before enqueueing the LSTM.
        for _ in jobs:
            deadline = monotonic() + 25
            while not train_one():
                if monotonic() >= deadline:
                    raise RuntimeError("Host resource limits paused the training worker.")
                sleep(2)
        jobs.append(enqueue(user, normal_version, algorithm="lstm", task="normal_anomaly",
                            config=shared | {"label": "normal_review", "positive": "reviewed_normal"}))
        deadline = monotonic() + 25
        while not train_one():
            if monotonic() >= deadline:
                raise RuntimeError("Host resource limits paused the LSTM worker.")
            sleep(2)
        for job in jobs:
            job.refresh_from_db()
            assert job.state == "completed", f"{job.algorithm}: {job.error}"
        ml, dl = jobs[0].model_version, jobs[-1].model_version
        for layer, model in (("ml", ml), ("dl", dl)):
            approve(user, model)
            model.refresh_from_db()
            deploy(user, device, layer, model)
        from monitoring.services import ingest
        stream = uuid4()
        samples = []
        for sequence in range(1, 5):
            observed = timezone.now()
            readings = sampler.sample()
            selected = {name: readings[name] for name in ("cpu_pct", "ram_pct", "ram_available_bytes", "ram_total_bytes", "swap_used_bytes")}
            samples.append({
                "schema_version": 1, "stream_id": stream, "sequence": sequence, "observed_at": observed,
                "metrics": selected, "available": sorted(selected), "units": {name: UNITS[name] for name in selected},
            })
            sleep(1)
        ingest(device.pk, secret, samples, uuid4(), perf_counter())
        assert evaluate_one()
        prediction = Prediction.objects.filter(device=device).first()
        assert prediction.ml_status == "Computed", prediction.ml_status
        assert prediction.dl_status == "Computed", prediction.dl_status
        AgentPreferences.objects.update_or_create(user=user, defaults={"enabled": True, "provider_summary": True})
        incident = Incident.objects.create(device=device, prediction=prediction, condition=f"Manual QA memory evidence review {uuid4().hex[:8]}", severity="Observe")
        investigation = Investigation.objects.create(incident=incident)
        for _ in range(12):
            if not investigate_one():
                break
            investigation.refresh_from_db()
            if investigation.status not in {"queued", "running"}:
                break
        assert investigation.status == "completed", investigation.report
        assert investigation.report["provider"] == "Provider unavailable", investigation.report["provider"]
        assert investigation.report["activities"], "The investigation must gather actual evidence."
        action = ActionProposal.objects.get(investigation=investigation)
        decide_action(user, action.pk, True)
        action.refresh_from_db()
        assert action.status == "executed"
        print(json.dumps({
            "source_rows": context_version.record_count, "held_out_sessions": ml.evaluation["independent_sessions"]["test"],
            "trained": [job.algorithm for job in jobs], "classifier_test": ml.evaluation["test"],
            "classifier_latency": ml.evaluation["latency"], "normal_autoencoder_test": dl.evaluation["test"],
            "live_classifier": prediction.ml_status, "live_autoencoder": prediction.dl_status,
            "tree_shap": bool(prediction.attribution), "agent_tools": len(investigation.report["activities"]),
            "agent_provider": investigation.report["provider"], "approved_action": action.get_kind_display(),
            "isolated_workspace": str(workspace.relative_to(ROOT)),
        }, indent=2), flush=True)
    finally:
        sampler.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse", help="Use previously observed sessions from the named local QA workspace.")
    args = parser.parse_args()
    run(args.reuse)
