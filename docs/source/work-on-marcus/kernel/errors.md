# When something fails

This page says which error to raise, what the agent sees, and which of the retry and fallback helpers really run.

**Start with this.**
Most tools do not raise anything at an agent.
They return an ordinary reply with `"success": False` and a reason, and that is what you should do when an agent breaks a rule.
The error classes are for failures deeper in the code, where there is no reply to return.

## Refusing an agent

A refusal is a normal reply, as section 2 of [the kernel contract](../../build-with-marcus/kernel-contract.md) promises.
Say what was wrong and what to do next.

```python
return {
    "success": False,
    "status": "board_write_failed",
    "error": str(board_write_err),
    "message": "... Retry the same report.",
}
```

If a program must tell two refusals apart, add an `error_code` or a `status`, because the wording of `error` can change.
A new code is a change to the contract, so follow [Change Marcus safely](../change-safely.md).

## Which error to raise

The classes are in `src/core/error_framework.py`, and all of them extend `MarcusBaseError`.
Each carries a severity, a `retryable` flag, an `ErrorContext` (what was being done, by which agent, on which card) and a suggestion for fixing it.

These are the ones the code raises today.

| Raise | When | Example |
| --- | --- | --- |
| `InvalidConfigurationError` | A declaration or setting is malformed | `src/core/project_registry.py` |
| `ConfigurationError` | A required setting is missing | `src/integrations/kanban_client_with_create.py` |
| `StateConflictError` | An id or a board is already taken | `src/integrations/providers/sqlite_kanban.py` |
| `ValidationError` | One value breaks a rule | `src/integrations/providers/sqlite_kanban.py` |
| `KanbanIntegrationError` | The board could not be read or written | `src/marcus_mcp/tools/task.py` |
| `DatabaseError` | A read of the records failed | `src/core/project_history.py` |
| `AIProviderError`, `BusinessLogicError`, `ProjectRootNotFoundError` | Software building only | `src/ai/advanced/prd/advanced_parser.py`, `src/integrations/nlp_tools.py`, `src/ai/validation/work_analyzer.py` |

For a mistake in the code itself, such as a wrong argument, raise `ValueError` or `TypeError`.
Those are by far the most common in `src/`.

The file defines about two dozen more classes, including every security and network error, that nothing in `src/` raises.
You may use them, but no code treats them specially.

```python
raise KanbanIntegrationError(
    board_name="project_board",
    operation="reset_verifier",
    context=ErrorContext(
        operation="request_task_redo", agent_id=agent_id, task_id=task_id
    ),
) from last_error
```

Three things about the classes will surprise you.

- **Each class takes its own arguments.** `ConfigurationError` and `BusinessLogicError` take a message. The more specific ones build the message from named parts. An unknown name raises a `TypeError` in place of your error, so read the class first.
- **Creating an error logs it**, even if you never raise it. The log line says only `Medium severity Marcus error`, because the message goes in the record's extra fields. Log the message yourself if you want to see it.
- **Three names hide Python's own**: `PermissionError`, `SystemError` and `EnvironmentError`. Import the names you need, never `*`.

## Adding context with `error_context`

`error_context` in `src/core/error_framework.py` is a `with` block that fills in what an error is missing.

```python
with error_context("load_decisions", custom_context={"project_id": project_id}):
    ...
```

| What is raised inside | What comes out |
| --- | --- |
| A Marcus error | The same error, with an empty operation, agent, card or integration filled in. The block's `custom_context` is not added. |
| Any other exception | An `ExternalServiceError` marked as safe to retry, with the original as its cause |

The second row includes a plain `KeyError` from a bug in your own code.
Keep the block around calls to something outside, not around logic.
It is used in project history and in project creation.

## Turning an error into a reply

`handle_mcp_tool_error` in `src/core/error_responses.py` turns an exception into a structured reply.
Only three tools use it: `create_project`, `add_project` and `log_artifact`, and only on some of their failures.

- **Its `error` is an object, not a string.** It holds `code`, `message`, `type`, `severity`, `retryable`, `context` and sometimes `remediation`. A caller of those three tools must accept both shapes.
- **An ordinary exception is reported as retryable**, whatever it was.
- **It hides values by the name of their key.** Any key containing `key`, `token`, `auth`, `secret` or `password` is replaced by `[REDACTED]`, so `author` and `token_count` are hidden too.

The other formats in that file, such as `ResponseFormat.JSON_API`, and the batch formatter have no callers in `src/`.

If a tool lets an exception escape, what the agent gets depends on the connection.
Over stdio, `handle_tool_call` in `src/marcus_mcp/handlers.py` replies with `error` and `tool`, and no `success` key.
Over HTTP, the MCP library sends its own error result, which is not a Marcus reply at all.
Catch what you expect, so that neither happens.

## Retry, fallback and circuit breaker

These helpers are in `src/core/resilience.py`.

| Helper | Used in `src/`? | Where |
| --- | --- | --- |
| `with_fallback` | Yes, so that a failed write to the records does not stop the work | `src/core/events.py`, `src/core/context.py` |
| `with_retry` | Only around calls to an AI model | `src/integrations/nlp_tools.py`, `src/ai/validation/work_analyzer.py`, `src/intelligence/dependency_inferer_hybrid.py` |
| `with_circuit_breaker` | No | |
| `GracefulDegradation` | No | |
| `resilient_persistence`, `resilient_external_call`, `resilient_ai_call` | No | |

A **circuit breaker** stops calling a service that keeps failing.
The decorator exists, but no call to a board or a model goes through one.

If you use these helpers, know how they behave.

- **`with_retry` retries every exception.** It does not look at `retryable`, so a wrong API key is tried again just like a timeout. It then raises the last error unchanged.
- **`with_fallback` passes the original arguments to the fallback.** A fallback that takes none fails with a `TypeError` if the function took any.
- **An open circuit breaker raises a plain `Exception`**, not a Marcus error.

Board writes that must survive a brief failure have their own small loops, for example `_write_verifier_reset` in `src/marcus_mcp/tools/task.py`.
More often the tool refuses and tells the agent to send the same call again, which is simpler and leaves the decision to the agent.

## Error monitoring

`record_error_for_monitoring` in `src/core/error_monitoring.py` is called when a card cannot be created and when the decomposer's model call fails.
It counts the error in memory and sends the class name, never the message, to [telemetry](https://github.com/painted-porch/marcus/blob/develop/docs/telemetry.md) if that is on.

Nothing reads the counts.
The loop that would save them is never started, and `get_error_health_status` has no callers.
To find out what failed, read the server's log and [the records](records.md).
