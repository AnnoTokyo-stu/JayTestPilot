# P7-09 浏览器复核

从仓库根目录运行。前端使用 dashboard.Dockerfile 的 build 阶段（Node 24、pnpm 和锁文件）。保留改前和改后两套 dist，禁止用同一份产物同时充当基线和候选。首次基线取自前端未修改的 8ca6fbd，复跑可直接使用已归档的 before-dist。证据目录不进 Git。

## 构建

下面以候选版本为例。先为每个版本取不同名称，避免把旧 chunk 混入新目录。

```powershell
$name = "candidate-" + (Get-Date -Format yyyyMMdd-HHmmss)
$dir = "artifacts/p709/$name-dist"
docker build --target build -f infrastructure/docker/dashboard.Dockerfile -t "jtp-p709-$name" .
if ($LASTEXITCODE) { throw "构建失败" }
docker run --rm "jtp-p709-$name" pnpm lint
if ($LASTEXITCODE) { throw "静态检查失败" }
$containerId = docker create "jtp-p709-$name"
try {
  docker cp "${containerId}:/app/dist/." $dir
  if ($LASTEXITCODE) { throw "无法导出 dist" }
} finally {
  docker rm $containerId
}
```

## 测试

Python 使用已含 pytest、Playwright 和 requests 的本地验收环境。首次运行需要安装对应的 Chromium headless shell。用例只监听随机回环端口，冻结样本由 frozen() 生成。其他接口缺省为 404。矩阵用于核查路由外壳和布局，截图中允许出现未提供样本时的加载或报错状态。核心用例单独等待数据与交互结果。

```powershell
$python = "../JayTestPilot/artifacts/runtime/windows-venv/Scripts/python.exe"
$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path artifacts/p709).Path + "\browsers"
& $python -m playwright install chromium --only-shell
& $python -m pytest pilots/visual --collect-only -q
$batch = Get-Date -Format yyyyMMdd-HHmmss
$env:P709_BUILD = "before"
$env:P709_RUN = "ref-$batch"
& $python -m pytest pilots/visual/test_visual.py -q -s --tb=short -k "not restore"
if ($LASTEXITCODE) { throw "基线失败" }
$env:P709_BASELINE = $env:P709_RUN
$env:P709_BUILD = $name
$env:P709_RUN = "verify-$batch"
$env:P709_RESTORE = "1"
& $python -m pytest pilots/visual/test_visual.py -q -s --tb=short
if ($LASTEXITCODE) { throw "复测失败" }
python pilots/visual/compare.py $env:P709_BASELINE $env:P709_RUN
```

P709_RESTORE 仅用于本机 drtql3qf 恢复实例。它通过 Python 请求 127.0.0.1:18085 的只读接口，凭据从本机恢复目录读取。浏览器访问的是本地数据副本，登录态使用固定样本。没有该环境时去掉这行，恢复关联项会跳过。不得将跳过记录为通过。

## 差异

将 Figma 设计基准列出的五张原尺寸 PNG 放在 artifacts/p709/figma，以 2-52.png 等节点号命名。离线 compare.py 通过本机 Python 3.12 的 Pillow 12.2.0（MIT-CMU，读取截图与输出差异图）及 NumPy 2.4.6（BSD-3-Clause，计算像素差）处理，不增加前端依赖。它生成批次名加 -review.html、diff.json、diff/ 及 sha256.txt。比较时不缩放也不遮罩。用于状态集的 2:335 按组件复核，不能直接把整张画板与某一页对齐。

冷启动从新浏览器进程的页面导航起点计时，等待项目名与首条任务链接出现，再等一帧。每版五次，比较中位数。入口统计 index.html 直接引用的 JS，gzip 级别 9。两组浏览器版本和 fixture.json 必须一致。
