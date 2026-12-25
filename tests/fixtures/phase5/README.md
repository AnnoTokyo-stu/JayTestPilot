# 阶段 5 原工具对照样本

使用 Node 22.16.0、Newman 6.2.1（Apache-2.0）、JMeter 5.6.3（Apache-2.0）和本机 JDK 17.0.18。两款工具仅用于生成对照结果。设置 NEWMAN_JS、JAVA_BIN、JMETER_JAR 分别指向 Newman 的 bin/newman.js、Java 程序和 bin/ApacheJMeter.jar 的绝对路径。创建空输出目录后，执行 `node tests/fixtures/phase5/reference.cjs <输出目录>`。仅监听 127.0.0.1:18975，执行结束关闭。

| 对照范围 | 正常样本 | 故意失败样本 |
| --- | --- | --- |
| Collection v2.1，环境覆盖集合变量，继承 Bearer（合成 SKU），两行迭代，测试脚本取值与传递 | 4 请求、6 断言通过，退出 0 | 两次 verify 预期 404，实得 200，退出 1 |
| 标准线程组 1 线程、启动 1 秒、2 循环，HTTP、CSV、响应码断言 | 2 次采样均成功 | 2 次均因期望 404 失败，原生进程退出 0，按 JTL 判断 |

首轮对照只涵盖表中组件。缺少环境、CSV 或凭据引用时要求补配置。v3、任意脚本及第三方插件须另行评估。文件逐字节摘要见 SHA256SUMS。
