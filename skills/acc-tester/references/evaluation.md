# 数据集与评测配置

本页涉及询问时按 [用户未响应时继续](../SKILL.md#用户未响应时继续) 处理：已有可执行配置则在回复窗口结束后沿用；没有可确定的配置/数据时记录受影响项目无法执行，继续其余项目，不因待确认项搁置整批报告。

## 发现所选数据集

GPQA 和 MMMU-Pro 是内置默认映射，不是白名单。收到 `aime2026` 等其他数据集时，模型自行完成以下发现，不要求用户提供模块名或导入变量：

1. 优先采用用户给出的精确配置；否则检查当前安装的 `configs/datasets`、对应 README 和 `ais_bench --help` 中的配置搜索方式。支持时可用 `ais_bench --datasets aime2026 --search` 定位候选，再阅读文件；不从数据集名称拼接猜测不存在的模块名。
2. 选择适用于当前在线服务的生成式 accuracy 配置。只有 chat/str 接口适配差异且评测口径一致时，优先使用与当前 Chat API 匹配的配置并记录选择。若 few-shot、CoT、子集、评分器等有多种不同口径且无法由用户意图或文档默认值确定，列出差异询问；无响应时保留用户已有配置或已经确定的默认配置，不自动换口径。确实没有可确定配置时仅记录该项无法执行。
3. 核对导出变量、数据加载器、数据来源/格式、prompt、评分后处理、模态及所需依赖；验证当前 API 适配器与默认参数兼容。已有安装缺少目标配置时检查该版本和官方支持情况，提出安装兼容版本/使用用户配置的具体方案；不自动升级已有环境或换成相似数据集。
4. 按官方准备说明自动获取缺失数据。需要格式转换时根据加载器实现转换并验证题目、答案、样本数，保留原数据；不能用猜测答案或合成题目代替正式数据。权限、来源或版本不确定时再询问。
5. 将已核实的导入模块和导出变量写入内部 `dataset_configs`，由辅助脚本生成独立配置。脚本支持任何已解析的 AISBench 数据集导入，不需要修改脚本增加白名单。若配置需要多路径、额外设置或用户自定义 Python 文件，模型按已核实规则编写本轮配置，不强行用统一 path 覆盖所有子集。

例如 [AIME2026 官方说明](https://github.com/AISBench/benchmark/blob/master/ais_bench/benchmark/configs/datasets/aime2026/README.md) 提供 `aime2026_gen_0_shot_chat_prompt`，导出 `aime2026_datasets`，数据为含 `problem`、`answer` 的 JSONL。可以采用此 Chat 配置，保留其数学答案抽取和评分器；执行前仍需核对安装版本。不能将 GPQA 的选择题提取规则套用到 AIME2026。

常规任务按在线 accuracy 流程执行。若目标需要 Agent/Harbor、额外评分服务、不同输入模态或当前版本尚无适配，先查明官方方法，说明具体差异及可行方案，仅对需要用户决定或补充的部分询问。不能因名称不在内置映射中直接拒绝，也不能未经核验就承诺通用命令适用于所有任务。特殊流程经确认后按其真实配置执行，仍串行保存每轮结果、配置和日志。

## 数据准备

先查用户指定路径、容器已有数据和实际 AISBench 配置。可用则复用；没有则自动从该数据集的 AISBench 官方说明指向的来源获取，并保存来源、版本/下载时间、文件 SHA-256。下面是内置默认数据集的准备入口。只读复用原数据，将必要路径覆盖写入每轮独立配置，不修改安装包的共享配置。

| 数据集 | 入口和所需数据 |
| --- | --- |
| GPQA | [官方准备说明](https://github.com/AISBench/benchmark/blob/master/ais_bench/benchmark/configs/datasets/gpqa/README.md) 指向 `http://opencompass.oss-cn-shanghai.aliyuncs.com/datasets/data/gpqa.zip`；从实际配置读取所需 CSV 文件，当前默认为 diamond。保留许可文件。 |
| MMMU-Pro | [官方准备说明](https://github.com/AISBench/benchmark/blob/master/ais_bench/benchmark/configs/datasets/mmmu_pro/README.md) 指向 `https://opencompass.openxlab.space/utils/VLMEval/MMMU_Pro_10c.tsv`。本任务只需 options10 数据，不下载/替换为 vision 版。 |

下载到新暂存目录，检查请求状态、文件格式和内容，避免将 HTML 错误页当作数据。解压前检查成员路径位于目标目录内，不覆盖已有文件。检查磁盘空间、数据文件非空、必需列、所选子集、样本数量；MMMU-Pro 还应通过实际数据加载器验证图像能解码和访问。记录实际使用的范围和计数，不把某个版本的样本数写死。

GPQA 的数据路径是包含所选 CSV 的目录；MMMU-Pro 的数据路径是 `MMMU_Pro_10c.tsv` 文件的绝对路径。模型 tokenizer 路径和数据路径是不同字段。若来源失效、格式与加载器不符、需授权下载或存在不同版本无法选择，提示用户；无响应时复用当前已配置的可用数据，不擅自换源或版本，确实没有可用数据时记录该项无法执行并继续其他数据集。

## 内置默认配置

- GPQA：从 `ais_bench.benchmark.configs.datasets.gpqa.gpqa_gen_0_shot_cot_chat_prompt` 导入 `gpqa_datasets`。当前上游默认 diamond，执行时核对该安装版本的实际子集，不根据 `gpqa` 一词自行扩展到所有 CSV。
- MMMU-Pro：从 `ais_bench.benchmark.configs.datasets.mmmu_pro.mmmu_pro_options10_cot_gen` 导入 `mmmu_pro_datasets`。保留图文 prompt、CoT 和 10 选项评分后处理；不能误用 `mmlu_pro`、4 选项或 vision 配置。

读取上述实际配置和加载器，保持其 prompt、retriever、inferencer、evaluator、数据集级后处理不变。模型级 `extract_non_reasoning_content` 与数据集级答案提取同时存在，不能用前者覆盖后者。验证处理后的答案包含可评分最终答案；解析失败应追溯原始响应，不能为了更高分擅自修改规则。

## 模型默认值和覆盖

默认值唯一保存在 [model-defaults.json](../assets/model-defaults.json)，由辅助脚本生成 `VLLMCustomAPIChat` 模型配置，沿用：`stream=false`、`request_rate=0`、`use_timestamp=false`、`retry=2`、`max_out_len=55000`、`batch_size=16`、`trust_remote_code=false`，采样 `temperature=1.0, top_p=0.95, top_k=0, ignore_eos=false`，模型后处理 `extract_non_reasoning_content`。`path/model/host_ip/host_port/url` 来自本次环境，`abbr` 自动按轮次生成，API key 默认空，有鉴权时在运行环境注入。

用户配置优先于默认值。辅助脚本支持普通标量及 generation_kwargs 覆盖；用户给出完整 Python 评测配置时，先阅读确认其目标和参数，再复制到独立轮次配置并只调整必要的环境/输出字段。Python 配置可执行代码，审查前不要导入。不得静默忽略脚本不支持的覆盖；需要自定义适配器/后处理等时由模型依据明确输入处理并记录。

整批正式评测开始前，按 [上下文长度检查](environment.md#上下文长度检查) 一次性核对必填部署脚本及运行配置中实际生效的 `max_model_len`，通过标准仍是严格大于本批最大有效输出上限，并能容纳各配置的完整输入加输出。复用本批预检记录，不在每轮 AISBench 启动前重复检查。值未知、等于/小于最大输出上限或输入加输出超限时提示用户，未响应则按现有配置尝试测试并将该项记为未确认/失败。`top_k` 不被支持、远程代码要求与 `trust_remote_code=false` 冲突等情况同样提示后沿用当前设置，记录实际执行错误，不自动降 `55000`、降并发、改采样或启用远程代码。检查数据配置/服务/加载器是否存在额外长度限制或参数覆盖；最终请求的有效值才是报告值。512 token 的 curl 预检仅验证对话，不代表正式评测配置已兼容。

多模态在线请求仍优先使用支持图文消息的 `VLLMCustomAPIChat`。验证当前版本从图文数据到请求体的路径，不能把本地 `file://` 原样传给无法访问该文件的远端服务；使用加载器/模板支持的图像转换。若现有适配器不支持，则报告并询问，不自动换为本地模型推理。

模型 `path` 优先由部署与容器挂载发现；当前适配器不需要 tokenizer 时可为空，不为填写字段而要求用户提供权重目录。需要 tokenizer 却没有容器可读路径时，才补问挂载/路径。检查最终请求 URL，避免 `url` 覆盖 host/port 后指向另一服务。

执行前保存配置和 SHA-256，解析所选数据集并核实样本数；用同一适配器完成必要的最小请求检查，预检输出独立保存，不计入正式成绩。兼容性已明确后才启动完整评测。

上游配置：[GPQA](https://github.com/AISBench/benchmark/blob/master/ais_bench/benchmark/configs/datasets/gpqa/gpqa_gen_0_shot_cot_chat_prompt.py)、[MMMU-Pro](https://github.com/AISBench/benchmark/blob/master/ais_bench/benchmark/configs/datasets/mmmu_pro/mmmu_pro_options10_cot_gen.py)、[API Chat](https://github.com/AISBench/benchmark/blob/master/ais_bench/benchmark/configs/models/vllm_api/vllm_api_general_chat.py)。
