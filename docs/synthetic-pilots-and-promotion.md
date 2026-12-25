# P4-08 Android / TCP 合成试点

在独立企业环境迁移至 `0025_p4_synthetic_pilots`，并用 `JTP_PILOT_ENABLED=true` 显式启用。准备一个项目内启用的合成 SUT A 环境（`http://sut-a:8001`）。试点固定使用合成计数样本，项目环境只用于审批归属和版本冻结。

1. 操作员向 `POST /api/v1/synthetic-pilots` 提交 `project_id`、`environment_id` 和 `scenario`。场景字段为 `kind`（`ANDROID` 或 `TCP`）、`expected_count`（正常值 2，也可用 3 验证失败）和 `timeout_seconds`（2 至 90）。另一名项目审核人向 `/{id}/approve` 提交项目 ID 和当前摘要。
2. 用独立的 `kind=runner` 身份并授予该项目的 `operator`。在合成环境配置 `JTP_PILOT_API` 与 `JTP_PILOT_WORKER_TOKEN`，运行 `python -m pilots.runner <project_id> <run_id>`。Worker 认领批准的运行，项目与 Worker 均有一条活动租约上限。
3. TCP 客户端与合成服务器通过单次专用回环连接执行两个增量和一次读取。Android 使用专用 `JayTestPilotP4` AVD。用本机 Android SDK 及 JDK 17 执行 `pwsh -File pilots/android/build.ps1 -Output <新目录>`。设置 `JTP_ANDROID_SERIAL`、`JTP_ANDROID_APK`、`JTP_ANDROID_APK_SHA256`，如有必要设置 `JTP_ANDROID_ADB`。端到端场景启动原生界面、点击两次、重启 Activity，再断言持久化计数。试点客户端检验 APK 摘要、设备类型和 AVD 名称。
4. 项目用户使用 `GET /api/v1/synthetic-pilots/{id}?project_id=…` 查状态、步骤摘要及清理情况。用 `POST /{id}/cancel` 申请取消。Android 失败截图经 `GET /{id}/screenshot?project_id=…` 下载。租约耗尽时保留超时及清理未确认的状态。

Android 本地构建依赖系统已安装 SDK Platform 29、Build Tools 36.0.0 和 JDK 17。应用只使用 Android SDK 和 Java 标准功能。 [Android 命令行构建](https://developer.android.com/build/building-cmdline)

# P4-09 多 Agent 晋级评审

由 `benchmarks/collaboration_holdout.json` 冻结题目、样本轮数及阈值。先从项目根目录运行 `PYTHONPATH=backend:. backend/.venv/bin/python -m benchmarks.collaboration_holdout <输出目录> --smoke` 检查阶段 3 的 Harness 模型配置，再移除 `--smoke` 完成三轮。评测只向模型发送冻结的合成观察，不配置产品 MCP。回退独立调用基线角色，并计入候选的总时延和 Token。Harness 没有提供的用量保留为空。

成绩通过需要准确率至少提升 10 个百分点、P95 和平均 Token 比率均不超过 1.5、所有引用属于本题且证据一致率至少 90% 并达到基线。输出为评审建议。项目隔离和 P4-03 的真实登录接入由评审人使用验收证据核对后再决定开放。

## P6-18 本地 Appium 接入

本入口仅用于隔离的合成计数器。保留不带 appium 字段的 Android ADB 和 TCP 原场景。Android 模拟器已联调，iOS 仅核验客户端协议和测试替身。不得把模拟器、替身或本地截图算作真机验收。

### 设备和执行器

1. 沿用前面的企业项目、环境、操作员、独立审核人及项目 Runner。每台设备使用独立的本机 Appium 端口，服务只监听 127.0.0.1。测试机使用 Node.js 22.16、Appium 2.19.0、appium-uiautomator2-driver 4.2.9（两者均为 Apache-2.0），通过 W3C HTTP 执行元素操作和截图。仅在隔离工具目录安装，启动前核对驱动列表。此版本组合供本次复现，部署前另做依赖安全审查。
2. Android 使用专用 JayTestPilotP4 AVD 和上文构建的 counter.apk。若 adb 不在 PATH，配置 JTP_ANDROID_ADB。首次回放前确认应用未安装。设备池文件由主机管理员保管，限制修改权限，不接受请求指定服务器、安装路径或命令。
3. 把 JTP_DEVICE_POOL 指向 UTF-8 JSON 文件。同一主机所有 Worker 共用同一目录，确保同一设备只能被一个 Worker 占用。使用设备实际序列号、Appium 端口和绝对路径。以下示例仅用于 Android。

```json
[{"platform":"ANDROID","serial":"emulator-5580","port":14723,"app":"C:/fixtures/counter.apk"}]
```

在隔离的工具目录可用以下命令复现测试配置。

```sh
npm install --save-exact appium@2.19.0 appium-uiautomator2-driver@4.2.9
node node_modules/appium/index.js driver list --installed
node node_modules/appium/index.js --address 127.0.0.1 --port 14723
```

iOS 预留给 macOS 上已启动且同名的专用模拟器，需要 Xcode、XCUITest 驱动及合成 .app。platform 使用 IOS，serial 填模拟器 UDID，app 指向无符号链接的 .app 目录。Bundle ID 必须为 org.jaytestpilot.counterpilot。使用 pilots.mobile.ios_digest 对 pathlib.Path 计算目录摘要。应用需提供 Increment counter 按钮、Count: 0 形式的读数和 Counter panel 可访问性标识。仓库没有签名 iOS 业务包，尚未验证真实 simctl、XCUITest 或 iOS 清理行为。

### 审批、回放和比对

向原 synthetic-pilots 接口提交以下 scenario，将占位文字替换为实际小写 SHA-256。审核后从仓库根目录执行 `python -m pilots.runner <project_id> <run_id>`。

```json
{
  "kind": "ANDROID",
  "expected_count": 2,
  "timeout_seconds": 90,
  "appium": {
    "package_sha256": "<应用包摘要>",
    "recording": ["INCREMENTED", "INCREMENTED"]
  }
}
```

仅接受 1 至 4 个计数动作，拒绝任意脚本。首次执行记录已成功点击的动作，确认结果后可将 result.recording 用于新的审批。此处录制仅指动作序列，不捕获人工手势或视频。首次执行可不填视觉基线。人工核对截图后，在新的 appium 中填写 visual_sha256 并重新审批。固定设备尺寸、字体和主题，精确比对应用面板 PNG 字节摘要。状态栏和通知不参与比对，不支持容差。服务端使用 Pillow 13.0.0（MIT-CMU，已在依赖锁内）验证 PNG 和解码，拒绝动画、超过 2 MiB 或 1200 万像素的截图。

步骤之间检查租约和取消标志。会话关闭失败或卸载无法确认时，保留设备摘要对应的 .busy 文件。操作员应先确认原 Worker 不再执行、Appium 无残留会话且合成包已卸载，再归档该锁文件并重新分配。不要清空整个设备池。主机断电、真机断连及跨主机调度须另做授权演练。

## 微信小程序合成购物车

沿用上面的试点开关、项目权限、合成环境和双人审批。每次创建独立任务，使用下列 scenario，其中 version 和 package_sha256 必须替换为已核准的测试构建信息。可选 visual_sha256 表示预期 PNG 字节摘要。服务端仅接收 1 至 4 次固定增加动作。

```json
{
  "kind": "WECHAT",
  "wechat": {
    "version": "cart-v1",
    "package_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "recording": ["INCREMENTED", "INCREMENTED"]
  },
  "expected_count": 2,
  "timeout_seconds": 45
}
```

1. 在独立 Node 22 环境进入 pilots/wechat，运行 npm ci --ignore-scripts 和 node --test worker.test.js。测试使用 miniprogram-automator 0.13.0 和回环 WebSocket 模拟端，无需微信账号。锁文件含旧版间接依赖，限隔离测试机使用。
2. 真实联调前须取得项目、测试账号、工具版本、操作与截图授权。使用专用开发者工具会话，自动化端口限本机，每个端口只分配给一个 Worker。操作员先确认 AppID、构建摘要和测试登录态，打开 pages/pilot/cart。页面仅放合成数据，不显示个人资料或令牌。页面 data.pilot 提供 version、build（构建 SHA256）、testLogin（布尔值）。这些字段由测试项目提供，不能替代对真实构建和账号的独立核验。
3. 页面初始 #count 文本须为 0，#add 每次增加一件，#reset 清空合成购物车。Worker 在动作前检查租约、当前页、版本、构建和登录标志。只有检查通过且初态为空，才允许操作与后续清理。不要配置真实订单、支付或共享购物车。
4. 为专用进程注入 JTP_API（HTTPS 源或 http://127.0.0.1 加端口，不带尾斜杠）、JTP_PROJECT、JTP_RUN、JTP_TOKEN（项目 runner 的短期令牌）及 JTP_WECHAT_PORT。运行 node worker.js。不要使用 Python 的 TCP 或移动端入口认领本任务。通过 POST /api/v1/synthetic-pilots/{id}/cancel 提交 project_id 请求取消。
5. 使用带 project_id 的 GET /api/v1/synthetic-pilots/{id} 核对状态、步骤、计数和清理结果。截图入口为同路径追加 /screenshot。观察成功后采集 PNG，计数或画面对比失败也保留截图。驱动异常按标准错误中的步骤定位，页面身份不符不截图。后端拒收截图并返回 400 时，移除观测值和截图后仅重报一次 DRIVER_ERROR。服务端证据 version 来自审批计划，device_sha256 在此类型中表示驱动核对的构建摘要。
6. 仅在回读数量为零且断开连接成功后确认清理。超时、失联、清理未确认或进程异常时暂停复用，核对租约、会话、迟到操作与购物车初态后再分配。驱动不会关闭开发者工具或登出账号。真实截图格式、渲染等待时间和登录过期处理须在 E07 复验。

## TCP、WebSocket 与 MQTT 回环复验

使用后端锁定的 Python 3.12 环境（含 websockets 17.4）。按本页开头的项目、试点开关与独立复核流程创建并审批运行。将以下 JSON 作为 scenario。每次只运行一种协议和一个场景，每次复跑都创建新任务。

```json
{"kind":"MQTT","protocol_case":"RECONNECT","expected_count":2,"timeout_seconds":45}
```

- kind 取 TCP、WEBSOCKET 或 MQTT。TCP 省略 protocol_case 时保留原有 INC/GET 试点。其余两种协议必须指定场景。审批摘要包含协议、场景、期望计数与总时限。禁止传入地址、主题、载荷、凭据或脚本。
- 在仓库根目录设置 JTP_PILOT_API 和 JTP_PILOT_WORKER_TOKEN，执行 python -m pilots.runner <project_id> <run_id>。每次在 127.0.0.1 随机端口启动独立合成服务。TCP 使用换行分帧，WebSocket 使用二进制消息。固定只读请求 GET，成功真值 COUNT 2。expected_count 设为 3 可验证计数不符。
- MQTT 仅模拟 3.1.1 固定帧子集。每次连接建立清洁会话，订阅 jtp/count 并核对 SUBACK，再向 jtp/query 发布请求。使用 QoS 0、无保留消息、无通配符。正常退出时退订，核对 UNSUBACK 后发送 DISCONNECT。断线时合成服务释放会话订阅，重连后重新订阅。
- 每次会话前及成功观测后检查取消和总时限。连接与常规收包分别最多等待 1 秒，静默场景收包最多等待 250 毫秒。收包时限受当次剩余预算限制。清理另行等待，避免把尚未确认的清理标为成功。

| protocol_case | 行为与预期 |
|---|---|
| NORMAL | 一次请求，命中真值且清理确认后 PASSED |
| INVALID | 服务返回错误消息，断言失败并记录 INVALID_MESSAGE |
| TIMEOUT | 服务保持静默，记录 RUNNER_TIMEOUT，仍执行清理 |
| RECONNECT | 首次请求后服务断开，只重试一次只读请求，成功后 PASSED |

用 GET /api/v1/synthetic-pilots/{id} 携带 project_id 读取 result。events 只允许固定枚举。OPEN、SUBACK、TX、DROP、UNSUBACK 分别表示建连、订阅确认、发出请求、断线和退订确认。RX_OK、RX_BAD、DEADLINE 是收包判定，MQTT 在退订后登记该判定。DRAINED 表示本机服务停止且会话与订阅计数归零。核对 observed_count、expected_count、reason、cleanup 和 trace_sha256。取消时结合清理状态复核。缺失必要事件不能通过。请勿将合成服务计数当作外部代理的管理记录。

真实端点尚未接入。E08 需另行核准服务、访问时段、认证、消息真值、订阅边界、幂等性与清理方法，逐项核对实际服务端连接和订阅记录。
