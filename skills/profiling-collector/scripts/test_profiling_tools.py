from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from capture_window import capture, control_one, post, validate_targets
from load_plan import build_plan
from profiler import original_directory


class LoadTests(unittest.TestCase):
    def test_default_and_partial_override(self):
        plan = build_plan({}, 1, "PD")
        self.assertEqual(plan["case"]["data_num"], 16)
        self.assertEqual(plan["case"]["input_len"], 16384)
        self.assertIn("--prefix_test", plan["argv"])
        plan = build_plan({"input_len": "128k"}, 1, "PD")
        self.assertEqual(plan["case"]["input_len"], 131072)
        self.assertEqual(plan["case"]["output_len"], 1024)

    def test_requested_directory_format_and_count(self):
        plan = build_plan({"input_len": "32k", "output_len": 1, "prefix_percent": 0, "concurrency": 8}, 1, "P")
        self.assertEqual(plan["directory_name"], "profiling_P_input_32k_output_1_prefixcachehit_0_concurrency_8_interval1s")
        self.assertEqual(plan["case"]["data_num"], 32)
        self.assertIn("0%", plan["argv"])

    def test_instance_names_and_fractional_duration(self):
        first = build_plan({}, 0.5, "D", "d_01")
        second = build_plan({}, 0.5, "D", "d_02")
        self.assertNotEqual(first["directory_name"], second["directory_name"])
        self.assertTrue(first["directory_name"].endswith("interval0.5s_d_01"))

    def test_invalid_load_cannot_create_command(self):
        for overrides in ({"data_num": 999}, {"concurrency": True}, {"input_len": "1; echo x"},
                          {"prefix_percent": 101}, {"request_rate": float("inf")}, {"prefix_test": "false"}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                build_plan(overrides, 1, "P")
        for duration in (0, -1, float("nan"), float("inf")):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                build_plan({}, duration, "P")

    def test_shell_path_is_quoted_without_execution(self):
        import shlex
        plan = build_plan({}, 1, "PD", wrapper="/tools/x y/aisbench_test.py")
        self.assertEqual(shlex.split(plan["container_command"]), plan["argv"])


class CaptureTests(unittest.TestCase):
    target = {"id": "p_01", "base_url": "http://p-host:8000"}

    def test_timing_subtracts_start_latency(self):
        cancel = Mock()
        cancel.is_set.return_value = False
        with patch("capture_window.time.monotonic", side_effect=[10, 10.04, 10.06]):
            record = control_one(self.target, 0.06, 1, 1, cancel, lambda *args: 200)
        self.assertAlmostEqual(cancel.wait.call_args.args[0], 0.02)
        self.assertTrue(record["control_ok"])
        self.assertAlmostEqual(record["request_interval_seconds"], 0.06)

    def test_start_timeout_still_stops(self):
        calls = []
        def request(target, action, timeout):
            calls.append(action)
            if action == "start_profile":
                raise TimeoutError()
            return 200
        record = control_one(self.target, 1, 1, 1, threading.Event(), request)
        self.assertEqual(calls, ["start_profile", "stop_profile"])
        self.assertTrue(record["stop_ok"])
        self.assertFalse(record["control_ok"])

    def test_definitive_start_rejection_does_not_stop(self):
        calls = []
        def request(target, action, timeout):
            calls.append(action)
            raise HTTPError(target["base_url"], 403, "Forbidden", {}, None)
        record = control_one(self.target, 1, 1, 1, threading.Event(), request)
        self.assertEqual(calls, ["start_profile"])
        self.assertFalse(record["control_ok"])

    def test_partial_server_start_failure_stops(self):
        def request(target, action, timeout):
            if action == "start_profile":
                raise HTTPError(target["base_url"], 500, "Failure", {}, None)
            return 200
        record = control_one(self.target, 1, 1, 1, threading.Event(), request)
        self.assertTrue(record["stop_ok"])
        self.assertFalse(record["control_ok"])

    def test_stop_failure_not_reported_success(self):
        def request(target, action, timeout):
            if action == "stop_profile":
                raise TimeoutError()
            return 200
        record = control_one(self.target, 0.001, 1, 1, threading.Event(), request)
        self.assertFalse(record["control_ok"])
        self.assertEqual(record["stop_error"], "TimeoutError")

    def test_cancel_after_start_cleans_up(self):
        cancel = threading.Event()
        def request(target, action, timeout):
            if action == "start_profile":
                cancel.set()
            return 200
        record = control_one(self.target, 30, 1, 1, cancel, request)
        self.assertTrue(record["interrupted"])
        self.assertTrue(record["stop_ok"])
        self.assertLess(record["request_interval_seconds"], 1)

    def test_cancel_before_start_issues_no_requests(self):
        cancel = threading.Event()
        cancel.set()
        def request(*args):
            self.fail("request sent despite prior cancellation")
        result = capture([self.target], 1, 1, 1, cancel, request)
        self.assertFalse(result["control_ok"])
        self.assertIsNone(result["start_spread_seconds"])

    def test_parallel_instances_all_receive_cleanup(self):
        targets = [self.target, {"id": "d_01", "base_url": "http://d-host:8000"}]
        barrier = threading.Barrier(2)
        stopped = []
        def request(target, action, timeout):
            if action == "start_profile":
                barrier.wait(timeout=2)  # Serial dispatch would fail here.
                if target["id"] == "p_01":
                    raise TimeoutError()
            else:
                stopped.append(target["id"])
            return 200
        result = capture(targets, 0.01, 1, 1, threading.Event(), request)
        self.assertCountEqual(stopped, ["p_01", "d_01"])
        self.assertFalse(result["control_ok"])
        self.assertTrue(result["targets"][1]["control_ok"])

    def test_invalid_or_duplicate_target_fails_before_network(self):
        for targets in ([], [self.target, self.target], [{"id": "a", "base_url": "http://user:pass@host"}],
                        [{"id": "a", "base_url": "https://host?token=secret"}],
                        [{"id": "a", "base_url": "http://host"}, {"id": "b", "base_url": "http://HOST:80/"}]):
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                validate_targets(targets)


class HttpTests(unittest.TestCase):
    def test_real_post_and_redirect_not_followed(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(self.path)
                self.send_response(302 if self.path == "/redirect/start_profile" else 200)
                if self.path == "/redirect/start_profile":
                    self.send_header("Location", "/unexpected")
                self.end_headers()
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
                self.assertEqual(post({"base_url": base}, "start_profile", 1), 200)
                with self.assertRaises(HTTPError):
                    post({"base_url": base + "/redirect"}, "start_profile", 1)
            self.assertEqual(received, ["/start_profile", "/redirect/start_profile"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class ParserTests(unittest.TestCase):
    def test_empty_directory_not_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                original_directory(temp)
            Path(temp, "raw.data").write_bytes(b"data")
            self.assertEqual(original_directory(temp), Path(temp))


if __name__ == "__main__":
    unittest.main()
