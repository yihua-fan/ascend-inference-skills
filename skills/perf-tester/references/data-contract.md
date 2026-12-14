# 数据契约与辅助工具

Python 3.10+，无第三方依赖。用户可只提供自然语言基础输入；`assets/input.example.json` 展示相应最小 JSON。完整 session 为模型通过 SSH 查询后生成的内部运行记录，不是用户必填表单。`assets/session.example.json` 与 `assets/evidence.example.json` 是离线虚构样例，不能用作真实报告。JSON 字段是本 skill 的归一化接口，不是 aisbench 官方输出格式。

## session

| 字段 | 含义 |
| --- | --- |
| schema_version | 当前为 1 |
| model | 本次服务的模型标识及版本，跨 case 一致 |
| ssh.target | SSH 别名或 user@host；可附 port、identity_file 引用，不存密钥内容 |
| endpoint | 模型从部署配置、进程/网络发现并验证的 HTTP(S) 地址（明确端口）；用户可选提供，执行前必须确定 |
| container | 用户必填的 aisbench 测试容器名称；模型核实其存在、运行状态及 aisbench 可用性，不自动代选 |
| deployments | 用户只需提供 script 路径；模型定位后补齐 ssh_target、location（host 或 container:名称）与绝对路径；可附 role、stop/start 命令及依赖信息 |
| tool | 容器内 workdir、python、script、supports_npu_num；最后一项仅在实际 --help 支持时 true |
| environment | max_model_len；npu_count 仅在封装支持并启用 --npu_num 时必需；非纯 P 还需 decode_dp、kv_tokens_per_dp、kv_scope_verified=true；保存容量来源和资源口径说明；npu_count 仅用于封装参数，不作为报告单卡分母 |
| budget | max_exploration_runs、run_timeout_seconds、health_timeout_seconds，均为正整数，由代理设定、在计划中明示并执行预算；用户限制优先 |
| cases | 仅本次选定 case 和明确引用的基准定义；不自动扩展测试范围 |

每个 case：未指定 id/prefix_num/statistic 时，辅助脚本在副本中自动生成唯一 `case-001` 等 ID、采用单前缀和 mean；显式值保持不变，冲突/错误由校验报告。完整 case 的 `id` 唯一，`scenario=P/D/PD`，正整数 `input_len/output_len/prefix_num`，`target_cache_pct=0..100`，`statistic=mean/p50/p90/p95/p99`。`limits` 中纯 P 必需 `ttft_ms`，纯 D 必需 `tpot_ms`，PD 两者必需。阈值为正数，严格小于验收。

PD 可使用 `p_baseline_id` 引用 session 内同输入长度的纯 P 定义；执行时通过 `assess --baseline` 传入它的完整证据文件。基准只用于对比时，在运行计划中标注为“已有结果”，不要无授权补测。

脚本支持通用 prefix-cache case；池化拓扑需求、特定前缀分布、鉴权/服务地址设置方式和启动配置由代理在计划与报告中显式记录和核验，不能因为 JSON 能通过校验就认为这些前提已满足。

## 缺失输入提示

```bash
python scripts/perf_tools.py intake assets/input.example.json
```

可输入只包含已知信息的 JSON 对象。输出 READY 或 NEEDS_INPUT、缺项列表、中文提示及 defaults_applied。将 SSH、container（测试容器名称）、部署脚本路径和 case 场景/长度/目标缓存比例/阈值作为必需用户输入；不要求用户提供 endpoint、部署位置、case ID、前缀数和统计量。container 缺失、空白或非字符串时返回 NEEDS_INPUT，并明确提示补充容器名称。READY 只表示可进入只读环境发现，不表示可安装或测试。模型自行查询后补齐完整 session，提示实际未解决的歧义。`plan/assess/table` 仍要求已核实的 endpoint（含有效端口）、测试容器和完整部署位置，防止因精简用户输入而跳过执行前校验。normalize_session/validate 返回规范化副本，不修改原始输入；validate 返回值供调用者继续生成计划。

## 生成计划

```bash
python scripts/perf_tools.py plan session.json CASE_ID --concurrency 4 --request-rate 0 --output run/plan.json
```

输出容器内 `argv/container_command`、统计模式、缓存开关需求、是否重置、理论/对齐容量。脚本不连接 SSH，也不写远程配置。服务 IP/端口由模型从部署脚本及运行环境发现并验证，再按照实际封装配置入口设置；计划中的 endpoint 提示不代表已经注入目标地址。

## evidence

顶层 `model`、`case_id` 匹配 session；`selected_iteration` 为 2 或 3；`selection_reason` 必填。`final_runs` 为同一固定候选的连续 2～3 遍；有第 3 遍时必填 `third_run_reason`。探索过程单独存放并进入 Markdown 报告，不混入该数组。

每遍包含：

| 字段 | 记录要求 |
| --- | --- |
| iteration | 1/2/3 连续整数 |
| parameters | concurrency、data_num、request_rate；data_num=4×concurrency |
| mode / statistic | 实际 default_perf/stable_stage 及对应时延统计量 |
| service_fingerprint | 关键推理配置、模型/代码/镜像版本的规范化哈希或唯一快照标识；同候选需一致 |
| prefix_caching | 实际服务缓存开关布尔值 |
| started_at / ended_at | 含时区的 ISO8601 时间，建议 UTC |
| command | 实际完整执行命令，剔除明文凭据，不能只记录计划 |
| exit_code / successful_requests / failed_requests | 进程真实退出码和全测试请求统计；steady_stage 指标窗口的样本数可另记 |
| length_verified | 已核对实际 token 长度且无意外截断 |
| steady_state_valid | 非纯 P 必须 true；无有效区间不能填 true |
| reset_ok / reset_evidence | 非 100% 缓存必须成功，并引用响应和时间记录 |
| cache_behavior_verified / cache_evidence | 已核验目标缓存场景、预热/重置作用和实测指标，引用证据或解释不可直接观测时的验证方法 |
| metrics | 验收值 ttft_ms/tpot_ms、报告所需实测字段（见下表）及 cache_hit_pct；缺失用 null，验收必需指标缺失导致无效 |
| metric_notes | 指标字段名到缺失/不适用原因的映射；缺值必须在交付报告中解释 |
| measurement_scope | 本轮统计窗口/模式、系统并发与 ITL 口径、总吞吐覆盖的服务实例范围 |
| device_accounting | 按 P/D 角色记录本轮已核实物理卡数、部署并行配置及设备映射证据，见下文 |
| field_mapping | 原始字段名、单位、统计模式/列到归一化字段的映射说明；也可引用本轮映射文件 |
| log_path | 本轮实际 aisbench 主运行日志文件路径，或完整捕获其 stdout/stderr 的文件；真实运行使用绝对路径，报告同时标明对应 SSH 主机和 host/container:名称 |
| aisbench_log_paths（可选） | 若 aisbench 另有多个原生日志文件，在此补充其绝对路径列表，并在报告逐项列出；不能只记录目录名 |
| raw_result_path / service_logs | 原始结构化结果、所有相关服务端日志索引，不能替代 aisbench 运行日志 |
| speculative_enabled | 是否启用投机解码；未知不应填 true |

配置指纹不包含客户端并发/请求率，但必须包含影响 P/PD 可比性的启动参数及版本。纯 P/PD 必要的测量模式、输出长度、缓存开关差异单独记录，不能用任意相同字符串掩盖服务差异。池化与单前缀存在不同条件时，在顶层 `baseline_comparability_note` 说明为何可比及限制；脚本仅作必要条件检查，代理仍须审阅真实快照。

启用投机解码时 `expected_decode_instances` 列出全部 D 实例唯一 ID；`speculative_counters` 每项含 `instance`、`same_process_window_verified`、`accepted_start/end`、`drafted_start/end`。每实例应先按标签序列正确汇总，禁止重复计数。若取窗口日志增量，可以将 start=0、end=增量并在证据中标明来源。窗口/重启检查由采集者保证，脚本拒绝缺实例、重复实例、负差值、accepted 大于 drafted 或零分母的统计结论。

采信率在验收结果中使用 `acceptance.ratio`，在报告行中使用 `report_row.acceptance_ratio`，均按 0 到 1 的比例记录，单位为 1。缺少有效统计时数值为 null，表格显示 N/A；纯 P 的报告行和表格仍用 `/`。读取历史百分数结果时，仅对旧字段 `acceptance.percent` 和 `report_row.acceptance_pct` 中的数值除以 100 一次，原始计数器无需转换。

## 报告结果字段

每个 case 的报告表按以下顺序保留全部 13 列，表头中的星号为字面字符，在 Markdown 中写成 `\*`。总请求数、最大并发数、请求频率这三个字段以实际执行命令为准，不以计划或成功请求计数替代；其他指标使用同一轮、同一结果统计窗口；单卡吞吐由该窗口实测总吞吐与该轮已核实物理卡数计算。

纯 P 的 TPOT平均、ITL、采信率、输出吞吐、单卡输出吞吐统一填 `/`；纯 D 的 TTFT平均、QPS、输入吞吐、单卡输入吞吐统一填 `/`。完整 PD 无此固定占位。该规则适用于最终、探索和复测的所有 13 列结果表，即使原始结果有值也按场景显示 `/`；原始指标继续保留在证据中，不改写为字符串。

`report_row` 对上述列输出字符串 `/`，并通过 `report_not_applicable` 列出字段；这些字段不进入 `report_missing_metrics/report_notes`，也不生成不适用方向的 `report_calculations`。其他适用字段仍是数值或 null。原始 `metrics` 及验收统计值不受展示规则影响。

| 报告列 | 证据字段/来源 | 记录要求 |
| --- | --- | --- |
| \*总请求数 | parameters.data_num / 命令 --data_num | 设置的总请求数；成功/失败请求数另记 |
| 最大并发数 | parameters.concurrency / 命令 --concurrency | 配置上限 |
| 系统并发数 | metrics.system_concurrency / 测试结果 | 实测系统并发，可为小数；标明原字段和统计口径，不用最大并发代替 |
| 请求频率(req/s) | parameters.request_rate / 命令 --request_rate | 原值记录，包括 0；不填实测 QPS |
| \*TTFT平均(ms) | metrics.ttft_mean_ms / 测试结果 | 同窗口均值，不用 p99 等分位数替代 |
| \*QPS | metrics.qps / 测试结果 | Request Throughput，request/s |
| \*TPOT平均(ms) | metrics.tpot_mean_ms / 测试结果 | 同窗口均值；输出仅一个 token 时不适用 |
| ITL | metrics.itl_ms / 测试结果 | 默认同窗口 mean，单位 ms；无 token 间隔时不适用；不能用 TPOT 代替 |
| 采信率 | 同轮全部 D 实测 accepted/drafted 增量 | 按 [加权公式](methodology.md#投机解码采信率) 计算，显示比例（单位为 1），如 `0.8`；纯 P 填 `/`；D/PD 未启用或统计无效时 N/A |
| \*输入吞吐(tps) | metrics.input_tps / 测试结果 | 输入 token/s，不用输入长度×QPS 补算 |
| \*单卡输入吞吐(tps) | report_row.input_tps_per_device / 计算 | 实测 input_tps ÷ 对应角色物理卡数（P/PD 用 P；纯 D 填 `/`） |
| \*输出吞吐(tps) | metrics.output_tps / 测试结果 | 输出 token/s，不是输入+输出总吞吐 |
| \*单卡输出吞吐(tps) | report_row.output_tps_per_device / 计算 | 实测 output_tps ÷ 对应角色物理卡数（D/PD 用 D；纯 P 填 `/`） |

`metrics.ttft_ms/tpot_ms` 仍保存 case.statistic 指定的验收统计值；即使验收采用 p99，也要另外读取适用的 `ttft_mean_ms/tpot_mean_ms` 来填写平均列。均值不可得时填 null/N/A，不能把验收值复制过来。若需展示其他 ITL 统计量，另加说明或补充表，不覆盖约定的 mean 字段。

除上述固定 `/` 列外，结果缺值时保持 null，表格显示 N/A，`metric_notes` 给出原因。缺少报告补充指标不会凭空改变已知时延验收结果，但必须补充采集或在报告明确披露；PASS 不代表 13 列都有有效数值。脚本不会从 `npu_count`、输入输出长度、请求率或最大并发推导缺失结果。

## 单卡吞吐的计卡证据

卡数和计卡证据由模型通过 SSH 自动查询、结合部署脚本填写，不是用户必填项。每轮的 `device_accounting` 是以 `P`、`D` 为键的对象；纯 P 至少需要 P，纯 D 至少需要 D，完整 PD 两者都需要。每个角色保存：

| 字段 | 约束 |
| --- | --- |
| verified | 仅在部署配置与运行设备映射均核对后填 true |
| card_count | 该角色参与本次吞吐统计的去重物理卡数，正整数 |
| hardware | 实际产品/板卡/芯片型号，不能仅凭 A3/A5 名称推断映射 |
| parallelism | 实际生效 TP/PP/DP/EP、实例数和覆盖主机范围 |
| deployment_evidence | 部署脚本及引用配置、运行参数的快照路径/哈希 |
| mapping_evidence | 主机、角色进程/rank、逻辑设备到物理卡映射清单的证据路径 |
| basis | 从上述配置和映射得到 card_count 的过程、去重范围与覆盖实例说明 |

详细采集和示例见 [物理卡计数](device-accounting.md)。模型核实卡数并写入证据，Python 确定性执行除法；不使用通用正则从任意启动脚本猜卡数，也不将 EP 作为额外乘数。设备数与物理卡数是不同概念。

`metrics` 仅提供实测总吞吐；即使输入有旧的 `input_tps_per_device/output_tps_per_device`，也不采信它们。`report_row` 中同名字段兼容既有输出，但这里的 device 明确指物理卡。适用方向缺总吞吐或未核实对应角色卡数时，该项为 null/N/A，并提示缺口；不从 session.environment.npu_count 或硬件代际名称取默认分母。标记 verified=true 却缺字段、卡数为零/负数/非整数时拒绝计算。

## 验收

```bash
python scripts/perf_tools.py assess session.json CASE_ID evidence.json --output run/assessment.json
# 完整 PD：
python scripts/perf_tools.py assess session.json PD_CASE evidence.json --baseline p-evidence.json --output run/assessment.json
```

`status` 为 PASS（所有适用的数值门槛通过）、FAIL（至少一项适用门槛失败）、PENDING（还缺有效 PD 对照）、INVALID（所选轮次无效）。另行输出 `latency`、`pd_comparison`，必须分别写入报告；投机采信率不可用时独立记 N/A 并披露。

`assess` 同时输出采信遍的 `report_row`、`report_table_md`、`report_missing_metrics`（缺失或不适用字段）、`report_notes` 和 `report_calculations`（每项分母、角色、公式及计卡证据）。表格数据只来自该采信遍，不跨遍拼接。需要单独的 Markdown 表格片段时使用：

```bash
python scripts/perf_tools.py table session.json CASE_ID evidence.json --output run/case-table.md
# 完整 PD 可同样传 --baseline p-evidence.json
```

该命令输出表格、验收状态、单卡计算依据和缺值说明；无效结果也会明确标注状态。将片段纳入 `assets/report-template.md`，补齐环境、统计口径、探索/复测记录和证据，才是完整性能报告。

脚本退出码 0 仅表示计算完成，不表示测试通过；读取 status。输入结构错误或参数违规退出码 2。`--output` 以临时文件替换方式保存结果；table 必须使用 `.md`，其余命令输出 JSON。脚本不验证远程证据文件是否存在/真实，也不自动选择最优值，不生成已执行的假报告。

## 输出归档

建议每次运行使用独立目录：`session.json`、每轮 `plan.json/console.log/raw-result/reset-response/metrics-before/metrics-after`、每 case `evidence.json/assessment.json` 和统一 `performance-report.md`。文件名可按实际工具调整；报告引用对应路径和 run ID。

每个 case 的最终采信结果下单独填写 aisbench 运行日志位置，探索/复测表按 run 逐轮填写。`log_path` 只有在 `console.log` 完整包含该轮 aisbench stdout/stderr 时才能指向它；若封装把 aisbench 输出写到独立文件，保存并记录实际文件。模型通过 SSH 核实文件存在，保留原始主机/容器/绝对路径；若复制归档，另列副本路径。脚本的非空路径检查不代表日志存在性验证。未执行或未生成日志的记录写明原因，不伪造路径；不把这类记录作为有效复测证据。

由模型按 `assets/report-template.md` 写 Markdown，探索行按实际轮次扩展，场景固定占位填 `/`，其他缺失或不可用指标填 N/A 并注明原因；不把模板占位符留在交付报告中。每个 case 完成后保存当前报告，所有选定 case 均须有状态，包括未执行和中断。恢复部署状态后填写最终健康验证结果并返回报告绝对路径。
