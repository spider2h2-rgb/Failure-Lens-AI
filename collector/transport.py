import ipaddress
import json
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .schema import MAX_BATCH, MAX_PAYLOAD

MAX_QUEUE = 720


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def validate_origin(url):
    parsed = urlsplit(url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise ValueError("Enter the backend origin without credentials or a path.")
    host = parsed.hostname
    if host is None or parsed.scheme not in {"https", "http"}:
        raise ValueError("Enter an HTTPS origin or a loopback HTTP origin.")
    loopback = host == "localhost"
    try:
        loopback = loopback or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if parsed.scheme == "http" and not loopback:
        raise ValueError("Remote collectors require HTTPS.")
    return url.rstrip("/")


class Transport:
    def __init__(self, origin, device, token):
        self.base_url = f"{validate_origin(origin)}/api/v1/devices/{device}/"
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def send(self, samples):
        return self._send("telemetry/", {"samples": samples})

    def send_action_poll(self, payload):
        return self._send("actions/", payload)

    def _send(self, endpoint, payload):
        body = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
        request = Request(self.base_url + endpoint, data=body, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "User-Agent": "FailureLens-Collector/1",
        })
        try:
            with self.opener.open(request, timeout=6) as response:
                return response.status, json.loads(response.read(8192))
        except HTTPError as error:
            try:
                retry = max(0, min(120, int(error.headers.get("Retry-After", 0))))
            except (TypeError, ValueError):
                retry = 0
            finally:
                error.close()
            return error.code, {"retry_after": retry}
        except (URLError, TimeoutError, OSError, ValueError):
            return 0, {}


class Buffer:
    def __init__(self, database):
        self.db = sqlite3.connect(database)
        self.db.execute("CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")

    def add(self, sample):
        body = json.dumps(sample, allow_nan=False, separators=(",", ":"))
        with self.db:
            self.db.execute("INSERT INTO samples (body) VALUES (?)", (body,))
            return self.db.execute(
                "DELETE FROM samples WHERE id IN (SELECT id FROM samples ORDER BY id DESC LIMIT -1 OFFSET ?)",
                (MAX_QUEUE,),
            ).rowcount

    def batch(self):
        rows = []
        size = 40
        for row in self.db.execute("SELECT id, body FROM samples ORDER BY id LIMIT ?", (MAX_BATCH,)):
            size += len(row[1].encode()) + 1
            if size > MAX_PAYLOAD and rows:
                break
            rows.append((row[0], json.loads(row[1])))
        return rows

    def remove(self, rows):
        with self.db:
            self.db.executemany("DELETE FROM samples WHERE id=?", [(row[0],) for row in rows])

    def close(self):
        self.db.close()
