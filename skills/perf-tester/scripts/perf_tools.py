#!/usr/bin/env python3
"""Offline planning and evidence assessment; never connects to a service."""
import argparse
import copy
import json
import math
import shlex
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value, name, minimum=0, integer=False):
    require(type(value) in (int, float) and math.isfinite(value), f'{name}: 必须是有限数值')
    require(value >= minimum, f'{name}: 不能小于 {minimum}')
    if integer:
        require(type(value) is int, f'{name}: 必须是整数')
    return value


def nonempty(value, name):
    require(isinstance(value, str) and bool(value.strip()) and '\x00' not in value,
            f'{name}: 必须是非空字符串')
    return value


def load(path):
    with open(path, encoding='utf-8-sig') as stream:
        return json.load(stream)


def normalize_session(session):
    """Apply documented workload defaults without guessing environment facts."""
    result = copy.deepcopy(session)
    if not isinstance(result, dict):
        return result
    cases = result.get('cases')
    if isinstance(cases, list):
        used = {c['id'] for c in cases if isinstance(c, dict) and isinstance(c.get('id'), str)}
        next_id = 1
        for case in cases:
            if not isinstance(case, dict):
                continue
            if 'id' not in case:
                while f'case-{next_id:03}' in used:
                    next_id += 1
                case['id'] = f'case-{next_id:03}'
                used.add(case['id'])
            case.setdefault('prefix_num', 1)
            case.setdefault('statistic', 'mean')
    return result


def intake(session):
    """Collect user-facing omissions without requiring discoverable environment data."""
    require(isinstance(session, dict), '输入必须是 JSON 对象')
    missing = []

    def text_present(value):
        return isinstance(value, str) and bool(value.strip())

    ssh = session.get('ssh')
    if not isinstance(ssh, dict) or not text_present(ssh.get('target')):
        missing.append('SSH 机器信息（ssh.target：SSH 别名或 user@host）')
    if not text_present(session.get('container')):
        missing.append('已安装 aisbench 的测试容器名称（container，由用户指定）')
    deployments = session.get('deployments')
    if not isinstance(deployments, list) or not deployments:
        missing.append('部署脚本路径（deployments[].script；主机/容器位置可先自动定位）')
    else:
        for index, item in enumerate(deployments):
            if not isinstance(item, dict) or not text_present(item.get('script')):
                missing.append(f'deployments[{index}].script')
    cases = session.get('cases')
    if not isinstance(cases, list) or not cases:
        missing.append('性能 case（cases：场景、输入/输出长度、目标缓存比例、时延阈值）')
    else:
        for index, case in enumerate(cases):
            case = case if isinstance(case, dict) else {}
            for key in ('scenario', 'input_len', 'output_len', 'target_cache_pct'):
                value = case.get(key)
                if value is None or (isinstance(value, str) and not value.strip()):
                    missing.append(f'cases[{index}].{key}')
            limits = case.get('limits')
            required = {'P': ('ttft_ms',), 'D': ('tpot_ms',), 'PD': ('ttft_ms', 'tpot_ms')}.get(
                case.get('scenario'), ())
            if not isinstance(limits, dict) or not limits:
                missing.append(f'cases[{index}].limits（时延阈值，单位 ms）')
            else:
                for key in required:
                    if limits.get(key) is None or limits.get(key) == '':
                        missing.append(f'cases[{index}].limits.{key}')
    normalized = normalize_session(session)
    defaults = {}
    if isinstance(cases, list):
        for index, case in enumerate(cases):
            if isinstance(case, dict):
                for key in ('id', 'prefix_num', 'statistic'):
                    if key not in case:
                        defaults[f'cases[{index}].{key}'] = normalized['cases'][index][key]
    return {'status': 'NEEDS_INPUT' if missing else 'READY', 'missing_inputs': missing,
            'defaults_applied': defaults,
            'prompt': ('请补充以下输入；已提供的信息会保留：\n- ' + '\n- '.join(missing)) if missing else
                      '基础输入已齐备；核实用户指定的测试容器，通过 SSH 发现并核实服务入口及部署位置，再安装缺失封装和测试。',
            'notice': '未指定时采用单前缀和 mean，自动生成 case ID；在计划中明示。环境存在多个候选或查询失败时仅补问无法确定的信息。'}


def validate(session):
    session = normalize_session(session)
    collected = intake(session)
    require(not collected['missing_inputs'], collected['prompt'])
    require(session['schema_version'] == 1, 'schema_version 必须为 1')
    for key in ('model', 'container', 'endpoint'):
        nonempty(session.get(key), key + '（先核实目标信息）')
    try:
        url = urlsplit(session['endpoint'])
        endpoint_ok = (url.scheme in ('http', 'https') and url.hostname
                       and url.hostname not in ('0.0.0.0', '::')
                       and url.port is not None and url.port > 0)
    except ValueError:
        endpoint_ok = False
    require(endpoint_ok, 'endpoint 需为发现并验证的 HTTP(S) 可达地址和明确端口，不能使用通配监听地址')
    nonempty(session['ssh']['target'], 'ssh.target')
    require(bool(session['deployments']), '必须提供部署脚本路径')
    for item in session['deployments']:
        for key in ('ssh_target', 'location', 'script'):
            nonempty(item.get(key), 'deployments.' + key + '（先定位实际部署位置）')
        require(item['script'].startswith('/'), '部署脚本须为远程绝对路径')
    for key in ('workdir', 'python', 'script'):
        nonempty(session['tool'][key], 'tool.' + key)
    require(session['tool']['workdir'].startswith('/'), '工具 workdir 须为容器内绝对路径')
    require(type(session['tool']['supports_npu_num']) is bool, 'supports_npu_num 须为布尔值')
    env = session['environment']
    number(env['max_model_len'], 'max_model_len', 1, True)
    if session['tool']['supports_npu_num'] or env.get('npu_count') is not None:
        number(env.get('npu_count'), 'npu_count', 1, True)
    for key in ('max_exploration_runs', 'run_timeout_seconds', 'health_timeout_seconds'):
        number(session['budget'][key], key, 1, True)
    require(bool(session['cases']), 'cases 不能为空')
    ids = set()
    for case in session['cases']:
        cid = nonempty(case['id'], 'case.id')
        require(cid not in ids, 'case ID 重复')
        ids.add(cid)
        require(case['scenario'] in ('P', 'D', 'PD'), 'scenario 须为 P/D/PD')
        for key in ('input_len', 'output_len', 'prefix_num'):
            number(case[key], key, 1, True)
        number(case['target_cache_pct'], 'target_cache_pct')
        require(case['target_cache_pct'] <= 100, '缓存比例应在 0..100')
        require(case['input_len'] + case['output_len'] <= env['max_model_len'], '请求超出服务上下文上限')
        require(case['statistic'] in ('mean', 'p50', 'p90', 'p95', 'p99'), '不支持的时延统计量')
        needed = {'P': ('ttft_ms',), 'D': ('tpot_ms',), 'PD': ('ttft_ms', 'tpot_ms')}[case['scenario']]
        for key in needed:
            require(key in case['limits'], f'{cid} 缺少 {key} 阈值')
        require(set(case['limits']) <= {'ttft_ms', 'tpot_ms'}, '未知时延阈值字段')
        for key, value in case['limits'].items():
            number(value, key, 0.000000001)
        if case['scenario'] != 'P':
            number(env['decode_dp'], 'decode_dp', 1, True)
            number(env['kv_tokens_per_dp'], 'kv_tokens_per_dp', 1, True)
            require(env['kv_scope_verified'] is True, '需确认同构单 DP KV 容量口径')
    for case in session['cases']:
        bid = case.get('p_baseline_id')
        if bid:
            require(bid in ids, 'p_baseline_id 必须引用本 session 中定义的 case')
            baseline = get_case(session, bid)
            require(baseline['scenario'] == 'P' and baseline['input_len'] == case['input_len'],
                    '纯 P 基准场景或输入长度不匹配')
    return session


def get_case(session, case_id):
    for case in session['cases']:
        if case['id'] == case_id:
            return case
    raise ValueError('未知 case: ' + case_id)


def plan(session, case, concurrency, rate):
    number(concurrency, 'concurrency', 1, True)
    number(rate, 'request_rate')
    env, tool = session['environment'], session['tool']
    capacity = aligned = None
    if case['scenario'] != 'P':
        dp = env['decode_dp']
        capacity = env['kv_tokens_per_dp'] * dp // (case['input_len'] + case['output_len'])
        aligned = capacity if capacity <= dp else capacity // dp * dp
        require(concurrency <= capacity, '并发超过 KV 理论上限')
        require(concurrency <= dp or concurrency % dp == 0, '并发大于 DP 时须对齐实际 DP')
    if case['scenario'] == 'D':
        require(rate == 0, '纯 D 必须 request_rate=0')
    args = [tool['python'], tool['script'], '--input_len', str(case['input_len']),
            '--output_len', str(case['output_len']), '--data_num', str(concurrency * 4),
            '--concurrency', str(concurrency), '--request_rate', str(rate),
            '--dataset_type', 'prefix_cache', '--repeat_rate', f"{case['target_cache_pct']:g}%",
            '--prefix_num', str(case['prefix_num']), '--prefix_test']
    if tool['supports_npu_num']:
        args += ['--npu_num', str(env['npu_count'])]
    return {
        'case_id': case['id'], 'mode': 'default_perf' if case['scenario'] == 'P' else 'stable_stage',
        'required_prefix_caching': not (case['scenario'] == 'P' and case['target_cache_pct'] == 0),
        'reset_required': case['target_cache_pct'] != 100,
        'theoretical_capacity': capacity, 'aligned_capacity': aligned,
        'concurrency': concurrency, 'data_num': concurrency * 4, 'request_rate': rate,
        'argv': args, 'container_command': 'cd ' + shlex.quote(tool['workdir']) + ' && ' + shlex.join(args),
        'endpoint_to_verify_in_tool_config': session['endpoint'],
        'notice': '只生成计划；执行前核实实际封装接口、服务地址、配置生效和缓存前提。',
    }


def acceptance(case, run):
    if case['scenario'] == 'P':
        return {'percent': None, 'reason': '纯 P 采信率不适用'}
    if run.get('speculative_enabled') is not True:
        return {'percent': None, 'reason': '未启用或未确认投机解码'}
    rows = run.get('speculative_counters') or []
    expected = run.get('expected_decode_instances') or []
    if not expected or len(set(expected)) != len(expected):
        return {'percent': None, 'reason': '缺少唯一 D 实例清单'}
    names = [row['instance'] for row in rows]
    if len(set(names)) != len(names) or set(names) != set(expected):
        return {'percent': None, 'reason': 'D 实例缺失或重复'}
    accepted = drafted = 0
    for row in rows:
        if row.get('same_process_window_verified') is not True:
            return {'percent': None, 'reason': '窗口内进程身份未确认或发生重启'}
        for key in ('accepted_start', 'accepted_end', 'drafted_start', 'drafted_end'):
            number(row[key], key, 0, True)
        a = row['accepted_end'] - row['accepted_start']
        d = row['drafted_end'] - row['drafted_start']
        if a < 0 or d < 0 or a > d:
            return {'percent': None, 'reason': '计数器重置或增量不合法'}
        accepted += a
        drafted += d
    return {'percent': accepted / drafted * 100 if drafted else None,
            'accepted_delta': accepted, 'drafted_delta': drafted,
            'reason': '全部 D 实例同窗口加权差分' if drafted else 'drafted 分母为零'}


REPORT_COLUMNS = (
    ('*总请求数', 'data_num'),
    ('最大并发数', 'concurrency'),
    ('系统并发数', 'system_concurrency'),
    ('请求频率(req/s)', 'request_rate'),
    ('*TTFT平均(ms)', 'ttft_mean_ms'),
    ('*QPS', 'qps'),
    ('*TPOT平均(ms)', 'tpot_mean_ms'),
    ('ITL', 'itl_ms'),
    ('采信率', 'acceptance_pct'),
    ('*输入吞吐(tps)', 'input_tps'),
    ('*单卡输入吞吐(tps)', 'input_tps_per_device'),
    ('*输出吞吐(tps)', 'output_tps'),
    ('*单卡输出吞吐(tps)', 'output_tps_per_device'),
)

REPORT_NOT_APPLICABLE = {
    'P': {'tpot_mean_ms', 'itl_ms', 'acceptance_pct', 'output_tps', 'output_tps_per_device'},
    'D': {'ttft_mean_ms', 'qps', 'input_tps', 'input_tps_per_device'},
    'PD': set(),
}


def per_card_throughput(case, run):
    """Divide measured throughput by verified physical cards for the relevant role."""
    scenario = case['scenario']
    require(scenario in ('P', 'D', 'PD'), 'scenario 须为 P/D/PD')
    accounting = run.get('device_accounting') or {}
    require(isinstance(accounting, dict), 'device_accounting 必须是角色到计卡依据的映射')
    values, notes, calculations = {}, {}, {}
    for direction in ('input', 'output'):
        key, total_key = direction + '_tps_per_device', direction + '_tps'
        role = ('P' if direction == 'input' else 'D') if scenario == 'PD' else scenario
        item = accounting.get(role)
        values[key] = None
        if key in REPORT_NOT_APPLICABLE[scenario]:
            continue
        if not isinstance(item, dict) or item.get('verified') is not True:
            notes[key] = f'{role} 侧物理卡数未核实；请补充部署并行配置及设备到物理卡映射，不能默认每卡 2 个设备'
            continue
        count = number(item['card_count'], role + '.card_count', 1, True)
        for field in ('hardware', 'parallelism', 'deployment_evidence', 'mapping_evidence', 'basis'):
            nonempty(item[field], role + '.' + field)
        total = run['metrics'].get(total_key)
        if total is None:
            notes[key] = f'缺少该轮实测 {total_key}，无法计算单卡吞吐'
            continue
        number(total, total_key)
        values[key] = total / count
        calculations[key] = {**item, 'role': role, 'total_tps': total,
                             'formula': f'{total} / {count} = {values[key]} token/s/物理卡'}
    return values, notes, calculations


def report_table(case, run):
    """Keep command settings, measurements and evidence-based derivations separate."""
    params, metrics = run['parameters'], run['metrics']
    rate = acceptance(case, run)
    values = {key: params[key] for key in ('data_num', 'concurrency', 'request_rate')}
    per_card, card_notes, calculations = per_card_throughput(case, run)
    values.update(per_card)
    for _, key in REPORT_COLUMNS:
        if key not in values:
            values[key] = rate['percent'] if key == 'acceptance_pct' else metrics.get(key)
    not_applicable = REPORT_NOT_APPLICABLE[case['scenario']]
    for key in not_applicable:
        values[key] = '/'
    missing, notes = [], {}
    metric_notes = run.get('metric_notes', {})
    require(isinstance(metric_notes, dict), 'metric_notes 必须是字段到原因的映射')
    cells = []
    for label, key in REPORT_COLUMNS:
        value = values[key]
        if key in not_applicable:
            cells.append('/')
        elif value is None:
            cells.append('N/A')
            missing.append(key)
            notes[key] = (rate['reason'] if key == 'acceptance_pct' else
                          card_notes.get(key) or metric_notes.get(key) or
                          '该轮结果未提供此指标，需补充采集或说明不适用原因')
            nonempty(notes[key], 'metric_notes.' + key)
        else:
            number(value, key)
            rendered = str(value)
            cells.append(rendered + '%' if key == 'acceptance_pct' else rendered)
    header = '| ' + ' | '.join(label.replace('*', r'\*') for label, _ in REPORT_COLUMNS) + ' |'
    separator = '| ' + ' | '.join('---' for _ in REPORT_COLUMNS) + ' |'
    row = '| ' + ' | '.join(cells) + ' |'
    return {'report_row': values, 'report_table_md': '\n'.join((header, separator, row)),
            'report_missing_metrics': missing, 'report_notes': notes,
            'report_not_applicable': [key for _, key in REPORT_COLUMNS if key in not_applicable],
            'report_calculations': calculations}


def run_issues(session, case, run):
    params = run['parameters']
    p = plan(session, case, params['concurrency'], params['request_rate'])
    issues = []
    for key in ('command', 'service_fingerprint', 'log_path', 'raw_result_path', 'field_mapping'):
        nonempty(run[key], key)
    require(isinstance(run['service_logs'], list) and bool(run['service_logs']), '缺少服务端日志索引')
    for path in run['service_logs']:
        nonempty(path, 'service_log')
    start = datetime.fromisoformat(run['started_at'].replace('Z', '+00:00'))
    end = datetime.fromisoformat(run['ended_at'].replace('Z', '+00:00'))
    require(start.tzinfo is not None and end.tzinfo is not None and end > start, '需提供有时区的有效测试窗口')
    checks = {
        'data_num 不等于并发四倍': params['data_num'] == p['data_num'],
        '实际统计模式不符': run['mode'] == p['mode'],
        '实际时延统计量不符': run['statistic'] == case['statistic'],
        'prefix caching 开关不符': run['prefix_caching'] is p['required_prefix_caching'],
        '非 100% 缓存未成功重置': not p['reset_required'] or run.get('reset_ok') is True,
        '测试进程失败': run['exit_code'] == 0,
        '请求失败或请求数不完整': run['successful_requests'] == p['data_num'] and run['failed_requests'] == 0,
        '未验证实际输入输出长度': run['length_verified'] is True,
        '无有效稳态区间': case['scenario'] == 'P' or run.get('steady_state_valid') is True,
        '缓存场景尚未验证': run.get('cache_behavior_verified') is True,
    }
    issues.extend(message for message, ok in checks.items() if not ok)
    metrics = run['metrics']
    for key in ('qps', 'output_tps', *case['limits']):
        if metrics.get(key) is None:
            issues.append('缺少指标: ' + key)
        else:
            number(metrics[key], key)
    for key in ('ttft_ms', 'tpot_ms', 'cache_hit_pct', 'system_concurrency', 'ttft_mean_ms',
                'tpot_mean_ms', 'itl_ms', 'input_tps'):
        if metrics.get(key) is not None:
            number(metrics[key], key)
    if metrics.get('cache_hit_pct') is not None:
        require(metrics['cache_hit_pct'] <= 100, '实测缓存命中率超出 100%')
    if p['reset_required']:
        nonempty(run.get('reset_evidence'), 'reset_evidence')
    nonempty(run['cache_evidence'], 'cache_evidence')
    return issues


def assess(session, case, evidence, baseline=None):
    require(evidence['case_id'] == case['id'] and evidence['model'] == session['model'], '证据模型或 case 不匹配')
    runs = evidence['final_runs']
    require(2 <= len(runs) <= 3, '定参后必须保留 2～3 遍记录')
    require([r['iteration'] for r in runs] == list(range(1, len(runs) + 1)), '复测编号须连续从 1 开始')
    selected = evidence['selected_iteration']
    require(type(selected) is int and selected in (2, 3) and selected <= len(runs), '仅可采信第 2 或第 3 遍')
    nonempty(evidence['selection_reason'], 'selection_reason')
    if len(runs) == 3:
        nonempty(evidence.get('third_run_reason'), 'third_run_reason')
    fixed = ('parameters', 'service_fingerprint', 'mode', 'statistic', 'prefix_caching')
    require(all(all(r[key] == runs[0][key] for key in fixed) for r in runs), '复测参数/配置不一致，应重新定义候选组')
    records = []
    for run in runs:
        issues = run_issues(session, case, run)
        per_card_throughput(case, run)
        latency = {key: run['metrics'].get(key) is not None and run['metrics'][key] < limit
                   for key, limit in case['limits'].items()}
        records.append({'iteration': run['iteration'], 'issues': issues, 'latency': latency,
                        'valid': not issues, 'metrics': run['metrics']})
    run = runs[selected - 1]
    record = records[selected - 1]
    metrics = run['metrics']
    pd = {'status': 'N/A'}
    if case['scenario'] == 'PD':
        pd = {'status': 'PENDING', 'reason': '缺少可比纯 P 基准'}
        if baseline is not None and case.get('p_baseline_id'):
            pcase = get_case(session, case['p_baseline_id'])
            previous = assess(session, pcase, baseline)
            prun = baseline['final_runs'][baseline['selected_iteration'] - 1]
            comparable = (previous['valid'] and all(previous['latency'].values())
                          and pcase['statistic'] == case['statistic']
                          and prun['service_fingerprint'] == run['service_fingerprint'])
            different_cache = (pcase['target_cache_pct'], pcase['prefix_num']) != (case['target_cache_pct'], case['prefix_num'])
            if different_cache and not evidence.get('baseline_comparability_note'):
                comparable = False
            pttft, pqps = prun['metrics']['ttft_ms'], prun['metrics']['qps']
            if comparable and pttft and pqps and record['valid']:
                ttft_ok = metrics['ttft_ms'] <= pttft * 1.05
                qps_ok = metrics['qps'] >= pqps * .95
                pd = {'status': 'PASS' if ttft_ok and qps_ok else 'FAIL',
                      'baseline_case_id': pcase['id'], 'baseline_ttft_ms': pttft, 'baseline_qps': pqps,
                      'ttft_degradation_pct': (metrics['ttft_ms'] / pttft - 1) * 100,
                      'qps_degradation_pct': (1 - metrics['qps'] / pqps) * 100,
                      'ttft_pass': ttft_ok, 'qps_pass': qps_ok}
            else:
                pd['reason'] = '基准无效、配置/统计条件不可比、基准为零或当前结果无效'
    status = 'PASS'
    if not record['valid']:
        status = 'INVALID'
    elif not all(record['latency'].values()) or pd['status'] == 'FAIL':
        status = 'FAIL'
    elif pd['status'] == 'PENDING':
        status = 'PENDING'
    return {**report_table(case, run), 'case_id': case['id'], 'selected_iteration': selected, 'status': status,
            'valid': record['valid'], 'issues': record['issues'], 'latency': record['latency'],
            'pd_comparison': pd, 'acceptance': acceptance(case, run),
            'final_runs': records,
            'repeat_warning': '保留全部复测；该结论不代表稳定通过。' if any(
                not r['valid'] or not all(r['latency'].values()) for r in records) else
                '复测均满足自身时延；跨 case 仅对采信遍计算，不推断长期稳定性。'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    i = sub.add_parser('intake', help='列出缺少的用户输入，不连接机器')
    i.add_argument('session')
    p = sub.add_parser('plan', help='校验输入并生成容器内命令候选，不执行')
    p.add_argument('session')
    p.add_argument('case_id')
    p.add_argument('--concurrency', type=int, required=True)
    p.add_argument('--request-rate', type=float, required=True)
    a = sub.add_parser('assess', help='校验归一化复测证据并计算验收结果')
    a.add_argument('session')
    a.add_argument('case_id')
    a.add_argument('evidence')
    a.add_argument('--baseline')
    t = sub.add_parser('table', help='生成采信遍的 13 列 Markdown 表格片段，不代替完整报告')
    t.add_argument('session')
    t.add_argument('case_id')
    t.add_argument('evidence')
    t.add_argument('--baseline')
    for command in (i, p, a, t):
        command.add_argument('--output', help='可选输出路径；table 使用 .md，其他命令使用 JSON；默认打印到 stdout')
    args = parser.parse_args()
    try:
        session = load(args.session)
        if args.action == 'intake':
            result = intake(session)
        else:
            session = validate(session)
            case = get_case(session, args.case_id)
            if args.action == 'plan':
                result = plan(session, case, args.concurrency, args.request_rate)
            else:
                result = assess(session, case, load(args.evidence), load(args.baseline) if args.baseline else None)
        if args.action == 'table':
            if args.output:
                require(Path(args.output).suffix.lower() == '.md', '表格片段输出路径必须使用 .md 扩展名')
            serialized = result['report_table_md'] + f"\n\n验收状态：{result['status']}；采信第 {result['selected_iteration']} 遍。\n"
            serialized += '\n总请求数、最大并发数、请求频率来自实际命令；单卡吞吐由该轮实测吞吐除以对应角色的物理卡数计算；其余来自该轮结果。ITL 为 mean ms，采信率为百分比。\n'
            serialized += '\n/ 表示该场景按报告约定不展示的指标；N/A 表示适用指标缺失或当前不可用。\n'
            for key, item in result['report_calculations'].items():
                detail = (f"{key}（{item['role']} 侧）：{item['formula']}；硬件：{item['hardware']}；"
                          f"并行配置：{item['parallelism']}；计卡依据：{item['basis']}；"
                          f"部署证据：{item['deployment_evidence']}；设备映射：{item['mapping_evidence']}")
                serialized += '\n- ' + detail.replace('\r', ' ').replace('\n', ' ') + '\n'
            serialized += '\n' + result['repeat_warning'] + '\n'
            for issue in result['issues']:
                serialized += '\n- 无效原因：' + issue + '\n'
            for key, note in result['report_notes'].items():
                serialized += '\n- ' + key + '：' + note.replace('\r', ' ').replace('\n', ' ') + '\n'
        else:
            serialized = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
        if args.output:
            path = Path(args.output)
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + '.tmp')
            temporary.write_text(serialized, encoding='utf-8')
            temporary.replace(path)
        else:
            print(serialized, end='')
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(f'输入或证据错误: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
