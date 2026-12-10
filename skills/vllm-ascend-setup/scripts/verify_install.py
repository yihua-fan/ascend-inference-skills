#!/usr/bin/env python3
"""Verify requested editable installs from a fresh process outside their source trees."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import url2pathname


PROBE = r'''
import importlib, importlib.metadata as md, json, pathlib, sys, traceback
out = {"packages": {}, "native": {}, "platform": None}
for dist, module in json.loads(sys.argv[2]):
    item = {}
    try:
        d = md.distribution(dist)
        item["version"] = d.version
        item["direct_url"] = json.loads(d.read_text("direct_url.json") or "null")
        imported = importlib.import_module(module)
        item["module_version"] = str(imported.__version__)
        item["module_file"] = getattr(imported, "__file__", None)
        item["ok"] = True
    except Exception:
        item["ok"] = False
        item["error"] = traceback.format_exc()
    out["packages"][dist] = item
for module in json.loads(sys.argv[3]):
    try:
        imported = importlib.import_module(module)
        out["native"][module] = {"ok": True, "module_file": getattr(imported, "__file__", None)}
    except Exception:
        out["native"][module] = {"ok": False, "error": traceback.format_exc()}
if sys.argv[4] == "1":
    try:
        from vllm.platforms import current_platform
        device = current_platform.device_type
        out["platform"] = {"device_type": device, "ok": device == "npu"}
    except Exception:
        out["platform"] = {"ok": False, "error": traceback.format_exc()}
pathlib.Path(sys.argv[1]).write_text(json.dumps(out), encoding="utf-8")
'''


def check_source(item, expected):
    expected = Path(expected).resolve()
    problems = []
    if not item.get("ok"):
        problems.append("Package metadata or import failed")
    module_file = item.get("module_file")
    if not module_file or not Path(module_file).resolve().is_relative_to(expected):
        problems.append("Imported module is outside expected source checkout")
    direct = item.get("direct_url") or {}
    parsed = urlsplit(direct.get("url", ""))
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        problems.append("Editable local source metadata missing")
    else:
        origin = Path(url2pathname(parsed.path)).resolve()
        if origin != expected:
            problems.append("Editable metadata points to another checkout")
    if direct.get("dir_info", {}).get("editable") is not True:
        problems.append("Install is not recorded as editable")
    return problems


def verify(sources, native_modules=(), platform=False, timeout=120):
    modules = {"vllm": "vllm", "vllm-ascend": "vllm_ascend"}
    with tempfile.TemporaryDirectory(prefix="vllm_setup_verify_") as temp:
        output = Path(temp) / "probe.json"
        command = [sys.executable, "-c", PROBE, str(output), json.dumps([(name, modules[name]) for name in sources]),
                   json.dumps(list(native_modules)), "1" if platform else "0"]
        try:
            run = subprocess.run(command, cwd=temp, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            return {"ok": False, "error": "Import probe timed out", "timeout_seconds": timeout}
        result = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
        result.update({"python": sys.executable, "probe_exit_code": run.returncode,
                       "probe_stdout": run.stdout, "probe_stderr": run.stderr})
    ok = run.returncode == 0
    for name, source in sources.items():
        item = result.setdefault("packages", {}).setdefault(name, {})
        item["source_errors"] = check_source(item, source)
        ok = ok and not item["source_errors"]
    for module in native_modules:
        ok = ok and result.get("native", {}).get(module, {}).get("ok", False)
    if platform:
        ok = ok and (result.get("platform") or {}).get("ok", False)
    result["ok"] = bool(ok)
    result["scope"] = "Package/import checks only; no model inference or full native operator coverage"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vllm-source", type=Path)
    parser.add_argument("--ascend-source", type=Path)
    parser.add_argument("--native-module", action="append", default=[])
    parser.add_argument("--platform", action="store_true", help="also require discovered vLLM platform to be npu")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    sources = {k: v for k, v in (("vllm", args.vllm_source), ("vllm-ascend", args.ascend_source)) if v is not None}
    if not sources or not 0 < args.timeout < float("inf"):
        parser.error("Provide at least one source and a finite positive timeout")
    if any(not p.is_absolute() or not p.is_dir() for p in sources.values()):
        parser.error("Source paths must be existing absolute directories")
    print(json.dumps(result := verify(sources, args.native_module, args.platform, args.timeout), ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
