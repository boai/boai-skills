#!/usr/bin/env python3
"""
OpenAPI 契约变更分析（openapi-breaking-diff）
--------------------------------------------
对比两个版本的 OpenAPI 3.x / Swagger 2.0 文档，识别破坏性变更、警告与兼容变更：
  - 接口增删、弃用
  - 参数增删、必填性、类型、枚举、约束变化
  - 请求体/响应体字段增删、类型/格式、必填性、可空性、枚举变化
  - additionalProperties 收紧、oneOf/anyOf 组合变化
并给出客户端（Swift Codable 等模型）影响说明与迁移建议。

支持 JSON，以及 YAML（需要 PyYAML，可选）。
不联网，纯本地解析。

退出码：
  0  分析完成
  1  输入/解析错误
  2  使用了 --fail-on-breaking 且发现破坏性变更

用法：
  python3 diff_openapi.py --old api-v1.json --new api-v2.json
  python3 diff_openapi.py --old api-v1.json --new api-v2.json --out diff.md --json-out diff.json
  python3 diff_openapi.py --old api-v1.json --new api-v2.json --fail-on-breaking
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import OrderedDict

VERSION = "1.0.0"
HTTP_METHODS = ["get", "put", "post", "delete", "options", "head", "patch", "trace"]
MAX_DEPTH = 28

SEVERITY_LABELS = OrderedDict(
    [
        ("breaking", "破坏性变更（必须处理）"),
        ("warning", "警告（需人工确认）"),
        ("nonbreaking", "兼容变更（无需改造）"),
    ]
)

RULE_SUGGESTIONS = {
    "endpoint_removed": "确认是否为新增大版本；若必须下线，提前通知所有调用方并保留过渡期，客户端移除对应调用代码。",
    "endpoint_added": "新增接口，兼容变更；客户端可按需接入。",
    "endpoint_deprecated": "接口被标记为 deprecated：评估替代接口并安排迁移时间表。",
    "param_added_required": "新增必填参数会让旧客户端请求失败。建议改为可选并给默认值，或升级接口版本；客户端同步补齐参数。",
    "param_added_optional": "新增可选参数，兼容变更。",
    "param_removed": "参数被移除：确认服务端是否仍兼容旧客户端继续传参，并通知调用方后续清理。",
    "param_required_changed": "参数由可选变必填：旧调用方不传会报错。建议保持可选或升级版本；客户端发版需先于后端启用。",
    "param_type_changed": "参数类型/格式变化会破坏旧调用方：保持原类型或升级版本，客户端同步调整参数编码与模型。",
    "request_body_required": "请求体变为必填：旧客户端不带 body 会失败；建议保持可选或升级版本。",
    "request_body_required_changed": "请求体由可选变必填：旧客户端不带 body 会失败；建议保持可选或升级版本。",
    "request_body_added": "新增可选请求体，兼容变更。",
    "request_body_removed": "请求体被移除：确认服务端是否仍接受旧客户端提交的 body。",
    "request_media_type_changed": "请求 Content-Type 变化：确认服务端是否兼容旧格式，客户端同步修改。",
    "request_field_removed": "服务端不再声明该请求字段：若校验严格可能拒绝旧客户端；确认兼容性并通知客户端。",
    "request_field_added_required": "请求体新增必填字段：旧客户端不传会失败；改为可选并给默认值，或升级接口版本。",
    "field_type_changed": "字段类型变化：Swift Codable / Gson 等模型解码可能失败或丢精度。确认是否升级版本，客户端同步更新模型并做兼容兜底。",
    "field_format_changed": "字段 format 变化：可能影响日期/数值解析，确认客户端模型与序列化策略。",
    "field_became_required": "字段由可选变必填（请求）：旧客户端不传会失败；建议保持可选或升级版本。",
    "field_became_optional": "请求字段由必填变可选：兼容变更。",
    "field_became_optional_response": "响应字段由必填变为可选：该字段可能缺失，客户端强解包会失败。确认服务端是否仍保证返回，或客户端改为可选值。",
    "field_became_required_response": "响应字段由可选变必填：服务端保证会返回该字段，兼容变更。",
    "field_nullable_tightened": "可空性收紧：客户端遇到 null 会解码失败。服务端保证绝不为 null，或客户端改为可选并做好兜底。",
    "field_nullable_relaxed": "可空性放宽（请求）：客户端现在可以传 null，兼容变更。",
    "field_added": "新增可选字段/请求字段：兼容变更；确认客户端模型可忽略未知字段。",
    "response_field_added": "响应新增字段：旧客户端通常忽略未知字段，兼容变更。",
    "response_field_removed": "响应字段被删除：依赖该字段的客户端逻辑会失效，强解包会解码失败。建议保留字段（可标 deprecated）或升级版本，客户端先做兼容再切换。",
    "enum_value_removed": "请求枚举值被移除：仍发送旧值的客户端会被拒绝。保留旧值或升级接口版本。",
    "enum_value_added": "请求枚举新增值：兼容变更。",
    "enum_value_added_response": "响应枚举新增值：旧客户端若使用严格枚举会解码失败。客户端枚举增加未知值兜底（如 String 原始值 + default 分支）。",
    "enum_value_removed_response": "响应枚举移除值：服务端不再返回该值，一般兼容。",
    "response_removed": "响应状态码被移除：确认旧客户端是否仍依赖该分支，再决定是否下线。",
    "response_added": "新增响应状态码：兼容变更，客户端可按需处理。",
    "response_media_type_changed": "响应内容类型被移除/替换：客户端解析器可能无法处理，保持兼容或同步升级客户端。",
    "request_media_type_changed": "请求内容类型被移除/替换：仍按旧类型发送的客户端可能被拒绝，保持兼容或同步升级客户端。",
    "response_schema_removed": "响应体内容被移除：旧客户端依赖响应字段解析，2xx 响应移除属于破坏性变更；恢复响应 schema 或升级接口版本。",
    "response_schema_added": "新增响应体内容：兼容变更，确认客户端可按需处理。",
    "request_schema_removed": "请求体 schema 被移除：确认服务端是否仍接受旧格式；必要时恢复或升级接口版本。",
    "const_changed": "字段 const 约束变化：客户端按旧常量值构造请求或判断响应会失败，确认是否升级接口版本。",
    "schema_expansion_limit": "schema 展开节点数超过上限，部分深层结构未参与对比；建议拆分文档或人工复核。",
    "additional_properties_restricted": "对象从允许额外字段变为严格模式：携带额外字段的旧请求可能被拒绝（或响应中多余字段消失），确认兼容性。",
    "additional_properties_relaxed": "对象放宽额外字段限制：一般兼容。",
    "constraint_tightened": "参数/请求约束收紧：旧客户端可能发送超出新范围的值而被拒绝，放宽约束或评估调用方数据分布。",
    "composition_changed": "oneOf/anyOf 组合 schema 变化，自动规则无法完全判断兼容性，需要人工确认客户端解析逻辑。",
    "schema_unresolved": "存在无法解析的 $ref：检查文档引用路径是否写错，已跳过该节点的对比。",
}


class SpecError(Exception):
    pass


def clip(value, limit=160):
    if value is None:
        return "(无)"
    if not isinstance(value, str):
        try:
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            value = str(value)
    value = " ".join(value.split())
    if len(value) > limit:
        return value[: limit - 1] + "…"
    return value


_CANON_MEMO = {}
_CANON_MEMO_MAX = 4096


def canonical(value):
    # 归一化后的 schema 节点会跨接口复用，缓存序列化结果避免每个接口重复 json.dumps
    key = id(value)
    hit = _CANON_MEMO.get(key)
    if hit is not None and hit[0] is value:
        return hit[1]
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        text = str(value)
    if len(_CANON_MEMO) >= _CANON_MEMO_MAX:
        _CANON_MEMO.clear()
    _CANON_MEMO[key] = (value, text)
    return text


def load_spec_file(path):
    if not os.path.isfile(path):
        raise SpecError("找不到文件：%s" % path)
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except OSError as exc:
        raise SpecError("无法读取文件：%s（%s）" % (path, exc))
    doc = None
    parse_err = None
    try:
        doc = json.loads(text)
    except RecursionError:
        raise SpecError("JSON 嵌套过深，无法解析。")
    except ValueError as exc:
        parse_err = "JSON: %s" % exc
    if doc is None and parse_err is not None:
        try:
            import yaml  # type: ignore
        except ImportError:
            raise SpecError(
                "无法解析为 JSON（%s），且当前环境缺少 PyYAML 无法读取 YAML。"
                "请安装 PyYAML（python3 -m pip install --user pyyaml）或把文档另存为 JSON。" % parse_err
            )
        try:
            loader = getattr(yaml, "CSafeLoader", None) or yaml.SafeLoader  # 有 libyaml 时快数倍
            doc = yaml.load(text, Loader=loader)
        except Exception as exc:  # noqa: BLE001
            raise SpecError("无法解析为 JSON 或 YAML：%s；YAML: %s" % (parse_err, exc))
    if not isinstance(doc, dict):
        raise SpecError("文档顶层不是对象，无法识别为 OpenAPI/Swagger。")
    if "openapi" not in doc and "swagger" not in doc:
        raise SpecError("缺少 openapi / swagger 字段，不是 OpenAPI 或 Swagger 文档。")
    return doc


def merge_norm(a, b):
    """合并两个规范化 schema（allOf 语义：都需满足）。"""
    if not a:
        return dict(b or {})
    if not b:
        return dict(a)
    out = dict(a)
    for k, v in b.items():
        if k == "properties":
            props = dict(out.get("properties") or {})
            for pk, pv in (v or {}).items():
                props[pk] = merge_norm(props[pk], pv) if pk in props else pv
            out["properties"] = props
            out.setdefault("type", "object")
        elif k == "required":
            req = list(out.get("required") or [])
            for r in v or []:
                if r not in req:
                    req.append(r)
            out["required"] = req
        elif k == "enum":
            if isinstance(out.get("enum"), list) and isinstance(v, list):
                try:
                    allowed = set(v)
                except TypeError:
                    out["enum"] = [x for x in out["enum"] if x in v]
                else:
                    out["enum"] = [x for x in out["enum"] if x in allowed]
            else:
                out["enum"] = v
        elif k in ("oneOf", "anyOf"):
            if k not in out:
                out[k] = v
            elif out[k] != v:
                combined = list(out[k])
                for x in v:
                    if x not in combined:
                        combined.append(x)
                out[k] = combined
        elif k == "nullable":
            if "nullable" in a:
                if not v or not a.get("nullable"):
                    out["nullable"] = False
                else:
                    out["nullable"] = True
            else:
                out["nullable"] = bool(v)
        elif k in out and out[k] == v:
            continue
        else:
            if k not in out or out[k] in (None, "any"):
                out[k] = v
    if out.get("nullable") is False:
        out.pop("nullable", None)
    if "properties" in out and "type" not in out:
        out["type"] = "object"
    return out


def merge_override(base, extra):
    """$ref 带 siblings 时：siblings 覆盖/合并到解析结果上。"""
    if not extra:
        return dict(base)
    out = dict(base or {})
    for k, v in extra.items():
        if k == "nullable":
            if v:
                out["nullable"] = True
            else:
                out.pop("nullable", None)
        elif k == "required":
            req = list(out.get("required") or [])
            for r in v or []:
                if r not in req:
                    req.append(r)
            out["required"] = req
        elif k == "properties":
            props = dict(out.get("properties") or {})
            for pk, pv in (v or {}).items():
                props[pk] = merge_norm(props[pk], pv) if pk in props else pv
            out["properties"] = props
            out.setdefault("type", "object")
        elif k == "enum":
            if isinstance(out.get("enum"), list) and isinstance(v, list):
                try:
                    allowed = set(v)
                except TypeError:
                    out["enum"] = [x for x in out["enum"] if x in v]
                else:
                    out["enum"] = [x for x in out["enum"] if x in allowed]
            else:
                out["enum"] = v
        else:
            out[k] = v
    if "properties" in out and "type" not in out:
        out["type"] = "object"
    return out


def _contains_cycle(obj):
    stack = [obj]
    seen_ids = set()
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            oid = id(cur)
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
            if cur.get("type") == "cycle":
                return True
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            oid = id(cur)
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)
    return False


class Spec:
    NODE_BUDGET = 100000

    def __init__(self, doc, path):
        self.doc = doc
        self.path = path
        self.is_swagger = "swagger" in doc and "openapi" not in doc
        self.info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
        self._norm_cache = {}
        self._node_budget = self.NODE_BUDGET
        self.budget_hit = False

    def resolve_ref(self, ref):
        if not isinstance(ref, str) or not ref.startswith("#/"):
            return None
        cur = self.doc
        for raw_tok in ref[2:].split("/"):
            tok = raw_tok.replace("~1", "/").replace("~0", "~")
            if isinstance(cur, dict) and tok in cur:
                cur = cur[tok]
            elif isinstance(cur, list):
                try:
                    cur = cur[int(tok)]
                except (ValueError, IndexError):
                    return None
            else:
                return None
        return cur

    def normalize(self, schema, depth=0, seen=frozenset()):
        """把 schema 归一化为只含结构关键字的 dict（解析 $ref、合并 allOf、统一可空）。"""
        if depth > MAX_DEPTH:
            return {"type": "any"}
        self._node_budget -= 1
        if self._node_budget < 0:
            self.budget_hit = True
            return {"type": "any"}
        if not isinstance(schema, dict):
            return {"type": "any"}
        if "$ref" in schema and isinstance(schema["$ref"], str):
            ref = schema["$ref"]
            if not ref.startswith("#/"):
                return {"type": "unresolved", "ref": ref[:120]}
            if ref in seen:
                return {"type": "cycle", "ref": ref.rsplit("/", 1)[-1]}
            siblings = {k: v for k, v in schema.items() if k != "$ref"}
            if not siblings:
                cached = self._norm_cache.get(ref)
                if cached is not None:
                    return cached
            target = self.resolve_ref(ref)
            if target is None:
                return {"type": "unresolved", "ref": ref[:120]}
            resolved = self.normalize(target, depth + 1, seen | {ref})
            if siblings:
                extra = self.normalize(siblings, depth + 1, seen | {ref})
                return merge_override(resolved, extra)
            if not _contains_cycle(resolved):
                self._norm_cache[ref] = resolved
            return resolved

        if isinstance(schema.get("allOf"), list):
            own = {k: v for k, v in schema.items() if k != "allOf"}
            result = self.normalize(own, depth + 1, seen) if own else {}
            for part in schema["allOf"]:
                part_n = self.normalize(part, depth + 1, seen)
                result = merge_norm(result, part_n)
            return result

        out = {}
        typ = schema.get("type")
        nullable = bool(schema.get("nullable", False))
        if isinstance(typ, list):
            if "null" in typ:
                nullable = True
            non_null = [t for t in typ if isinstance(t, str) and t != "null"]
            if len(non_null) == 1:
                typ = non_null[0]
            elif len(non_null) > 1:
                out["oneOf"] = [self.normalize({"type": t}, depth + 1, seen) for t in non_null]
                typ = None
            else:
                typ = None
        if isinstance(typ, str) and typ:
            out["type"] = typ

        if isinstance(schema.get("properties"), dict):
            out["type"] = out.get("type") or "object"
            out["properties"] = {
                str(k): self.normalize(v, depth + 1, seen)
                for k, v in schema["properties"].items()
            }
        if isinstance(schema.get("items"), dict):
            out["type"] = out.get("type") or "array"
            out["items"] = self.normalize(schema["items"], depth + 1, seen)
        if isinstance(schema.get("required"), list):
            req = [r for r in schema["required"] if isinstance(r, str)]
            if req:
                out["required"] = req
        if "additionalProperties" in schema:
            ap = schema["additionalProperties"]
            if isinstance(ap, bool):
                out["additionalProperties"] = ap
            elif isinstance(ap, dict):
                out["additionalProperties"] = self.normalize(ap, depth + 1, seen)
        if isinstance(schema.get("enum"), list):
            out["enum"] = list(schema["enum"])
            if "type" not in out:
                for v in schema["enum"]:
                    if isinstance(v, bool):
                        out["type"] = "boolean"
                        break
                    if isinstance(v, int):
                        out["type"] = "integer"
                        break
                    if isinstance(v, float):
                        out["type"] = "number"
                        break
                    if isinstance(v, str):
                        out["type"] = "string"
                        break
        if "const" in schema:
            out["const"] = schema["const"]
        if isinstance(schema.get("format"), str):
            out["format"] = schema["format"]
        if nullable:
            out["nullable"] = True
        for comb in ("oneOf", "anyOf"):
            if isinstance(schema.get(comb), list):
                out[comb] = [self.normalize(x, depth + 1, seen) for x in schema[comb]]
        for k in ("minimum", "maximum", "minLength", "maxLength", "pattern", "minItems", "maxItems"):
            if k in schema and isinstance(schema[k], (int, float, str)):
                out[k] = schema[k]
        if "type" not in out and not any(k in out for k in ("oneOf", "anyOf", "enum", "const")):
            out["type"] = "any"
        return out


def type_desc(s):
    if not isinstance(s, dict):
        return "任意"
    if s.get("type") == "cycle":
        return "循环引用(%s)" % s.get("ref", "?")
    if s.get("type") == "unresolved":
        return "未解析引用(%s)" % s.get("ref", "?")
    t = s.get("type") or "any"
    if t == "array":
        return "[%s]" % type_desc(s.get("items") or {})
    if t == "any":
        return "任意"
    desc = t
    if s.get("format"):
        desc += "(%s)" % s["format"]
    if s.get("nullable"):
        desc += "?"
    if isinstance(s.get("enum"), list):
        desc += " enum[%s]" % ",".join(clip(v, 20) for v in s["enum"][:6])
    return desc


def pick_media_type(content):
    if not isinstance(content, dict) or not content:
        return None
    for mt in content:
        if str(mt).split(";")[0].strip().lower() == "application/json":
            return mt
    for mt in content:
        if "json" in str(mt).lower():
            return mt
    return next(iter(content))


def _schema_for_param(spec, p):
    if spec.is_swagger:
        if isinstance(p.get("schema"), dict):
            return p["schema"]
        raw = {}
        for k in ("type", "format", "enum", "items"):
            if k in p:
                v = p[k]
                if k == "items" and isinstance(v, dict):
                    v = {ik: v[ik] for ik in ("type", "format", "enum", "items") if ik in v}
                raw[k] = v
        return raw
    if isinstance(p.get("schema"), dict):
        return p["schema"]
    if isinstance(p.get("content"), dict):
        mt = pick_media_type(p["content"])
        if mt and isinstance(p["content"].get(mt), dict):
            return p["content"][mt].get("schema") or {}
    return {}


def _iter_parameters(spec, raw_list):
    out = []
    if not isinstance(raw_list, list):
        return out
    for p in raw_list:
        if not isinstance(p, dict):
            continue
        if "$ref" in p:
            p = spec.resolve_ref(p.get("$ref"))
            if not isinstance(p, dict):
                continue
        out.append(p)
    return out


def _pick_primary_media_type(variants):
    if not variants:
        return None
    if "application/json" in variants:
        return "application/json"
    for mt in variants:
        if "json" in mt:
            return mt
    return next(iter(variants))


def _openapi_content_variants(spec, content):
    variants = {}
    if isinstance(content, dict):
        for mt, media_obj in content.items():
            key = str(mt).split(";")[0].strip().lower()
            if not key or not isinstance(media_obj, dict):
                continue
            variants[key] = spec.normalize(media_obj.get("schema") or {})
    return variants


def extract_operations(spec):
    ops = {}
    paths = spec.doc.get("paths")
    if not isinstance(paths, dict):
        return ops
    doc_consumes = spec.doc.get("consumes") if isinstance(spec.doc.get("consumes"), list) else None
    doc_produces = spec.doc.get("produces") if isinstance(spec.doc.get("produces"), list) else None
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        path_params_raw = _iter_parameters(spec, item.get("parameters"))
        for method in HTTP_METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            op_params_raw = _iter_parameters(spec, op.get("parameters"))
            all_raw = path_params_raw + op_params_raw
            params = {}
            body_param = None
            for p in all_raw:
                pin = str(p.get("in") or "").lower()
                if spec.is_swagger and pin == "body":
                    body_param = p
                    continue
                name = p.get("name")
                if not isinstance(name, str) or not pin:
                    continue
                params[(pin, name)] = {
                    "in": pin,
                    "name": name,
                    "required": True if pin == "path" else bool(p.get("required")),
                    "schema": spec.normalize(_schema_for_param(spec, p)),
                }
            # 请求体
            request = None
            if not spec.is_swagger:
                rb = op.get("requestBody")
                if isinstance(rb, dict):
                    if "$ref" in rb:
                        rb = spec.resolve_ref(rb.get("$ref"))
                    if isinstance(rb, dict):
                        variants = _openapi_content_variants(spec, rb.get("content"))
                        mt = _pick_primary_media_type(variants)
                        request = {
                            "required": bool(rb.get("required")),
                            "media_type": mt,
                            "schema": variants.get(mt) if mt else None,
                            "variants": variants,
                        }
            elif body_param is not None:
                consumes = op.get("consumes") if isinstance(op.get("consumes"), list) else doc_consumes
                mt = str(consumes[0] if isinstance(consumes, list) and consumes else "application/json").split(";")[0].strip().lower()
                schema_n = spec.normalize(body_param.get("schema") or {})
                request = {
                    "required": bool(body_param.get("required")),
                    "media_type": mt,
                    "schema": schema_n,
                    "variants": {mt: schema_n},
                }
            # 响应
            responses = {}
            raw_responses = op.get("responses")
            if isinstance(raw_responses, dict):
                for code, r in raw_responses.items():
                    if not isinstance(r, dict):
                        continue
                    if "$ref" in r:
                        r = spec.resolve_ref(r.get("$ref"))
                    if not isinstance(r, dict):
                        continue
                    code_s = str(code)
                    if not spec.is_swagger:
                        variants = _openapi_content_variants(spec, r.get("content"))
                        mt = _pick_primary_media_type(variants)
                        responses[code_s] = {
                            "media_type": mt,
                            "schema": variants.get(mt) if mt else None,
                            "variants": variants,
                        }
                    else:
                        produces = op.get("produces") if isinstance(op.get("produces"), list) else doc_produces
                        mt = str(produces[0] if isinstance(produces, list) and produces else "application/json").split(";")[0].strip().lower()
                        schema = r.get("schema")
                        schema_n = spec.normalize(schema) if isinstance(schema, dict) else None
                        responses[code_s] = {
                            "media_type": mt if schema_n is not None else None,
                            "schema": schema_n,
                            "variants": ({mt: schema_n} if schema_n is not None else {}),
                        }
            ops[(method.upper(), path)] = {
                "method": method.upper(),
                "path": path,
                "operationId": op.get("operationId"),
                "deprecated": bool(op.get("deprecated")),
                "params": params,
                "request": request,
                "responses": responses,
            }
    return ops


def emit(changes, severity, rule, method, path, location, message,
         before=None, after=None, suggestion=None):
    changes.append(
        {
            "severity": severity,
            "rule": rule,
            "method": method,
            "path": path,
            "location": location,
            "message": message,
            "before": clip(before),
            "after": clip(after),
            "suggestion": suggestion or RULE_SUGGESTIONS.get(rule, ""),
        }
    )


def _constraint_tightened(old, new):
    """返回收紧的约束描述列表（仅比较数值/长度/pattern）。"""
    tightened = []
    for key, kind in (
        ("minimum", "up"), ("maximum", "down"),
        ("minLength", "up"), ("maxLength", "down"),
        ("minItems", "up"), ("maxItems", "down"),
    ):
        ov = old.get(key)
        nv = new.get(key)
        if isinstance(ov, (int, float)) and isinstance(nv, (int, float)):
            if (kind == "up" and nv > ov) or (kind == "down" and nv < ov):
                tightened.append("%s %s → %s" % (key, ov, nv))
        elif ov is None and isinstance(nv, (int, float)):
            # 新增约束也算收紧（但 minimum/default 常见，保守标 warning）
            tightened.append("%s 新增约束 %s" % (key, nv))
    if old.get("pattern") != new.get("pattern") and new.get("pattern") is not None:
        tightened.append("pattern %s → %s" % (old.get("pattern"), new.get("pattern")))
    return tightened


def _enum_diff(old_enum, new_enum):
    """返回 (removed, added)，保持原列表顺序；值可哈希时用 set 把 O(n·m) 降到 O(n+m)。"""
    try:
        new_set = set(new_enum)
        old_set = set(old_enum)
    except TypeError:  # 含 dict/list 等不可哈希枚举值时退回线性查找
        return ([v for v in old_enum if v not in new_enum],
                [v for v in new_enum if v not in old_enum])
    return ([v for v in old_enum if v not in new_set],
            [v for v in new_enum if v not in old_set])


def diff_schema(old, new, direction, scope, method, path, loc, changes, depth=0, visited=None):
    """递归比较两个规范化 schema。direction: request/response；scope: param/request/response。"""
    if depth > MAX_DEPTH:
        return
    if not isinstance(old, dict) or not isinstance(new, dict):
        return
    if visited is None:
        visited = set()
    # 共享 $ref 归一并缓存后可能形成 DAG；同一对 schema 只比较一次，避免指数级重复遍历
    pair_key = (id(old), id(new), direction)
    if pair_key in visited:
        return
    visited.add(pair_key)
    if old.get("type") == "unresolved" or new.get("type") == "unresolved":
        ref = (old.get("ref") if old.get("type") == "unresolved" else new.get("ref"))
        emit(changes, "warning", "schema_unresolved", method, path, loc,
             "无法解析 schema 引用：%s" % clip(ref, 100),
             before=type_desc(old), after=type_desc(new))
        return
    if old.get("type") == "cycle" or new.get("type") == "cycle":
        return

    ot, nt = old.get("type"), new.get("type")
    if ot and nt and ot != nt and "any" not in (ot, nt):
        rule = "param_type_changed" if scope == "param" else "field_type_changed"
        emit(changes, "breaking", rule, method, path, loc,
             "类型由 %s 变为 %s" % (type_desc(old), type_desc(new)),
             before=type_desc(old), after=type_desc(new))
        return  # 类型已变，继续比较子结构意义不大

    # format 变化
    if old.get("format") != new.get("format") and (old.get("format") or new.get("format")):
        emit(changes, "warning", "field_format_changed", method, path, loc,
             "format 由 %s 变为 %s" % (old.get("format") or "(无)", new.get("format") or "(无)"),
             before=type_desc(old), after=type_desc(new))

    # nullable 变化
    on, nn = bool(old.get("nullable")), bool(new.get("nullable"))
    if on != nn:
        if direction == "response":
            if not on and nn:
                emit(changes, "breaking", "field_nullable_tightened", method, path, loc,
                     "响应字段变为可空（可能返回 null）", before=type_desc(old), after=type_desc(new))
            else:
                emit(changes, "nonbreaking", "field_nullable_relaxed", method, path, loc,
                     "响应字段不再可空", before=type_desc(old), after=type_desc(new))
        else:
            if on and not nn:
                emit(changes, "breaking", "field_nullable_tightened", method, path, loc,
                     "请求字段不再允许 null", before=type_desc(old), after=type_desc(new))
            else:
                emit(changes, "nonbreaking", "field_nullable_relaxed", method, path, loc,
                     "请求字段允许为 null（放宽）", before=type_desc(old), after=type_desc(new))

    # enum 变化
    old_enum = old.get("enum") if isinstance(old.get("enum"), list) else None
    new_enum = new.get("enum") if isinstance(new.get("enum"), list) else None
    if old_enum is not None and new_enum is not None:
        if old_enum != new_enum:
            removed, added = _enum_diff(old_enum, new_enum)
            if removed or added:
                old_s = clip(old_enum)
                new_s = clip(new_enum)
            if removed:
                removed_s = clip(removed, 120)
                if direction == "request":
                    emit(changes, "breaking", "enum_value_removed", method, path, loc,
                         "枚举值被移除：%s" % removed_s,
                         before=old_s, after=new_s)
                else:
                    emit(changes, "nonbreaking", "enum_value_removed_response", method, path, loc,
                         "响应枚举移除值：%s" % removed_s,
                         before=old_s, after=new_s)
            if added:
                added_s = clip(added, 120)
                if direction == "request":
                    emit(changes, "nonbreaking", "enum_value_added", method, path, loc,
                         "枚举新增值：%s" % added_s,
                         before=old_s, after=new_s)
                else:
                    emit(changes, "warning", "enum_value_added_response", method, path, loc,
                         "响应枚举新增值：%s" % added_s,
                         before=old_s, after=new_s)
    elif old_enum is None and new_enum is not None:
        emit(changes, "warning", "constraint_tightened", method, path, loc,
             "新增枚举约束：%s" % clip(new_enum, 120),
             before=type_desc(old), after=type_desc(new))
    elif old_enum is not None and new_enum is None:
        emit(changes, "nonbreaking", "enum_value_removed_response" if direction == "response" else "enum_value_added",
             method, path, loc, "移除了枚举约束", before=clip(old_enum), after="(无约束)")

    # const 变化（单值约束）
    if "const" in old or "const" in new:
        has_oc = "const" in old
        has_nc = "const" in new
        oc = old.get("const")
        nc = new.get("const")
        if has_oc != has_nc or oc != nc:
            if not has_oc and has_nc:
                sev = "breaking" if direction == "request" else "warning"
                emit(changes, sev, "const_changed", method, path, loc,
                     "新增 const 约束：%s" % clip(nc, 60), before="(无)", after=clip(nc, 60))
            elif has_oc and not has_nc:
                emit(changes, "nonbreaking", "const_changed", method, path, loc,
                     "移除了 const 约束", before=clip(oc, 60), after="(无)")
            else:
                emit(changes, "breaking", "const_changed", method, path, loc,
                     "const 值由 %s 变为 %s" % (clip(oc, 60), clip(nc, 60)),
                     before=clip(oc, 60), after=clip(nc, 60))

    # 请求方向约束收紧
    if direction == "request":
        tightened = _constraint_tightened(old, new)
        if tightened:
            emit(changes, "warning", "constraint_tightened", method, path, loc,
                 "约束收紧：%s" % "；".join(tightened), before=type_desc(old), after=type_desc(new))

    # 对象属性
    old_props = old.get("properties") if isinstance(old.get("properties"), dict) else {}
    new_props = new.get("properties") if isinstance(new.get("properties"), dict) else {}
    old_req = set(old.get("required") or [])
    new_req = set(new.get("required") or [])
    if old_props or new_props:
        for name in sorted(set(old_props) | set(new_props)):
            ploc = "%s.properties.%s" % (loc, name)
            if name in old_props and name not in new_props:
                if direction == "response":
                    emit(changes, "breaking", "response_field_removed", method, path, ploc,
                         "响应字段被删除：%s" % name,
                         before="%s: %s" % (name, type_desc(old_props[name])), after="(已删除)")
                else:
                    emit(changes, "warning", "request_field_removed", method, path, ploc,
                         "请求字段被移除：%s" % name,
                         before="%s: %s" % (name, type_desc(old_props[name])), after="(已删除)")
            elif name not in old_props and name in new_props:
                if direction == "request" and name in new_req:
                    emit(changes, "breaking", "request_field_added_required", method, path, ploc,
                         "请求体新增必填字段：%s" % name,
                         before="(不存在)", after="%s: %s（必填）" % (name, type_desc(new_props[name])))
                elif direction == "request":
                    emit(changes, "nonbreaking", "field_added", method, path, ploc,
                         "请求体新增可选字段：%s" % name,
                         before="(不存在)", after="%s: %s" % (name, type_desc(new_props[name])))
                else:
                    emit(changes, "nonbreaking", "response_field_added", method, path, ploc,
                         "响应新增字段：%s" % name,
                         before="(不存在)", after="%s: %s" % (name, type_desc(new_props[name])))
            else:
                was_req = name in old_req
                is_req = name in new_req
                if was_req != is_req:
                    if direction == "request":
                        if not was_req and is_req:
                            emit(changes, "breaking", "field_became_required", method, path, ploc,
                                 "请求字段由可选变为必填：%s" % name,
                                 before="可选", after="必填")
                        else:
                            emit(changes, "nonbreaking", "field_became_optional", method, path, ploc,
                                 "请求字段由必填变为可选：%s" % name,
                                 before="必填", after="可选")
                    else:
                        if was_req and not is_req:
                            emit(changes, "breaking", "field_became_optional_response", method, path, ploc,
                                 "响应字段由必填变为可选：%s" % name,
                                 before="必填", after="可选")
                        else:
                            emit(changes, "nonbreaking", "field_became_required_response", method, path, ploc,
                                 "响应字段由可选变为必填：%s" % name,
                                 before="可选", after="必填")
                diff_schema(old_props[name], new_props[name], direction, scope, method, path, ploc, changes, depth + 1, visited)

    # 没有在 properties 中声明的 required 集合变化（例如只有 required 的对象）
    handled_req = set(old_props) | set(new_props)
    for name in sorted((old_req ^ new_req) - handled_req):
        rloc_name = "%s.required.%s" % (loc, name)
        if direction == "request":
            if name in new_req:
                emit(changes, "breaking", "field_became_required", method, path, rloc_name,
                     "请求字段由可选变为必填：%s" % name, before="可选", after="必填")
            else:
                emit(changes, "nonbreaking", "field_became_optional", method, path, rloc_name,
                     "请求字段由必填变为可选：%s" % name, before="必填", after="可选")
        else:
            if name in old_req:
                emit(changes, "breaking", "field_became_optional_response", method, path, rloc_name,
                     "响应字段由必填变为可选：%s" % name, before="必填", after="可选")
            else:
                emit(changes, "nonbreaking", "field_became_required_response", method, path, rloc_name,
                     "响应字段由可选变为必填：%s" % name, before="可选", after="必填")

    # 数组 items
    if isinstance(old.get("items"), dict) and isinstance(new.get("items"), dict):
        diff_schema(old["items"], new["items"], direction, scope, method, path, loc + ".items", changes, depth + 1, visited)

    # additionalProperties
    oap = old.get("additionalProperties")
    nap = new.get("additionalProperties")
    if oap is not False and nap is False:
        emit(changes, "warning", "additional_properties_restricted", method, path, loc + ".additionalProperties",
             "对象新增限制 additionalProperties: false", before=type_desc({"type": "object"}) if oap is None else "允许额外字段",
             after="禁止额外字段")
    elif oap is False and nap is not False:
        emit(changes, "nonbreaking", "additional_properties_relaxed", method, path, loc + ".additionalProperties",
             "对象放宽 additionalProperties 限制", before="禁止额外字段", after="允许额外字段")
    elif isinstance(oap, dict) and isinstance(nap, dict):
        diff_schema(oap, nap, direction, scope, method, path, loc + ".additionalProperties", changes, depth + 1, visited)

    # oneOf / anyOf
    for comb in ("oneOf", "anyOf"):
        oc = old.get(comb)
        nc = new.get(comb)
        if oc is None and nc is None:
            continue
        if canonical(oc) != canonical(nc):
            emit(changes, "warning", "composition_changed", method, path, loc + "." + comb,
                 "%s 组合 schema 发生变化，需人工确认兼容性" % comb,
                 before=clip(oc) if oc is not None else "(无)", after=clip(nc) if nc is not None else "(无)")


def compare_specs(old_spec, new_spec):
    old_ops = extract_operations(old_spec)
    new_ops = extract_operations(new_spec)
    changes = []
    if old_spec.budget_hit or new_spec.budget_hit:
        emit(changes, "warning", "schema_expansion_limit", "ALL", "*", "document",
             "schema 展开节点数超过上限，部分深层结构未参与对比，建议拆分文档或人工复核",
             before="正常", after="已截断")

    old_keys = set(old_ops)
    new_keys = set(new_ops)

    for key in sorted(old_keys - new_keys):
        op = old_ops[key]
        emit(changes, "breaking", "endpoint_removed", op["method"], op["path"],
             "%s %s" % (op["method"], op["path"]),
             "接口被删除：%s %s" % (op["method"], op["path"]),
             before="存在", after="(已删除)")
    for key in sorted(new_keys - old_keys):
        op = new_ops[key]
        emit(changes, "nonbreaking", "endpoint_added", op["method"], op["path"],
             "%s %s" % (op["method"], op["path"]),
             "新增接口：%s %s" % (op["method"], op["path"]),
             before="(不存在)", after="存在")

    for key in sorted(old_keys & new_keys):
        method, path = key
        old_op = old_ops[key]
        new_op = new_ops[key]
        base = "%s %s" % (method, path)

        if not old_op["deprecated"] and new_op["deprecated"]:
            emit(changes, "nonbreaking", "endpoint_deprecated", method, path, base,
                 "接口被标记为 deprecated", before="正常", after="deprecated")

        # ---- 参数 ----
        old_params = old_op["params"]
        new_params = new_op["params"]
        for pk in sorted(old_params, key=lambda x: (x[0], x[1])):
            pin, pname = pk
            loc = "params.%s.%s" % (pin, pname)
            if pk not in new_params:
                if pin == "path":
                    continue
                emit(changes, "warning", "param_removed", method, path, loc,
                     "参数被移除：%s(%s)" % (pname, pin),
                     before=type_desc(old_params[pk]["schema"]), after="(已删除)")
                continue
            op_ = old_params[pk]
            np_ = new_params[pk]
            if not op_["required"] and np_["required"]:
                emit(changes, "breaking", "param_required_changed", method, path, loc,
                     "参数由可选变为必填：%s(%s)" % (pname, pin),
                     before="可选", after="必填")
            elif op_["required"] and not np_["required"]:
                emit(changes, "nonbreaking", "param_added_optional", method, path, loc,
                     "参数由必填变为可选：%s(%s)" % (pname, pin),
                     before="必填", after="可选")
            diff_schema(op_["schema"], np_["schema"], "request", "param", method, path, loc, changes)
        for pk in sorted(new_params, key=lambda x: (x[0], x[1])):
            if pk in old_params:
                continue
            pin, pname = pk
            loc = "params.%s.%s" % (pin, pname)
            np_ = new_params[pk]
            if np_["required"]:
                emit(changes, "breaking", "param_added_required", method, path, loc,
                     "新增必填参数：%s(%s)" % (pname, pin),
                     before="(不存在)", after="%s（必填，%s）" % (pname, type_desc(np_["schema"])))
            else:
                emit(changes, "nonbreaking", "param_added_optional", method, path, loc,
                     "新增可选参数：%s(%s)" % (pname, pin),
                     before="(不存在)", after=type_desc(np_["schema"]))

        # ---- 请求体 ----
        oreq = old_op["request"]
        nreq = new_op["request"]
        if oreq is None and nreq is not None:
            if nreq["required"]:
                emit(changes, "breaking", "request_body_required", method, path, "requestBody",
                     "新增必填请求体", before="(无)", after="必填（%s）" % (nreq.get("media_type") or "-"))
            else:
                emit(changes, "nonbreaking", "request_body_added", method, path, "requestBody",
                     "新增可选请求体", before="(无)", after="可选（%s）" % (nreq.get("media_type") or "-"))
        elif oreq is not None and nreq is None:
            emit(changes, "warning", "request_body_removed", method, path, "requestBody",
                 "请求体被移除", before="存在", after="(无)")
        elif oreq is not None and nreq is not None:
            ov = oreq.get("variants") or {}
            nv = nreq.get("variants") or {}
            if not ov and oreq.get("media_type") and oreq.get("schema") is not None:
                ov = {oreq["media_type"]: oreq["schema"]}
            if not nv and nreq.get("media_type") and nreq.get("schema") is not None:
                nv = {nreq["media_type"]: nreq["schema"]}
            removed_mt = sorted(set(ov) - set(nv))
            if removed_mt:
                emit(changes, "breaking", "request_media_type_changed", method, path, "requestBody",
                     "请求移除了内容类型：%s（旧 %s → 新 %s）" % (
                         "、".join(removed_mt), "、".join(sorted(ov)), "、".join(sorted(nv)) or "(无)"),
                     before="、".join(sorted(ov)), after="、".join(sorted(nv)) or "(无)")
            if not oreq["required"] and nreq["required"]:
                emit(changes, "breaking", "request_body_required_changed", method, path, "requestBody",
                     "请求体由可选变为必填", before="可选", after="必填")
            common_mt = sorted(set(ov) & set(nv))
            for mt in common_mt:
                os_, ns_ = ov.get(mt), nv.get(mt)
                if isinstance(os_, dict) and isinstance(ns_, dict):
                    diff_schema(os_, ns_, "request", "request", method, path,
                                "requestBody(%s).schema" % mt, changes)
                elif isinstance(os_, dict) and not isinstance(ns_, dict):
                    emit(changes, "breaking", "request_schema_removed", method, path,
                         "requestBody(%s)" % mt, "请求体 schema 被移除（%s）" % mt,
                         before=type_desc(os_), after="(已移除)")

        # ---- 响应 ----
        oresps = old_op["responses"]
        nresps = new_op["responses"]
        all_codes = sorted(set(oresps) | set(nresps), key=lambda c: (c == "default", c))
        for code in all_codes:
            rloc = "response[%s]" % code
            if code in oresps and code not in nresps:
                sev = "breaking" if code.startswith("2") else "warning"
                emit(changes, sev, "response_removed", method, path, rloc,
                     "响应状态码 %s 被移除" % code, before=type_desc(oresps[code].get("schema") or {}) if oresps[code].get("schema") else "存在", after="(已删除)")
                continue
            if code not in oresps and code in nresps:
                emit(changes, "nonbreaking", "response_added", method, path, rloc,
                     "新增响应状态码 %s" % code, before="(不存在)", after="存在")
                continue
            or_ = oresps[code]
            nr_ = nresps[code]
            ov = or_.get("variants") or {}
            nv = nr_.get("variants") or {}
            if not ov and or_.get("media_type") and or_.get("schema") is not None:
                ov = {or_["media_type"]: or_["schema"]}
            if not nv and nr_.get("media_type") and nr_.get("schema") is not None:
                nv = {nr_["media_type"]: nr_["schema"]}
            removed_mt = sorted(set(ov) - set(nv))
            if removed_mt and nv:
                emit(changes, "breaking", "response_media_type_changed", method, path, rloc,
                     "响应移除了内容类型：%s（旧 %s → 新 %s）" % (
                         "、".join(removed_mt), "、".join(sorted(ov)), "、".join(sorted(nv)) or "(无)"),
                     before="、".join(sorted(ov)), after="、".join(sorted(nv)) or "(无)")
            common_mt = sorted(set(ov) & set(nv))
            if ov and not nv:
                sev = "breaking" if code.startswith("2") else "warning"
                emit(changes, sev, "response_schema_removed", method, path, rloc,
                     "响应体内容被移除（状态码 %s 不再声明 response content）" % code,
                     before="、".join(sorted(ov)), after="(已移除)")
            elif nv and not ov:
                emit(changes, "nonbreaking", "response_schema_added", method, path, rloc,
                     "新增响应体内容（状态码 %s）" % code,
                     before="(无)", after="、".join(sorted(nv)))
            else:
                multi_mt = len(common_mt) > 1
                for mt in common_mt:
                    os_, ns_ = ov.get(mt), nv.get(mt)
                    mloc = ("%s.schema[%s]" % (rloc, mt)) if multi_mt else ("%s.schema" % rloc)
                    if isinstance(os_, dict) and isinstance(ns_, dict):
                        diff_schema(os_, ns_, "response", "response", method, path, mloc, changes)
                    elif isinstance(os_, dict) and not isinstance(ns_, dict):
                        sev = "breaking" if code.startswith("2") else "warning"
                        emit(changes, sev, "response_schema_removed", method, path, mloc,
                             "响应体 schema 被移除（状态码 %s，内容类型 %s）" % (code, mt),
                             before=type_desc(os_), after="(已移除)")

    sev_order = {"breaking": 0, "warning": 1, "nonbreaking": 2}
    changes.sort(key=lambda c: (sev_order.get(c["severity"], 9), c["method"], c["path"], c["location"], c["rule"]))
    return changes


# ---------------- 报告 ----------------

def _esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def summarize(changes):
    counts = {"breaking": 0, "warning": 0, "nonbreaking": 0}
    by_op = OrderedDict()
    for c in changes:
        counts[c["severity"]] = counts.get(c["severity"], 0) + 1
        key = "%s %s" % (c["method"], c["path"])
        d = by_op.setdefault(key, {"operation": key, "breaking": 0, "warning": 0, "nonbreaking": 0})
        d[c["severity"]] += 1
    by_op_list = sorted(by_op.values(), key=lambda d: (-d["breaking"], -d["warning"], d["operation"]))
    return counts, by_op_list


def render_report(old_spec, new_spec, old_path, new_path, changes):
    counts, by_op = summarize(changes)
    out = []
    out.append("# 接口契约变更分析报告")
    out.append("")
    old_ver = old_spec.info.get("version", "-")
    new_ver = new_spec.info.get("version", "-")
    out.append("- 旧版本：`%s`（%s / v%s）" % (old_path, old_spec.info.get("title", "-"), old_ver))
    out.append("- 新版本：`%s`（%s / v%s）" % (new_path, new_spec.info.get("title", "-"), new_ver))
    if counts["breaking"]:
        out.append("- 分析结果：❌ 发现 **%d 项破坏性变更**，%d 项警告，%d 项兼容变更" % (counts["breaking"], counts["warning"], counts["nonbreaking"]))
    else:
        out.append("- 分析结果：✅ 未发现破坏性变更（警告 %d 项，兼容变更 %d 项）" % (counts["warning"], counts["nonbreaking"]))
    out.append("")

    out.append("## 结论（先看这里）")
    out.append("")
    breaking = [c for c in changes if c["severity"] == "breaking"]
    if breaking:
        by_rule = OrderedDict()
        for c in breaking:
            by_rule.setdefault(c["rule"], []).append(c)
        for rule, items in by_rule.items():
            out.append("- **%s**：%d 处（%s）" % (rule, len(items), "、".join(sorted(set("%s %s" % (c["method"], c["path"]) for c in items))[:4])))
        out.append("")
        out.append("**建议**：破坏性变更需要同步发版或保留兼容期。先与后端确认是否可改为兼容设计；"
                   "必须升级时，按下方清单逐项更新客户端模型（Swift Codable 等）与接口版本。")
    else:
        out.append("- 新旧版本向后兼容，客户端可以按需跟进兼容变更。")
    out.append("")

    def section(title, severity, empty_text):
        items = [c for c in changes if c["severity"] == severity]
        out.append("## %s（%d）" % (title, len(items)))
        out.append("")
        if not items:
            out.append(empty_text)
            out.append("")
            return
        for idx, c in enumerate(items, 1):
            out.append("### %d. [%s] %s" % (idx, c["rule"], c["message"]))
            out.append("")
            op_str = "%s %s" % (c["method"], c["path"])
            if c["location"] == op_str:
                out.append("- 位置：`%s`" % op_str)
            else:
                out.append("- 位置：`%s → %s`" % (op_str, c["location"]))
            out.append("- 变更：`%s` → `%s`" % (c["before"], c["after"]))
            if c["suggestion"]:
                out.append("- 建议：%s" % c["suggestion"])
            out.append("")

    section("破坏性变更（必须处理）", "breaking", "无。")
    section("警告（需人工确认）", "warning", "无。")
    section("兼容变更（无需改造）", "nonbreaking", "无。")

    if by_op:
        out.append("## 按接口汇总")
        out.append("")
        out.append("| 接口 | 破坏性 | 警告 | 兼容 |")
        out.append("|------|--------|------|------|")
        for d in by_op:
            out.append("| `%s` | %d | %d | %d |" % (_esc(d["operation"]), d["breaking"], d["warning"], d["nonbreaking"]))
        out.append("")

    out.append("## 使用说明")
    out.append("")
    out.append("- 规则口径与判定依据见 `references/breaking-change-rules.md`")
    out.append("- CI 接入：加 `--fail-on-breaking`，发现破坏性变更时退出码为 2，可阻塞合并")
    out.append("- 本报告只基于 OpenAPI 结构对比，不包含示例值/描述文案变化；`structure only` 避免误报")
    out.append("")
    return "\n".join(out)


def write_text(path, content, force):
    if path == "-":
        sys.stdout.write(content)
        return
    if os.path.exists(path) and not force:
        sys.stderr.write("错误：输出文件已存在：%s（使用 --force 覆盖）\n" % path)
        sys.exit(1)
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def main(argv=None):
    parser = argparse.ArgumentParser(description="OpenAPI / Swagger 契约变更分析（破坏性变更检测，本地运行不联网）")
    parser.add_argument("--old", required=True, help="旧版本 OpenAPI / Swagger 文件（JSON 或 YAML）")
    parser.add_argument("--new", required=True, help="新版本 OpenAPI / Swagger 文件（JSON 或 YAML）")
    parser.add_argument("--out", default="-", help="Markdown 报告输出路径，默认 stdout")
    parser.add_argument("--json-out", default=None, help="可选：结构化 JSON 输出路径")
    parser.add_argument("--fail-on-breaking", action="store_true", help="发现破坏性变更时退出码为 2（用于 CI 卡口）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = parser.parse_args(argv)

    try:
        old_doc = load_spec_file(args.old)
        new_doc = load_spec_file(args.new)
        old_spec = Spec(old_doc, args.old)
        new_spec = Spec(new_doc, args.new)
    except SpecError as exc:
        sys.stderr.write("错误：%s\n" % exc)
        return 1

    changes = compare_specs(old_spec, new_spec)
    counts, by_op = summarize(changes)
    md = render_report(old_spec, new_spec, args.old, args.new, changes)
    write_text(args.out, md, args.force)
    if args.json_out:
        data = {
            "version": VERSION,
            "old": {"path": args.old, "title": old_spec.info.get("title"), "version": old_spec.info.get("version")},
            "new": {"path": args.new, "title": new_spec.info.get("title"), "version": new_spec.info.get("version")},
            "summary": counts,
            "by_operation": by_op,
            "changes": changes,
        }
        write_text(args.json_out, json.dumps(data, ensure_ascii=False, indent=2) + "\n", args.force)
    if args.fail_on_breaking and counts["breaking"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
