# P7-01 本机复跑

在 PowerShell 7 中从仓库根目录执行 ./scripts/Get-PetClinicArchives.ps1。将两个压缩包解压到仓库同级 samples，保留带提交号的根目录。两者均为 Apache-2.0。使用 JDK 21.0.10 与 Maven 3.9.11，在两个解压目录分别执行 mvn -B -ntp -DskipTests package。本次用 -gs ../settings.xml -s ../settings.xml 将镜像限定到 https://repo.maven.apache.org/maven2，未运行上游测试。

进入 pilots/petclinic 后运行 docker compose up -d。使用 Temurin 21 JRE（GPLv2 + Classpath Exception）运行两个独立 H2 内存应用。仅在 jtp-p701_default 内访问 web:18083 和 rest:9966，无宿主机端口。启动后通过 docker compose logs 确认两个 Started，再从同网 Runner 请求 /owners/find 和 /petclinic/api/owners 确认均为 200。

使用本机已有 JayTestPilot Web Runner。其他环境可在仓库根目录执行 docker build -f infrastructure/docker/web-runner.Dockerfile -t p701-runner . 并为以下命令指定 -Image p701-runner。

1. ./run.ps1 -Fault 应只失败 W1。打开 artifacts/p701 下对应批次的 W1.png、W1.error 和 Playwright Trace W1.zip。页面显示 Samantha 的 spayed，与注入的 wrong-visit 不符。
2. ./run.ps1 关闭错误预期。核对两批 result.json 的脚本摘要、services.txt 和 image.txt，检查四例均通过。每次自动生成不同批次。
3. docker compose restart 重置两个内存库，等待重新就绪。docker compose down 仅清理本实验。

脚本直接向 Runner 标准输入提交任务，未走平台 API、任务队列或工作台。用例限 GET，Web 每例至多 40 次拦截请求，REST 使用固定路径且禁止重定向。只运行受信任的仓库脚本。证据仅本地保留。

## 缺陷记录模板

记录批次、样例提交、脚本摘要、复现输入、预期、实际、截图和 Trace、原因分类、变更、复测批次及剩余影响。区分环境故障、断言错误和被测应用缺陷。

## P7-04 双 CI

私库分支 p7-petclinic-ci 上的 .github/workflows/p7.yml 只响应本分支 push。GitHub 托管机每次校验并构建两个固定版本，启动临时隔离网络，构建 Web Runner，归档 evidence 14 天。服务随托管机释放。缓存按下载脚本摘要区分。

Jenkins 使用 pilots/petclinic/Jenkinsfile。实测使用独立的 WSL Ubuntu 24.04 Jenkins 2.580.3，单执行器 linux-docker，通过 docker.exe 访问 P7-01 现有服务。由本机从远端分支的独立克隆导出指定提交的 pilots/petclinic 目录，加载该提交的 Jenkinsfile，不在控制器保存 GitHub 凭据。每轮使用空工作区。此模式手动选取提交，未配置 webhook 或 Jenkins SCM 自动轮询。

在已有 Linux Jenkins 上复用时，将可信提交通过 git archive 导入空工作区，设置 P7_COMMIT 为完整提交号，从该快照加载 Jenkinsfile。预先部署上述两个服务，确保节点可使用 Docker 及 P7_IMAGE 指定的 Web Runner 镜像。共享脚本 ci.sh 通过 pytest 入口输出 JUnit，失败返回非零。仅在隔离的可信工作区运行，不接收外部 PR。两套 CI 都只留制品，未配置 JTP_CI_URL。

复现时以 fault 文件内容 0、1、0 分三次提交，第二次预期仅 W1 失败。将每次下载的 Actions 制品与 Jenkins archive/evidence 平铺放到同一根目录的 actions-运行号、jenkins-构建号下。在 PowerShell 7 执行 ./pilots/petclinic/verify-ci.ps1 -Root ./artifacts/p704/verified 核验六次结果。
