# ascend-inference-skills

面向昇腾 NPU 模型推理开发场景的 Agent Skills 集合。将环境搭建、模型评测、性能分析及工程辅助等开发经验沉淀为可执行、可复用的标准化工作流程，帮助提升推理开发效率。

## 支持 Skill 列表

### 🛠️ 环境搭建 · Environment Setup

- **[vllm-ascend-setup](skills/vllm-ascend-setup/SKILL.md)** — 在指定容器中安装指定版本的 vLLM、vLLM-Ascend。

### 📊 模型评测 · Model Evaluation

- **[acc-tester](skills/acc-tester/SKILL.md)** — 对已部署模型执行指定数据集的精度测试。
- **[perf-tester](skills/perf-tester/SKILL.md)** — 对已部署模型执行在线推理性能测试，完成有限探索、复测与验收。

### 🔍 性能分析 · Performance Analysis

- **[profiling-collector](skills/profiling-collector/SKILL.md)** — 采集并解析指定时长的 Profiling 数据。

### ⚙️ 工程辅助 · Engineering Tools

- **[pr-writer](skills/pr-writer/SKILL.md)** — 结合代码改动、测试结果及其他说明，生成英文 PR 描述草稿。

## 在 Codex 中安装和使用

### 1. 安装 Skill

本仓库中的每个 Skill 都是独立目录，包含 `SKILL.md` 和所需的辅助脚本、参考文档或模板，可以单独安装，无需下载整个仓库。

使用 Codex 自带的 `$skill-installer` 安装指定 Skill。

以 `perf-tester` 为例，在 Codex 中输入：

```text
$skill-installer 安装以下 Skill：

https://github.com/yihua-fan/ascend-inference-skills/tree/main/skills/perf-tester
```

安装目录以安装器返回为准。其他 Skill 只需将 URL 替换为仓库中对应的 `skills/<skill-name>` 地址。安装目录以安装器返回为准。若安装后未识别，可重新加载 Codex。

### 2. 调用 Skill

安装完成后，通过 `$<skill-name>` 调用对应 Skill。

#### `vllm-ascend-setup` 调用示例

```text
$vllm-ascend-setup 安装指定版本的 vLLM 和 vLLM-Ascend

vLLM：0.33.0
vLLM-Ascend：基于最新 main 分支叠加 PR #20946
机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
```

预期产出：安装结果、版本验证与兼容性检查信息，以及相关日志路径。

示例版本与 PR 请按实际需求替换；仅指定叠加项、未指定基线时，基于容器当前镜像源码叠加。

#### `acc-tester` 调用示例

```text
$acc-tester 完成指定数据集的精度测试

机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
部署脚本：/mnt/share/xxx/xxx
数据集：gpqa 第 1 次、gpqa 第 2 次、mmmu_pro
评测配置（可选）：沿用默认配置
```

预期产出：指定数据集各轮次的精度评测 Markdown 报告，包含评测配置文件路径和运行日志路径。

默认评测配置见 [model-defaults.json](skills/acc-tester/assets/model-defaults.json)。

#### `perf-tester` 调用示例

```text
$perf-tester 测试以下已部署模型的性能 case

机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
部署脚本：/mnt/share/xxx/xxx

测试 case：
1. 纯 P 输入 16k，输出 1，配置 Prefix Cache 命中率 0%，卡 TTFT 4s
2. 纯 D 输入 16k，输出 1k，配置 Prefix Cache 命中率 100%，卡 TPOT 20ms
3. 完整 PD：输入 16k，输出 1k（单前缀），配置 Prefix Cache 命中率 0%，卡 TTFT 10s，卡 TPOT 20ms
4. 完整 PD：输入 16k，输出 1k（多前缀），配置 Prefix Cache 命中率 0%，卡 TTFT 10s，卡 TPOT 20ms
```

预期产出：各性能测试 case 的 Markdown 报告，包含性能指标、复测记录、验收结论和 AISBench 运行日志路径。

#### `profiling-collector` 调用示例

```text
$profiling-collector 采集 1s Profiling 数据

机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
部署脚本：/mnt/share/xxx/xxx
性能测试 case（可选）：输入 128k，输出 1k，配置 Prefix Cache 命中率 100%
```

预期产出：目标实例的 Profiling 原始数据与解析结果路径，以及采集记录和相关日志路径。

默认性能测试 case 见 [load-defaults.json](skills/profiling-collector/assets/load-defaults.json)。多实例或 P/D 分离场景默认采集全部模型实例，也可指定仅采集部分实例。

#### `pr-writer` 调用示例

```text
$pr-writer 生成 PR 描述草稿

PR：https://github.com/vllm-project/vllm-ascend/pull/22164
说明（可选）：补充精度或性能测试结果、改动背景等信息
```

预期产出：按 [PR 模板](skills/pr-writer/assets/pr-description.md)生成的英文 Markdown PR 描述草稿，可直接复制使用，不会修改远端 PR。
