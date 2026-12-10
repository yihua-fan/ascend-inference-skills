import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from build_mode import decide
from verify_install import check_source, verify


class BuildModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve()
        self.git("init", "-q")
        self.git("config", "core.hooksPath", str(self.repo / "no_hooks"))
        self.write("vllm_ascend/worker.py", "VALUE = 1\n")
        self.write("csrc/kernel.cpp", "// kernel v1\n")
        self.git("add", ".")
        self.commit()
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True, stderr=subprocess.PIPE)

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self):
        self.git("-c", "user.name=Skill Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")

    def decision(self, **kwargs):
        options = dict(baseline=self.base, artifacts_confirmed=True, abi_confirmed=True)
        options.update(kwargs)
        return decide(self.repo, **options)

    def test_missing_provenance_requires_full_build(self):
        self.assertEqual(self.decision(baseline=None)["mode"], "full")
        self.assertEqual(self.decision(artifacts_confirmed=False)["mode"], "full")
        self.assertEqual(self.decision(abi_confirmed=False)["mode"], "full")

    def test_missing_commit_is_full_not_empty_diff(self):
        self.assertEqual(self.decision(baseline="1" * 40)["mode"], "full")

    def test_unchanged_tree_can_reuse_confirmed_artifacts(self):
        self.assertEqual(self.decision()["mode"], "skip-kernels")

    def test_python_patch_in_working_tree_is_included(self):
        self.write("vllm_ascend/worker.py", "VALUE = 2\n")
        result = self.decision()
        self.assertEqual(result["mode"], "skip-kernels")
        self.assertEqual(result["changed_paths"], ["vllm_ascend/worker.py"])

    def test_untracked_native_file_forces_compile(self):
        self.write("csrc/new_kernel.cpp", "// new\n")
        self.assertEqual(self.decision()["mode"], "full")

    def test_staged_native_file_forces_compile(self):
        self.write("csrc/kernel.cpp", "// changed\n")
        self.git("add", "csrc/kernel.cpp")
        self.assertEqual(self.decision()["mode"], "full")

    def test_full_history_diff_not_just_last_commit(self):
        self.write("csrc/kernel.cpp", "// changed\n")
        self.git("add", ".")
        self.commit()
        self.write("vllm_ascend/worker.py", "VALUE = 3\n")
        self.git("add", ".")
        self.commit()
        self.assertEqual(self.decision()["mode"], "full")

    def test_python_build_script_requires_compile(self):
        self.write("setup.py", "# packaging changed\n")
        self.assertEqual(self.decision()["mode"], "full")

    def test_rename_of_native_file_to_python_not_misclassified(self):
        self.git("mv", "csrc/kernel.cpp", "vllm_ascend/generated.py")
        result = self.decision()
        self.assertEqual(result["mode"], "full")
        self.assertIn("csrc/kernel.cpp", result["changed_paths"])

    def test_generator_python_requires_compile(self):
        self.write("vllm_ascend/codegen/generate.py", "# generation logic\n")
        self.assertEqual(self.decision()["mode"], "full")


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        module = self.root / "vllm"
        module.mkdir()
        (module / "__init__.py").write_text('__version__ = "1.0"\n', encoding="utf-8")
        metadata = self.root / "vllm-1.0.dist-info"
        metadata.mkdir()
        (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: vllm\nVersion: 1.0\n", encoding="utf-8")
        self.direct = {"url": self.root.as_uri(), "dir_info": {"editable": True}}
        (metadata / "direct_url.json").write_text(json.dumps(self.direct), encoding="utf-8")
        env_patch = patch.dict(os.environ, {"PYTHONPATH": str(self.root), "PYTHONDONTWRITEBYTECODE": "1"})
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_fresh_process_reports_version_and_source(self):
        result = verify({"vllm": self.root})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["packages"]["vllm"]["module_version"], "1.0")

    def test_wrong_editable_checkout_rejected(self):
        result = verify({"vllm": self.root / "other"})
        self.assertFalse(result["ok"])

    def test_missing_module_version_is_visible_failure(self):
        (self.root / "vllm/__init__.py").write_text("# missing version\n", encoding="utf-8")
        self.assertFalse(verify({"vllm": self.root})["ok"])

    def test_native_import_failure_not_hidden_by_package_import(self):
        result = verify({"vllm": self.root}, ["does_not_exist_native_fixture"])
        self.assertFalse(result["ok"])
        self.assertTrue(result["packages"]["vllm"]["ok"])

    def test_non_npu_platform_not_success(self):
        (self.root / "vllm/platforms.py").write_text('class Platform:\n    device_type = "cpu"\ncurrent_platform = Platform()\n', encoding="utf-8")
        self.assertFalse(verify({"vllm": self.root}, platform=True)["ok"])

    def test_import_error_is_recorded(self):
        (self.root / "vllm/__init__.py").write_text('raise RuntimeError("incompatible API")\n', encoding="utf-8")
        result = verify({"vllm": self.root})
        self.assertFalse(result["ok"])
        self.assertIn("incompatible API", result["packages"]["vllm"]["error"])

    def test_timeout_not_reported_as_success(self):
        (self.root / "vllm/__init__.py").write_text('import time\ntime.sleep(10)\n', encoding="utf-8")
        self.assertFalse(verify({"vllm": self.root}, timeout=0.1)["ok"])

    def test_non_editable_package_rejected_even_if_import_path_matches(self):
        item = {"ok": True, "module_file": str(self.root / "vllm/__init__.py"),
                "direct_url": {"url": self.root.as_uri(), "dir_info": {"editable": False}}}
        self.assertIn("Install is not recorded as editable", check_source(item, self.root))


if __name__ == "__main__":
    unittest.main()
