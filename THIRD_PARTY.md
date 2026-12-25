# 第三方组件与许可

桌面试点依赖见 [pyproject.toml](pilots/desktop/pyproject.toml) 和 uv.lock。Mosquitto 2.1.4（EPL-2.0 或 EDL-1.0）由 Docker 单独拉取。MCPorter 0.9.0（MIT）和 MCP Inspector CLI 1.0.9（上游 MIT / Apache-2.0 过渡许可）仅用于外部客户端验证，源码包不包含其安装副本。演示视频为本项目本地界面录制，无音轨。

当前发布包分发 JayTestPilot 源码及依赖声明。容器镜像、已安装的软件包、模型权重和运行工件由各自的来源提供。

| 组件 | 来源与许可 |
|---|---|
| Python 后端、POC 与传递依赖 | 精确版本及发行文件摘要见 `backend/uv.lock` 和 `poc/uv.lock`。常用直接依赖包括 FastAPI、SQLAlchemy、Alembic、Pydantic 和 LangGraph（MIT），Uvicorn 和 pypdf（BSD-3-Clause），Requests、openapi-spec-validator 和 FastEmbed（Apache-2.0），psycopg（LGPL-3.0-only）。 |
| LangGraph 的序列化依赖 | [Trail of Bits meteorjson](https://pypi.org/project/meteorjson/)，发行元数据标注 MPL-2.0 AND (Apache-2.0 OR MIT)。版本和文件摘要见 Python 锁文件。 |
| Dashboard 及构建工具 | 精确版本见 `frontend/pnpm-lock.yaml`。React、React Router、TanStack Query、XYFlow、Zustand 与 Vite 按各自上游许可分发，Lucide 图标见 [Lucide 许可](https://lucide.dev/license)。 |
| 宿主与合成测试镜像 | Python、Node.js、NGINX、PostgreSQL 与 pgvector、Redis、Playwright/Chromium、OWASP Juice Shop、Tesseract 和 uv 的版本见 Compose 及 Dockerfile。各镜像所含组件保留镜像发行方的许可及归属声明。 |
| HTTP 性能预览 | [Grafana k6 1.8.3](https://github.com/grafana/k6/releases/tag/v1.8.3)，AGPL-3.0。官方镜像与摘要锁定在性能 Runner 的 Dockerfile，用于独立容器中的固定合成 HTTP 测试。 |
| 原生资产执行器 | Newman 6.2.3 和 Apache JMeter 5.6.3（Apache-2.0），Azul Zulu OpenJDK JRE 17.0.17（GPLv2 + Classpath Exception）。依赖版本及校验值见 [npm 锁文件](infrastructure/compatibility/package-lock.json) 和[构建脚本](scripts/build-native-runners.sh)。 |
| 微信小程序离线试点 | miniprogram-automator 0.13.0（MIT），本地 WebSocket 测试使用 ws 6.2.8（MIT）。[依赖锁](pilots/wechat/package-lock.json)记录版本及摘要。仅验证合成购物车，未验证授权项目或二维码登录。 |
| 知识检索模型 | [Qdrant/bge-small-zh-v1.5](https://huggingface.co/Qdrant/bge-small-zh-v1.5)。准备脚本锁定上游修订及文件摘要，许可及使用说明见模型仓库。 |

发布材料提供 CycloneDX SBOM，用于查询锁定的传递依赖。分发镜像或编译产物时随其实际组件保留上游许可和归属声明。
