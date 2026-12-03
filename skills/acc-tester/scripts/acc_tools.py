#!/usr/bin/env python3
"""Offline material generation for acc-tester. No SSH or AISBench execution."""

import argparse
import base64
import copy
from datetime import datetime, timezone
import hashlib
import json
import keyword
import math
from pathlib import Path, PurePosixPath
import re
import shlex
import uuid

ASSETS = Path(__file__).resolve().parents[1] / "assets"
DEFAULT_DATASETS = {
    "gpqa": ("gpqa.gpqa_gen_0_shot_cot_chat_prompt", "gpqa_datasets"),
    "mmmu_pro": ("mmmu_pro.mmmu_pro_options10_cot_gen", "mmmu_pro_datasets"),
}


def read_json(path):
    def reject_constant(value):
        raise ValueError(f"Non-finite JSON number: {value}")
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      parse_constant=reject_constant)


def object_keys(value, allowed, context):
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be an object")
    unknown = set(value) - set(allowed)
    if unknown:
        raise ValueError(f"Unsupported {context} fields: {sorted(unknown)}")


def nonempty(value, field):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{field} must be a non-empty string without NUL")
    return value


def remote_path(value, field):
    nonempty(value, field)
    path = PurePosixPath(value)
    if not value.startswith("/") or value.startswith("//") or ".." in path.parts:
        raise ValueError(f"{field} must be an absolute container path without '..'")
    if "\n" in value or "\r" in value:
        raise ValueError(f"{field} must not contain newlines")
    return str(path)


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def merge_options(defaults, overrides):
    object_keys(overrides, defaults, "model_overrides")
    result = copy.deepcopy(defaults)
    for key, value in overrides.items():
        if key == "generation_kwargs":
            object_keys(value, defaults[key], "generation_kwargs")
            result[key].update(value)
        else:
            result[key] = value
    for key in ("stream", "use_timestamp", "trust_remote_code"):
        if type(result[key]) is not bool:
            raise ValueError(f"{key} must be boolean")
    for key in ("max_out_len", "batch_size", "retry"):
        minimum = 0 if key == "retry" else 1
        if type(result[key]) is not int or result[key] < minimum:
            raise ValueError(f"{key} must be an integer >= {minimum}")
    if not finite_number(result["request_rate"]) or result["request_rate"] < 0:
        raise ValueError("request_rate must be finite and >= 0")
    gen = result["generation_kwargs"]
    if not finite_number(gen["temperature"]) or gen["temperature"] < 0:
        raise ValueError("temperature must be finite and >= 0")
    if not finite_number(gen["top_p"]) or not 0 < gen["top_p"] <= 1:
        raise ValueError("top_p must be in (0, 1]")
    if type(gen["top_k"]) is not int or gen["top_k"] < -1:
        raise ValueError("top_k must be an integer >= -1")
    if type(gen["ignore_eos"]) is not bool:
        raise ValueError("ignore_eos must be boolean")
    return result


def dataset_registry(extra):
    """Accept discovered AISBench imports, without importing or executing them here."""
    if not isinstance(extra, dict):
        raise ValueError("dataset_configs must be an object")
    registry = dict(DEFAULT_DATASETS)
    for name, spec in extra.items():
        name = dataset_name(name)
        object_keys(spec, {"module", "symbol"}, "dataset config")
        module = nonempty(spec.get("module"), "dataset module")
        symbol = nonempty(spec.get("symbol"), "dataset symbol")
        # Relative to the installed AISBench configs.datasets package only.
        parts = module.split(".") + [symbol]
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part)
               or keyword.iskeyword(part) for part in parts):
            raise ValueError("Dataset module/symbol must be Python identifiers, not code or paths")
        registry[name] = (module, symbol)
    return registry


def dataset_name(value):
    name = nonempty(value, "dataset name")
    name = "mmmu_pro" if name == "mmmu-pro" else name
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise ValueError("Use a lowercase dataset key; keep the original display name in label")
    return name


def render_config(spec, data_path, endpoint, options, run_id, key_env):
    module, symbol = spec
    lines = [
        "import os",
        "from mmengine.config import read_base",
        "from ais_bench.benchmark.models import VLLMCustomAPIChat",
        "from ais_bench.benchmark.utils.postprocess.model_postprocessors import extract_non_reasoning_content",
        "with read_base():",
        f"    from ais_bench.benchmark.configs.datasets.{module} import {symbol} as datasets",
        "",
    ]
    if data_path is not None:
        lines.extend(["for dataset in datasets:", f"    dataset['path'] = {data_path!r}", ""])
    lines.extend(["models = [dict(", "    attr='service', type=VLLMCustomAPIChat,",
                  f"    abbr={run_id!r},"])
    for key in ("path", "model", "host_ip", "host_port", "url"):
        lines.append(f"    {key}={endpoint.get(key, '')!r},")
    for key, value in options.items():
        lines.append(f"    {key}={value!r},")
    api_value = f"os.environ[{key_env!r}]" if key_env else "''"
    lines.extend([
        f"    api_key={api_value},",
        "    pred_postprocessor=dict(type=extract_non_reasoning_content),",
        ")]", "",
    ])
    return "\n".join(lines)


def build_plan(session):
    object_keys(session, {"ssh", "container", "remote_root", "endpoint", "datasets",
                          "dataset_paths", "dataset_configs", "model_overrides", "api_key_env"}, "session")
    for key in ("ssh", "container"):
        nonempty(session.get(key), key)
    root = remote_path(session.get("remote_root"), "remote_root")
    if root == "/":
        raise ValueError("remote_root must be a dedicated run directory")
    endpoint = session.get("endpoint")
    object_keys(endpoint, {"path", "model", "host_ip", "host_port", "url"}, "endpoint")
    for key in ("model", "host_ip"):
        nonempty(endpoint.get(key), f"endpoint.{key}")
    if type(endpoint.get("host_port")) is not int or not 1 <= endpoint["host_port"] <= 65535:
        raise ValueError("host_port must be an integer in [1, 65535]")
    for key in ("path", "url"):
        if key in endpoint and not isinstance(endpoint[key], str):
            raise ValueError(f"endpoint.{key} must be a string")
    key_env = session.get("api_key_env", "")
    if not isinstance(key_env, str) or (key_env and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env)):
        raise ValueError("api_key_env must be an environment variable name, not a credential")
    tasks = session.get("datasets")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("datasets must be a non-empty ordered list")
    paths = session.get("dataset_paths")
    registry = dataset_registry(session.get("dataset_configs", {}))
    object_keys(paths, registry, "dataset_paths")
    defaults = read_json(ASSETS / "model-defaults.json")
    global_options = merge_options(defaults, session.get("model_overrides", {}))
    session_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    manifest = {"session_id": session_id, "ssh": session["ssh"], "container": session["container"],
                "endpoint": endpoint, "runs": []}
    files = {}
    for index, task in enumerate(tasks, 1):
        if isinstance(task, str):
            task = {"name": task}
        object_keys(task, {"name", "label", "model_overrides"}, "dataset task")
        name = dataset_name(task.get("name"))
        if name not in registry:
            raise ValueError(f"Unresolved dataset: {name}; discover its AISBench config and supply dataset_configs")
        label = nonempty(task.get("label", name), "label")
        data_path = remote_path(paths[name], f"dataset_paths.{name}") if name in paths else None
        options = merge_options(global_options, task.get("model_overrides", {}))
        run_id = f"{session_id}-{index:03d}-{name}"
        relative = f"{index:03d}-{name}"
        run_dir = str(PurePosixPath(root) / session_id / relative)
        config = render_config(registry[name], data_path, endpoint, options, run_id, key_env)
        compile(config, "config.py", "exec")  # Syntax only; never execute user values.
        files[f"{relative}/config.py"] = config
        manifest["runs"].append({
            "order": index, "run_id": run_id, "label": label, "dataset": name,
            "dataset_config": registry[name][0].split(".")[-1],
            "dataset_module": "ais_bench.benchmark.configs.datasets." + registry[name][0],
            "dataset_symbol": registry[name][1],
            "data_path": data_path, "model_options": options,
            "local_config": f"{relative}/config.py", "remote_dir": run_dir,
            "remote_config": f"{run_dir}/config.py", "work_dir": f"{run_dir}/work",
            "aisbench_log": f"{run_dir}/aisbench.log", "exit_code_file": f"{run_dir}/exit-code.txt",
            "config_sha256": hashlib.sha256(config.encode("utf-8")).hexdigest(),
            "command_example": "ais_bench " + shlex.quote(f"{run_dir}/config.py")
                + " --mode all --work-dir " + shlex.quote(f"{run_dir}/work"),
            "status": "not_started",
        })
    manifest["remote_session_dir"] = str(PurePosixPath(root) / session_id)
    return manifest, files


def smoke_payload(model, image_path=None):
    nonempty(model, "model")
    content = "Who are you?"
    if image_path:
        data = Path(image_path).read_bytes()
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValueError("Smoke image must be JPEG")
        content = [{"type": "text", "text": "请详细描述这张图片的内容"},
                   {"type": "image_url", "image_url": {
                       "url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")}}]
    return {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": 512, "temperature": 1.0, "top_p": 0.95, "stream": False}


def write_new(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(text)


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def prepare(session, output_dir):
    manifest, files = build_plan(session)  # Validate everything before creating files.
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        write_new(target / name, content)
    write_new(target / "manifest.json", json_text(manifest))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("prepare", help="Generate isolated configs and ordered manifest")
    plan.add_argument("--session", required=True)
    plan.add_argument("--output", required=True, help="New local directory; existing directories are rejected")
    smoke = commands.add_parser("smoke", help="Create a text or image curl request body")
    smoke.add_argument("--model", required=True)
    smoke.add_argument("--multimodal", action="store_true")
    smoke.add_argument("--output", required=True, help="New JSON file")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            manifest = prepare(read_json(args.session), args.output)
            print(f"Prepared {len(manifest['runs'])} runs: {manifest['session_id']}")
        else:
            payload = smoke_payload(args.model, ASSETS / "smoke-image.jpg" if args.multimodal else None)
            write_new(args.output, json_text(payload))
            print(f"Created {args.output}")
    except (ValueError, OSError) as exc:
        parser.exit(2, f"error: {exc}\n")


if __name__ == "__main__":
    main()
