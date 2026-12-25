"""Bounded imports for reviewed synthetic targets."""

import csv
import hashlib
import io
import json
import re
from typing import Literal
from xml.etree import ElementTree as ET

from pydantic import BaseModel, ConfigDict, Field

from app import postman
from app.core.errors import ValidationFailed
from app.security import targets
from app.security.secrets import reject_plaintext_in_variables

LOCAL = "http://127.0.0.1:18975"
VAR = re.compile(r"{{([A-Za-z_]\w*)}}")
STATUS = r"pm\.test\('[\w -]{1,50}', \(\) => pm\.response\.to\.have\.status\([1-5]\d\d\)\);"
SAVE = r"pm\.collectionVariables\.set\('(\w+)', pm\.response\.json\(\)\.(\w+)\);"
CHECK = (r"pm\.test\('[\w -]{1,50}', \(\) => pm\.expect\(pm\.response\.json\(\)\.(\w+)\)"
         r"\.to\.eql\(pm\.iterationData\.get\('(\w+)'\)\)\);")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class NativeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str = Field(min_length=1, max_length=32)
    environment_id: str = Field(min_length=1, max_length=32)
    kind: Literal["postman", "jmeter"]
    source: str = Field(min_length=1, max_length=250000)
    environment: str = Field(default="", max_length=32000)
    csv: str = Field(default="", max_length=32000)
    index: int | None = Field(default=None, ge=0, le=49)
    timeout: int = Field(default=30, ge=1, le=60)

    def manifest(self):
        options = self.model_dump(include={"environment", "index", "timeout"})
        if self.kind == "jmeter":
            options["jmeter_libs_sha256"] = JMETER_LIBS
        return dict(project_id=self.project_id, environment_id=self.environment_id, kind=self.kind,
                    asset_sha256=digest(self.source), data_sha256=digest(self.csv) if self.csv else None,
                    parameters_sha256=digest(json.dumps(options, sort_keys=True)))


def require(condition, message):
    if not condition:
        raise ValidationFailed(message)


def rows_of(text):
    if not text:
        return [{}]
    reader = csv.DictReader(io.StringIO(text), strict=True)
    names = reader.fieldnames
    require(names and len(set(names)) == len(names) and all(re.fullmatch(r"\w+", k) for k in names),
            "CSV 表头缺失或重复")
    reject_plaintext_in_variables(dict.fromkeys(names))
    rows = list(reader)
    require(0 < len(rows) <= 100 and all(None not in row and all(
        v and re.fullmatch(r"[\w.-]{1,80}", v) for v in row.values()
    ) for row in rows), "CSV 限 1–100 行，列数须一致，值限简单标识符")
    return rows


def variables(items):
    result = {}
    for item in items:
        key, value = item["key"], item["value"]
        require(re.fullmatch(r"\w+", key) and key not in result and isinstance(value, str)
                and item.get("type") != "secret" and set(item) <= {"key", "value", "enabled", "type"},
                "变量格式不支持或重复")
        if item.get("enabled", True):
            result[key] = value
    return reject_plaintext_in_variables(result)


def auth_variables(auth):
    if auth is None or auth == {"type": "noauth"}:
        return set()
    kind = auth["type"]
    require(kind in {"bearer", "basic"} and set(auth) == {"type", kind}, "仅支持 Bearer 和 Basic 变量鉴权")
    keys = {"token"} if kind == "bearer" else {"username", "password"}
    require(len(auth[kind]) == len(keys) and {arg["key"] for arg in auth[kind]} == keys, "鉴权字段不完整")
    result = set()
    for arg in auth[kind]:
        match = VAR.fullmatch(arg["value"])
        require(match and set(arg) <= {"key", "value", "type"}, "鉴权只能引用变量")
        result.add(match[1])
    return result


def inspect_request(item, inherited, columns, secrets):
    require(set(item) <= {"name", "request", "event"}, "请求包含未获准组件")
    request = item["request"]
    require(set(request) <= {"method", "url", "auth", "header", "body"} and
            request["method"] in {"GET", "HEAD", "POST"}, "仅支持 GET、HEAD 和 POST")
    url = request["url"]
    require(re.fullmatch(r"{{base}}/[\w./{}?=&-]*", url) and ".." not in url
            and not re.search(r"[{}]", VAR.sub("", url)),
            "请求地址必须使用 {{base}} 和相对路径")
    needed = set(VAR.findall(url))
    headers = set()
    for header in request.get("header", []):
        key, value = header["key"].lower(), header["value"]
        require(set(header) <= {"key", "value", "type"} and key not in headers and (
            (key in {"content-type", "accept"} and value == "application/json")
            or (key in {"x-sku", "x-correlation-id"} and VAR.fullmatch(value))
        ), "仅允许 JSON 内容头和受控变量请求头")
        headers.add(key)
        needed.update(VAR.findall(value))
    if "body" in request:
        body = request["body"]
        require(request["method"] == "POST" and set(body) <= {"mode", "raw", "options"}
                and body["mode"] == "raw" and body.get("options", {}) in ({}, {"raw": {"language": "json"}})
                and "content-type" in headers, "仅支持 application/json 的 POST raw 请求体")
        fields = postman.parse(body["raw"])
        require(isinstance(fields, dict) and len(fields) <= 32, "请求体必须是平铺 JSON 对象")
        reject_plaintext_in_variables(fields)
        for key, value in fields.items():
            require(re.fullmatch(r"\w{1,64}", key) and (type(value) in (int, bool) or
                    isinstance(value, str) and (VAR.fullmatch(value) or re.fullmatch(r"[\w.-]{1,80}", value))),
                    "JSON 仅允许简单值或完整变量")
        needed.update(VAR.findall(body["raw"]))
    require(not secrets.intersection(needed), "密钥仅可用于鉴权")
    needed.update(auth_variables(request["auth"]) if "auth" in request else inherited)
    produced = set()
    for event in item.get("event", []):
        require(event["listen"] == "test" and set(event) == {"script", "listen"} and
                set(event["script"]) <= {"type", "exec"} and
                event["script"].get("type", "text/javascript") == "text/javascript" and
                isinstance(event["script"]["exec"], list), "仅支持受控测试脚本")
        for line in event["script"]["exec"]:
            require(any(re.fullmatch(pattern, line) for pattern in (SAVE, STATUS, CHECK)), "未获准的脚本语句")
            if match := re.fullmatch(SAVE, line):
                require(match[1] != "base", "脚本不得改写目标")
                reject_plaintext_in_variables({match[1]: None, match[2]: None})
                produced.add(match[1])
            if match := re.fullmatch(CHECK, line):
                require(match[2] in columns, "断言引用的 CSV 字段缺失")
    return needed, produced


def collection(data, rows, origin, environment):
    doc = postman.flatten(postman.parse(data.source))
    items = doc["item"]
    require(isinstance(items, list) and 1 <= len(items) <= 50 and len(items) * len(rows) <= 200,
            "集合最多 50 个请求、200 次采样")
    require(data.index is None or data.index < len(items), "调试请求索引越界")
    imported = postman.parse(data.environment or "{}")
    require(set(imported) <= {"id", "name", "values", "_postman_variable_scope",
                              "_postman_exported_at", "_postman_exported_using"}, "环境包含不支持的字段")
    bindings = {**environment.variables, **variables(imported.get("values", []))}
    secrets = {name for name, ref in environment.secret_refs.items()
               if ref == "env:JAYTESTPILOT_ORDER_TOKEN"}
    defaults = variables(doc.get("variable", []))
    require("base" not in rows[0], "迭代数据不能覆盖目标地址")
    bindings.setdefault("base", defaults.get("base", origin))
    require(bindings["base"] in {LOCAL, origin}, "请配置与已选环境或冻结回环目标匹配的 base")
    writes = any(item["request"]["method"] == "POST" for item in items)
    if writes or any(item["request"].get("header") for item in items):
        bindings["base"] = origin
    inherited = auth_variables(doc.get("auth"))
    require(not secrets.intersection(set(bindings) | set(defaults) | set(rows[0]) | {"base"}),
            "密钥引用不得由普通变量覆盖")
    known = set(bindings) | set(defaults) | set(rows[0]) | secrets
    used_secrets = set()
    entries = []
    for index, item in enumerate(items):
        entry = {"index": index, "name": item.get("name", str(index)), "status": "READY"}
        entries.append(entry)
        try:
            needed, produced = inspect_request(item, inherited, rows[0], secrets)
            require(not produced.intersection(secrets), "不得覆盖密钥引用")
            for name in needed - secrets - {"base"}:
                value = rows[0].get(name, bindings.get(name, defaults.get(name)))
                require(value is None or re.fullmatch(r"[\w.-]{1,80}", value), "请求变量仅支持简单标识符")
            used_secrets.update(needed & secrets)
            if needed - known:
                entry.update(status="CONFIG_REQUIRED", reason="缺少变量 " + ", ".join(sorted(needed - known)))
            elif data.index is None or data.index == index:
                known.update(produced)
        except (ValidationFailed, KeyError, TypeError, AttributeError) as exc:
            entry.update(status="UNSUPPORTED", reason=str(exc) if isinstance(exc, ValidationFailed) else "请求格式无效")
    return entries, {"source": json.dumps(doc, ensure_ascii=False), "writes": writes,
                     "environment": {"values": [{"key": k, "value": v} for k, v in bindings.items()]},
                     "rows": rows, "secret_names": sorted(used_secrets)}


STATUS_SCRIPT = "AssertionResult.setFailure(prev.getResponseCode() != '200')"
JMETER_LIBS = "dce9b7aac8cf350f77d132954827fcdbe1c1690059ff6533488788252b887f35"
COMPONENTS = {"ConstantTimer", "JSR223Assertion", "TestPlan", "ThreadGroup", "CSVDataSet", "HTTPSamplerProxy", "ResponseAssertion"}
PROPERTIES = {"jmeterTestPlan", "hashTree", "elementProp", "collectionProp", "stringProp",
              "intProp", "boolProp", "longProp"}


def plan(data, rows, origin):
    require(not data.environment and data.index is None, "JMX 仅接受计划、CSV 和超时参数")
    require("<!" not in data.source and "<?" not in data.source.lstrip().removeprefix("<?xml")
            and "__" not in data.source.replace("${__threadNum}", ""), "禁止外部声明、函数和动态脚本")
    root = ET.fromstring(data.source)
    require(root.tag == "jmeterTestPlan" and root.get("jmeter", "5.6.3") == "5.6.3", "需要 JMeter 5.6.3 计划")
    allowed_props = {
        "ThreadGroup.duration", "ThreadGroup.delay", "ConstantTimer.delay", "scriptLanguage", "script",
        "ThreadGroup.on_sample_error", "ThreadGroup.main_controller", "LoopController.loops",
        "ThreadGroup.num_threads", "ThreadGroup.ramp_time", "ThreadGroup.scheduler",
        "TestPlan.user_defined_variables", "Arguments.arguments", "filename", "delimiter",
        "variableNames", "recycle", "stopThread", "shareMode", "HTTPsampler.Arguments",
        "HTTPSampler.domain", "HTTPSampler.port", "HTTPSampler.protocol", "HTTPSampler.path",
        "HTTPSampler.method", "Asserion.test_strings", "Assertion.test_field", "Assertion.test_type",
        "Assertion.assume_success", "TestPlan.functional_mode", "TestPlan.serialize_threadgroups",
        "LoopController.continue_forever", "HTTPSampler.use_keepalive", "fileEncoding",
    }
    for node in root.iter():
        if node.tag in PROPERTIES - {"hashTree", "jmeterTestPlan"}:
            require(node.get("name") in allowed_props or
                    (node.tag == "stringProp" and re.fullmatch(r"-?\d+|expected", node.get("name", ""))
                     and re.fullmatch(r"[1-5]\d\d", node.text or "")), "未批准的 JMX 属性")
        if node.get("name") == "LoopController.continue_forever":
            require(node.text == "false", "禁止无限循环")
        require(node.tag in COMPONENTS | PROPERTIES, f"未支持组件或插件 {node.tag}")
        require(set(node.attrib) <= {"name", "testname", "testclass", "guiclass", "enabled",
                                     "elementType", "version", "properties", "jmeter"} and
                node.get("elementType") in {None, "Arguments", "LoopController"} and
                node.get("testclass", node.tag) == node.tag and node.get("enabled", "true") == "true",
                "未支持的组件属性")
        text = node.text or ""
        if node.get("name") == "HTTPSampler.path":
            text = text.replace("${__threadNum}", "")
        require("__" not in text and all("__" not in v for v in node.attrib.values()),
                "禁止函数调用")
        if node.get("name") in {"script", "scriptLanguage"}:
            require(any(node in s for s in root.iter("JSR223Assertion")), "脚本属性超出允许范围")
        if node.tag in COMPONENTS:
            names = [child.get("name") for child in node]
            require(len(names) == len(set(names)), "组件属性重复")
    plans = root.findall("./hashTree/TestPlan")
    require(len(plans) == len(root.findall(".//TestPlan")) == 1, "需要一个标准计划")
    tree = root.find("./hashTree/hashTree")
    require(tree is not None, "缺失计划执行树")
    groups = tree.findall("./ThreadGroup")
    require(1 <= len(groups) <= 4 and len(groups) == len(root.findall(".//ThreadGroup")),
            "需要 1–4 个并列标准线程组")
    require(len(tree) == 2 * len(groups), "计划仅支持成对的线程组和执行树")
    summaries = []
    bound_samplers = set()
    samples = csv_rows = threads_total = 0
    for i, group in enumerate(groups):
        branch = tree[2 * i + 1]
        require(tree[2 * i] is group and branch.tag == "hashTree", "线程组缺失执行树")
        controller = group.find("./elementProp[@name='ThreadGroup.main_controller']")
        require(controller is not None and controller.get("elementType") == "LoopController",
                "需要标准循环控制器")
        require(len({n.get("name") for n in controller}) == len(controller) and all(
            n.get("name") in {"LoopController.loops", "LoopController.continue_forever"} and not len(n)
            for n in controller), "循环参数重复或无效")
        require(all(n is controller or (not len(n) and n.get("name", "").startswith("ThreadGroup.")
                    and n.tag in {"boolProp", "intProp", "stringProp"}) for n in group), "线程组属性无效")
        if controller.find("./boolProp[@name='LoopController.continue_forever']") is None:
            require(controller.find("./*[@name='LoopController.continue_forever']") is None,
                    "循环开关必须为布尔值")
            ET.SubElement(controller, "boolProp", name="LoopController.continue_forever").text = "false"
        props = {n.get("name"): n.text for n in group.iter()}
        for key in ("ThreadGroup.num_threads", "ThreadGroup.ramp_time", "LoopController.loops",
                    "ThreadGroup.duration", "ThreadGroup.delay"):
            require(re.fullmatch(r"[0-9]{1,3}", props.get(key) or "0"), "线程参数须为十进制整数")
        threads = int(props["ThreadGroup.num_threads"])
        loops = int(props["LoopController.loops"])
        ramp = int(props["ThreadGroup.ramp_time"])
        scheduled = props.get("ThreadGroup.scheduler", "false")
        delay = int(props.get("ThreadGroup.delay") or 0)
        duration = int(props.get("ThreadGroup.duration") or 0)
        require((scheduled == "false" and delay == duration == 0) or
                (scheduled == "true" and 0 <= delay <= 30 and 1 <= duration <= 60 and delay + duration <= 60),
                "定时组延迟 0–30 秒，持续 1–60 秒，总计不超过 60 秒")
        count = len(branch.findall("./HTTPSamplerProxy"))
        require(1 <= threads <= 5 and 0 <= ramp <= 30 and 1 <= loops <= 200 and count,
                "线程 1–5，启动 0–30 秒，循环 1–200，至少一个请求")
        threads_total += threads
        samples += count * threads * loops
        if branch.findall("./CSVDataSet"):
            csv_rows += threads * loops
            bound_samplers.update(branch.findall("./HTTPSamplerProxy"))
        summaries.append(dict(threads=threads, loops=loops, ramp=ramp, delay=delay, duration=duration,
                              samples=count * threads * loops))
    samplers = root.findall(".//HTTPSamplerProxy")
    require(sum(len(t.findall("./HTTPSamplerProxy")) for t in tree.findall("./hashTree")) == len(samplers)
            and threads_total <= 5 and samples <= 200, "总线程上限 5，总采样上限 200，采样器须位于组内")
    for timer in root.iter("ConstantTimer"):
        require(len(timer) == 1 and timer[0].get("name") == "ConstantTimer.delay"
                and 0 <= int(timer[0].text) <= 1000, "固定定时器限 0–1000 毫秒")
    for script in root.iter("JSR223Assertion"):
        require(all(n.tag == "stringProp" and not len(n) for n in script) and
                {n.get("name"): n.text for n in script} == {"scriptLanguage": "groovy", "script": STATUS_SCRIPT},
                "仅允许固定的 HTTP 200 断言模板")
    for assertion in root.findall(".//ResponseAssertion"):
        require(assertion.findtext("./stringProp[@name='Assertion.test_field']") == "Assertion.response_code"
                and assertion.findtext("./intProp[@name='Assertion.test_type']") == "8",
                "首轮仅支持响应码相等断言")
    files = root.findall(".//CSVDataSet")
    require(len(files) <= 1, "首轮限一个 CSV")
    filename = ""
    if files:
        filename = files[0].findtext("./stringProp[@name='filename']")
        require(re.fullmatch(r"[\w-]+\.csv", filename), "CSV 必须使用简单相对文件名")
        require(data.csv and csv_rows and len(rows) >= csv_rows, "请绑定足量 CSV 数据：" + filename)
    else:
        require(not data.csv, "计划未声明 CSVDataSet")
    for sampler in samplers:
        values = {n.get("name"): n.text for n in sampler}
        target = "{}://{}:{}".format(*(values["HTTPSampler." + k] for k in ("protocol", "domain", "port")))
        path = values["HTTPSampler.path"]
        require(target in {LOCAL, origin} and values["HTTPSampler.method"] in {"GET", "HEAD"}
                and re.fullmatch(r"/[\w./{}$?=&-]*", path) and ".." not in path,
                "HTTP 采样器目标或方法未获准")
        columns = set(rows[0]) if sampler in bound_samplers else set()
        static = path.replace("${__threadNum}", "")
        require(set(re.findall(r"\$\{(\w+)\}", static)) <= columns, "请在当前线程组绑定引用的 CSV 列")
        require(not re.search(r"[$}{]", re.sub(r"\$\{\w+\}", "", static)), "路径变量格式无效")
    return [{"name": "JMeter 5.6.3", "status": "READY", "threads": threads_total, "groups": summaries,
             "dependencies_sha256": JMETER_LIBS, "ramp": summaries[0]["ramp"], "loops": summaries[0]["loops"], "csv": filename, "components": sorted({n.tag for n in root.iter()} & COMPONENTS),
             "samples": samples}], {"filename": filename, "source": ET.tostring(root, encoding="unicode")}


def inspect_inputs(data, environment):
    origin = environment.base_url.rstrip("/")
    targets.authorize(environment, data.kind)
    try:
        rows = rows_of(data.csv)
        if data.kind == "postman":
            entries, payload = collection(data, rows, origin, environment)
        else:
            entries, payload = plan(data, rows, origin)
    except (ValueError, KeyError, TypeError, AttributeError, ET.ParseError, csv.Error, RecursionError):
        raise ValidationFailed("资产格式无效，检查版本、必填字段和数据类型") from None
    units = (len(rows) * (1 if data.index is not None else len(entries))
             if data.kind == "postman" else entries[0]["samples"])
    targets.authorize(environment, data.kind, units=units, writes=payload.get("writes", False))
    return entries, {"source": data.source, **payload, "origin": origin, "kind": data.kind,
                     "index": data.index, "csv": data.csv}
