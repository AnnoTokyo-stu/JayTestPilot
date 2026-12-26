<h1 align="center">JayTestPilot</h1>

<p align="center"><strong>把需求、测试用例和每一次运行的证据放在同一个项目里。</strong></p>
<p align="center">导入接口或需求文档，编排测试流程。失败时，从报告直接找到出错的步骤、请求和截图。</p>

<p align="center">
  <a href="#start"><b>快速安装</b></a>　·
  <a href="#choose">按场景选功能</a>　·
  <a href="#tour">看一次订单测试</a>　·
  <a href="#connect">接入 AI 助手</a>　·
  <a href="docs/personal.md">部署手册</a>
</p>

<p align="center">
  <a href="https://github.com/AnnoTokyo-stu/JayTestPilot/actions/workflows/ci.yml"><img alt="自动化检查" src="https://github.com/AnnoTokyo-stu/JayTestPilot/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-835139"></a>
  <a href="docs/linux-deployment.md"><img alt="Docker Compose" src="https://img.shields.io/badge/deploy-Docker%20Compose-2563a6"></a>
</p>

<a href="docs/screens/overview.png"><img src="docs/screens/overview.png" width="100%" alt="项目总览显示最近任务、待审批数、成功率和测试入口"></a>

<a id="choose"></a>
## 你想先做什么？

| 手头的工作 | 在平台里怎么做 | 入口 |
|---|---|---|
| 从一份 PRD 开始 | 导入文档，核对需求原文，编辑用例并对比版本 | 测试设计 → 文档中心 |
| 验证一组 API | 导入 OpenAPI，检查依赖，串联请求并预检 | API 测试 → API 业务流与预检 |
| 复用已有测试资产 | 导入 Postman 集合或 JMeter 计划，检查变量、CSV 和运行参数 | [导入指南](docs/native-imports.md) |
| 排查页面自动化失败 | 检查元素定位，在运行详情查看失败截图和 Trace | Web 自动化 → Web 快照与元素定位 |
| 组织回归 | 将用例编入套件，安排计划，核对需求覆盖 | 测试管理 → 测试计划与执行 |
| 跟踪修复 | 从失败记录创建缺陷候选，查看相似缺陷并关联工单 | 执行与质量 → 缺陷管理与相似缺陷 |

<a id="tour"></a>
## 看一次订单测试

一笔合成订单从登录、创建、查询到取消，再检查取消后的支付请求是否被拒绝。展开运行记录，可以逐步查看耗时和结果。**业务预期为拒绝时，正确拒绝也算测试通过。**

<table>
<tr>
<td width="50%" valign="top"><a href="docs/screens/report.png"><img src="docs/screens/report.png" alt="订单流程的七个步骤及单步结果"></a><br><b>核对每个步骤</b><br>从最近任务打开报告，按执行顺序检查请求与断言。</td>
<td width="50%" valign="top"><a href="docs/screens/help.png"><img src="docs/screens/help.png" alt="搜索排查断言失败，查看定位步骤"></a><br><b>定位失败原因</b><br>在帮助中心搜索「排查断言失败」，对照错误信息检查参数。</td>
</tr>
</table>

<a id="start"></a>
## 快速安装

准备 Linux 或 Windows WSL2、Docker Engine 和 Docker Compose 2.24.4 以上版本。首次构建需要联网下载依赖、镜像和知识检索模型。使用可信的本机环境，Worker 需要访问 Docker。

```bash
git clone --depth 1 https://github.com/AnnoTokyo-stu/JayTestPilot.git
cd JayTestPilot
bash scripts/deploy-linux.sh up --demo
curl -fsS http://127.0.0.1:8080/readyz
```

打开 [本机工作台](http://127.0.0.1:8080)，在「项目与环境」中新建项目。首次使用可从「使用帮助」搜索「导入 Postman」。`--demo` 会启动合成测试服务，数据库中不会预置截图里的历史运行。

<details>
<summary><b>查看服务、备份或停止</b></summary>

```bash
bash scripts/deploy-linux.sh status
bash scripts/deploy-linux.sh backup ../jtp-backup
bash scripts/deploy-linux.sh stop
```

备份目标应为新目录。附件和密钥配置需要另行保存。恢复时请使用隔离空库。详见[个人部署与回退](docs/personal.md)。

</details>

<a id="connect"></a>
## 让 AI 助手查询测试结果

想知道“这次订单测试跑完了吗？”可以让 MCP 客户端先调用 `list_projects`，再用项目和任务编号调用 `get_task_status`。配置只读身份后，助手只能查询授权项目。

| 使用方式 | 开始接入 |
|---|---|
| MCP Inspector CLI、MCPorter | [配置只读账户，查询任务并检查项目权限](docs/mcp-clients.md) |
| DeepSeek Harness | [安装 dsh-jaytestpilot 插件](docs/integrations.md) |
| 自有工具或持续集成 | [REST、审批和 CI 接入](docs/integrations.md) |

外部模型按需配置，调用可能产生费用。默认本地模式适合个人使用。多人协作前请配置独立身份、授权与审批，执行环境保留在私网。

<details>
<summary><b>适用范围与常见问题</b></summary>

- **哪些功能需要额外部署？** Android 计数和 TCP 回环测试需要专用执行环境。性能任务需要管理员启用执行器。微信小程序、WebSocket 和 MQTT 通过独立脚本验证，工作台没有对应的执行入口。
- **下载哪个版本？** 本页展示主分支界面。使用上方 Git 命令获取新版导航。需要固定版本时，前往[发行页](https://github.com/AnnoTokyo-stu/JayTestPilot/releases)核验源码包和摘要。
- **如何保护数据？** 使用合成样例，令牌只保存在本机。查看[安全说明](SECURITY.md)和[依赖与已知限制](docs/preview.md)。

</details>

[部署与恢复](docs/linux-deployment.md) · [开发者手册](DEVELOPMENT.md) · [参与贡献](CONTRIBUTING.md) · [第三方许可](THIRD_PARTY.md) · [Apache-2.0](LICENSE)
