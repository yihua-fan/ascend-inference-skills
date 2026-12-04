#!/usr/bin/env python3
"""Generate a container-local argv and profile directory name; no remote actions."""
import argparse
import json
import math
from pathlib import Path
import re
import shlex


def positive_number(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError("duration must be finite and positive")
    return number


def tokens(value):
    match = re.fullmatch(r"([1-9][0-9]*)([kK]?)", str(value))
    if not match:
        raise ValueError("token length must be a positive integer or integer k (1024)")
    return int(match[1]) * (1024 if match[2] else 1)


def integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def build_plan(overrides, duration, role, instance=None, python="python3", wrapper="aisbench_test.py"):
    defaults = Path(__file__).resolve().parents[1] / "assets" / "load-defaults.json"
    case = json.loads(defaults.read_text(encoding="utf-8"))
    unknown = set(overrides) - set(case)
    if unknown:
        raise ValueError(f"unknown load fields: {sorted(unknown)}")
    case.update(overrides)
    duration = positive_number(duration)
    if role not in ("P", "D", "PD"):
        raise ValueError("role must be P, D or PD")
    if instance is not None and not re.fullmatch(r"[A-Za-z0-9_]+", instance):
        raise ValueError("instance must contain only letters, digits and underscores")
    for key in ("input_len", "output_len"):
        case[key] = tokens(case[key])
    for key in ("concurrency", "prefix_num"):
        integer(case[key], key)
    for key, upper in (("request_rate", math.inf), ("prefix_percent", 100)):
        value = case[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= upper:
            raise ValueError(f"invalid {key}")
    if not isinstance(case["prefix_test"], bool):
        raise ValueError("prefix_test must be boolean")
    case["data_num"] = case["concurrency"] * 4
    argv = [python, wrapper]
    for key in ("input_len", "output_len", "data_num", "concurrency", "request_rate"):
        argv.extend(["--" + key, str(case[key])])
    argv.extend(["--dataset_type", "prefix_cache", "--repeat_rate", f'{case["prefix_percent"]:g}%', "--prefix_num", str(case["prefix_num"])])
    if case["prefix_test"]:
        argv.append("--prefix_test")
    def label(value):
        return f"{value // 1024}k" if value % 1024 == 0 else str(value)
    # Decimal points are retained for readability; verify path support on the target stack.
    name = (f'profiling_{role}_input_{label(case["input_len"])}_output_{label(case["output_len"])}'
            f'_prefixcachehit_{case["prefix_percent"]:g}_concurrency_{case["concurrency"]}_interval{duration:g}s')
    if instance:
        name += "_" + instance
    return {"case": case, "duration_seconds": duration, "role": role, "instance": instance,
            "directory_name": name, "argv": argv, "container_command": shlex.join(argv)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, help="optional JSON overrides; no SSH credentials")
    parser.add_argument("--duration", required=True, type=float)
    parser.add_argument("--role", required=True, choices=["P", "D", "PD"])
    parser.add_argument("--instance")
    parser.add_argument("--python", default="python3")
    parser.add_argument("--wrapper", default="aisbench_test.py")
    args = parser.parse_args()
    try:
        overrides = json.loads(args.case.read_text(encoding="utf-8")) if args.case else {}
        if not isinstance(overrides, dict):
            raise ValueError("case must be a JSON object")
        print(json.dumps(build_plan(overrides, args.duration, args.role, args.instance, args.python, args.wrapper), ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
