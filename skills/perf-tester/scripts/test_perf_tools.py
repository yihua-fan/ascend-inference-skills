"""Behavioral checks for capacity, measurement validity, and acceptance rules."""
import copy
import unittest
from pathlib import Path

import perf_tools as perf

ASSETS = Path(__file__).resolve().parents[1] / 'assets'


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.session = perf.load(ASSETS / 'session.example.json')
        self.evidence = perf.load(ASSETS / 'evidence.example.json')
        self.p = perf.get_case(self.session, 'p16')
        self.d = perf.get_case(self.session, 'd16')
        self.pd = perf.get_case(self.session, 'pd16')
        perf.validate(self.session)

    def non_p_evidence(self, case):
        evidence = copy.deepcopy(self.evidence)
        evidence['case_id'] = case['id']
        for run in evidence['final_runs']:
            run['mode'] = 'stable_stage'
            run['prefix_caching'] = True
            run['steady_state_valid'] = True
            run['parameters']['request_rate'] = 0
            run['metrics']['tpot_ms'] = 15
            run['metrics']['tpot_mean_ms'] = 15
            run['metrics']['itl_ms'] = 14
        return evidence

    def test_valid_fixture(self):
        result = perf.assess(self.session, self.p, self.evidence)
        self.assertEqual(result['status'], 'PASS')
        self.assertIsNone(result['acceptance']['ratio'])

    def test_table_separates_command_values_from_results(self):
        run = self.evidence['final_runs'][1]
        run['metrics'].update(data_num=999, concurrency=999, request_rate=999,
                              system_concurrency=2.4, qps=0.75)
        report = perf.report_table(self.p, run)
        row = report['report_row']
        self.assertEqual(row['data_num'], 16)
        self.assertEqual(row['concurrency'], 4)
        self.assertEqual(row['request_rate'], 0.8)
        self.assertEqual(row['system_concurrency'], 2.4)
        self.assertEqual(row['qps'], 0.75)

    def test_report_mean_is_independent_of_percentile(self):
        self.p['statistic'] = 'p99'
        for run in self.evidence['final_runs']:
            run['statistic'] = 'p99'
            run['metrics']['ttft_ms'] = 4500
            run['metrics']['ttft_mean_ms'] = 3000
        result = perf.assess(self.session, self.p, self.evidence)
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual(result['report_row']['ttft_mean_ms'], 3000)

    def test_missing_measurements_are_not_inferred(self):
        run = self.evidence['final_runs'][1]
        for key in ('system_concurrency', 'ttft_mean_ms', 'input_tps', 'output_tps'):
            run['metrics'].pop(key)
        report = perf.report_table(self.p, run)
        for key in ('system_concurrency', 'ttft_mean_ms', 'input_tps', 'input_tps_per_device'):
            self.assertIsNone(report['report_row'][key])
            self.assertIn(key, report['report_notes'])

    def test_per_card_values_override_tool_device_normalization(self):
        run = self.evidence['final_runs'][1]
        run['metrics'].update(input_tps=2000, input_tps_per_device=123,
                              output_tps=100, output_tps_per_device=7)
        result = perf.assess(self.session, self.p, self.evidence)
        self.assertEqual(result['report_row']['input_tps_per_device'], 250)
        self.assertEqual(result['report_row']['output_tps_per_device'], '/')
        self.assertEqual(result['report_calculations']['input_tps_per_device']['card_count'], 8)

    def test_a3_example_and_pd_role_denominators(self):
        run = self.evidence['final_runs'][1]
        run['metrics'].update(input_tps=1600, output_tps=320)
        run['device_accounting']['D'].update(card_count=16, parallelism='TP4DP8EP32',
            basis='测试夹具：32 个参与设备映射至 16 张物理卡，EP 不额外计卡')
        for case, expected in ((self.p, (200, '/')), (self.d, ('/', 20)),
                               (self.pd, (200, 20))):
            with self.subTest(scenario=case['scenario']):
                row = perf.report_table(case, run)['report_row']
                self.assertEqual((row['input_tps_per_device'], row['output_tps_per_device']), expected)

    def test_no_hardware_generation_default(self):
        run = self.evidence['final_runs'][1]
        run['metrics']['input_tps'] = 1600
        # Arbitrary verified test mapping, not an assertion about A5 hardware.
        run['device_accounting']['P'].update(hardware='A5 fictitious test mapping', card_count=16,
            basis='测试专用映射：16 张不同物理卡，不代表真实 A5 规格')
        self.session['environment']['npu_count'] = 999
        result = perf.assess(self.session, self.p, self.evidence)
        self.assertEqual(result['report_row']['input_tps_per_device'], 100)

    def test_missing_or_unverified_card_mapping_does_not_use_raw_value(self):
        run = self.evidence['final_runs'][1]
        run['metrics']['input_tps_per_device'] = 123
        for accounting in ({}, {'P': {'verified': False, 'card_count': 8}}, None):
            with self.subTest(accounting=accounting):
                run['device_accounting'] = accounting
                result = perf.report_table(self.p, run)
                self.assertIsNone(result['report_row']['input_tps_per_device'])
                self.assertIn('请补充', result['report_notes']['input_tps_per_device'])

    def test_pd_missing_d_count_keeps_verified_p_calculation(self):
        run = self.evidence['final_runs'][1]
        run['device_accounting'].pop('D')
        result = perf.report_table(self.pd, run)
        self.assertIsNotNone(result['report_row']['input_tps_per_device'])
        self.assertIsNone(result['report_row']['output_tps_per_device'])

    def test_invalid_card_counts_rejected(self):
        run = self.evidence['final_runs'][1]
        for count in (0, -1, 1.5, True, float('nan'), float('inf')):
            with self.subTest(count=count), self.assertRaises(ValueError):
                run['device_accounting']['P']['card_count'] = count
                perf.report_table(self.p, run)

    def test_verified_card_count_requires_traceable_evidence(self):
        run = self.evidence['final_runs'][1]
        run['device_accounting']['P']['mapping_evidence'] = ''
        with self.assertRaises(ValueError):
            perf.report_table(self.p, run)

    def test_zero_measured_throughput_stays_zero(self):
        run = self.evidence['final_runs'][1]
        run['metrics'].update(input_tps=0, output_tps=0)
        row = perf.report_table(self.pd, run)['report_row']
        self.assertEqual(row['input_tps_per_device'], 0)
        self.assertEqual(row['output_tps_per_device'], 0)

    def test_scenario_slashes_override_measured_values_without_mutating_evidence(self):
        run = self.non_p_evidence(self.d)['final_runs'][1]
        run.update(speculative_enabled=True, expected_decode_instances=['d1'],
                   speculative_counters=[dict(instance='d1', same_process_window_verified=True,
                       accepted_start=0, accepted_end=8, drafted_start=0, drafted_end=10)])
        original = copy.deepcopy(run)
        for case, hidden in (
                (self.p, {'tpot_mean_ms', 'itl_ms', 'acceptance_ratio', 'output_tps', 'output_tps_per_device'}),
                (self.d, {'ttft_mean_ms', 'qps', 'input_tps', 'input_tps_per_device'}),
                (self.pd, set())):
            with self.subTest(scenario=case['scenario']):
                result = perf.report_table(case, run)
                cells = [cell.strip() for cell in result['report_table_md'].splitlines()[2].strip('|').split('|')]
                self.assertEqual(set(result['report_not_applicable']), hidden)
                self.assertEqual(cells.count('/'), len(hidden))
                for (_, key), cell in zip(perf.REPORT_COLUMNS, cells):
                    if key in hidden:
                        self.assertEqual(result['report_row'][key], '/')
                        self.assertEqual(cell, '/')
                        self.assertNotIn(key, result['report_notes'])
                        self.assertNotIn(key, result['report_missing_metrics'])
                        self.assertNotIn(key, result['report_calculations'])
                    elif key == 'acceptance_ratio':
                        self.assertEqual(result['report_row'][key], 0.8)
                        self.assertEqual(cell, '0.8')
                    else:
                        self.assertIsInstance(result['report_row'][key], (int, float))
        self.assertEqual(run, original)

    def test_scenario_slashes_are_not_reported_as_missing_measurements(self):
        run = self.evidence['final_runs'][1]
        run['metrics'] = {}
        run['device_accounting'] = {}
        for case in (self.p, self.d):
            result = perf.report_table(case, run)
            for key in result['report_not_applicable']:
                self.assertEqual(result['report_row'][key], '/')
                self.assertNotIn(key, result['report_missing_metrics'])
                self.assertNotIn(key, result['report_notes'])
            self.assertIsNone(result['report_row']['system_concurrency'])
            self.assertIn('system_concurrency', result['report_missing_metrics'])

    def test_report_uses_selected_iteration_and_exact_columns(self):
        result = perf.assess(self.session, self.p, self.evidence)
        self.assertEqual(result['report_row']['ttft_mean_ms'], 3000)
        lines = result['report_table_md'].splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(all(len(line.strip('|').split('|')) == 13 for line in lines))
        self.assertTrue(lines[0].startswith('| \\*总请求数 | 最大并发数 | 系统并发数 |'))

    def test_report_rejects_nonfinite_measured_values(self):
        for value in (-1, float('nan'), float('inf'), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.evidence['final_runs'][1]['metrics']['input_tps'] = value
                perf.assess(self.session, self.p, self.evidence)

    def test_rate_zero_is_preserved_in_table(self):
        run = self.evidence['final_runs'][1]
        run['parameters']['request_rate'] = 0
        self.assertEqual(perf.report_table(self.p, run)['report_row']['request_rate'], 0)

    def test_intake_lists_all_primary_missing_inputs(self):
        result = perf.intake({})
        self.assertEqual(result['status'], 'NEEDS_INPUT')
        self.assertEqual(len(result['missing_inputs']), 4)
        self.assertIn('请补充', result['prompt'])

    def test_intake_preserves_zero_cache_and_discoverable_fields(self):
        for key in ('model', 'tool', 'environment', 'budget', 'schema_version', 'endpoint'):
            self.session.pop(key)
        before = copy.deepcopy(self.session)
        result = perf.intake(self.session)
        self.assertEqual(result['status'], 'READY')
        self.assertEqual(self.session, before)

    def test_intake_prompts_only_missing_details(self):
        self.session['deployments'][0].pop('script')
        self.pd['limits'].pop('tpot_ms')
        result = perf.intake(self.session)
        self.assertEqual(result['missing_inputs'], ['deployments[0].script', 'cases[2].limits.tpot_ms'])

    def test_execution_requires_discovered_valid_endpoint(self):
        for endpoint in (None, '', 'http://192.0.2.10', 'http://192.0.2.10:abc',
                         'http://192.0.2.10:99999', 'http://192.0.2.10:0',
                         'http://0.0.0.0:8000', 'http://[::]:8000', 'ftp://192.0.2.10:8000'):
            with self.subTest(endpoint=endpoint):
                self.session['endpoint'] = endpoint
                self.assertEqual(perf.intake(self.session)['status'], 'READY')
                with self.assertRaises(ValueError):
                    perf.validate(self.session)

    def test_minimal_input_enters_discovery_not_execution(self):
        minimal = perf.load(ASSETS / 'input.example.json')
        original = copy.deepcopy(minimal)
        result = perf.intake(minimal)
        self.assertEqual(result['status'], 'READY')
        self.assertEqual(result['defaults_applied'], {
            'cases[0].id': 'case-001', 'cases[0].prefix_num': 1, 'cases[0].statistic': 'mean'})
        self.assertEqual(minimal, original)
        with self.assertRaises(ValueError):
            perf.validate(minimal | {'schema_version': 1})

    def test_case_defaults_preserve_explicit_choices_and_unique_ids(self):
        source = {'cases': [{'id': 'case-001', 'prefix_num': 4, 'statistic': 'p99'}, {}, {}]}
        normalized = perf.normalize_session(source)
        self.assertEqual([c['id'] for c in normalized['cases']], ['case-001', 'case-002', 'case-003'])
        self.assertEqual(normalized['cases'][0], source['cases'][0])
        self.assertEqual(normalized['cases'][1]['prefix_num'], 1)
        self.assertEqual(source['cases'][1], {})

    def test_validate_returns_normalized_session_for_plan(self):
        self.session['cases'] = [self.p]
        for key in ('id', 'prefix_num', 'statistic'):
            self.p.pop(key)
        normalized = perf.validate(self.session)
        case = perf.get_case(normalized, 'case-001')
        self.assertEqual(case['statistic'], 'mean')
        self.assertEqual(perf.plan(normalized, case, 4, 0)['case_id'], 'case-001')
        self.assertNotIn('id', self.p)

    def test_discovered_deployment_location_still_required(self):
        self.session['deployments'][0].pop('location')
        self.assertEqual(perf.intake(self.session)['status'], 'READY')
        with self.assertRaises(ValueError):
            perf.validate(self.session)

    def test_container_is_required_user_input(self):
        for value in (None, '', '   ', 123):
            with self.subTest(container=value):
                session = copy.deepcopy(self.session)
                if value is None:
                    session.pop('container')
                else:
                    session['container'] = value
                result = perf.intake(session)
                self.assertEqual(result['status'], 'NEEDS_INPUT')
                self.assertEqual(len(result['missing_inputs']), 1)
                self.assertIn('容器名称', result['missing_inputs'][0])
                self.assertIn('由用户指定', result['prompt'])
                with self.assertRaises(ValueError):
                    perf.validate(session)

    def test_npu_count_only_required_when_tool_uses_it(self):
        self.session['environment'].pop('npu_count')
        normalized = perf.validate(self.session)
        self.assertNotIn('--npu_num', perf.plan(normalized, self.p, 4, 0)['argv'])
        self.session['tool']['supports_npu_num'] = True
        with self.assertRaises(ValueError):
            perf.validate(self.session)

    def test_incomplete_input_reports_actionable_error(self):
        with self.assertRaisesRegex(ValueError, '请补充'):
            perf.validate({})

    def test_latency_is_strict(self):
        self.evidence['final_runs'][1]['metrics']['ttft_ms'] = 4000
        self.assertEqual(perf.assess(self.session, self.p, self.evidence)['status'], 'FAIL')

    def test_capacity_uses_actual_dp(self):
        planned = perf.plan(self.session, self.d, 60, 0)
        self.assertEqual(planned['theoretical_capacity'], 60)
        self.assertEqual(planned['aligned_capacity'], 60)
        self.assertEqual(planned['data_num'], 240)
        with self.assertRaises(ValueError):
            perf.plan(self.session, self.d, 64, 0)
        with self.assertRaises(ValueError):
            perf.plan(self.session, self.d, 6, 0)
        self.assertEqual(perf.plan(self.session, self.d, 3, 0)['concurrency'], 3)

    def test_p_not_constrained_by_d_kv(self):
        self.assertIsNone(perf.plan(self.session, self.p, 99, 0)['theoretical_capacity'])

    def test_d_rate_must_be_zero(self):
        with self.assertRaises(ValueError):
            perf.plan(self.session, self.d, 4, 0.5)

    def test_reset_and_prefix_requirements(self):
        p = perf.plan(self.session, self.p, 4, 0)
        d = perf.plan(self.session, self.d, 4, 0)
        self.assertTrue(p['reset_required'])
        self.assertFalse(p['required_prefix_caching'])
        self.assertFalse(d['reset_required'])
        self.assertTrue(d['required_prefix_caching'])
        self.evidence['final_runs'][1]['reset_ok'] = False
        self.assertEqual(perf.assess(self.session, self.p, self.evidence)['status'], 'INVALID')

    def test_stable_stage_missing_invalid(self):
        evidence = self.non_p_evidence(self.d)
        evidence['final_runs'][1]['steady_state_valid'] = False
        self.assertEqual(perf.assess(self.session, self.d, evidence)['status'], 'INVALID')

    def test_missing_metric_invalid(self):
        self.evidence['final_runs'][1]['metrics']['ttft_ms'] = None
        self.assertEqual(perf.assess(self.session, self.p, self.evidence)['status'], 'INVALID')

    def test_nan_and_bool_rejected(self):
        for value in (float('nan'), float('inf'), True, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                perf.plan(self.session, self.p, 4, value)

    def test_first_run_cannot_be_selected(self):
        self.evidence['selected_iteration'] = 1
        with self.assertRaises(ValueError):
            perf.assess(self.session, self.p, self.evidence)

    def test_changed_parameters_are_not_retests(self):
        self.evidence['final_runs'][1]['parameters']['request_rate'] = 0.9
        with self.assertRaises(ValueError):
            perf.assess(self.session, self.p, self.evidence)

    def test_third_run_requires_reason_and_preserves_failure(self):
        third = copy.deepcopy(self.evidence['final_runs'][1])
        third['iteration'] = 3
        self.evidence['final_runs'][1]['metrics']['ttft_ms'] = 5000
        self.evidence['final_runs'].append(third)
        self.evidence['selected_iteration'] = 3
        with self.assertRaises(ValueError):
            perf.assess(self.session, self.p, self.evidence)
        self.evidence['third_run_reason'] = '第二遍出现波动，按预算增加一次复核'
        result = perf.assess(self.session, self.p, self.evidence)
        self.assertEqual(result['status'], 'PASS')
        self.assertFalse(result['final_runs'][1]['latency']['ttft_ms'])
        self.assertIn('不代表稳定通过', result['repeat_warning'])

    def test_pd_exact_five_percent_passes(self):
        evidence = self.non_p_evidence(self.pd)
        metrics = evidence['final_runs'][1]['metrics']
        metrics['ttft_ms'], metrics['qps'] = 3150, 0.76
        result = perf.assess(self.session, self.pd, evidence, self.evidence)
        self.assertEqual(result['status'], 'PASS')
        self.assertAlmostEqual(result['pd_comparison']['ttft_degradation_pct'], 5)
        metrics['ttft_ms'] = 3150.01
        self.assertEqual(perf.assess(self.session, self.pd, evidence, self.evidence)['status'], 'FAIL')

    def test_pd_improvement_is_not_absolute_error_failure(self):
        evidence = self.non_p_evidence(self.pd)
        evidence['final_runs'][1]['metrics'].update(ttft_ms=2500, qps=1.2)
        self.assertEqual(perf.assess(self.session, self.pd, evidence, self.evidence)['status'], 'PASS')

    def test_pd_missing_or_changed_baseline_pending(self):
        evidence = self.non_p_evidence(self.pd)
        self.assertEqual(perf.assess(self.session, self.pd, evidence)['status'], 'PENDING')
        for run in evidence['final_runs']:
            run['service_fingerprint'] = 'different-version'
        self.assertEqual(perf.assess(self.session, self.pd, evidence, self.evidence)['status'], 'PENDING')

    def test_cache_difference_requires_comparability_note(self):
        self.pd['prefix_num'] = 4
        evidence = self.non_p_evidence(self.pd)
        self.assertEqual(perf.assess(self.session, self.pd, evidence, self.evidence)['status'], 'PENDING')
        evidence['baseline_comparability_note'] = '已核实拓扑与预期前缀差异，模型推理参数一致'
        self.assertEqual(perf.assess(self.session, self.pd, evidence, self.evidence)['status'], 'PASS')

    def test_weighted_acceptance_and_reset_detection(self):
        run = {'speculative_enabled': True, 'expected_decode_instances': ['d1', 'd2'],
               'speculative_counters': [
                   {'instance': 'd1', 'same_process_window_verified': True,
                    'accepted_start': 0, 'accepted_end': 90, 'drafted_start': 0, 'drafted_end': 100},
                   {'instance': 'd2', 'same_process_window_verified': True,
                    'accepted_start': 0, 'accepted_end': 10, 'drafted_start': 0, 'drafted_end': 50}]}
        self.assertAlmostEqual(perf.acceptance(self.d, run)['ratio'], 100 / 150)
        run['speculative_counters'][0]['same_process_window_verified'] = False
        self.assertIsNone(perf.acceptance(self.d, run)['ratio'])
        run['speculative_counters'][0]['same_process_window_verified'] = True
        run['speculative_counters'][0]['accepted_start'] = 91
        self.assertIsNone(perf.acceptance(self.d, run)['ratio'])
        run['speculative_counters'].pop()
        self.assertIsNone(perf.acceptance(self.d, run)['ratio'])

    def test_zero_drafts_and_disabled_speculation(self):
        run = {'speculative_enabled': True, 'expected_decode_instances': ['d1'],
               'speculative_counters': [{'instance': 'd1', 'same_process_window_verified': True,
                                        'accepted_start': 0, 'accepted_end': 0,
                                        'drafted_start': 0, 'drafted_end': 0}]}
        self.assertIsNone(perf.acceptance(self.d, run)['ratio'])
        counter = run['speculative_counters'][0]
        counter['drafted_end'] = 10
        for accepted, expected in ((0, 0), (10, 1)):
            with self.subTest(accepted=accepted):
                counter['accepted_end'] = accepted
                self.assertEqual(perf.acceptance(self.d, run)['ratio'], expected)
        run['speculative_enabled'] = False
        self.assertIsNone(perf.acceptance(self.d, run)['ratio'])

    def test_cli_command_is_posix_quoted(self):
        import shlex
        self.session['tool']['script'] = 'bench with spaces;echo injection.py'
        p = perf.plan(self.session, self.p, 4, 0)
        self.assertEqual(shlex.split(p['container_command'].split(' && ', 1)[1]), p['argv'])

    def test_service_length_and_capacity_scope(self):
        self.session['environment']['max_model_len'] = 1024
        with self.assertRaises(ValueError):
            perf.validate(self.session)
        self.session['environment']['max_model_len'] = 32768
        self.session['environment']['kv_scope_verified'] = False
        with self.assertRaises(ValueError):
            perf.validate(self.session)

    def test_wrong_request_count_invalid(self):
        self.evidence['final_runs'][1]['successful_requests'] = 15
        self.assertEqual(perf.assess(self.session, self.p, self.evidence)['status'], 'INVALID')


if __name__ == '__main__':
    unittest.main()
