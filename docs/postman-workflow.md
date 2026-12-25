# P6-11 集合调试、迁移与草稿

先在合成环境选择 `http://sut-a:8001` 或 `http://sut-b:8001`。本次增加了无持久化写入的合成 POST /preview，升级时同步更新合成服务、API、Worker 和工作台。沿用 Newman 6.2.3 镜像，无新增数据库迁移。

## 对照样本

| 输入 | 验证方式 | 预期 |
| --- | --- | --- |
| [v2.1 JSON](../tests/fixtures/phase6/nested.postman_collection.json) | Postman CLI 1.98.0 和平台分别执行 | 两层目录，两行数据，4 请求、6 断言通过 |
| [v3 目录](../tests/fixtures/phase6/postman-v3) | 同版本 CLI 从上述 JSON 迁移，直接运行目录，平台按顺序转换到 v2.1 后执行 | 请求与断言计数一致 |
| v3 单独调试 preview | 原工具选 catalog/samples/preview，工作台选 1，项目 CLI 选 0 | 两行数据，2 请求、2 断言通过 |
| v2.1 首个状态断言改为 201 | 两套工具重新执行，平台重新冻结审批 | 实际均为 200，6 条断言中 2 条失败 |

在工作台选择「集合 v3 目录」并选中 postman-v3 根目录，或直接选择 v2.1 JSON。绑定 [items.csv](../tests/fixtures/phase5/items.csv)，执行兼容预检。首个请求用 CSV 的 sku 生成 Basic 合成鉴权、X-Sku 和 JSON 请求体。第二个请求继承集合 Bearer，通过上一步响应中的 sku 查询并与本轮 CSV 比对。单独调试第二项需给 found 初值。SKU 仅用于合成测试，禁止导入实际账号或密钥。

```bash
python scripts/native-run.py preflight --project "$PROJECT" --environment "$ENVIRONMENT" \
  --kind postman --asset tests/fixtures/phase6/postman-v3 --csv tests/fixtures/phase5/items.csv
```

按[导入、审批与启动流程](native-imports.md#cli-示例)继续。CLI 将相对文件名与 UTF-8 文本打包到 source 内的 v3_files 对象。接口冻结原始包，执行时在内存中转换。重新导入可能因文件换行或打包顺序改变摘要，审批前核对当前版本。

## 支持边界

- v2.1 目录按数组顺序展开。v3 支持本次 CLI 输出的 `.resources/definition.yaml` 与 `*.request.yaml`，多项同级须各有唯一整数 order，单项可省略。最多八层目录、100 个文件、50 个请求、200 次采样，source 上限 250000 字符。拒绝 YAML 别名、重复键、外部资源和不支持的脚本。原格式说明见 [Postman 集合规范](https://learning.postman.com/docs/use/use-collections/collections-schemas)。
- 请求 URL 为以 {{base}}/ 开头的字符串。支持 GET、HEAD、POST。POST 可带 application/json 的 raw 平铺对象，字段值为整数、布尔值、简单字符串或完整变量。允许 Content-Type 和 Accept 的 application/json，以及变量形式的 X-Sku 和 X-Correlation-Id。包含 POST 或请求头时，冻结回环地址映射到审批环境的实际内部地址。试点 POST 还要求目标授权允许写入且环境允许动态操作。含 POST 的集合一律单次审批，不开放计划复用。
- 普通变量由高至低为迭代 CSV、导入环境、项目环境、集合。集合脚本取值可能被同名的高优先级变量遮盖，建议使用独立名称。base 不允许 CSV 或脚本改写。Basic 和 Bearer 只接受变量引用。密钥引用仅限鉴权，禁止普通变量覆盖。
- 只接受样本格式的响应后状态断言、顶层 JSON 字段保存及 CSV 相等断言。拒绝预请求脚本、目录脚本、自定义代码及请求地址改写。只使用脱敏、受信的目标与数据。未覆盖多种默认鉴权并存、二进制、嵌套请求体、对象 URL 和通用脚本。

## 企业模式草稿

填写任务编号，确认允许发送已脱敏的方法和路径，再生成草稿。模型仅提供顺序、名称、预期状态和可选取值字段。平台用固定模板生成脚本，拒绝非法字段、重号和先引用后取值。集合已含取值时保留原脚本，避免重复声明。OpenAPI JSON 支持 GET、HEAD 和 POST，路径参数转成变量，带请求体时需要 application/json 的 example。其他请求头、鉴权和业务数据需在编辑区核对并补齐。

核对依赖和断言后预检、冻结、人工审批及启动。对话中的模型建议不能替代审批。回退前停止新提交、核对在途写入及证据并保留原件。旧版本无法解析 v3 包及 POST，回退后不要用旧 Worker 执行这些版本。
