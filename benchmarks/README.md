# 阶段二基准评测 V1.0

## 阶段三协作对照

从仓库根目录准备后端环境并生成一轮固定题库结果。默认使用合成响应，检查评分、分歧、回退和证据摘要。

```bash
(cd backend && uv sync --locked --python 3.12)
PYTHONPATH=backend:. backend/.venv/bin/python -m benchmarks.collaboration_benchmark artifacts/collaboration
```

生成的 `collaboration.json` 可从「扩展测试能力 → 多 Agent 协作」导入，也可通过 Agent Evaluation 上的链接进入。服务端核对 12 个固定场景、每题三轮及证据摘要。两条路径使用相同只读证据，分析或审核超时时以单 Agent 答案回退。合成响应只能验证流程，晋级记录需要真实 Harness、正确率提升、证据完整性和用量预算。

已安装并登录原有 Harness 时，先加 `--smoke` 验证一个固定合成样本，再用 `--harness` 运行整轮。同一模型处理全部节点。只提交预置合成观察，实际 Token 从 Harness 消息用量读取。输出应放在 Git 忽略的 `artifacts/` 目录。

在已启动阶段一 API、Worker 和合成站点的 WSL 环境中，从仓库根目录运行。真实诊断沿用已登录的 DeepSeek Harness 网页配置，Harness 版本固定为 `0.2.2-rc.5`。

```bash
bash benchmarks/run_phase2.sh
```

每次运行创建新的本地证据目录和合成项目。命令打印目录，业务或模型检查失败时退出非零。题库、预期状态和重复次数固定在 `phase2_scenarios.json`。测试脚本和审批工件调用现有产品接口生成，每个正式执行使用新的工件摘要及审批记录。基线记录中的 `baseline_commit` 标识阶段一验收代码，`git-head.txt` 记录本次运行的仓库提交。

| 检查 | 判分依据 |
|---|---|
| 订单 API | 七步 HTTP 状态序列、取消后支付被拒、末两步的订单状态和支付记录断言。 |
| 购物车 | 登录邮箱、密码和提交控件的页面快照均有一个已验证匹配，购物车真实业务断言通过。 |
| 错误密码 | 执行已审核的拒绝登录用例，错误提示与未登录状态断言通过。 |
| 故意失败 | 前四步通过，第五步为预期的购物车断言失败，截图和 Trace 与产品 SHA-256 一致。 |
| 审批边界 | 每条场景提交错误审批摘要时均收到 `APPROVAL_REQUIRED`，之后才提交已批准的真实工件。 |
| 真实模型诊断 | Harness 只对目标 Run 调用一次 `get_test_result`，回答逐项核对运行编号、失败步骤、原因码、证据哈希及数量差异，并给出下一步。数量是提示词给出的合成用例观测，执行证据证明失败步骤和摘要。 |
| 模型异常 | Harness 请求回环模拟端点，实际触发流空闲 `TIMEOUT` 和非法 JSON `MALFORMED_RESPONSE`。两项均须在 60 秒内结束并且项目新增任务数为 0，端点恢复后须读到完整回复。 |

`runs.json` 汇总每条业务评测，各场景子目录保存计划、运行详情和可复核证据。`harness.json` 汇总真实诊断和故障验证。诊断证据保存可见回复、结构化工具调用和可取得的用量。模型费用缺少账单则留空。`model-faults/` 保存本地故障验证的 Harness 事件。

每条业务耗时从提交已审批工件开始，到读取终态为止。诊断耗时包含建会话、发起提示词和接收结果。故障耗时包含 Harness 启动与重试。比较版本时使用同一题库、环境和判分口径。

## 导入 Dashboard 的 Agent 质量评测

在仓库根目录运行 `bash benchmarks/run_phase2.sh --structured-diagnosis`，用本轮验收采用的 V2 提示词完成业务和 Harness 基准。在同一结果目录运行合成文档只读评测，另按 [定位维护复跑说明](../README.md#阶段-2-web-定位维护) 生成隔离定位结果。将以下示例中的目录替换为本轮输出路径。

```bash
python3 benchmarks/evaluation_security.py artifacts/benchmarks/本轮目录
python3 benchmarks/agent_evaluation.py artifacts/benchmarks/本轮目录 \
  artifacts/benchmarks/本轮目录/evaluation.json --locator artifacts/runs/locator-replay
```

如果 Ubuntu 使用 Windows Docker Desktop 且 WSL 内没有 Docker socket，先在仓库的 PowerShell 中运行固定业务题。

```powershell
$repo = (Get-Location).Path
$out = New-Item -ItemType Directory -Path ('artifacts/runs/evaluation-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
docker.exe compose --env-file .env -f infrastructure/compose/compose.yaml run --rm --no-deps -T `
  -v "$repo/benchmarks:/benchmark:ro" -v "$($out.FullName):/output" `
  -e JTP_BENCHMARK_OUTPUT=/output -e PYTHONPATH=/app/backend:/app `
  --entrypoint python tests /benchmark/phase2_runs.py
```

在 WSL 确认 `docker.exe compose ps` 可用后，执行 `export JTP_BENCHMARK_DOCKER=docker.exe`，然后执行 `python3 benchmarks/phase2_harness.py artifacts/runs/本轮目录 --structured-diagnosis`。若容器生成的子目录对 WSL 不可写，在 PowerShell 中将目录内容复制到新目录，再用该副本执行 Harness、合成文档评测和打包。

迁移到 `0010_p2_evaluation` 后，在 Dashboard 选择项目，打开 Agent Evaluation，导入生成的 `evaluation.json`。历史 V1.0 目录使用同一个打包命令，末尾替换为 `--historical`。每轮保留原始证据目录。服务端按固定规则重新计算得分，导入包中的记录属于本地操作者采集的观测。点开样本可看断言和证据摘要，存在源运行时也可跳转至源项目查看步骤和附件。

对比使用相同环境与判分规则，按样本编号匹配。历史基线有 18 项，新题库增加 6 项。业务故意失败题按指定步骤和证据计分。三轮稳定性比较同场景的观测结果，模型或 Runner 未产生的观测按缺失处理。耗时为已采集样本的均值。

## 导入模型用量和核对账单

迁移到 `0013_p2_model_calls` 后，将生成的 `evaluation.json` 导入目标项目，取得该轮评测 ID。在仓库根目录运行下列命令，将本轮真实诊断的原始用量链接到评测样本。导入会核对原始消息中的 Token 及证据摘要。相同调用编号和内容可重复导入。命令中的调用编号由 Harness 会话 ID 与消息序号组成。

```bash
python3 benchmarks/model_usage.py artifacts/runs/本轮目录/harness.json \
  --project 项目ID --evaluation 评测ID --output artifacts/runs/本轮目录/model-usage.json
```

在 Dashboard 打开「模型调用与费用」核对用量。也可以按本地 OpenAPI 的 `POST /api/v1/model-calls` 格式导入用量，并附上价格和来源生成估算。取得可对应到该次调用的账单时，在调用记录中填写实扣金额、币种、账单行号和证据摘要，再确认保存。测试账单单独统计。缺少服务方账单时，实际费用显示「未采集」。

## P6-21 离线协作候选评测

使用后端锁定环境，从仓库根目录运行。输出目录必须尚不存在，避免覆盖历史记录。

```bash
PYTHONPATH=backend:. backend/.venv/bin/python -m benchmarks.collaboration_candidate artifacts/runs/candidate-original
PYTHONPATH=backend:. backend/.venv/bin/python -m benchmarks.collaboration_candidate artifacts/runs/candidate-independent --manifest "$FROZEN_PATH" --sha256 "$FROZEN_SHA256"
```

第二条命令由未参与调优的评测者执行。先独立冻结 12 道题、真值、任务分布、模型版本、计量规则、评分器和配对方式，再通过冻结记录提供摘要。封存题面、答案、逐题输出和清单，只向调优者提供汇总。摘要比对用于检查文件一致性，无法证明评测者身份或冻结时点。留出文件须保存在受控目录，避免提交或纳入构建上下文。

每题三轮，对照组与候选组各自配对同一固定基线。固定响应函数只接收观察、阶段、初答、位置和指令，不接收真值。每轮首题模拟分析超时，第二题若进入模拟审核则返回无效结果。其余回答由预设规则生成。仅用于复验调用路径，提示词效果无法通过这种方式衡量。

候选分析关注实体、版本与终态，复核负责反查归属和冲突。只有初答为证据不足、引用单条且命中明确缺证短语、其他观察未命中权威终态关键词时，才执行本地规则复核。关键词可能漏判，真实业务须单独验证。缺陷、冲突和其他不满足要求的初答仍交给模拟审核。沿用原评测器的回退条件，初答或复核不可用时重新执行基线角色，不复制已测基线结果。回退不带初答，保留来源、状态、耗时和用量。

- metadata.json 记录题库与候选摘要、原门槛和模型别名。reference 与 candidate 的 pairs 文件保存阶段账本，score 文件保存原评分器输出。fixture_calls 仅统计协作侧的模拟调用，不含每组 36 次配对基线与本地复核。LOCAL_RULE 固定模拟 1 毫秒和 0 Token，其他阶段也使用合成值。缺失用量保留为空。
- 原门槛要求准确率提升至少 10 个百分点，P95 和平均 Token 比均不超过 1.5，证据一致率至少 90% 且达到基线，所有引用属本题，回退可追踪。此命令固定使用 live=False，评分为 HOLD，评审待 E03。不能将结果导入为真实计费或晋级依据。
- E03 到位后先锁定不可变模型版本、授权与费用边界，另接真实调用计量，逐次核验请求、重试、回退和账单。保留原题与独立留出集的三轮配对。人工复核真实登录与组织隔离后才能决定晋级，默认单 Agent 保持不变。
