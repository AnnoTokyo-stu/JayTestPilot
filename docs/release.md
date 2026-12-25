# 发布候选流程

## 固定版本并验收

从已审查的提交开始，按 [接入手册](integrations.md) 运行静态及容器验收，保存 JUnit、业务运行、REST OpenAPI、MCP 工具契约和失败证据。使用 [部署手册](linux-deployment.md) 在新的项目和数据卷启动发布候选，核对回环入口、迁移与 Runner，其中备份恢复应在独立目标完成。

## 打包和校验

在仓库根目录选择提交及版本。以下示例生成源码归档、提交编号及 SHA-256。

```bash
mkdir -p artifacts/releases
bash scripts/release-candidate.sh HEAD v0.1.0-rc.1 artifacts/releases/rc1
(cd artifacts/releases/rc1 && sha256sum -c SHA256SUMS)
```

源码包保留 `LICENSE`、`NOTICE`、[第三方组件说明](../THIRD_PARTY.md)、锁文件及部署手册。解包到新目录后生成 SBOM，并按锁文件执行依赖安全扫描。

```bash
syft scan dir:. -o cyclonedx-json=../source.cdx.json
osv-scanner scan source --format json \
  --lockfile=backend/uv.lock --lockfile=poc/uv.lock --lockfile=frontend/pnpm-lock.yaml \
  --lockfile=infrastructure/compatibility/package-lock.json \
  > ../osv-lockfiles.json
```

校验扫描工具退出码与覆盖范围。OSV-Scanner 退出 1 表示有发现，需核对公告与版本并完成处置。工具失败与无法扫描的范围记入放行记录。SBOM 表示扫描范围内的依赖清单。

## 阶段 5 离线候选

按[离线部署与回退](linux-deployment.md#阶段-5-离线交付)准备同一提交的镜像、模型和运行环境。归档源码、离线包的 SHA256SUMS 和 images.lock、启用的 Runner 名称及配置开关。环境文件和备份单独受控保存。在解包根目录执行 `(cd tests/fixtures/phase5 && sha256sum -c SHA256SUMS)`，再用[导入指南](native-imports.md)复核两类通过及故意失败样本。记录运行编号、CLI 退出码、断言和原始证据。

## 放行记录

候选证据应包括源码归档、提交号、摘要、CycloneDX SBOM、依赖扫描报告、测试和部署验收，以及从该提交导出的 REST 和 MCP 契约。发布维护者在目标仓库关联版本标签与 Release，附已验收的材料，并在上传后复核摘要。发布源码包时，依赖镜像和模型继续由已记录的公开来源提供。
