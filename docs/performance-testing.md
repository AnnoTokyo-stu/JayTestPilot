# 隔离 HTTP 负载与监控

部署管理员启用 `JTP_PERF_ENABLED=true`。默认使用 k6。升级时重新构建 perf-runner-image、API、Worker 和 Dashboard，确保 k6 镜像含有采样脚本。JMeter 使用现有 5.6.3 原生镜像和库校验。通用脚本使用 Python 标准库，Locust 通过 HttpUser 发起请求，两者共用隔离 Python 镜像。新增 Locust 2.32.10（MIT）用于运行 Python HTTP 用户，专用 Worker 及默认 Worker 的宿主机都需要预载镜像。

```bash
docker pull locustio/locust@sha256:878af5232072a7379157ddfbb87a63a4be54c854f7bee4626aab4831fcadb88c
```

在工作台「性能测试」选择项目、隔离环境与引擎。提交后由审核人核对场景、环境和摘要并批准，操作员再执行。运行中可申请取消。API 使用 `POST /api/v1/performance-runs`，请求体包含 project_id、environment_id 与 scenario。以下为通用脚本的 scenario 示例。

```json
{"engine":"generic","script":["/items/alpha","/items/beta"],"rate":2,"vus":2,"seconds":3,"expected_status":200,"p95_ms":500,"p99_ms":1000,"min_rps":1,"max_error_rate":0.05}
```

- engine 支持 k6、generic、locust、jmeter。默认 GET /openapi.json。仅内置合成目标的 generic 允许轮询上述两条商品路径及 /openapi.json，最多十个步骤。禁止自定义代码、地址、请求头和写请求。
- 同项目共享并发配额。每次 1–5 个虚拟用户、1–10 请求/秒、2–60 秒。JMeter 使用不超过用户上限且可整除请求速率的最大线程数，固定次数循环，间隔另计响应耗时。其他引擎按目标到达速率调度。请求量受预算限制，实际吞吐可能低于目标。
- summary 返回的 samples 每行依次为结束时间（Unix 毫秒）、耗时毫秒、状态码。吞吐为请求数除以配置秒数与首个请求开始至最后响应结束秒数的较大值。错误率按不符合预期状态的数量除以请求数。P95/P99 按耗时升序取 ceil(N × p / 100) 的第一个对应秩次。状态断言仍独立生效，因此允许错误率不抵消断言失败。alerts 标出超限项。无样本、超过预算或异常退出须检查执行器。
- resources 按运行记录相对时间、执行器 CPU 累计纳秒和内存、当前项目排队的性能运行数与执行中的应用任务数、平台数据库 SELECT 1 往返时间。工作台展开「资源采样」查看曲线和明细。监控缺失显示空值。应用任务和数据库探针仅反映平台侧，不代表被测业务内部指标。
- 同环境版本、场景及节点数的成功运行可以比较基线。多节点按速率比例分摊最低吞吐，报告展示最高节点 P95/P99。各分片保留原样本，最高节点分位数不代表全池合并后的分位数。

## 专用 Worker

1. 为各专用节点建独立的 `kind=runner` 账号，授予获授权项目的 `operator`，将原始凭据注入 `JTP_PERF_NODE_A_TOKEN` 和 `JTP_PERF_NODE_B_TOKEN`。
2. 准备上述执行器镜像。用既有的 Compose 文件追加 `-f infrastructure/compose/performance-nodes.yaml --profile performance-cluster`，启动 `worker-perf-a worker-perf-b`。在每台 Worker 主机准备名称符合配置且标记为内部网络的合成 SUT 网络。
3. 配置的是整次运行的请求速率和虚拟用户数。双节点将整数总量按节点分配，余数给排序靠前的节点。每项目同时最多一条性能运行，每专用 Worker 同时保留一个分片槽位。API / Web Worker 使用自己的队列与配额。
4. 通过 Dashboard 或 `GET /api/v1/performance-runs/{id}/summary?project_id=…` 下载结果。成功需要所有分片通过各自阈值。报告保留节点阈值与摘要校验值，汇总请求数、错误数、错误率、丢弃数和各节点速率之和。延迟汇总使用最高节点 P95。缺少分片指标时标明不完整。
5. 用另一条相同项目、同环境版本、同场景、同节点数的成功结果作为基线。Dashboard「与基线比较」或 API `/{id}/comparison?project_id=…&baseline_id=…` 返回当前值、基线值及变化。
6. 节点失联时，存活的授权 Worker 将超期分片标记为 `RUNNER_LOST`。已启动分片留待原节点重启清理，保留本次失败结论。也可在执行过程中申请取消。

保留有项目操作权限的普通 Worker，以便专用池全部失联时仍能检查心跳。已启动分片保留原节点归属和清理错误。原节点恢复后清理带有对应标签的容器，保留 RUNNER_LOST 失败结论。若所有普通和专用 Worker 一起停止，需等授权 Worker 恢复后再检查。

## 隔离验收的资源记录

在专用 CI 机器运行 `benchmarks/performance_resources.py` 时，将 PERF_PROJECT 设为本次 jtp-ci-run- 开头的临时 Compose 项目名，挂载独立的 /output 输出目录。仅在可信验收环境授予 Docker 访问权限，日常服务无需此脚本。脚本核对项目及服务标签，记录临时 api、worker、postgres、sut-a 的累计 CPU 时间和内存。每轮后间隔 0.5 秒，写入 services.jsonl。验收结束创建 /output/stats.done，或等待 240 秒自动停止。按 at_ms 与各运行的 resources 时间范围关联，保留实际时间间隔。CPU 用量取相邻采样差值，内存取采样瞬时值。
