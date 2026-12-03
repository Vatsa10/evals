"""Convert exported trace files (OpenTelemetry, Langfuse, LangSmith) into evals traces, offline."""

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
