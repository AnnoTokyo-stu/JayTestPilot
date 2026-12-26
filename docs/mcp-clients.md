# 本机只读 MCP 客户端

## 兼容性矩阵

本次实测使用 Windows、PowerShell、Python 3.12 和 Docker Desktop Linux 容器。每次 CLI 调用均新建 stdio 会话，完成初始化后查询并退出。没有安装商店插件。

| 客户端 | 工具清单 | list_projects | 同一订单任务 | 未分配项目 | 新会话重查 |
|---|---:|---:|---|---|---|
| MCP Inspector CLI 1.0.9 | 15 | 2 | SUCCEEDED | PROJECT_SCOPE_MISMATCH | SUCCEEDED |
| MCPorter 0.9.0 | 15 | 2 | SUCCEEDED | PROJECT_SCOPE_MISMATCH | SUCCEEDED |
| Codex、VS Code | 仅提供配置方式 | 未测 | 未测 | 未测 | 未测 |
| DeepSeek Harness 0.2.2-rc.5 | SDK 配置已加载插件 | 外部探针查到 2 个项目 | SUCCEEDED | PROJECT_SCOPE_MISMATCH | 未测 |

原服务包含写工具。本地[适配器](../scripts/mcp_viewer.py)按 Compose 标签定位唯一运行中的 API 容器，只接受 token 模式、项目范围非空的 viewer。适配器只在独立 stdio 进程内加载只读工具，API 服务仍执行权限校验。不要给远端提供 Docker 权限。

Harness 行使用已安装插件导出的 stdio 启动命令和只读桥接器。该验证不覆盖模型自主选工具或付费对话。

## 身份准备

1. 在可信工作站创建项目并记录真实 proj_ 开头的 ID。为管理员和只读用户分别生成随机令牌，使用密码管理器保存。对于已经启用 token 的环境，应保留已有管理员和其他授权，追加新的 viewer 条目。
2. 在受保护的部署环境文件中设置 `JayTestPilot_ACCESS_MODE=token`。以下命令在 Linux / WSL2 生成两份仅本人可读的文件，并仅输出授权摘要。用实际项目 ID 替换示例，每次在新的私有目录运行。

```bash
umask 077
mkdir "$HOME/jtp-access" && cd "$HOME/jtp-access"
python3 - proj_REPLACE <<'PY'
import hashlib, json, secrets, sys
from pathlib import Path
grants = []
for role in ("admin", "viewer"):
    value = secrets.token_hex(32)
    with Path(role + ".token").open("x") as f:
        f.write(value)
    grants.append(dict(actor="personal-" + role, role=role,
        projects=[] if role=="admin" else [sys.argv[1]],
        sha256=hashlib.sha256(value.encode()).hexdigest()))
print("JayTestPilot_ACCESS_GRANTS='" + json.dumps(grants) + "'")
PY
```

3. 将输出的授权配置合并到 .env.deploy，返回仓库根目录，重新启动部署并确认身份生效。仅将 viewer.token 路径提供给客户端。Windows 原生 Python 需使用其可访问的受限文件，不能直接使用 Linux 路径。令牌也可通过客户端继承的 JTP_VIEWER_TOKEN 注入。

## 通用启动与客户端命令

在仓库根目录执行。使用独立目录安装两个 CLI，版本为本次复验基线。Inspector v1 已有弃用提示，勿长期运行或开放网络代理。本例只使用 CLI。将下方配置保存为仓库外的 jtp.json，替换绝对路径与项目名。

```json
{"mcpServers":{"jtp":{"command":"python","args":["C:/work/JayTestPilot/scripts/mcp_viewer.py","--project","jaytestpilot-local","--token-file","C:/private/viewer.token"]}}}
```

```powershell
$cfg = (Resolve-Path ./jtp.json).Path
npm install --ignore-scripts @modelcontextprotocol/inspector@1.0.9 mcporter@0.9.0
$project = 'proj_REPLACE'
$task = 'task_REPLACE'
Push-Location node_modules/@modelcontextprotocol/inspector-cli/build
node cli.js --cli --config $cfg --server jtp --method tools/list
node cli.js --cli --config $cfg --server jtp --method tools/call --tool-name list_projects
node cli.js --cli --config $cfg --server jtp --method tools/call --tool-name get_task_status --tool-arg project_id=$project --tool-arg task_id=$task
node cli.js --cli --config $cfg --server jtp --method tools/call --tool-name get_project_context --tool-arg project_id=proj_unassigned
Pop-Location
node node_modules/mcporter/dist/cli.js --config $cfg list jtp --json
node node_modules/mcporter/dist/cli.js --config $cfg call jtp.list_projects --output json
node node_modules/mcporter/dist/cli.js --config $cfg call jtp.get_task_status project_id=$project task_id=$task --output json
node node_modules/mcporter/dist/cli.js --config $cfg call jtp.get_project_context project_id=proj_unassigned --output json
```

重跑两条 get_task_status 命令核对任务和状态。Inspector 1.0.9 找不到 package.json 时从上面的 build 工作目录运行。权限错误以返回内容中的 error.code 为准，客户端进程可能仍退出 0。

WSL2 从同一发行版调用 python3，路径改用 /home/user/JayTestPilot/scripts/mcp_viewer.py 和 /home/user/jtp-access/viewer.token。VS Code 在本地 MCP 配置的 servers 下使用相同 command 和 args。Codex 可用以下 TOML 片段。

```toml
[mcp_servers.jtp]
command = "python3"
args = ["/home/user/JayTestPilot/scripts/mcp_viewer.py", "--project", "jaytestpilot-local", "--token-file", "/home/user/jtp-access/viewer.token"]
```

卸载时先退出客户端、移除本地配置，再撤销对应 viewer 摘要并重建 API。验证旧身份无法启动，删除该令牌文件。安装目录中执行 npm uninstall @modelcontextprotocol/inspector mcporter。
