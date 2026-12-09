import argparse
import getpass
import json
import os
import signal
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from time import monotonic
from uuid import UUID, uuid4

from .approved_actions import ApprovedActions
from .sampler import Sampler
from .schema import UNITS, VERSION
from .transport import Buffer, Transport


def parser():
    args = argparse.ArgumentParser(description="FailureLens AI device collector")
    commands = args.add_subparsers(dest="action", required=True)
    commands.add_parser("probe", help="Read basic local measurements without sending them.")
    run = commands.add_parser("run", help="Start sampling and send samples to the registered backend.")
    control = commands.add_parser("control", help="Pause, resume or stop a collector on this device.")
    for command in (run, control):
        command.add_argument("--device", type=UUID, required=True)
        command.add_argument("--state", type=Path, default=Path.home() / ".failurelens")
    control.add_argument("operation", choices=("pause", "resume", "stop"))
    run.add_argument("--url", default="http://127.0.0.1:8000")
    run.add_argument("--interval", type=int, choices=range(2, 301), metavar="2–300", default=None)
    run.add_argument("--slow-interval", type=int, choices=range(15, 301), metavar="15–300", default=30)
    run.add_argument("--samples", type=int, default=0, help="Stop after this many samples. Zero runs continuously.")
    run.add_argument("--processes", action="store_true", help="Send bounded process summaries from this device.")
    run.add_argument("--connection-count", action="store_true", help="Send an aggregate socket count.")
    run.add_argument("--event-counts", action="store_true", help="Send Windows error-event counts.")
    run.add_argument("--approved-actions", type=Path, help="Enable local manifest-bound test actions.")
    return args


def checkpoint(directory, operation):
    state = directory / "control"
    temporary = directory / f"control-{uuid4().hex}.tmp"
    temporary.write_text(operation, encoding="ascii")
    temporary.replace(state)


@contextmanager
def state_lock(directory):
    with (directory / "collector.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def send_queue(transport, rows):
    code, response = transport.send([entry for _, entry in rows])
    if code == 200:
        return code, response, rows, 0
    removed = []
    rejected = 0
    if code == 422 and rows:
        # The backend rejects batches atomically, so split only on validation errors.
        for row in rows:
            individual_status, _ = transport.send([row[1]])
            if individual_status not in (200, 422):
                break
            rejected += individual_status == 422
            removed.append(row)
    return code, response, removed, rejected


def run(args, directory):
    token = os.environ.get("FAILURELENS_DEVICE_TOKEN") or getpass.getpass("Device enrollment credential: ")
    if not token or not token.isascii():
        raise ValueError("A valid device enrollment credential is required.")
    transport = Transport(args.url, args.device, token)
    sampler = Sampler(
        processes=args.processes, connections=args.connection_count,
        events=args.event_counts, slow_interval=args.slow_interval,
    )
    buffer = Buffer(directory / "telemetry.sqlite3")
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, lambda *_: stop.set())
    stream, sequence, drops = str(uuid4()), 0, 0
    interval = args.interval or 5
    delay = 2
    next_send = 0
    next_sample = monotonic() + .25
    paused = False
    outbound = ThreadPoolExecutor(max_workers=1, thread_name_prefix="transport")
    pending = None
    action_transport = Transport(args.url, args.device, token) if args.approved_actions else None
    executor = ApprovedActions(args.approved_actions, directory / "approved-actions.sqlite3") if args.approved_actions else None
    action_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="approved-actions") if executor else None
    action_pending = None
    rejected = 0
    control_file = directory / "control"
    checkpoint(directory, "resume")
    print("Collector started. Use the control command to pause, resume or stop.", flush=True)
    try:
        while not stop.is_set():
            operation = control_file.read_text(encoding="ascii").strip()
            if operation == "stop":
                break
            if paused and operation == "resume":
                next_sample = monotonic()
            paused = operation == "pause"
            now = monotonic()
            if not paused and now >= next_sample and (not args.samples or sequence < args.samples):
                sequence += 1
                metrics = sampler.sample()
                metrics["buffer_drops"] = drops
                sample = {
                    "stream_id": stream, "sequence": sequence,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "schema_version": VERSION, "metrics": metrics,
                    "available": sorted(metrics), "units": {key: UNITS[key] for key in metrics},
                }
                drops += buffer.add(sample)
                next_sample = monotonic() + interval
                if next_send == 0:
                    next_send = now
            if pending is not None and pending.done():
                status, result, acknowledged, invalid = pending.result()
                pending = None
                buffer.remove(acknowledged)
                rejected += invalid
                if status == 200:
                    configured = result.get("interval_seconds", 5)
                    if args.interval is None and type(configured) is int and 2 <= configured <= 300:
                        if sequence <= 1 and not paused:
                            next_sample = monotonic() + configured
                        interval = configured
                    delay = 2
                    next_send = monotonic() + (2 if buffer.batch() else min(interval, 15))
                else:
                    if status in (401, 403, 404, 410):
                        print("Backend rejected enrollment. The local buffer was kept.", flush=True)
                        return 2
                    next_send = monotonic() + max(delay, result.get("retry_after", 0))
                    delay = min(delay * 2, 120)
            if pending is None and now >= next_send and (paused or sequence):
                pending = outbound.submit(send_queue, transport, buffer.batch())
            if executor and not paused and now >= executor.next_poll and (action_pending is None or action_pending.done()):
                action_pending = action_pool.submit(executor.poll, action_transport)
            if args.samples and sequence >= args.samples:
                if not buffer.batch() and pending is None:
                    print(f"Sampled {sequence} records. Queue empty. Rejected records: {rejected}.", flush=True)
                    return int(bool(rejected))
                if delay >= 32:
                    print("Backend unavailable. Samples remain in the local buffer.", flush=True)
                    return 1
            stop.wait(.25)
    finally:
        outbound.shutdown(wait=True, cancel_futures=True)
        if action_pool:
            action_pool.shutdown(wait=True, cancel_futures=True)
        sampler.close()
        buffer.close()
    print("Collector stopped. Any unsent samples remain in the local buffer.", flush=True)
    return 0


def main():
    options = parser()
    args = options.parse_args()
    if args.action == "probe":
        sampler = Sampler()
        Event().wait(.3)
        try:
            print(json.dumps(sampler.sample(wait_for_sensors=True), indent=2, allow_nan=False))
        finally:
            sampler.close()
        return 0
    directory = args.state / str(args.device)
    if args.action == "control":
        if not directory.is_dir():
            options.error("No collector state exists for this device.")
        checkpoint(directory, args.operation)
        return 0
    if args.samples < 0:
        options.error("Sample count must be nonnegative.")
    directory.mkdir(parents=True, exist_ok=True, mode=0o777 if os.name == "nt" else 0o700)
    try:
        with state_lock(directory):
            return run(args, directory)
    except (OSError, ValueError) as exc:
        print(f"Collector stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
