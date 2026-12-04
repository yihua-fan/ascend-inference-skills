# 采集与解析

## 生成负载命令

辅助脚本不建立 SSH、不修改部署，不检查目标工具版本；由模型发现环境后上传到适合的运行位置。不要让用户填写内部 JSON。若只传输脚本，`load_plan.py` 还需要保留同级上层 `assets/load-defaults.json` 的目录关系。

```bash
python3 scripts/load_plan.py --duration 1 --role P --instance p_01
```

可选 `--case /absolute/case.json` 覆盖默认字段；例如：

```json
{"input_len":"32k","output_len":1,"concurrency":8,"prefix_percent":0}
```

支持字段与 [默认值](../assets/load-defaults.json) 一致；`--python` 和 `--wrapper` 可填已发现的解释器和封装路径。输出 JSON 含规范化 case、推导出的 `data_num`、容器内 argv/命令及目录名。不接受独立的 `data_num`，保持并发乘 4。该目录名用于单个采集实例，负载仍按整个选定 case 发起，不为每个 worker 重复压测。

默认完整命令：

```bash
python3 aisbench_test.py \
  --input_len 16384 --output_len 1024 --data_num 16 \
  --concurrency 4 --request_rate 0 --dataset_type prefix_cache \
  --repeat_rate 100% --prefix_num 1 --prefix_test
```

在隔离工作副本中执行。Shell 引用按 SSH、容器、POSIX 各层处理，优先用参数列表或上传脚本，不把 JSON 字符串直接拼接成 shell。捕获完整 stdout/stderr 和 AISBench 原生日志；封装内部管道退出码可能掩盖 AISBench 失败，要核对实际日志和请求结果。

## 等待有效负载

启动一次可断线存活的后台负载任务，记录准确 PID、PGID、进程开始时间、命令及日志位置。可用受控 Python `Popen(..., start_new_session=True)` 或当前容器已有任务管理器创建独立进程组；实际进程身份应在终止前重查，不能仅按名称匹配。

用户指定输出 1 的纯 P case 也需在正式请求计算阶段采集。`--prefix_test` 会先预热；通过当前封装源码和日志识别预热结束与正式负载阶段，再核对推理请求活动。不要将数据集生成、模型预热、缓存预热、结果汇总阶段当作有效推理窗口。保存观察依据和采集前后负载状态。可设置并记录合理的启动观察上限，超时后报告具体原因。

预检要判断一次 `concurrency*4` 请求能否覆盖目标时间。无法判断时观察；提前结束则记录窗口不足，询问是否调整并发或重新执行，不自动增加请求总数、重复无限压测或只采空闲服务。用户未提供多个 case 时不开展性能调优搜索。

## 同步控制各实例

开始前保存原目录文件的相对路径、大小、mtime/必要的哈希和已有 rank 子目录；确认没有其他正在使用该 profiler 的任务。确定本轮的全部控制端点，创建 `targets.json`，结构见 [targets.example.json](../assets/targets.example.json)。一条记录对应一个独立控制域，其下可能包含多个 worker；不能针对共享同一 profiler 的 API 副本重复操作。

`base_url` 是管理接口前缀（通常不含 `/v1`），脚本追加 `/start_profile`、`/stop_profile`；需要 API key 时增加 `token_env` 指向运行环境已安全注入的变量。脚本不接受 URL 中的用户名/密码/query，不跟随重定向，不保存令牌或响应正文。端点应从同一控制器位置均可达，可使用已有 SSH 连接的回环转发。跨主机不能共同访问且无法转发时，询问可行连接方案，不静默漏采。

```bash
python3 scripts/capture_window.py \
  --targets /absolute/run/targets.json --duration 1 \
  --start-timeout 30 --stop-timeout 300 \
  --output /absolute/run/profile-control.json
```

输出文件必须尚不存在，父目录需已创建且可写。控制器以线程并发操作目标。每个实例从发出 start 前的单调时钟开始计时，等待 start 成功后仅等待剩余时间，再发出 stop；若 start 返回晚于目标间隔，则立即 stop 并如实记录实际超时。不同实例开始有偏差，输出 `start_spread_seconds`；不能声称硬件严格同步或有效 NPU trace 精确持续指定秒数。

控制器处理 SIGINT/SIGTERM 时提前停止自己的采集；start 的超时/传输错误或 5xx 可能是部分成功，会尝试 stop 并记为失败待核对。明确 4xx 拒绝时不当作已成功启动。某个实例失败不会阻止其他已启动实例收尾。HTTP 失败不无限重试：读取实际服务日志与文件后再决定补救，未知状态不直接再 start。

采集日志的 `control_ok` **仅表示请求控制结果**，不是产物验收。记录实际间隔与目标差值，用户有时间误差限制时按其要求判断；没有限制也须披露显著偏差，不自行将超长/过短采集标为满足时长。信号中断前尚未开始的实例不再启动。远程任务应避免 SSH 断连造成控制器突然消失；SIGKILL、机器故障等无法保证 finally 执行，重连后按清单核对并结束本次状态未明的 profiler。

## 落盘、结束负载、解析

1. `/stop_profile` 可能耗时落盘，HTTP 超时不代表服务已经停止；检查实例日志/进程和文件写入状态。默认 stop 超时 300 秒，可按实际数据量调整并记录。等待全部涉及 worker 的刷新完成，设置有限观察预算；不要重复 stop 干扰正在解析/写出的进程，也不要以 HTTP 2xx 代替落盘检查。
2. 收集完成后可停止本次负载，无需等待整个 benchmark。核对进程组属于本次任务，先发送 SIGINT，给予有限退出时间；再视情况 SIGTERM。最后强制结束仅限已核对的本次进程组并记录原因。禁止误杀模型服务/其他压测；断连后 PID 可能复用，必须核对开始时间和命令。停止客户端后检查仍在运行的请求是否结束。
3. 在服务侧或同一真实挂载目录可见且版本兼容的环境运行解析，读取当前版本的 `analyse` 用法。默认使用服务环境的 torch_npu，不为解析另装不兼容版本。

```bash
python3 /absolute/skill/scripts/profiler.py \
  --path /exact/effective/torch_profiler_dir > /absolute/run/analyse.log 2>&1
```

脚本核心为 `from torch_npu.profiler.profiler import analyse; analyse(path)`，使用显式入口保护，不能把固定历史目录写入脚本。路径必须与部署中生效的原始 profiling 目录一致。一个共享实际目录解析一次；同一文本路径位于不同主机/不同容器文件系统时不是同一实际目录，须分别处理。

已有目录可能含历史数据，`analyse` 可能扫描历史内容；保留原始目录并用采集前后清单、rank/进程和时间确认本次产物。不得清空目录，也不得声称所有文件均来自本次。解析前保存已有解析产物清单，需要保护会覆盖的历史解析产物时先复制备份。自动解析已产生结果时核实是否需要再次离线解析，避免并发解析同一目录；最终报告实际使用自动还是离线解析及日志。

`analyse` 返回后按 [结果规范](results.md) 验收，不只看进程退出码。参考 [Ascend PyTorch 离线解析说明](https://github.com/Ascend/pytorch/blob/master/docs/en/developer_notes/ascend_pytorch_profiler_user_guide.md)。配置路径保留；按实例命名的归档副本只在解析完成且归属清楚后创建。
