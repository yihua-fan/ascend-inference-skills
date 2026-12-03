# aisbench_auto_tools_prefix 检查与安装

本流程由执行 skill 的模型通过 SSH 在用户指定的容器内完成。缺少封装时直接执行安装，不只提供安装建议。默认来源为 [rayn-zzz/aisbench_auto_tools_prefix](https://github.com/rayn-zzz/aisbench_auto_tools_prefix)；用户提供镜像源、固定 commit 或离线源码时优先采用，并记录实际来源和版本。

## 1. 判断是否可用

先确认指定容器运行中及其 Python 解释器。使用该解释器运行 `python -m pip show ais-bench-benchmark`，核实 aisbench 本体所在路径和功能。检查用户给出的封装目录；未给出时在已知挂载工作目录及容器工作目录中查找 `aisbench_test.py`，不把宿主机文件存在当作容器内安装成功。

可用状态需同时满足：存在完整源码（含 `config.py` 和所需模块）、依赖可导入、`aisbench_test.py --help` 正常退出、支持本轮 case 所需参数。

- 完整且可用：直接复用，记录目录/commit；不自动更新。
- 目录不存在：执行下一节安装。
- 目录存在但不完整、依赖缺失或报错：保留现有文件，定位原因；补齐缺少依赖或安装到新的独立目录，不覆盖用户修改。

## 2. 获取源码并补齐依赖

在容器内选择本次运行工作目录下可写且未被使用的 `tools/aisbench_auto_tools_prefix`，作为 `wrapper_dir`。下面为容器内 Bash 命令，执行前填入已确定的绝对路径；通过 SSH/docker exec 调用时使用正确的逐层引用。

```bash
wrapper_dir='/absolute/run-directory/tools/aisbench_auto_tools_prefix'
mkdir -p "$(dirname "$wrapper_dir")"
git clone -- https://github.com/rayn-zzz/aisbench_auto_tools_prefix.git "$wrapper_dir"
git -C "$wrapper_dir" rev-parse HEAD
```

若用户指定版本，获取并 checkout 对应 ref，记录解析后的 commit。没有指定版本则记录本次默认分支的实际 commit。只对新目录执行 clone，失败后保留安装日志并识别不完整目录，再选择新目录重试，禁止删除未知内容。

容器不能联网但执行机可以联网时，可在执行机获取同一来源源码、打包并复制到指定容器；验证传输哈希并记录 commit。两端都不能获取时，提示用户提供可访问镜像地址或离线包。容器无 Git 时也可采用该方式，不为下载封装而改变宿主机软件环境。

该项目按源码运行，不假设它提供可用的 `pip install aisbench_auto_tools_prefix` 包。阅读当前版本的依赖声明和 import，核验现有 Python 环境。当前源码使用 transformers、torch、pandas、requests 等库；实际版本的依赖为准。依赖齐全时直接使用已有解释器。

若缺少必要 Python 依赖，在封装独立虚拟环境中补齐，并复用容器已有的 aisbench/兼容计算栈：

```bash
# python3 应替换为上一步确认已安装 aisbench 的解释器。
python3 -m venv --system-site-packages "$wrapper_dir/.venv"
"$wrapper_dir/.venv/bin/python" -m pip check
```

随后仅对已确认缺失的依赖使用该虚拟环境的 `python -m pip install`，按当前源码要求和现有兼容约束选择版本，保存安装清单。若当前版本提供依赖文件，先检查其是否会替换已有 torch/CANN/vLLM，再采用必要部分。不能无条件安装/升级 torch 或推理栈；缺少与硬件兼容的基础运行环境时，提示用户补充合适环境，停止该安装路径。虚拟环境内验证 aisbench 仍可导入并可调用，选择该解释器作为 `session.tool.python`。

## 3. 配置本次环境

配置入口以下载/已有版本实际 `config.py` 为准。修改前保存原文件及哈希，按字段修改并检查差异；避免用全局字符串替换误改。配置值从本次输入或容器中发现，缺少关键信息时提示用户。

| 字段 | 应填写的内容 |
| --- | --- |
| DATASET_PATH | 已创建、可写的本轮数据集绝对目录 |
| WORK_PATH | 当前 aisbench 安装所对应的工作根目录；核实目录结构，不只抄 pip show 输出 |
| MODEL_NAME | 实际服务的 served model name |
| MODEL_PATH | 容器内可读取且与服务模型匹配的 tokenizer/权重路径；不能猜默认路径 |
| HOST_IP / HOST_PORT | 从部署脚本、运行配置和网络映射发现并验证的服务地址/端口；用户显式提供时核对一致性 |
| URL | 版本支持时的 base URL；非空可能覆盖 HOST_IP/HOST_PORT，必须核对实际最终目标 |
| API_KEY | 有需要时通过安全引用注入，不写入仓库或公开日志 |
| DEFAULT_PERFORMANCE_TEST | 纯 P 为 default_perf，其他为 stable_stage |
| OUTPUT_DIR | 本轮可写、独立的结果输出目录 |
| POD_INFO | 缓存 metrics 对应实例列表；PD 场景核实 P 侧 DP 地址，不与 D 投机指标地址混淆 |

字段及 URL 优先级参见 [上游 config.py](https://github.com/rayn-zzz/aisbench_auto_tools_prefix/blob/main/config.py)。对数据生成和依赖导入方式参见上游 [generate_dataset.py](https://github.com/rayn-zzz/aisbench_auto_tools_prefix/blob/main/generate_dataset.py)、[save_file.py](https://github.com/rayn-zzz/aisbench_auto_tools_prefix/blob/main/save_file.py)、[cal_prefix_hit_rate.py](https://github.com/rayn-zzz/aisbench_auto_tools_prefix/blob/main/cal_prefix_hit_rate.py)。

## 4. 验证完成后再测试

使用选定解释器，在封装目录运行 `python aisbench_test.py --help`，确认无导入错误且参数满足 case。验证数据/输出目录可写，tokenizer 可加载，aisbench 模块/配置目录可访问；核对实际服务地址、模式和必要的 DP 预热范围。上游支持 `--dp` 时，应按实际前缀预热涉及的 P 侧 DP 域设置；它不必等于 D 的 `decode_dp`，不能直接混用。

封装会生成或修改 aisbench 配置/链接；运行前阅读当前代码识别写入位置，使用独立工作副本或备份必要文件，避免同一 aisbench 工作目录并发测试相互覆盖。逐轮独立执行，不用封装 `--repeat` 代替需要分别保存重置和指标窗口的复测。

最后完成实际端到端最小生成请求并验证响应。只有安装、依赖、配置和服务验证全部通过，才进入正式压测。安装成功但配置缺失仍是待补充状态，不能写为“可测试”。

将安装/复用状态、来源 commit、路径、解释器、依赖变化、配置差异、验证输出保存到报告证据目录。安装过程失败时给出失败步骤、错误日志和用户需补充的具体信息，不无限重试。
