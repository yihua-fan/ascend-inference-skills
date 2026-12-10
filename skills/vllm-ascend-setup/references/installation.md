# 环境检查、编译与安装

## 安装必要性判断

在 checkout、创建工作分支、编译或 pip install 之前，分别判断两个组件是否已满足用户要求。只读查询版本与导入路径不需要停止已有服务。

1. **目标源码**：将指定 tag/commit、明确要求最新的分支及全部 PR/commit/patch 解析为可核对目标，比较当前源码与叠加状态。仅要求 0.33.0 时检查准确 tag/源码关系；只给 PR 时基于当前镜像源码检查其是否已应用；明确 main 最新时查询远程 main 的实际 SHA。不要只看版本文件字符串或本地旧 main。
2. **实际安装**：使用选定 Python，在源码目录之外的新进程读取 `__version__`、包元数据和实际模块路径。确认该环境已安装要求的版本且来源可对应目标。editable 应指向正确源码；正常 wheel 安装可通过镜像/包构建来源等证据核对，不要求为了符合 editable 模板而重装。检查本次需求涉及的必要导入/依赖状态，不要求无变更复用时补造旧编译基线。
3. **决定动作**：源码与实际安装均满足、没有待应用叠加或已知需要修复的问题时，该组件标记“已满足，跳过安装”。不执行源码切换、重复 merge、编译、pip install、构建依赖安装或维护停机；只保留检查记录。只一项满足就只跳过该项；两项均满足则完成只读检查后交付。
4. **区分异常**：仅源码相同但包缺失/不同版本/路径错误，或者导入失败时，报告差异并按原因采取必要的安装或最小修复，不能把“源码相同”写成已完成。现有工作区含不明修改时先核对，不因版本号相同而掩盖差异。无法确认来源时记录未确认并继续查证，仍有歧义再询问，不盲目卸载重装。

例如：镜像源码为 v0.33.0，容器目标 Python 的 vLLM 元数据及 `vllm.__version__`、导入路径均匹配且正常，则无需再执行 vLLM 的 pip 命令。vLLM-Ascend 若有新的 PR 仍需应用和安装，不能因此把 vLLM 一并重装。后续若另一个组件的安装/必要依赖修改影响了已跳过组件，结束前重新核对其状态；发现问题再按实际原因修复。

下面的编译方式与安装命令只用于确需安装的组件；“跳过整个安装”与 `COMPILE_CUSTOM_KERNELS=0`（仍执行 pip 安装）不同，不可混用。

## 同一 Python 环境

通过 SSH 进入指定容器后，确认安装使用的 Python 绝对路径、`python -m pip --version`、两个组件的已安装版本及 editable 来源，保存当前依赖清单和 `pip check` 结果。检查容器架构、NPU 型号、驱动/CANN、torch、torch_npu、编译器和当前版本要求的构建依赖。不要求用户手填这些值。

读取**本次最终源码**的 `pyproject.toml`、setup/requirements 文件以及对应版本的官方兼容信息；检查用户要求的 vLLM 与 vLLM-Ascend 是否相容，不将两个同号版本自动视为兼容。不同机器或镜像的构建条件不可套用。发现活动服务使用目标 editable 源码或 Python 环境时，在 checkout 和安装前处理维护范围；安装授权不自动包含停止业务服务。

`--no-build-isolation` 使用现有环境中的构建依赖，`--no-deps` 不补运行依赖。缺少明确的必要辅助构建包时可按源码约束安装到该容器环境并记录；若需变更 torch/torch_npu/CANN/驱动等基础栈、另一个未指定组件或版本关系不确定，先询问，不直接交给 pip 大范围解析升级。

vLLM 安装会解析依赖：若当前 pip 支持，先用同样配置执行 `--dry-run --report <独立文件>` 检查计划变更；否则查看源码约束和现有包逐项核对。计划会替换兼容计算栈时先询问。需要约束文件时从已验证环境生成，不伪造版本、不用 `--no-deps` 掩盖不满足的要求。pip 源认证从安全运行环境提供，不写入记录。

## 是否重编算子

判断基线应是**现有可用原生产物对应的源码 SHA**，不是随手取当前 HEAD、PR 父提交或最近一个 commit。镜像元数据、可靠构建记录、对应产物位置/哈希可提供依据；仅看到 `.so` 存在不能证明来源。基线未知就全量编译。

允许跳过编译需同时满足：

- 现有原生产物实际存在，并且当前安装位置能继续找到它们，来源与所选基线可追溯；新 worktree/源码路径切换后重新检查。
- 与产物构建时相比，Python ABI、torch/torch_npu、CANN、编译相关硬件/设备类型等未变化；无法确认就全量。
- 相对基线的**全部最终差异**仅涉及普通 Python 运行时代码（无变化也可复用）。必须包含 branch 更新、全部 PR/commit、tracked patch、未跟踪新文件和 submodule，不只检查最后一个 PR。
- setup.py、构建脚本、依赖声明、cmake、csrc、生成器、原生扩展、二进制、submodule 变化或无法分类的路径均按全量处理，即使其中有 `.py` 文件。疑似算子生成器/API 依赖变化由模型复核，不能把脚本的候选结果当成 ABI 证明。

辅助命令，以下两个确认开关由模型完成真实核对后使用，不要求用户填写：

```bash
python3 /absolute/skill/scripts/build_mode.py \
  --repo /vllm-workspace/vllm-ascend \
  --baseline <产物对应的完整SHA> \
  --artifacts-confirmed --abi-confirmed
```

基线或确认开关缺失时输出 full；符合条件时输出 skip-kernels 及差异清单。脚本只做本地 Git 只读检查，不安装、不判断 PR 语义、不自动证明产物来源。执行安装前重新检查 SHA/差异未被外部修改。

## 安装命令

以容器实际 Python 替换下面的 `python3`，在正确源码目录执行；工作目录要记录。用户指定镜像/约束优先，否则沿用以下来源。

vLLM：

```bash
cd /vllm-workspace/vllm
VLLM_TARGET_DEVICE=empty python3 -m pip install -v -e . \
  --no-build-isolation \
  -i https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple
```

vLLM-Ascend 全量（显式设为 1，避免继承旧的 `COMPILE_CUSTOM_KERNELS=0`）：

```bash
cd /vllm-workspace/vllm-ascend
COMPILE_CUSTOM_KERNELS=1 python3 -m pip install -v -e . \
  --no-build-isolation \
  --trusted-host triton-ascend.osinfra.cn \
  --upgrade-strategy only-if-needed \
  --extra-index-url https://triton-ascend.osinfra.cn/pypi/simple \
  --no-deps
```

确认可复用现有算子时同一命令仅改为 `COMPILE_CUSTOM_KERNELS=0`。当前版本不认识该变量或行为发生变化时查看实际 setup/构建源码并适配；不要假设变量存在就一定生效。

保留文档指定的 HTTPS Triton 源及限定主机选项，不扩大为全局禁用 TLS。下载权限/镜像不可达时说明具体错误并询问可用来源；不随意替换来源。使用非交互日志捕获和真实退出码，`tee` 成功不代表 pip 成功。长时间构建可作为可断线存活的远程任务运行，记录任务 PID/开始时间；重连先查询，不能重复并发安装同一环境。

“全量”意味着实际重新编译所需原生产物，不能只看到 pip 退出 0。检查编译日志、构建依赖/子模块和产物路径。若旧构建缓存可能污染结果，按该版本构建方式将**已确认的生成目录**移动到本次备份位置或使用独立构建目录；先验证绝对范围，禁止 `git clean -fdx` 或删除未知源码/用户文件。不能复制另一个版本的 `.so` 来伪装重编成功。

需要子模块时只更新目标提交明确要求的子模块，并保存实际 SHA；用户已有修改不覆盖。一项安装失败后不要继续依赖它的下一项。缺工具/依赖、源码不兼容、磁盘不足等应按日志定位，不能无限重试相同命令。

接口核对来源：[vLLM-Ascend 安装说明](https://docs.vllm.ai/projects/ascend/en/latest/getting_started/installation.html)、[setup.py](https://github.com/vllm-project/vllm-ascend/blob/main/setup.py)、[构建依赖声明](https://github.com/vllm-project/vllm-ascend/blob/main/pyproject.toml)。执行时匹配选定版本，不把这些链接中的最新版本写成固定默认值。
