# 辅助脚本用法

`scripts/acc_tools.py` 仅依赖 Python 标准库，在本机或容器中运行；不会执行 SSH、安装软件、启动测试或自动判断模型输出。它生成的材料需模型核验后再执行。

## 预检请求

服务模型名发现后即可使用，不需要完成数据准备：

```bash
python /path/to/acc-tester/scripts/acc_tools.py smoke \
  --model '实际 served model name' --output /new/local/text-request.json
python /path/to/acc-tester/scripts/acc_tools.py smoke \
  --model '实际 served model name' --multimodal --output /new/local/image-request.json
```

上传请求 JSON 到指定容器，按 [环境检查](environment.md) 使用 curl 执行并检查结果。生成文件不是请求成功的证据。

## 独立轮次配置

模型根据已发现信息填写 [session.example.json](../assets/session.example.json) 的副本，**不要求用户填写这个文件**。用户须提供 SSH、容器名称和部署脚本路径；先读取脚本发现服务与运行参数，再填入内部会话。辅助脚本不读取部署脚本，因此该路径保存在批次预检证据中，不必作为材料生成器的参数。

| 字段 | 说明 |
| --- | --- |
| `ssh` / `container` | 用于清单定位；不放密码或令牌。脚本不执行该 SSH 字符串。 |
| `remote_root` | 容器内已确认可写的运行根目录，Linux 绝对路径；脚本添加唯一会话子目录。 |
| `endpoint` | `host_ip/host_port/model` 为实际服务；`path` 可空，`url` 默认空。非空 URL 须按当前适配器规则核对最终 chat 目标，不在 URL 中嵌入凭据。 |
| `datasets` | 保留顺序和重复的数组；元素为已解析的数据集键，或带 `name`、可选 `label`、可选 `model_overrides` 的对象。键用小写字母、数字、下划线或连字符，原始显示名称可放在 label。 |
| `dataset_configs` | 可选，由模型发现后填写的导入映射：键为数据集键，值为 `module` 和 `symbol`。module 相对于 `ais_bench.benchmark.configs.datasets`，symbol 为实际导出的数据集列表变量。GPQA/MMMU-Pro 已有默认映射，其他数据集无需改脚本。显式映射优先，仅在用户指定或已核实需要时覆盖默认映射。 |
| `dataset_paths` | 数据集键到容器绝对路径的映射，可为 `{}`。只对提供的键覆盖 path；未提供则保留预置配置的数据路径，模型必须提前确认其可用。多子集需要不同路径时不使用统一覆盖，应独立调整本轮配置。 |
| `model_overrides` | 可选，全局模型参数覆盖。轮次内同名字段优先；`generation_kwargs` 按字段合并，不丢失其他默认值。 |
| `api_key_env` | 可选，运行时已安全注入的环境变量名称；生成配置读取其值，缺失时直接报错。不传密钥本身。 |

生成：

```bash
python /path/to/acc-tester/scripts/acc_tools.py prepare \
  --session /local/resolved-session.json --output /new/local/materials
```

输出 `manifest.json` 和 `001-gpqa/config.py` 等逐轮文件。所有输入校验完成后才写入；输出目录已存在则拒绝覆盖。清单的初始状态 `not_started` 不是测试结果。每条含配置哈希、命令示例、远端配置/工作/主日志路径。将材料目录上传到 `remote_session_dir`，保持相对结构；校验文件传输哈希。在指定容器中将 `ais_bench` 替换为已核实的绝对可执行路径，再按清单顺序逐轮执行，不将 `command_example` 批量并发提交。

脚本仅支持 [默认模型参数](../assets/model-defaults.json) 的字段及同一组 generation_kwargs。未知覆盖字段会报错，不能为了生成成功删掉用户要求；完整 Python 用户配置或额外参数由模型审查后按 [评测配置](evaluation.md) 单独处理，仍保留独立轮次与证据。校验/编译配置语法通过不代表 AISBench 已验证兼容。脚本不查询部署上限；执行模型必须在整批启动前一次性完成 [上下文长度检查](environment.md#上下文长度检查)，汇总全部最终配置，核验 `max_model_len > 最大有效 max_out_len` 及各配置的输入加输出预算。后续轮次复用该结论，不重复检查；不能把材料生成成功当作长度检查通过。

例如发现 AIME2026 的实际配置后，可在内部会话 JSON 中加入以下字段（同时保留 SSH、容器和 endpoint 等字段）：

```json
{
  "datasets": ["aime2026", "aime2026"],
  "dataset_configs": {
    "aime2026": {
      "module": "aime2026.aime2026_gen_0_shot_chat_prompt",
      "symbol": "aime2026_datasets"
    }
  },
  "dataset_paths": {"aime2026": "/workspace/datasets/aime2026/aime2026.jsonl"}
}
```

`Unresolved dataset` 表示模型尚未填入发现的配置，不代表 Skill 不支持该数据集。模型应继续检查安装版本和官方说明，补齐映射；仅当存在无法自行确定的特殊问题时询问用户。脚本只做语法校验，不在本机导入远端配置；实际模块存在性、列表变量及数据可用性需在指定容器中验证。特殊评测流程若不适用此配置生成器，可按已确认方案单独生成配置，不能以脚本限制代替任务判断。
