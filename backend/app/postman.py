"""Normalize supported Postman exports into an ordered, reviewable Newman collection."""

import json
import re

import yaml

from app.core.errors import ValidationFailed

SCHEMA = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"


def require(condition, message):
    if not condition:
        raise ValidationFailed(message)


def unique_pairs(pairs):
    result = {}
    for name, value in pairs:
        require(isinstance(name, str) and name not in result, "对象字段重复或无效")
        result[name] = value
    return result


class ExportLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        return unique_pairs(self.construct_pairs(node, deep=deep))


def auth(value):
    if isinstance(value, list):
        require(len(value) == 1, "仅支持一个默认鉴权")
        value = value[0]
    kind = value["type"]
    require(set(value) <= {"id", "name", "type", "credentials"} and kind in {"basic", "bearer"},
            "v3 鉴权格式不支持")
    return {"type": kind, kind: [{"key": k, "value": v} for k, v in value["credentials"].items()]}


def request(name, data):
    require(data["$kind"] == "http-request" and set(data) <= {
        "$kind", "order", "method", "url", "headers", "body", "auth", "scripts"
    }, "仅支持 v3 HTTP 请求及受审脚本")
    req = {"method": data["method"], "url": data["url"]}
    if "headers" in data:
        req["header"] = [{"key": k, "value": v} for k, v in data["headers"].items()]
    if "body" in data:
        body = data["body"]
        require(set(body) == {"type", "content"} and body["type"] == "json", "v3 仅支持 JSON 请求体")
        req["body"] = {"mode": "raw", "raw": body["content"], "options": {"raw": {"language": "json"}}}
    if "auth" in data:
        req["auth"] = auth(data["auth"])
    events = []
    for script in data.get("scripts", []):
        require(set(script) == {"type", "code", "language"} and script["type"] == "afterResponse"
                and script["language"] == "text/javascript", "v3 仅支持受控响应脚本")
        events.append({"listen": "test", "script": {"type": "text/javascript", "exec": script["code"].splitlines()}})
    return {"name": name, "request": req, "event": events}


def migrate(files):
    require(isinstance(files, dict) and 1 <= len(files) <= 100, "v3 文件数量无效")
    folders = {"": []}
    seen = set()
    definitions = {}
    for path, raw in files.items():
        parts = path.split("/")
        require(path.casefold() not in seen and len(parts) <= 10
                and all(re.fullmatch(r"[\w. -]{1,100}", part) and part not in {".", ".."} for part in parts),
                "v3 文件路径重复或无效")
        seen.add(path.casefold())
        require(isinstance(raw, str) and not any(isinstance(t, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken,
                yaml.tokens.TagToken)) for t in yaml.scan(raw)), "不允许 YAML 引用或标签")
        data = yaml.load(raw, Loader=ExportLoader)
        require(isinstance(data, dict) and type(data.get("order", 0)) is int, "v3 文件格式无效")
        definition = parts[-2:] == [".resources", "definition.yaml"]
        parents = parts[:-2] if definition else parts[:-1]
        require(".resources" not in parents, "不支持额外资源")
        folder = "/".join(parents)
        folders.setdefault(folder, [])
        if definition:
            allowed = {"$kind", "order", "name", "description", "auth"}
            if not folder:
                allowed.add("variables")
            require(data["$kind"] == "collection" and set(data) <= allowed, "v3 目录包含不支持的字段")
            definitions[folder] = data
        else:
            require(path.endswith(".request.yaml"), "v3 仅接受目录定义和 HTTP 请求文件")
            name = parts[-1].removesuffix(".request.yaml")
            folders[folder].append((data.get("order"), name, request(name, data)))
    for folder in sorted(folders, key=lambda p: p.count("/"), reverse=True):
        if folder:
            parent, _, name = folder.rpartition("/")
            require(parent in folders, "v3 缺失上层目录")
            meta = definitions.get(folder, {})
            group = {"name": name, "item": folders[folder]}
            if "auth" in meta:
                group["auth"] = auth(meta["auth"])
            folders[parent].append((meta.get("order"), name, group))
    for children in folders.values():
        orders = {n for n, _, _ in children}
        require(len(children) <= 1 or (None not in orders and len(orders) == len(children)),
                "v3 同级顺序缺失或重复")
        children[:] = [child for _, _, child in sorted(children)]
    root = definitions.get("", {})
    result = {"info": {"name": root.get("name", "v3"), "schema": SCHEMA}, "item": folders[""],
              "variable": [{"key": k, "value": v} for k, v in root.get("variables", {}).items()]}
    if "auth" in root:
        result["auth"] = auth(root["auth"])
    return result


def flatten(doc):
    if "v3_files" in doc:
        require(set(doc) == {"v3_files"}, "v3 输入包含额外字段")
        try:
            doc = migrate(doc["v3_files"])
        except yaml.YAMLError:
            raise ValidationFailed("v3 YAML 无效") from None
    require(doc["info"]["schema"].endswith("/v2.1.0/collection.json"), "仅支持 Collection v2.1 或 v3 文件包")
    require(set(doc) <= {"info", "item", "variable", "auth"}, "集合根级脚本或扩展组件未获准")
    flat = []

    def walk(items, inherited, prefix):
        require(isinstance(items, list) and items and len(prefix) <= 8, "目录不能空或超过八层")
        for item in items:
            require(isinstance(item, dict), "请求必须是对象")
            name = item.get("name", str(len(flat)))
            require(isinstance(name, str), "请求名称无效")
            if "item" in item:
                require(set(item) <= {"name", "item", "auth"}, "目录脚本或扩展组件未获准")
                walk(item["item"], item.get("auth", inherited), [*prefix, name])
            else:
                req = item["request"]
                require(isinstance(req, dict), "请求格式无效")
                if inherited is not None and "auth" not in req:
                    req = {**req, "auth": inherited}
                flat.append({**item, "name": "/".join([*prefix, name]), "request": req})

    walk(doc["item"], doc.get("auth"), [])
    return {**doc, "item": flat}


def parse(text):
    return json.loads(text, object_pairs_hook=unique_pairs)


def draft_input(text):
    doc = parse(text)
    if "paths" not in doc:
        return flatten(doc)
    items = []
    for path, methods in doc["paths"].items():
        require(path.startswith("/") and ".." not in path, "OpenAPI 路径无效")
        for method in ("get", "head", "post"):
            if method not in methods:
                continue
            url = "{{base}}" + re.sub(r"{(\w+)}", r"{{\1}}", path)
            req = {"method": method.upper(), "url": url}
            if "requestBody" in methods[method]:
                media = methods[method]["requestBody"]["content"]["application/json"]
                require("example" in media, "请提供 JSON 请求体示例")
                req["body"] = {"mode": "raw", "raw": json.dumps(media["example"])}
                req["header"] = [{"key": "Content-Type", "value": "application/json"}]
            items.append({"name": path, "request": req})
    return {"info": {"name": "API draft", "schema": SCHEMA}, "item": items}


def compose_draft(doc, suggestions):
    from app.native_inputs import SAVE, inspect_request
    from app.security.secrets import reject_plaintext_in_variables

    items = doc["item"]
    require(isinstance(suggestions, list) and all(type(s["index"]) is int for s in suggestions)
            and sorted(s["index"] for s in suggestions) == list(range(len(items))), "模型顺序无效")
    ordered = []
    producers = {}
    needs = []
    for position, suggestion in enumerate(suggestions):
        item = items[suggestion["index"]]
        status = suggestion["status"]
        require(type(status) is int and 100 <= status <= 599 and isinstance(suggestion["case"], str)
                and set(suggestion) <= {"index", "case", "status", "extract"}, "模型断言无效")
        item["name"] = suggestion["case"][:80]
        lines = [f"pm.test('status', () => pm.response.to.have.status({status}));"]
        if "extract" in suggestion:
            extract = suggestion["extract"]
            require(set(extract) == {"field", "as"} and all(
                re.fullmatch(r"[A-Za-z_]\w{0,49}", value) for value in extract.values()
            ), "模型取值无效")
            key, field = extract["as"], extract["field"]
            reject_plaintext_in_variables({key: None, field: None})
            lines.append(f"pm.collectionVariables.set('{key}', pm.response.json().{field});")
        item.setdefault("event", []).append({"listen": "test", "script": {"type": "text/javascript", "exec": lines}})
        # CSV field availability is checked at preflight once the data file is bound.
        columns = set(re.findall(r"pm\.iterationData\.get\('(\w+)'\)", json.dumps(item)))
        needed, _ = inspect_request(item, set(), columns, set())
        needs.append(needed)
        for event in item["event"]:
            for line in event["script"]["exec"]:
                if match := re.fullmatch(SAVE, line):
                    require(match[1] not in producers, "取值变量重复")
                    producers[match[1]] = position
        ordered.append(item)
    for key, producer in producers.items():
        consumers = [i for i, inputs in enumerate(needs) if key in inputs]
        require(consumers and min(consumers) > producer, "取值须先于引用且有下游请求")
    return {**doc, "item": ordered}
