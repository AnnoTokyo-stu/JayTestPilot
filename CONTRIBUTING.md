# 贡献

先按 [部署手册](docs/linux-deployment.md) 建立本地合成环境。提交前运行 `bash scripts/ci-check.sh` 和 `bash scripts/ci-acceptance.sh`。后一条生成 JUnit、业务证据和接口契约。在 PR 中写明修改目的、可复跑命令和真实验证结果。

修复或扩展执行能力时，覆盖审批、项目隔离、幂等和失败取证。使用合成业务数据，保持依赖锁文件和 [第三方组件记录](THIRD_PARTY.md) 同步。`.env`、真实业务资料和运行工件保存在各自本地目录。安全问题参见 [安全报告说明](SECURITY.md)。
