# Claude Code and Codex plugin

Start with `/evals:start` in Claude Code or `$evals-start` in Codex. The agent
inspects your project, asks what you want to target and what success means,
saves the answers, then executes the mode you choose. It reuses known facts
instead of repeating a questionnaire. Complete requests can proceed directly.

| Workflow | Claude Code | Codex |
| --- | --- | --- |
| Guided start | `/evals:start` | `$evals-start` |
| Evaluate only | `/evals:run` | `$evals-run` |
| Fix and verify | `/evals:improve` | `$evals-improve` |
| Trace | `/evals:trace` | `$evals-trace` |
| Find and fix what breaks it | `/evals:harden` | `$evals-harden` |
| Review results | `/evals:report` | `$evals-report` |

See the [command and saved-brief guide](docs/commands.md). Existing
`/evals:evals` and `$evals` invocations remain supported. Codex also offers
`/skills` to select a skill; custom Claude slash commands use the plugin namespace.

Codex CLI:

```console
codex plugin marketplace add Vatsa10/evals
codex plugin add evals@evals
```

Start a new Codex session in your application, then ask:

```text
Use $evals to inspect and evaluate this application, improve its failures,
and verify the changes against the same acceptance criteria.
```

Claude Code:

```text
/plugin marketplace add Vatsa10/evals
/plugin install evals@evals
```

Start a new session and invoke `/evals:evals` with the same request.
The plugin runs its bundled engine without a package installation. SDK tracing
inside your application requires that application to be able to import Evals.

For local development, build a clean marketplace:

```console
python scripts/build_plugin.py dist/evals-marketplace
codex plugin marketplace add /absolute/path/to/evals/dist/evals-marketplace
codex plugin add evals@evals
```

The build excludes Git history, virtual environments, reports, tests, and the
reference clone. Use a fresh build directory when rebuilding. See official
[Codex plugin documentation](https://developers.openai.com/plugins/build/plugins)
and [Claude Code manifests](https://code.claude.com/docs/en/plugins-reference).
