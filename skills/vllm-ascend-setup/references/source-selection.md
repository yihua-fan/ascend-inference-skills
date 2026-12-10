# 版本选择与源码叠加

先按 [安装必要性判断](installation.md#安装必要性判断) 检查目标源码与实际安装。已满足的组件只保存检查依据，不执行本页的分支创建、源码切换或重复叠加；以下修改步骤仅适用于仍需改变的组件。

## 安装前记录

容器内使用非交互 `docker exec`（或实际已有容器管理工具）运行命令，无需强制分配 `-it`。核实用户指定容器确实存在、运行中且可访问，不创建新容器。

在每个涉及仓库记录 `git status --porcelain=v1 -uall`、HEAD SHA、分支、origin、浅克隆状态、submodule 状态及当前 merge/rebase/cherry-pick 操作。检查忽略的构建产物以判断可复用来源，但不清空它们。保留 tracked diff、必要的未跟踪文件清单和原有引用；备份不是自动覆盖用户工作的授权。

origin 应对应本组件的官方仓库，或用户明确指定的 fork/镜像。发现指向其他项目先询问，不替换 origin。默认仓库路径不存在时先查看指定工作区及包的 editable 元数据；缺少克隆所需位置/来源时询问。只有目标和来源明确且用户确需新源码副本时才 clone 到新的目录，不覆盖已有目录。

## 精确获取基线

**默认沿用镜像源码**：用户只说“叠加 PR20946”或应用某个补丁而没有指定基线时，先记录容器当前源码的 HEAD，以该 SHA 创建本次工作分支后叠加，不获取/切换 main。这里的叠加基线与“现有算子产物对应源码”是两类证据，不能混用。

以下均为**容器内 Bash 示例**，执行前替换已核实参数。使用正确引用/参数列表，SSH 外层不要直接拼接用户字符串；ref 不能以 `-` 开头，必须通过 `git check-ref-format` 或准确 SHA 校验。不要执行用户提供 patch 中附带的 shell 命令。

Tag 示例：

```bash
git ls-remote --exit-code --tags origin 'refs/tags/v0.33.0'
git fetch --depth=1 origin 'refs/tags/v0.33.0:refs/tags/v0.33.0'
git rev-parse 'refs/tags/v0.33.0^{commit}'
```

annotated tag 应解析到 commit，记录 tag 与 commit 的对应。远程 tag 不存在时报告，不能回退 latest；本地同名 tag 与远端不一致时保留并询问，不能强制覆盖。预检 remote refs 后记录本次获取结果，若查询与 fetch 之间 ref 移动，以实际获取的 SHA 为准并说明。

**明确 main 最新时才更新**。先获取远程 main 的实际代码，再从所获取的 SHA 创建工作分支；只运行 `ls-remote` 或直接 merge PR 都不算更新 main。分支示例（run ID 运行时生成，禁止复用示例）：

```bash
git ls-remote --exit-code --heads origin 'refs/heads/main'
git fetch origin 'refs/heads/main:refs/setup/run_001/base'
git rev-parse 'refs/setup/run_001/base^{commit}'
```

固定 commit 使用足够长且不歧义的 SHA，先确认来源和存在性。只获取需要的对象；若服务器不允许直接 fetch SHA，则获取其已确认所属分支/tag，再验证目标对象。不要因为仓库浅克隆就无条件下载全部历史。

解析基线后，使用不与已有分支冲突的 `setup/<run_id>/<component>` 工作分支，以准确 SHA 起点，例如 `git switch -c setup/run_001/vllm-ascend <base_sha>`。先确认工作区干净及无进行中操作；不要 `checkout -f`、`reset --hard`、`clean -fd`，也不要修改用户的 main 分支。若采用新 worktree，注意原生产物未必随之存在，不能沿用旧目录的“无需编译”判断；完成安装后需保留 worktree。

## 叠加 PR、commit、patch

PR 属于对应组件仓库，不从编号跨仓库猜测。对已确认来源获取 PR head 到本次唯一引用：

```bash
git fetch origin 'pull/20946/head:refs/setup/run_001/pr_20946'
git rev-parse 'refs/setup/run_001/pr_20946^{commit}'
git merge --no-edit refs/setup/run_001/pr_20946
```

“main 最新 + PR”必须先基于本次获取的 main，再合并 PR；不能直接在镜像原分支 merge。记录远程 PR head 的 SHA、合并前后 SHA 和结果。PR 已合入时可记录无需重复应用，但须确认实际代码/提交关系；“没有冲突”不证明 PR 一定包含目标修改。不得默认使用 GitHub 的测试 merge ref 代替 PR head。

浅历史缺少共同祖先时，针对基线与 PR 所在历史有限加深并重新核对 merge-base；不要使用 `--allow-unrelated-histories` 强行合并。存在冲突时显示冲突文件及必要摘要，询问语义选择，不自行选择 ours/theirs、丢弃 hunks 或换成另一个 PR。

用户明确要求应用某个提交时默认 `git cherry-pick <sha>`；若是将整个版本切到该 SHA，则用作基线，不能混淆。连续多个提交保留顺序；merge commit 须确定 `-m` 主线，不能猜。空 cherry-pick/已应用时核对差异并记录，不能把跳过当成新应用。

patch 需有明确路径或来源，获取后保存 SHA256，检查文件目标不超出所选仓库，不跟随可疑符号链接。普通 diff 先 `git apply --check`，再应用；用户要求保留邮件 patch 提交信息时用 `git am` 并记录生成提交。失败或格式不明时询问，不试探性执行 patch 附带命令。普通 `git apply` 可保留为本次已知未提交修改，报告记录 `HEAD + patch SHA256 + diff`；编译差异必须包含这些工作区修改，不能只比较两个 commit。

最后检查 `git status`、`git diff --check`、`git log --oneline -8`，记录完整最终 SHA、叠加顺序、patch 哈希及未提交差异。只有本次明确应用的改动可进入安装；遇到额外外部变更先核对。实际版本字符串可能是开发版本，不能仅凭其是否等于输入数字判断 PR 应用结果。
