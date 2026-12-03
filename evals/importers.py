"""Convert exported trace files (OpenTelemetry, Langfuse, LangSmith) into evals traces, offline."""

import json
from pathlib import Path

from evals.adapters import reject_constant
from evals.monitoring import record_trace, validate_trace
from evals.storage import Store

# OpenTelemetry GenAI attribute names are unstable (renamed 2026-06-12): every alias lives here, newest first.
OTEL_ALIASES = {
    "input": ("gen_ai.input.messages", "gen_ai.prompt"),
    "output": ("gen_ai.output.messages", "gen_ai.completion"),
    "operation": ("gen_ai.operation.name",),
    "tool_name": ("gen_ai.tool.name",),
    "tool_arguments": ("gen_ai.tool.call.arguments", "gen_ai.tool.arguments"),
    "conversation": ("gen_ai.conversation.id", "gen_ai.session.id", "session.id"),
}


def otel_attribute(attributes, field):
    """Read one GenAI field from flat span attributes under any of its known names."""
    for key in OTEL_ALIASES[field]:
        if key in attributes:
            return attributes[key]
        # Older instrumentations flatten messages: gen_ai.prompt.0.role, gen_ai.prompt.0.content.
        flat = {}
        for name, value in attributes.items():
            index, _, part = name[len(key) + 1:].partition(".")
            if name.startswith(key + ".") and index.isdigit() and part:
                flat.setdefault(int(index), {})[part] = value
        if flat:
            return [flat[index] for index in sorted(flat)]
    return None


def _documents(path):
    """One JSON document, or one per line (JSONL, as collectors and exporters write)."""
    text = Path(path).read_text(encoding="utf-8-sig")
    try:
        return [json.loads(text, parse_constant=reject_constant)]
    except json.JSONDecodeError:
        return [json.loads(line, parse_constant=reject_constant) for line in text.splitlines() if line.strip()]


def _json(value):
    """Exporters often store structured values as JSON strings; decode those, keep plain text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("[", "{"):
        try:
            return json.loads(value, parse_constant=reject_constant)
        except json.JSONDecodeError:
            pass
    return value


def _flat(items):
    return [item for group in items for item in (group if isinstance(group, list) else [group])]


def _raw_messages(value):
    """Message dicts from a messages list, {messages}, LangChain {generations} or OpenAI {choices}."""
    value = _json(value)
    if isinstance(value, dict):
        if "messages" in value:
            value = value["messages"]
        elif "generations" in value:
            value = [g.get("message") or {"role": "assistant", "content": g.get("text")}
                     for g in _flat(value["generations"]) if isinstance(g, dict)]
        elif "choices" in value:
            value = [c.get("message") for c in value["choices"] if isinstance(c, dict)]
        else:
            value = [value]
    return [m for m in _flat(value) if isinstance(m, dict)] if isinstance(value, list) else []


def _text(value):
    """Plain text of a reply: a string, message content, text parts, or LangChain generations."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("content", "text", "parts", "output", "generations", "message", "choices"):
            if key in value:
                return _text(value[key])
        return None
    if isinstance(value, list):
        parts = [text for text in map(_text, value) if text]
        return "\n".join(parts) if parts else None
    return None


ROLES = {"human": "user", "ai": "assistant", "model": "assistant"}


def _messages(value):
    messages = []
    for message in _raw_messages(value):
        if isinstance(message.get("kwargs"), dict):  # LangChain serialized: {"id": [..., "HumanMessage"], "kwargs": {...}}
            role, message = str((message.get("id") or ["?"])[-1]).removesuffix("Message"), message["kwargs"]
        else:
            role = message.get("role") or message.get("type")
        if not isinstance(role, str):
            continue
        content = message.get("content", message.get("parts"))
        text = _text(content)
        messages.append({"role": ROLES.get(role.lower(), role.lower()),
                         "content": text if text is not None else ("" if content is None else json.dumps(content))})
    return messages


def _request(value):
    """The replayable input: the last user message of a conversation, else the input as exported."""
    users = [m["content"] for m in _messages(value) if m["role"] == "user"]
    if users:
        return users[-1]
    return None if value in ("", [], {}) else value


def _requested(value):
    """Tool calls a model asked for in its output (OpenAI tool_calls, LangChain args, GenAI tool_call parts)."""
    calls = []
    for message in _raw_messages(value):
        message = message["kwargs"] if isinstance(message.get("kwargs"), dict) else message
        parts = [p for p in message.get("parts") or [] if isinstance(p, dict) and p.get("type") == "tool_call"]
        for call in (message.get("tool_calls") or []) + parts:
            function = call.get("function") or call
            if isinstance(function.get("name"), str):
                calls.append({"name": function["name"],
                              "arguments": _json(function.get("arguments", function.get("args", {})))})
    return calls


def _trace(name, source, request, reply, history=(), thread_id=None, tools=(), requested=(), error=None):
    observation = {}
    messages = _messages(list(history))
    if messages:
        observation["messages"] = messages
    # Executed tool spans win; tool calls the model only asked for stand in when no tool span was captured.
    tools = list(tools) or list(requested)
    if tools:
        observation["tools"] = tools
    output = _text(_json(reply))
    if output:
        observation["output"] = output
    trace = {"name": name or "imported-trace", "source": source, "input": _request(_json(request)),
             "observation": observation}
    if thread_id:
        trace["thread_id"] = str(thread_id)
    if error:
        trace.update(status="error", error=str(error))
    return trace


def _records(path):
    """Records from a JSON list, an API page {"data": [...]}, or JSONL."""
    records = []
    for document in _documents(path):
        document = document.get("data", document) if isinstance(document, dict) else document
        records.extend(document if isinstance(document, list) else [document])
    if not all(isinstance(record, dict) for record in records):
        raise ValueError("Each exported record must be a JSON object")
    return records


def from_langfuse(path):
    """Langfuse trace export: traces with nested observations (GENERATION, SPAN, TOOL)."""
    traces = []
    for item in _records(path):
        if not item.get("id") or "observations" not in item:
            raise ValueError("Not a Langfuse trace export: a trace has no id or observations")
        steps = sorted(item.get("observations") or [], key=lambda step: str(step.get("startTime") or ""))
        generations = [step for step in steps if step.get("type") == "GENERATION"]
        first, last = (generations[0], generations[-1]) if generations else ({}, {})
        request = item.get("input") if item.get("input") is not None else first.get("input")
        reply = item.get("output") if item.get("output") is not None else last.get("output")
        requested = [call for step in generations for call in _requested(step.get("output"))]
        # TOOL observations are tool runs; a SPAN counts as one when it carries the name of a tool the model called.
        names = {call["name"] for call in requested}
        tools = [{"name": step.get("name") or "tool", "arguments": _json(step.get("input")) or {}} for step in steps
                 if step.get("type") == "TOOL" or (step.get("type") == "SPAN" and step.get("name") in names)]
        failed = [step for step in steps if step.get("level") == "ERROR"]
        error = failed and (failed[0].get("statusMessage") or f"{failed[0].get('name', 'observation')} failed")
        traces.append(_trace(item.get("name"), {"format": "langfuse", "trace_id": item.get("id")}, request, reply,
                             _raw_messages(last.get("input")) + _raw_messages(last.get("output")), item.get("sessionId"),
                             tools, requested, error))
    return traces


def from_langsmith(path):
    """LangSmith runs export (JSONL): chain, llm and tool runs grouped into one trace per trace_id."""
    groups = {}
    for run in _records(path):
        if "run_type" not in run:
            raise ValueError("Not a LangSmith run export: a run has no run_type")
        # shortcut: a run without trace_id becomes its own trace; walk parent_run_id if old exports need it.
        groups.setdefault(run.get("trace_id") or run.get("id"), []).append(run)
    traces = []
    for trace_id, runs in groups.items():
        runs.sort(key=lambda run: str(run.get("start_time") or ""))
        ids = {run.get("id") for run in runs}
        root = next((run for run in runs if run.get("parent_run_id") not in ids), runs[0])
        llms = [run for run in runs if run.get("run_type") == "llm"]
        last = llms[-1] if llms else {}
        metadata = (root.get("extra") or {}).get("metadata") or {}
        thread = next((metadata[key] for key in ("thread_id", "session_id", "conversation_id") if metadata.get(key)), None)
        reply = _text(root.get("outputs")) or _text(last.get("outputs"))
        tools = [{"name": run.get("name") or "tool", "arguments": run.get("inputs") or {}}
                 for run in runs if run.get("run_type") == "tool"]
        requested = [call for run in llms for call in _requested(run.get("outputs"))]
        error = root.get("error") or next((run["error"] for run in runs if run.get("error")), None)
        traces.append(_trace(root.get("name"), {"format": "langsmith", "trace_id": trace_id}, root.get("inputs"), reply,
                             _raw_messages(last.get("inputs")) + _raw_messages(last.get("outputs")), thread,
                             tools, requested, error))
    return traces


def import_traces(path, fmt, store=None, policy=None, root=None):
    """Record every trace of an export; online policies and capture alerts apply as for `evals ingest`."""
    parsers = {"otel": from_otel, "langfuse": from_langfuse, "langsmith": from_langsmith}
    if fmt not in parsers:
        raise ValueError(f"Unknown trace format: {fmt}")
    try:
        traces = parsers[fmt](path)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError(f"Not a {fmt} export: {exc!r}") from exc
    if not traces:
        raise ValueError("Export contains no traces")
    for trace in traces:  # validate all first so a bad record never leaves a half-imported file
        validate_trace(trace)
    store = store or Store()
    summary = {"traces": [], "failed": [], "errored": [], "incomplete": []}
    for trace in traces:
        receipt = record_trace(trace, store, policy, root)
        summary["traces"].append(receipt["trace_id"])
        if trace.get("status") == "error":
            summary["errored"].append(receipt["trace_id"])
        elif trace["input"] in (None, "", [], {}) or not trace["observation"].get("output"):
            summary["incomplete"].append(receipt["trace_id"])
        run = store.get("runs", receipt["run_id"]) if receipt["run_id"] else None
        if run and (run["summary"]["failed"] or run["summary"]["error"]):
            summary["failed"].append(receipt["trace_id"])
    return summary


def _any_value(value):
    if "arrayValue" in value:
        return [_any_value(item) for item in value["arrayValue"].get("values", [])]
    if "kvlistValue" in value:
        return {item["key"]: _any_value(item.get("value") or {}) for item in value["kvlistValue"].get("values", [])}
    if "intValue" in value:
        return int(value["intValue"])
    for key in ("stringValue", "boolValue", "doubleValue", "bytesValue"):
        if key in value:
            return value[key]
    return None


def _attributes(items):
    return {item["key"]: _any_value(item.get("value") or {}) for item in items or []}


def from_otel(path):
    """OTLP JSON export (resourceSpans/scopeSpans/spans): one trace per trace id."""
    groups = {}
    for document in _documents(path):
        if not isinstance(document, dict) or "resourceSpans" not in document:
            raise ValueError("Not an OTLP JSON export: expected resourceSpans")
        for resource in document["resourceSpans"]:
            for scope in resource.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    if not span.get("traceId"):
                        raise ValueError("OTLP span requires traceId")
                    attributes = _attributes(span.get("attributes"))
                    for event in span.get("events", []):  # older conventions put content in span events
                        for key, value in _attributes(event.get("attributes")).items():
                            attributes.setdefault(key, value)
                    groups.setdefault(span["traceId"], []).append(dict(span, attributes=attributes))
    return [_otel_trace(trace_id, spans) for trace_id, spans in groups.items()]


def _otel_trace(trace_id, spans):
    spans.sort(key=lambda span: int(span.get("startTimeUnixNano") or 0))
    ids = {span.get("spanId") for span in spans}
    root = next((span for span in spans if span.get("parentSpanId") not in ids), spans[0])
    field = lambda span, name: _json(otel_attribute(span["attributes"], name))
    is_tool = lambda span: field(span, "operation") == "execute_tool" or field(span, "tool_name") is not None
    tools = [{"name": field(span, "tool_name") or span.get("name") or "tool", "arguments": field(span, "tool_arguments") or {}}
             for span in spans if is_tool(span)]
    talk = [span for span in spans if not is_tool(span)
            and (field(span, "input") is not None or field(span, "output") is not None)]
    requested = [call for span in talk for call in _requested(field(span, "output"))]
    # The span that starts first asked the question; the one that ends last answered (the root, if it records both).
    first = talk[0] if talk else {"attributes": {}}
    last = max(talk, key=lambda span: int(span.get("endTimeUnixNano") or 0)) if talk else {"attributes": {}}
    thread = next((field(span, "conversation") for span in spans if field(span, "conversation")), None)
    history = _raw_messages(field(last, "input")) + _raw_messages(field(last, "output"))
    failed = [span for span in spans if (span.get("status") or {}).get("code") in (2, "STATUS_CODE_ERROR")]
    error = failed and ((failed[0].get("status") or {}).get("message") or failed[0]["attributes"].get("exception.message")
                        or f"{failed[0].get('name', 'span')} failed")
    return _trace(root.get("name"), {"format": "otel", "trace_id": trace_id}, field(first, "input"),
                  field(last, "output"), history, thread, tools, requested, error)
