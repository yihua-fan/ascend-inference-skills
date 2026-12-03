"""Offline invariants; no live service or AISBench installation required."""

import copy
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import shlex
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import acc_tools as tools


def load_config(text, dataset, spec=None):
    """Execute generated config against minimal dependency stubs, never a service."""
    module, symbol = spec or tools.DEFAULT_DATASETS[dataset]
    datasets = [{"path": "original", "name": "original-subset", "eval_cfg": {"keep": True}}]
    modules = {}
    for name in ("mmengine.config", "ais_bench.benchmark.models",
                 "ais_bench.benchmark.utils.postprocess.model_postprocessors",
                 "ais_bench.benchmark.configs.datasets." + module):
        modules[name] = types.ModuleType(name)
    modules["mmengine.config"].read_base = nullcontext
    modules["ais_bench.benchmark.models"].VLLMCustomAPIChat = object
    modules["ais_bench.benchmark.utils.postprocess.model_postprocessors"].extract_non_reasoning_content = str
    setattr(modules["ais_bench.benchmark.configs.datasets." + module], symbol, datasets)
    namespace = {}
    with patch.dict(sys.modules, modules):
        exec(compile(text, "config.py", "exec"), namespace)
    return namespace


class AccToolsTests(unittest.TestCase):
    def setUp(self):
        self.session = tools.read_json(tools.ASSETS / "session.example.json")

    def test_repeat_order_and_independent_artifacts(self):
        manifest, files = tools.build_plan(self.session)
        runs = manifest["runs"]
        self.assertEqual([r["dataset"] for r in runs], ["gpqa", "mmmu_pro", "gpqa"])
        for field in ("run_id", "work_dir", "remote_config", "aisbench_log"):
            self.assertEqual(len({r[field] for r in runs}), 3)
        for run in runs:
            source = files[run["local_config"]]
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), run["config_sha256"])
            config = load_config(source, run["dataset"])
            self.assertEqual(config["models"][0]["abbr"], run["run_id"])
            self.assertEqual(config["datasets"][0]["eval_cfg"], {"keep": True})
            self.assertEqual(config["datasets"][0]["name"], "original-subset")

    def test_defaults_are_effective_python_values(self):
        manifest, files = tools.build_plan(self.session)
        config = load_config(files["001-gpqa/config.py"], "gpqa")
        model = config["models"][0]
        self.assertEqual(model["max_out_len"], 55000)
        self.assertEqual(model["batch_size"], 16)
        self.assertEqual(model["generation_kwargs"],
                         {"temperature": 1.0, "top_p": 0.95, "top_k": 0, "ignore_eos": False})
        self.assertFalse(model["stream"])
        self.assertEqual(model["api_key"], "")
        self.assertEqual(config["datasets"][0]["path"], self.session["dataset_paths"]["gpqa"])
        self.assertEqual(manifest["runs"][1]["dataset_config"], "mmmu_pro_options10_cot_gen")

    def test_overrides_merge_without_cross_run_mutation(self):
        self.session["model_overrides"] = {"generation_kwargs": {"temperature": 0.5}}
        self.session["datasets"][0]["model_overrides"] = {
            "max_out_len": 4096, "generation_kwargs": {"top_p": 0.8}}
        before = copy.deepcopy(self.session)
        plan, _ = tools.build_plan(self.session)
        first, _, third = [r["model_options"] for r in plan["runs"]]
        self.assertEqual(first["generation_kwargs"]["temperature"], 0.5)
        self.assertEqual(first["generation_kwargs"]["top_p"], 0.8)
        self.assertEqual(third["generation_kwargs"]["top_p"], 0.95)
        self.assertEqual(third["max_out_len"], 55000)
        self.assertEqual(self.session, before)

    def test_env_key_is_resolved_only_at_config_execution(self):
        self.session["api_key_env"] = "ACC_TEST_TOKEN"
        _, files = tools.build_plan(self.session)
        with patch.dict("os.environ", {"ACC_TEST_TOKEN": "test-only-token"}):
            config = load_config(files["001-gpqa/config.py"], "gpqa")
        self.assertEqual(config["models"][0]["api_key"], "test-only-token")
        self.assertNotIn("test-only-token", "".join(files.values()))
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(KeyError):
                load_config(files["001-gpqa/config.py"], "gpqa")

    def test_string_values_cannot_inject_python_or_shell(self):
        model = "name'\nraise RuntimeError('injection')\n#"
        self.session["endpoint"]["model"] = model
        self.session["remote_root"] = "/workspace/a 'quoted' $(literal) dir"
        manifest, files = tools.build_plan(self.session)
        config = load_config(files["001-gpqa/config.py"], "gpqa")
        self.assertEqual(config["models"][0]["model"], model)
        run = manifest["runs"][0]
        self.assertEqual(shlex.split(run["command_example"]),
                         ["ais_bench", run["remote_config"], "--mode", "all", "--work-dir", run["work_dir"]])

    def test_unresolved_dataset_and_unknown_override_rejected(self):
        for change in ({"datasets": ["deepswe"]}, {"datasets": ["mmlu_pro"]},
                       {"datasets": []}, {"model_overrides": {"max_output_len": 1}},
                       {"model_overrides": {"generation_kwargs": {"typo": 1}}},
                       {"api_key": "never-accept-plaintext"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                tools.build_plan({**self.session, **change})

    def test_discovered_aime2026_mixed_queue_and_repeat(self):
        spec = ("aime2026.aime2026_gen_0_shot_chat_prompt", "aime2026_datasets")
        self.session["dataset_configs"] = {"aime2026": {"module": spec[0], "symbol": spec[1]}}
        self.session["dataset_paths"]["aime2026"] = "/datasets/aime2026/aime2026.jsonl"
        self.session["datasets"] = ["gpqa", "aime2026", "mmmu_pro", "aime2026"]
        plan, files = tools.build_plan(self.session)
        self.assertEqual([r["dataset"] for r in plan["runs"]], self.session["datasets"])
        config = load_config(files["002-aime2026/config.py"], "aime2026", spec)
        self.assertEqual(config["datasets"][0]["path"], "/datasets/aime2026/aime2026.jsonl")
        self.assertEqual(config["datasets"][0]["eval_cfg"], {"keep": True})
        self.assertNotEqual(plan["runs"][1]["work_dir"], plan["runs"][3]["work_dir"])

    def test_arbitrary_discovered_dataset_preserves_preset_paths(self):
        spec = ("new_benchmark.custom_chat", "evaluation_datasets")
        self.session["dataset_configs"] = {"new-benchmark": {"module": spec[0], "symbol": spec[1]}}
        self.session["datasets"] = ["new-benchmark"]
        self.session["dataset_paths"] = {}
        plan, files = tools.build_plan(self.session)
        config = load_config(files["001-new-benchmark/config.py"], "new-benchmark", spec)
        self.assertEqual(config["datasets"][0]["path"], "original")
        self.assertIsNone(plan["runs"][0]["data_path"])

    def test_import_mapping_rejects_code_and_paths(self):
        for module, symbol in (("../../evil", "datasets"), ("os; print(1)", "datasets"),
                               ("valid.module", "datasets; print(1)"), ("valid.class", "datasets")):
            with self.subTest(module=module, symbol=symbol), self.assertRaises(ValueError):
                tools.dataset_registry({"new": {"module": module, "symbol": symbol}})
        for name in ("../escape", "a/b", "x\ny", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                tools.dataset_registry({name: {"module": "valid.module", "symbol": "datasets"}})

    def test_invalid_numbers_and_types_rejected(self):
        for override in ({"max_out_len": 0}, {"batch_size": True}, {"retry": -1},
                         {"request_rate": float("inf")}, {"stream": "false"},
                         {"generation_kwargs": {"top_p": 2}},
                         {"generation_kwargs": {"temperature": float("nan")}}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                tools.build_plan({**self.session, "model_overrides": override})

    def test_paths_and_required_inputs_rejected(self):
        for root in ("relative", "/", "/workspace/../root", "//host/share", "/run\nnext"):
            with self.subTest(root=root), self.assertRaises(ValueError):
                tools.build_plan({**self.session, "remote_root": root})
        for field in ("ssh", "container", "endpoint", "dataset_paths"):
            session = copy.deepcopy(self.session)
            del session[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                tools.build_plan(session)

    def test_new_sessions_do_not_reuse_predictions(self):
        first, _ = tools.build_plan(self.session)
        second, _ = tools.build_plan(self.session)
        self.assertNotEqual(first["session_id"], second["session_id"])
        self.assertTrue({r["work_dir"] for r in first["runs"]}.isdisjoint(
            {r["work_dir"] for r in second["runs"]}))

    def test_prepare_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "materials"
            manifest = tools.prepare(self.session, target)
            original = (target / "manifest.json").read_bytes()
            with self.assertRaises(FileExistsError):
                tools.prepare(self.session, target)
            self.assertEqual((target / "manifest.json").read_bytes(), original)
            self.assertEqual(json.loads(original)["session_id"], manifest["session_id"])
            invalid = copy.deepcopy(self.session)
            invalid["datasets"].append("unsupported")
            with self.assertRaises(ValueError):
                tools.prepare(invalid, Path(temp) / "invalid")
            self.assertFalse((Path(temp) / "invalid").exists())

    def test_smoke_json_preserves_model_and_embeds_real_image(self):
        model = '模型"with quotes'
        text = tools.smoke_payload(model)
        image = tools.smoke_payload(model, tools.ASSETS / "smoke-image.jpg")
        self.assertEqual(json.loads(tools.json_text(text))["model"], model)
        self.assertEqual(text["messages"][0]["content"], "Who are you?")
        uri = image["messages"][0]["content"][1]["image_url"]["url"]
        self.assertEqual(tools.base64.b64decode(uri.split(",")[1]),
                         (tools.ASSETS / "smoke-image.jpg").read_bytes())
        self.assertEqual(image["max_tokens"], 512)

    def test_alias_and_label_preserve_user_order(self):
        self.session["datasets"] = ["mmmu-pro", {"name": "gpqa", "label": "第二轮"}]
        plan, _ = tools.build_plan(self.session)
        self.assertEqual([r["dataset"] for r in plan["runs"]], ["mmmu_pro", "gpqa"])
        self.assertEqual(plan["runs"][1]["label"], "第二轮")


if __name__ == "__main__":
    unittest.main()
