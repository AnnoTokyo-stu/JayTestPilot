# 从扫描页到只读集合草稿

在文档中心选择项目，导入 UTF-8 文本或单页 PNG。文件上限 512 KiB，PNG 最长边 5000 像素、总面积不超过 800 万像素，最多识别 120 行。图片在本地用已有 Tesseract 英语与简体中文语言包处理。扫描版 PDF 需先拆成 PNG，文本型 PDF 保留原导入流程。

## 明确给出断言

每条查询应包含一条读取步骤和一个预期。下面的合成图书查询见[文本样本](../tests/fixtures/phase6/library.txt)与[扫描样本](../tests/fixtures/phase6/library.png)。

```text
Requirement: Library lending
Rule: Check before checkout
Query: Book availability
Step: GET /books/42
Expected: available=YES
```

也可在中文文本中使用原来的需求、规则、场景、步骤和预期标签，并在场景名之前写 `[HTTP_READ]`。步骤只接受 GET 和由字母、数字、短横线或下划线组成的相对路径段。预期是 JSON 顶层字段与简单字符串的相等断言。草稿不支持写入、动态地址、查询参数、嵌套取值和数值类型转换。接口不从自然语言推测断言。

## 审核与回查

1. 对照原图核查每行文本。位置按左上角横坐标、纵坐标、宽、高记录，单位为像素。置信度取一行中最低的词分数，低于 85 的行计入提醒。所有扫描页都需填写确认记录。缺行或识别错误时应核对并修订，不能仅凭分数批准。
2. 在文档详情勾选当前版本，逐项填写确认记录，选择批准或驳回。每批最多 50 个不同版本。接口 `POST /api/v1/case-batches/review?project_id=…` 使用审核权限，提交 items 数组，每项包含 version_id、decision 和可选 confirmation。重复版本或输入格式错误会拒绝整批。业务校验逐条返回，核查 batch_id 和每项 ok、code、message。重试时仅选失败项。过期版本须重新核对。
3. 已审批的只读查询可查看集合草稿。通过 `GET /api/v1/test-case-versions/{case_id}/collection-draft?project_id=…` 可回查文档摘要、版本、需求、来源位置、断言、集合 JSON 和 CSV。将 source 与 csv 分别保存并按[原生导入流程](native-imports.md)预检、冻结和审批。用例审核不授予目标访问或运行权限。
4. 将扫描文档作为知识来源索引并审核发布后，可查询图中文字，结果携带原图区域和修订号。检索结合 OCR 文本向量与关键词。无字图形、图标和版面关系仍需人工识别。

本次变更不修改数据库结构。旧服务不能识别新的 PNG 格式与 HTTP_READ 场景。回退前停止相关导入和审核，保留原件、审计记录及版本，确认没有依赖新草稿的在途任务。
