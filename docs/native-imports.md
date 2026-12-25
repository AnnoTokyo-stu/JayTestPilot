# Postman 集合与 JMeter 计划

阶段 5 首轮使用独立 Docker Worker 与合成环境。选择 `http://sut-a:8001` 或 `http://sut-b:8001`。工作台的「Postman 集合」与「JMeter 计划」分别位于 API 测试和扩展测试能力下。JMeter 和 k6 共用项目内一个性能运行名额。

## 执行器安装

本版 Newman 依赖锁已更新。升级时重新构建 Postman 镜像，并核对 Worker 的实际镜像 ID。显式配置 JTP_POSTMAN_RUNNER_IMAGE 的部署需同步更新，旧 p6 标签仅供历史复验。

在 Linux x86-64 Docker 主机的仓库根目录执行 `bash scripts/build-native-runners.sh`。构建需要 npm、curl、unzip、sha256sum 和 sha512sum。可用环境变量 JTP_JMETER_ZIP 指向已有 Apache 5.6.3 压缩包。分别生成 jaytestpilot-postman:p623-389c22a28d 和 jaytestpilot-jmeter:p6。启用性能任务时设置 JTP_PERF_ENABLED=true，按项目部署步骤升级数据库到 0027_p5_native_inputs，更新 API、默认 Worker、两套订单合成服务和 Dashboard。每次运行独占一个只读容器，挂载 32 MiB 临时目录，限制为 1 CPU、512 MiB、96 个进程，结束后强制清理。

[镜像构建脚本](../scripts/build-native-runners.sh)使用 Newman 6.2.3（Apache-2.0，集合运行）、Apache JMeter 5.6.3（Apache-2.0，原生 JMX 执行）与 Azul Zulu OpenJDK JRE 17.0.17（GPLv2 + Classpath Exception，Linux Java 运行环境）。Node 基础镜像复用 Dashboard 的固定摘要。npm 依赖由同目录的 package-lock.json 锁定，JMeter 和 JRE 按脚本摘要核对。

## 导入与复核

从 PRD 生成的只读查询见[扫描页与用例批审](scan-review.md)。

1. 选择项目和环境。[对照样本](../tests/fixtures/phase5/README.md)中的集合同时选择 environment.json 和 items.csv，JMX 只绑定 items.csv。回环地址 127.0.0.1:18975 在容器内转发到已审批的合成服务。
2. 集合支持编辑请求与环境 JSON。填写从 1 开始的请求序号可单独调试，留空按顺序运行。单独执行依赖上一步结果的请求前，需为缺失变量提供初值。配置企业模型后，可用关联任务编号和脱敏路径请求生成顺序、用例名与状态码断言草稿。检查草稿的业务含义和前后依赖。
3. 点击「兼容预检」，补充缺项后再冻结提交。审批人在运行记录中展开冻结输入，核对环境、资产和数据、超时及摘要，批准后由操作员启动。修改时载入新版本并重新审批。
4. 在运行记录中查看状态、取消任务或下载报告、日志和 JTL。Postman 报告的 request 和 iteration 从 0 开始。JMeter 导出时间戳、耗时、响应码和断言成功标记。吞吐量为样本数除以最早开始至最晚结束的秒数（最小 1 毫秒），分位数取升序第 ceil(p × n) 项。任何采样失败或数量与计划不符都会使运行失败。

## 计划复用

1. 在「Postman 集合」导入完整集合，保持调试请求序号为空。审批人核对冻结内容、项目、环境、数据与超时，按授权范围选择「批准此版本」或「批准计划复用」。独立执行审批不能转为计划复用，需重新导入并明确批准。JMX 继续独立执行。
2. 选择「批准计划复用」后，记录 compat_ 开头的版本 ID 和摘要。该版本只能从计划执行入口调用。创建套件时选 Postman，在版本 ID 中填该编号，环境须与导入时一致。同一提交的每个位置需要独立工件。实际超时取套件项与已审批集合超时中的较小值。
3. 在计划页面为对应位置填写同一版本 ID，点击「解析」，确认后创建执行。可与 API、Web 串行混排。报告保留资产、源码、数据、参数、环境快照和审批摘要，按迭代和请求顺序记录状态码、耗时及断言数量。报告不保存响应正文。集合失败后按计划策略处理，只有确认未启动且已清理的基础设施故障才允许重试。
4. 对集合或 CSV 的修改需要重新导入审批，并创建新的套件修订。旧计划继续指向旧版本。环境或目标授权变化后，旧审批失效。操作员可以在原运行记录撤销后续复用。已启动的任务通过取消计划终止。

REST 调用沿用 `POST /api/v1/compatibility-runs/{run_id}/approve`，请求中显式增加 `"for_plan": true`，成功状态为 `PLAN_APPROVED`。在套件中设置 `kind` 为 `POSTMAN`，将 `version_id` 与计划绑定的 `artifact_id` 均设为冻结导入的 `run_id`。原有独立调用默认保持单次审批。MCP 仅提交已有审批。

部署时更新 Dashboard、API 和全部 Worker，旧 Worker 不能执行集合计划。升级不改写原计划。回退前先停发新任务，等待集合计划终态并核对清理，撤销复用授权。保留历史记录及证据。CI 分别执行原生构建脚本的 `--postman-only` 与 `--jmeter-only` 构建专用镜像，离线时可用 `JTP_CI_POSTMAN_ID` 提供已核验的本机完整镜像 ID。验收结束清理本次运行创建的标签。

## CLI 示例

从仓库根目录执行。JTP_TOKEN 由当前用户环境提供，本地模式可省略。PROJECT 和 ENVIRONMENT 分别为现有项目、环境编号。审批人应核对工作台中的冻结输入，再将 RUN、DIGEST 设为导入响应中的 run_id、digest。

```bash
fixture=tests/fixtures/phase5
python scripts/native-run.py import --project "$PROJECT" --environment "$ENVIRONMENT" --kind postman --asset "$fixture/pass.postman_collection.json" --variables "$fixture/environment.json" --csv "$fixture/items.csv"
python scripts/native-run.py import --project "$PROJECT" --environment "$ENVIRONMENT" --kind jmeter --asset "$fixture/pass.jmx" --csv "$fixture/items.csv"
python scripts/native-run.py approve --project "$PROJECT" --run "$RUN" --digest "$DIGEST"
python scripts/native-run.py start --project "$PROJECT" --run "$RUN"
python scripts/native-run.py wait --project "$PROJECT" --run "$RUN" --output artifacts/runs/native
```

将 import 换为 preflight 可单独预检。集合单请求使用零基索引 --index，运行超时用 --timeout 设为 1–60 秒。将 wait 换为 status 或 cancel 可查看状态或取消。默认地址为 http://127.0.0.1:8080，使用 --url 指定 Dashboard。退出码 0 表示操作成功，1 表示运行失败、取消或超时，2 表示配置、通信或证据校验异常。脚本下载附件前核对 SHA-256。

## 兼容范围

- [集合调试、迁移与草稿](postman-workflow.md)支持 v2.1 嵌套 JSON 和受限 v3 目录，使用字符串 URL、{{base}}、GET/HEAD/POST、继承或单独配置的 Bearer/Basic 变量鉴权。含 POST 的集合禁止计划复用。同步支持冻结样本中的状态码、JSON 字段提取和迭代值相等断言语句，按语句格式严格预检。合成订单凭据使用项目环境中的 env:JAYTESTPILOT_ORDER_TOKEN 引用，Worker 根据审批目标注入。仅导入脱敏资产。
- [JMeter 5.6.3 编辑与运行](jmeter-schedule.md)支持多个标准线程组、相对调度、固定等待、线程编号和固定断言脚本。只接受受控组件。
- 保存原始 UTF-8 输入与摘要。历史列表展示最近 50 次导入，同项目可按运行编号追溯更早的版本。执行器只保留结构化结果及终态清理日志。

## 阶段 6 受控运行时

Newman 6.2.3 的传递依赖由 package.json 的 overrides 固定，详见 package-lock.json 中的版本、来源与完整性校验。postman-collection 4.4.0（Apache-2.0）的旧动态变量模块无法加载新版 Faker。构建在镜像内核验原文件 SHA256 后将其替换为空的生成器表，保留依赖许可和原始来源。仅使用显式的环境、集合、鉴权引用、CSV 和受控脚本变量。动态随机变量不在支持范围内。Newman 在这里接收已解析的行数组，不开放独立 Newman CLI 的 CSV 加载器。

升级必须同时更新 Worker、离线包及两张 p6 镜像。检查镜像清单后执行 bash scripts/check-methods.sh <images.lock>，再复跑 tests/fixtures/phase5 中的正常和预期失败场景。镜像清单和变更审批须对应同一候选。回退需同步恢复上一版 Worker 和镜像清单，旧版转发 HEAD 存在已知偏差。
