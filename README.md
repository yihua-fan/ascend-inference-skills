# ascend-inference-skills

昇腾模型推理开发经验的可复用 Skill 集合。

## 支持 Skill 列表

| Skill | 用途 |
| --- | --- |
| [perf-tester](skills/perf-tester/SKILL.md) | 对已部署模型执行指定在线推理性能 case，完成有限探索、复测与验收 |
| [acc-tester](skills/acc-tester/SKILL.md) | 对已部署模型执行指定数据集的精度测试 |
| [profiling-collector](skills/profiling-collector/SKILL.md) | 采集并解析指定时长的 profiling |

## 在 Codex 中安装和使用

### 1. 安装 Skill

本仓库中的每个 Skill 都是独立目录，包含完整的 `SKILL.md`、辅助脚本、参考文档和资源模板，可以单独安装，无需下载整个仓库。

使用 Codex 自带的 `$skill-installer` 安装指定 Skill。

以 `perf-tester` 为例，在 Codex 中输入：

```text
$skill-installer 安装以下 Skill：

https://github.com/yihua-fan/ascend-inference-skills/tree/main/skills/perf-tester
```

安装目录以安装器返回为准。其他 Skill 只需将 URL 替换为仓库中对应的 `skills/<skill-name>` 地址。

安装后如未识别，可重新加载 Codex。安装 URL 需对应远端 `main` 分支中已发布的 Skill 目录。

### 2. 调用 Skill

安装完成后，通过 `$<skill-name>` 调用对应 Skill。

`perf-tester` 调用示例：

```text
$perf-tester 测试以下已部署模型的性能 case

机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
部署脚本：/mnt/share/xxx/xxx

测试 case：
1. 纯 P 输入 16k，输出 1，配置 Prefix Cache 命中率 0%，卡 TTFT 4s
2. 纯 D 输入 16k，输出 1k，配置 Prefix Cache 命中率 100%，卡 TPOT 20ms
3. 完整 PD：输入 16k，输出 1k，配置 Prefix Cache 命中率 90%，卡 TTFT 10s，卡 TPOT 20ms
```

`acc-tester` 调用示例：

```text
$acc-tester 完成指定数据集的精度测试

机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
部署脚本：/mnt/share/xxx/xxx
数据集：gpqa第1次、gpqa第2次、mmmu_pro
评测配置（可选）：沿用默认配置
```

默认评测配置见：[model-defaults.json](skills/acc-tester/assets/model-defaults.json)

`profiling-collector` 调用示例：

```text
$profiling-collector 采集 1s profiling

机器信息：ssh root@xxx.xxx.xxx.xxx
容器名称：xxx
部署脚本：/mnt/share/xxx/xxx
性能测试case（可选）：输入 128k，输出 1k，配置 Prefix Cache 命中率 100%
```

默认性能测试 case 见 [load-defaults.json](skills/profiling-collector/assets/load-defaults.json)
多实例或 P/D 分离场景默认采集全部模型实例；指定实例时仅采集所选实例。
