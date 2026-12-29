"""Fallback tool-calling protocol for models/endpoints without native function calling,
plus robust parsing of tool-call JSON produced by imperfect models."""
from __future__ import annotations

import ast
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .llm import new_call_id

TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.S)
FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S)


def parse_json_args(raw: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Parse tool arguments, repairing common model mistakes. Returns (args, error)."""
    if isinstance(raw, dict):
        return raw, None
    if raw is None:
        return {}, None
    s = str(raw).strip()
    if not s:
        return {}, None
    s = FENCE_RE.sub("", s).strip()
    attempts = [s]
    # trailing commas
    attempts.append(re.sub(r",\s*([}\]])", r"\1", s))
    # truncated object: try closing braces
    if s.count("{") > s.count("}"):
        attempts.append(s + "}" * (s.count("{") - s.count("}")))
    for a in attempts:
        try:
            v = json.loads(a, strict=False)
            if isinstance(v, str):  # double-encoded
                try:
                    v = json.loads(v, strict=False)
                except ValueError:
                    pass
            if isinstance(v, dict):
                return v, None
        except ValueError:
            continue
    try:
        v = ast.literal_eval(s)
        if isinstance(v, dict):
            return v, None
    except Exception:
        pass
    return None, f"Could not parse tool arguments as JSON: {s[:300]}"


def _normalize_call(obj: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(obj, dict):
        return None
    if "function" in obj and isinstance(obj["function"], dict):
        obj = obj["function"]
    name = obj.get("name") or obj.get("tool") or obj.get("tool_name")
    if not name:
        return None
    args = obj.get("arguments", obj.get("parameters", obj.get("args", obj.get("input", {}))))
    if isinstance(args, str):
        parsed, _ = parse_json_args(args)
        args = parsed if parsed is not None else {"_raw": args}
    return _call(str(name), args if isinstance(args, dict) else {})


def _call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": new_call_id(), "type": "function",
            "function": {"name": name, "arguments": json.dumps(args or {}, ensure_ascii=False)}}


def _clean_name(name: str) -> str:
    n = name.strip().strip('"').strip("'").strip()
    for prefix in ("functions.", "function.", "tools.", "default_api.", "tool."):
        if n.startswith(prefix):
            n = n[len(prefix):]
    return n.split(":")[0].strip()


_JSONISH = re.compile(r"^(\[.*\]|\{.*\}|-?\d+(\.\d+)?|true|false|null)$", re.S)


def _xml_value(v: str) -> Any:
    if v.startswith("\n"):
        v = v[1:]
    if v.endswith("\n"):
        v = v[:-1]
    t = v.strip()
    if _JSONISH.match(t):
        try:
            return json.loads(t)
        except ValueError:
            pass
    return v


def _parse_body(body: str) -> List[Dict[str, Any]]:
    """Parse the inside of a <tool_call> block in any of the common formats."""
    body = body.strip()
    if not body:
        return []
    # JSON (Hermes / Qwen2.5 style), possibly a list
    if body[:1] in "{[`":
        cleaned = FENCE_RE.sub("", body).strip()
        try:
            obj = json.loads(cleaned, strict=False)
        except ValueError:
            obj, _ = parse_json_args(cleaned)
        if isinstance(obj, list):
            return [c for c in (_normalize_call(o) for o in obj) if c]
        c = _normalize_call(obj) if obj is not None else None
        return [c] if c else []
    # Qwen3-Coder XML: <function=name><parameter=key>value</parameter></function>
    m = re.search(r"<function=([^>\s]+)>(.*?)(?:</function>|$)", body, re.S)
    if m:
        params = {k: _xml_value(v) for k, v in re.findall(r"<parameter=([^>\s]+)>(.*?)</parameter>", m.group(2), re.S)}
        return [_call(_clean_name(m.group(1)), params)]
    # GLM style: name\n<arg_key>k</arg_key><arg_value>v</arg_value>
    if "<arg_key>" in body:
        name = body.split("<arg_key>", 1)[0].strip()
        pairs = re.findall(r"<arg_key>(.*?)</arg_key>\s*<arg_value>(.*?)</arg_value>", body, re.S)
        return [_call(_clean_name(name), {k.strip(): _xml_value(v) for k, v in pairs})]
    # name{json} or name\n{json}
    m = re.match(r"^([\w.\-:]+)\s*(\{.*\})\s*$", body, re.S)
    if m:
        args, _ = parse_json_args(m.group(2))
        return [_call(_clean_name(m.group(1)), args or {})]
    return []


TOOL_MARKERS = ("<tool_call>", "<function=", "<|tool_call", "<｜tool▁call", "[TOOL_CALLS]", "to=functions.",
                "<|tool_calls_section_begin|>")


def has_tool_markup(text: str) -> bool:
    return any(mk in text for mk in TOOL_MARKERS)


def extract_text_tool_calls(text: str, known_tools: List[str]) -> Tuple[str, List[Dict[str, Any]]]:
    """Find tool calls written as text (many model-specific formats). Returns (text_without_calls, calls)."""
    calls: List[Dict[str, Any]] = []
    if not text or not has_tool_markup(text):
        return text, calls
    spans: List[Tuple[int, int]] = []

    def add(found: List[Dict[str, Any]], span: Tuple[int, int]) -> None:
        good = [c for c in found if c["function"]["name"] in known_tools or not known_tools]
        if good:
            calls.extend(good)
            spans.append(span)

    for m in TOOL_CALL_RE.finditer(text):
        add(_parse_body(m.group(1)), m.span())
    if not calls:  # bare Qwen3 XML without <tool_call> wrapper
        for m in re.finditer(r"<function=([^>\s]+)>(.*?)</function>", text, re.S):
            add(_parse_body(m.group(0)), m.span())
    # Kimi K2: <|tool_call_begin|>functions.name:0<|tool_call_argument_begin|>{...}<|tool_call_end|>
    for m in re.finditer(r"<\|tool_call_begin\|>\s*([^<]+?)\s*<\|tool_call_argument_begin\|>\s*(.*?)\s*"
                         r"(?:<\|tool_call_end\|>|$)", text, re.S):
        args, _ = parse_json_args(m.group(2))
        add([_call(_clean_name(m.group(1)), args or {})], m.span())
    # DeepSeek: <｜tool▁call▁begin｜>[function<｜tool▁sep｜>]name(<｜tool▁sep｜>|\n)```json {...} ```<｜tool▁call▁end｜>
    for m in re.finditer(r"<｜tool▁call▁begin｜>(.*?)(?:<｜tool▁call▁end｜>|$)", text, re.S):
        parts = [p for p in m.group(1).split("<｜tool▁sep｜>")]
        if parts and parts[0].strip() == "function":
            parts = parts[1:]
        if not parts:
            continue
        if len(parts) >= 2:
            name, raw = parts[0], "<｜tool▁sep｜>".join(parts[1:])
        else:
            name, _, raw = parts[0].partition("\n")
        name_lines = name.strip().split("\n")
        if len(name_lines) > 1:
            name, raw = name_lines[0], "\n".join(name_lines[1:]) + raw
        args, _ = parse_json_args(raw)
        add([_call(_clean_name(name), args or {})], m.span())
    # Mistral: [TOOL_CALLS][{...}]  or  [TOOL_CALLS]name[ARGS]{...}
    for m in re.finditer(r"\[TOOL_CALLS\]\s*(\[.*\]|[\w.\-]+\s*\[ARGS\]\s*\{.*?\}(?=\s*\[TOOL_CALLS\]|\s*$))",
                         text, re.S):
        body = m.group(1)
        if body.startswith("["):
            add(_parse_body(body), m.span())
        else:
            name, _, raw = body.partition("[ARGS]")
            args, _ = parse_json_args(raw)
            add([_call(_clean_name(name), args or {})], m.span())
    # gpt-oss harmony leak: to=functions.name ... <|message|>{...}<|call|>
    for m in re.finditer(r"to=functions\.([\w\-]+)[^{]*?(?:<\|message\|>)?\s*(\{.*?\})\s*(?:<\|call\|>|$)", text, re.S):
        args, _ = parse_json_args(m.group(2))
        add([_call(m.group(1), args or {})], m.span())

    if not calls:
        return text, calls
    out = []
    last = 0
    for a, b in sorted(spans):
        if a >= last:
            out.append(text[last:a])
            last = b
    out.append(text[last:])
    clean = "".join(out)
    clean = re.sub(r"<\|tool_calls_section_(begin|end)\|>|<｜tool▁calls▁(begin|end)｜>|<\|channel\|>\w*|"
                   r"<\|constrain\|>\w*|<\|start\|>assistant|<\|end\|>", "", clean)
    return clean.strip(), calls


def to_text_protocol(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert native tool-call history into plain user/assistant text messages."""
    out: List[Dict[str, Any]] = []

    def push(role: str, content: str) -> None:
        if out and out[-1]["role"] == role and role != "system":
            out[-1]["content"] = (out[-1]["content"] + "\n\n" + content).strip()
        else:
            out.append({"role": role, "content": content})

    for m in messages:
        role = m.get("role")
        if role == "system":
            out.append({"role": "system", "content": m.get("content") or ""})
        elif role == "assistant":
            content = m.get("content") or ""
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                args, _ = parse_json_args(fn.get("arguments"))
                block = json.dumps({"name": fn.get("name"), "arguments": args or {}}, ensure_ascii=False)
                content += f"\n<tool_call>\n{block}\n</tool_call>"
            push("assistant", content.strip() or "(no output)")
        elif role == "tool":
            name = m.get("name") or "tool"
            push("user", f"<tool_result name=\"{name}\">\n{m.get('content') or ''}\n</tool_result>")
        else:
            c = m.get("content")
            if isinstance(c, list):
                c = "\n".join(p.get("text", "") for p in c if isinstance(p, dict))
            push("user", c or "")
    return out


class TextToolDisplayFilter:
    """Hides tool-call markup (in any known format) from streamed text shown to the user."""

    TAGS = ("<tool_call>", "<function=", "<|tool_call", "<｜tool▁call", "[TOOL_CALLS]", "<|channel|>")

    def __init__(self) -> None:
        self.buf = ""
        self.hidden = False

    def feed(self, text: str) -> str:
        if self.hidden:
            return ""
        self.buf += text
        hits = [self.buf.find(t) for t in self.TAGS if t in self.buf]
        if hits:
            idx = min(hits)
            out = self.buf[:idx]
            self.buf = ""
            self.hidden = True
            return out
        # keep a possible partial tag at the end
        keep = 0
        for tag in self.TAGS:
            for k in range(len(tag) - 1, 0, -1):
                if self.buf.endswith(tag[:k]):
                    keep = max(keep, k)
                    break
        if keep:
            out, self.buf = self.buf[:-keep], self.buf[-keep:]
            return out
        out, self.buf = self.buf, ""
        return out

    def flush(self) -> str:
        if self.hidden:
            return ""
        out, self.buf = self.buf, ""
        return out
