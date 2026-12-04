# 准备环境和部署

## 发现实际目标

在已授权 SSH 主机只读查看指定部署脚本、引用文件、环境变量、服务进程参数及容器挂载/端口映射，不通过执行脚本来读取配置。容器名称指用户指定的负载容器；服务实例所在容器从部署发现。无法确定脚本位于宿主机还是容器、多个服务候选或缺少远端访问方式时询问。

建立本次实例清单：`id、角色(P/D/PD)、主机、服务容器、部署文件、管理 base URL、覆盖 worker/rank、实际 torch_profiler_dir、宿主机挂载映射`。单体服务角色标为 PD；P/D 分离按各自角色记录。默认全部模型实例，用户缩小范围则仅选指定实例；不得静默漏掉无法访问的节点。一个 API server 可能控制多个 worker，按实际实现核对，避免对同一底层 profiler 重复 start/stop。API server 副本若共用 engine，仅列一个控制入口并记录全部覆盖范围。

负载入口与管理入口分别核实。proxy 的推理端口不一定支持 profiler 接口，`0.0.0.0` 不是可直接使用的目标地址。通过脚本、实际路由/日志发现接口；不要为探测路由盲目 POST start。必要时通过现有 SSH 权限建立本地回环端口转发，记录各转发与真实实例的对应关系，不开放额外公网接口。目标尚未确定前不安装、不改部署、不压测。

记录当前 vLLM、vLLM-Ascend、torch、torch_npu、CANN 和 AISBench 版本。核实管理接口和 profiler 字段在此版本支持。读取实际 `max_model_len` 并核对输入+输出预算及模板额外 token，最小请求成功不代表长请求可执行；冲突时说明并询问，不静默缩短负载。

## 测试工具

在指定测试容器的可用 Python 环境检查 `ais-bench-benchmark`、`aisbench_test.py --help` 及必要 import；目录存在不代表可用。复用可工作的安装，不自动更新。缺少工具时：

1. 在本次独立工作目录获取 [aisbench_auto_tools_prefix](https://github.com/rayn-zzz/aisbench_auto_tools_prefix)，记录 commit。缺少 AISBench 本体时从 [AISBench 官方仓库](https://github.com/AISBench/benchmark) 的当前版本安装说明准备兼容版本。用户提供的固定版本/镜像优先；下载权限、来源或兼容关系不清晰时询问。
2. 先查看依赖，使用可复用现有兼容计算栈的独立环境补齐缺失项。不要无条件升级 torch、torch_npu、vLLM 或 CANN；禁止以另一个不匹配的 torch 替代服务环境。不能联网时可传输同源离线包并校验哈希，不随机更换来源。
3. 读取该版本 `config.py` 和写入逻辑，为本次运行使用独立源码/工作副本；封装可能改写 AISBench 配置和数据链接，不能与其他任务共用可写目录。需要复用位置时先核对占用并备份，结束恢复本次修改，不覆盖外部更新。
4. 按实际值设置 `DATASET_PATH、WORK_PATH、MODEL_NAME、MODEL_PATH、HOST_IP、HOST_PORT、OUTPUT_DIR` 等存在的字段。非空 `URL` 可能覆盖 HOST_IP/PORT，核对最终地址。前缀预热/命中检查用实际 P 侧 DP 地址配置 `POD_INFO`；版本支持时将已发现的 P 侧 DP 数通过 `--dp` 传给封装，不能用 D 侧 DP 代替。认证从运行时安全引用提供，不保存到可共享日志。
5. 验证所用 Python 能运行封装 `--help`、tokenizer 可加载、数据/输出目录可写以及端到端生成成功。`DEFAULT_PERFORMANCE_TEST` 默认可用 `default_perf`，仅用于负载；不要引入性能验收探索。只有参数确实被当前工具支持时才使用生成的命令。

参数检查和命令生成见 [采集与解析](collection.md)。上游配置入口：[config.py](https://github.com/rayn-zzz/aisbench_auto_tools_prefix/blob/main/config.py)。目标前缀比例不等于实测命中率：核对服务缓存能力、预热覆盖和实际日志；若目标无法在现有配置下实现，说明差异并询问，不擅自按另一 case 采集。

## profiler 配置与目录

以运行中的有效配置为准。已设置 profiler 时完整保留，解析也使用原路径；不能只读取脚本文本而忽略尚未生效的修改。已有配置若是另一 profiler、路径不可写、有限步数自动停止与用户时长冲突、脚本与运行状态冲突等，先询问如何处理。一个未知的采集会话不能被本次调用覆盖或停止。

缺少配置时，在用户指定部署文件的真正生效位置添加当前版本支持的配置，例如：

```bash
--profiler-config '{"profiler":"torch","torch_profiler_dir":"/workspace/profiling/run_20261204_001/profiling_P_input_32k_output_1_prefixcachehit_0_concurrency_8_interval1s_p_01","torch_profiler_with_stack":false}'
```

例子中的目录只是格式，运行时生成新的绝对目录；不得复用示例日期或把主机路径当成容器路径。根目录应可写、有足够空间且避免符号链接；按当前 torch_npu 的路径限制检查。

目录格式：`profiling_<角色>_input_<输入>_output_<输出>_prefixcachehit_<目标百分比>_concurrency_<并发>_interval<秒>s`。例如 `profiling_P_input_32k_output_1_prefixcachehit_0_concurrency_8_interval1s`。多实例在末尾增加稳定实例 ID，如 `_p_01`、`_d_02`；外层使用独立 run 目录防止历史覆盖。长度按 1024 的整数倍显示为 k，输出 1 保留 1；目录中的 cachehit 表示本次设置值，不代表已测得的命中率。小数时长/百分比默认保留小数点，若目标版本限制字符则用 `p` 替代点并在记录注明原值。

已有路径不改动：先记录目录清单和实例归属，使用原生 rank/进程子目录区分本次产物。交付需要统一目录名时，在解析后将本次可归属产物复制到上述命名的独立归档目录，记录原始路径映射，禁止移动/清空原目录。若共用文件系统上的多个实例可能覆盖同名文件，或无法确认产物归属，应在采集前询问是否允许调整配置路径，不能盲目采集后猜测。

修改与重启：

1. 保存原脚本/引用配置、权限、哈希和当前服务状态；备份可能含凭据，应留在受限目录。
2. 按选定实例做最小变更；修改前重新核对哈希。检查 JSON、shell 语法，避免重复参数。
3. 使用已确认的部署/服务管理机制，仅重启相关服务，按原依赖顺序启动。不能使用全局 `pkill python` 或无范围停止容器。
4. 设置有限健康等待时间，验证实际参数、各实例注册和端到端请求。启动失败时保留日志，恢复本次原配置并重新验证；恢复失败报告受影响实例，不继续采集。
5. 默认保留新增 profiler 启动配置，结束时 stop 活动采集；不额外重启以撤销成功启用的配置。记录最终状态，用户另有要求时执行。

实现参考：[vLLM profiling](https://docs.vllm.ai/en/stable/contributing/profiling/) 与 [vLLM-Ascend profiler 实现](https://github.com/vllm-project/vllm-ascend/blob/main/vllm_ascend/profiler/torch_npu_profiler.py)。这些链接用于核对接口，执行时以容器实际版本为准，不因最新文档支持而自动升级。
