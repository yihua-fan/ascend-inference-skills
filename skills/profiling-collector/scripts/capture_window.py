#!/usr/bin/env python3
"""Control already-enabled profiler endpoints. Does not launch or verify model load."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import signal
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def utc():
    return datetime.now(timezone.utc).isoformat()


def positive(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
        raise ValueError("duration and timeouts must be finite positive numbers")
    return value


def validate_targets(targets):
    if not isinstance(targets, list) or not targets:
        raise ValueError("targets must be a non-empty list")
    ids, urls = set(), set()
    for target in targets:
        if not isinstance(target, dict) or set(target) - {"id", "base_url", "token_env"}:
            raise ValueError("target fields: id, base_url, optional token_env")
        ident, base = target.get("id", ""), target.get("base_url", "")
        if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_]+", ident) or ident in ids:
            raise ValueError("target id must be unique letters/digits/underscores")
        if not isinstance(base, str):
            raise ValueError("base_url must be a string")
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
                or url.query or url.fragment or any(c.isspace() for c in base)):
            raise ValueError("base_url must be an HTTP(S) management base without credentials/query/fragment")
        port = url.port  # Validate malformed ports before any requests.
        canonical = (url.scheme, url.hostname.lower(), port or (443 if url.scheme == "https" else 80), url.path.rstrip("/"))
        if canonical in urls:
            raise ValueError("duplicate profiler endpoint; list shared worker coverage under one target")
        token_env = target.get("token_env")
        if token_env is not None and (not isinstance(token_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token_env) or not os.environ.get(token_env)):
            raise ValueError("token_env must reference a populated environment variable")
        ids.add(ident)
        urls.add(canonical)


def post(target, action, timeout):
    headers = {}
    if target.get("token_env"):
        headers["Authorization"] = "Bearer " + os.environ[target["token_env"]]
    request = Request(target["base_url"].rstrip("/") + "/" + action, data=b"", headers=headers, method="POST")
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        return response.status


def control_one(target, duration, start_timeout, stop_timeout, cancel, request=post):
    record = {"id": target["id"], "base_url": target["base_url"], "requested_seconds": duration}
    if cancel.is_set():
        return {**record, "interrupted": True, "control_ok": False, "skipped": "cancelled before start"}
    start_clock = time.monotonic()
    record["start_sent_utc"] = utc()
    record["start_sent_monotonic"] = start_clock
    stop_needed = True  # A transport error may happen after the server activated profiling.
    try:
        try:
            status = request(target, "start_profile", start_timeout)
            record["start_http_status"] = status
            if not 200 <= status < 300:
                stop_needed = status >= 500
                raise ValueError("start rejected")
            record["start_ok"] = True
        except HTTPError as exc:
            record["start_http_status"] = exc.code
            # A 5xx can be a partially executed distributed start; attempt cleanup.
            stop_needed = exc.code >= 500
            record["start_error"] = type(exc).__name__
        except Exception as exc:
            record["start_error"] = type(exc).__name__
        finally:
            record["start_returned_utc"] = utc()
        if record.get("start_ok"):
            cancel.wait(max(0, duration - (time.monotonic() - start_clock)))
    finally:
        record["interrupted"] = cancel.is_set()
        if stop_needed:
            record["stop_sent_utc"] = utc()
            record["request_interval_seconds"] = time.monotonic() - start_clock
            try:
                status = request(target, "stop_profile", stop_timeout)
                record["stop_http_status"] = status
                record["stop_ok"] = 200 <= status < 300
            except HTTPError as exc:
                record["stop_http_status"] = exc.code
                record["stop_error"] = type(exc).__name__
            except Exception as exc:
                record["stop_error"] = type(exc).__name__
            finally:
                record["stop_returned_utc"] = utc()
        record["control_ok"] = bool(record.get("start_ok") and record.get("stop_ok") and not record["interrupted"])
    return record


def capture(targets, duration, start_timeout, stop_timeout, cancel, request=post):
    validate_targets(targets)
    for value in (duration, start_timeout, stop_timeout):
        positive(value)
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        futures = [pool.submit(control_one, t, duration, start_timeout, stop_timeout, cancel, request) for t in targets]
        records = [future.result() for future in futures]
    starts = [r["start_sent_monotonic"] for r in records if "start_sent_monotonic" in r]
    return {"control_ok": all(r["control_ok"] for r in records),
            "start_spread_seconds": max(starts) - min(starts) if starts else None, "targets": records,
            "note": "HTTP control evidence only; inspect load, files, events and worker coverage separately."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", type=Path, required=True)
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start-timeout", type=float, default=30)
    parser.add_argument("--stop-timeout", type=float, default=300)
    args = parser.parse_args()
    try:
        targets = json.loads(args.targets.read_text(encoding="utf-8"))
        validate_targets(targets)
        for value in (args.duration, args.start_timeout, args.stop_timeout):
            positive(value)
        cancel = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: cancel.set())
        # Reserve evidence before starting; never overwrite another run's log.
        with args.output.open("x", encoding="utf-8") as output:
            json.dump({"state": "started", "utc": utc(), "targets": [t["id"] for t in targets]}, output)
            output.flush()
            result = capture(targets, args.duration, args.start_timeout, args.stop_timeout, cancel)
            output.seek(0)
            output.truncate()
            json.dump(result, output, ensure_ascii=False, indent=2)
            output.write("\n")
        return 0 if result["control_ok"] else 1
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
