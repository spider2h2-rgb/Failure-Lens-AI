"""Local opt-in executor for individually approved actions."""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import psutil

from .hardware import command_output

SERVICE_NAME = re.compile(r"FailureLensTest_[A-Za-z0-9_]{1,32}")


def file_manifest(path):
    with path.open("rb") as source:
        payload = source.read(16_385)
    if len(payload) > 16_384:
        raise ValueError("Action manifest exceeds the local size limit.")
    try:
        items = json.loads(payload)["grants"]
        if not isinstance(items, list) or len(items) > 8:
            raise ValueError
        by_id = {}
        for item in items:
            identifier = str(UUID(item["id"]))
            kind = item["kind"]
            if kind == "stop_test_process" and set(item) == {"id", "kind", "pid", "created_at", "name"}:
                if (
                    type(item["pid"]) is not int or item["pid"] < 1 or type(item["created_at"]) not in (int, float)
                    or not 0 < item["created_at"] < 1e12 or not isinstance(item["name"], str)
                    or not re.fullmatch(r"[A-Za-z0-9_.-]{1,55}", item["name"])
                ):
                    raise ValueError
            elif kind == "restart_service" and set(item) == {"id", "kind", "service", "definition_sha256"}:
                if not SERVICE_NAME.fullmatch(item["service"]) or not re.fullmatch("[a-f0-9]{64}", item["definition_sha256"]):
                    raise ValueError
            else:
                raise ValueError
            if identifier in by_id:
                raise ValueError
            by_id[identifier] = item
    except (KeyError, TypeError, AttributeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid local action manifest.") from exc
    return by_id


def fingerprint(grant):
    return hashlib.sha256(json.dumps(grant, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def checked_process(grant):
    process = psutil.Process(grant["pid"])
    if (
        process.pid in {os.getpid(), os.getppid()}
        or process.name() != grant["name"] or process.username() != psutil.Process().username()
        or abs(process.create_time() - grant["created_at"]) > .01
    ):
        return None
    return process


def checked_service(grant):
    if os.name != "nt" or not SERVICE_NAME.fullmatch(grant["service"]):
        return None
    service = psutil.win_service_get(grant["service"])
    digest = hashlib.sha256(service.binpath().encode()).hexdigest()
    return service if digest == grant["definition_sha256"] else None


def _wait_service(grant, state, deadline):
    while monotonic() <= deadline:
        service = checked_service(grant)
        if service is None:
            return False
        if service.status() == state:
            return True
        sleep(.25)
    return False


def execute(grant):
    try:
        if grant["kind"] == "stop_test_process":
            process = checked_process(grant)
            if process is None:
                return "identity_changed"
            process.terminate()
            process.wait(timeout=4)
            return "executed"
        service = checked_service(grant)
        if service is None:
            return "identity_changed"
        executable = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "sc.exe")
        name = grant["service"]
        if service.status() != "running":
            return "not_allowed"
        if command_output(executable, ["stop", name], 4) is None:
            return "failed"
        if not _wait_service(grant, "stopped", monotonic() + 6):
            return "uncertain"
        current = checked_service(grant)
        if current is None or current.status() != "stopped":
            return "identity_changed"
        if command_output(executable, ["start", name], 4) is None:
            return "failed"
        return "executed" if _wait_service(grant, "running", monotonic() + 6) else "uncertain"
    except psutil.AccessDenied:
        return "access_denied"
    except (psutil.NoSuchProcess, ProcessLookupError):
        return "identity_changed"
    except (OSError, psutil.TimeoutExpired, subprocess.SubprocessError):
        return "uncertain"


class ApprovedActions:
    def __init__(self, manifest, ledger):
        self.manifest, self.ledger = manifest, ledger
        self.next_poll = 0.

    def poll(self, transport):
        if monotonic() < self.next_poll:
            return
        self.next_poll = monotonic() + 5
        try:
            grants = file_manifest(self.manifest)
        except (OSError, ValueError):
            grants = {}
        capabilities = []
        for identifier, grant in grants.items():
            try:
                matching = checked_process(grant) if grant["kind"] == "stop_test_process" else checked_service(grant)
            except (psutil.Error, OSError):
                matching = None
            if matching:
                label = (
                    f"{grant['name']} (test PID {grant['pid']})"
                    if grant["kind"] == "stop_test_process" else grant["service"]
                )
                capabilities.append({"id": identifier, "kind": grant["kind"], "label": label,
                                     "fingerprint": fingerprint(grant)})
        with sqlite3.connect(self.ledger) as db:
            db.execute("CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, code TEXT NOT NULL, acknowledged INTEGER DEFAULT 0)")
            db.execute("UPDATE actions SET code='uncertain' WHERE code='running'")
            receipts = [{"id": identifier, "status": code} for identifier, code in db.execute(
                "SELECT id, code FROM actions WHERE acknowledged=0 LIMIT 12"
            )]
            status, response = transport.send_action_poll({"capabilities": capabilities, "receipts": receipts})
            if status != 200 or not isinstance(response, dict):
                return
            accepted = set(response.get("acknowledged", []))
            db.executemany("UPDATE actions SET acknowledged=1 WHERE id=?", [(receipt["id"],) for receipt in receipts if receipt["id"] in accepted])
            command = response.get("command")
            if not isinstance(command, dict):
                return
            try:
                identifier = str(UUID(command["id"]))
                grant = grants.get(str(UUID(command["grant"])))
                expiry = datetime.fromisoformat(command["expires_at"])
                allowed = (
                    grant and command["kind"] == grant["kind"] and command["fingerprint"] == fingerprint(grant)
                    and expiry > datetime.now(timezone.utc)
                )
            except (TypeError, KeyError, ValueError, AttributeError):
                return
            recorded = db.execute("INSERT OR IGNORE INTO actions (id, code) VALUES (?, 'running')", (identifier,))
            db.commit()
            if recorded.rowcount:
                if allowed:
                    try:
                        latest = file_manifest(self.manifest).get(str(UUID(command["grant"])))
                        allowed = latest is not None and fingerprint(latest) == command["fingerprint"]
                    except (ValueError, OSError):
                        allowed = False
                code = execute(grant) if allowed else "not_allowed"
                db.execute("UPDATE actions SET code=? WHERE id=?", (code, identifier))
