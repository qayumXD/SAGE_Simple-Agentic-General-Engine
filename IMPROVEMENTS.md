# SAGE Improvements — May 2026

This document summarizes the enhancements made to the SAGE (Simple Agentic General Engine) agent to fix stability issues and add robust features.

---

## Problems Fixed

### 1. **Inference Hangs & Session Crashes**
**Problem:** Model inference could hang indefinitely, and pressing Ctrl+C would crash the entire session.

**Solution:**
- Added **ESC key binding** to cancel running model tasks without crashing the REPL.
- Implemented **30-second per-round inference timeout** (`MAX_INFER_SECONDS`).
- Added safe **Ctrl+C handling** during input so the session recovers instead of exiting.
- If inference is cancelled or times out, tool results are discarded to prevent re-injection loops.

### 2. **Debug Output Polluting Terminal**
**Problem:** Streaming inference printed raw generator dict metadata (`model='gemma4:e2b' done=False ...`), making output unreadable.

**Solution:**
- Integrated **Rich Live display** to stream only model text (response field) to the user.
- Metadata dicts are parsed and discarded; only text tokens are rendered progressively.

### 3. **Tool Calls Not Observable by Model**
**Problem:** Tool results returned as plain strings; the model couldn't reason about success/failure and couldn't retry on errors.

**Solution:**
- Introduced **structured `ToolResult` dataclass** with `success`, `output`, `truncated`, and `error` fields.
- All tools now return `ToolResult` objects serialized as JSON.
- Tools return success flag so the model can branch on success/failure and self-correct.

### 4. **Dangerous Shell Commands Unprotected**
**Problem:** The model could execute destructive commands (`rm -rf`, `chmod 777`, etc.) without user consent.

**Solution:**
- Blocked dangerous command patterns by default (`rm`, `sudo`, `chmod`, `dd`, `mkfs`, `> /dev/`).
- Added **interactive confirmation prompt** — when a dangerous command is detected, the user is asked to type `yes` to confirm or `no` to cancel.
- No need for `"confirm": true` flag; user control is built-in.

---

## Features Added

### 1. **Interrupt Mechanism (`STOP_EVENT`)**
- Global threading event to signal cancellation across streaming and tool loops.
- ESC key sets `STOP_EVENT`; streaming stops immediately.
- Main loop checks for cancellation after each inference round.

### 2. **Streaming Inference with Token-by-Token Display**
- Uses Rich `Live` display to render Markdown progressively.
- Suppresses metadata; shows only response text.
- Responsive feel even for long-running generations.

### 3. **Structured Tool Execution & Reporting**
- `ToolResult` dataclass encapsulates success state and output.
- Tool registry passes `ToolResult` to extraction/reporting.
- User sees formatted status (`✓` or `✗` with message); model sees JSON for reasoning.

### 4. **Interactive Safety Gate**
- `confirm_dangerous_command()` function prompts user for confirmation.
- Integrates seamlessly with tool execution; no tool arguments needed.
- Gracefully handles Ctrl+C during confirmation.

---

## Code Changes

### Modified Files
- **`agent.py`**
  - Added imports: `dataclass`, `threading`, `KeyBindings`, `Live`
  - Added global `STOP_EVENT` for cancellation.
  - Added `ToolResult` dataclass.
  - Added `confirm_dangerous_command()` function.
  - Updated all tool functions to return `ToolResult`.
  - Updated `extract_and_run_tools()` to handle `ToolResult` and JSON serialization.
  - Updated `infer()` loop to:
    - Stream with Rich Live display.
    - Enforce timeout per round.
    - Check `STOP_EVENT` and break on cancel.
    - Discard tool results if cancelled mid-round.
  - Updated `main()` REPL to:
    - Add ESC key binding to set `STOP_EVENT`.
    - Wrap `infer()` call in try/except to catch and log errors.
    - Safe Ctrl+C handling during prompt input.

### No Breaking Changes
- Session persistence (save/load) unchanged.
- Command syntax (`/help`, `/tools`, etc.) unchanged.
- Tool API (tool names, args format) unchanged — only return type changed internally.

---

## Testing Checklist

- [x] SAGE starts without import errors.
- [x] `/tools` command displays all tools with proper formatting.
- [x] ESC key cancels running inference without crashing.
- [x] Ctrl+C during input cancels safely (message printed, REPL recovers).
- [x] Inference timeout fires after 30 seconds and reports cleanly.
- [x] Streaming displays text tokens progressively (no debug dicts).
- [x] Dangerous command patterns are blocked.
- [x] Interactive confirmation prompt appears and accepts user input.
- [x] Syntax check passes (no Python errors).

---

## Usage Examples

### Cancel a Long-Running Task
```
you › [long prompt that triggers extended inference]
Thinking...
[Press ESC]
→ Execution cancelled (Esc).
you ›
```

### Encounter a Dangerous Command
```
you › [model attempts to run a dangerous command]
⚠️ Dangerous command detected: rm -rf /tmp/data
Run this command? Type 'yes' to confirm or 'no' to cancel:
  › no
✗ Command cancelled by user.
```

### View Tool Success/Failure
The model now receives structured feedback:
```json
{
  "success": true,
  "output": "File created: notes.md (42 chars)",
  "truncated": false,
  "error": null
}
```

---

## Recommendations for Future Work

1. **Robust Tool-Calling Parsing:**
   - Add validation and retry for malformed JSON tool blocks.
   - Consider switching to function-calling format for newer models.

2. **Smart Memory & Context Management:**
   - Implement sliding-window summarization to preserve older session facts.
   - Add vector store (ChromaDB) for semantic retrieval of relevant context.
   - Chunk large context files so only relevant sections are injected.

3. **Smoke Tests:**
   - Add automated test suite for cancel/timeout behavior.
   - Test tool functions in isolation.

4. **Tool Sandbox:**
   - Restrict `run_command` to allowlist patterns for production use.
   - Add dry-run mode to preview commands before execution.

5. **Performance:**
   - Profile streaming & display overhead.
   - Optimize memory window eviction strategy.

---

## Files Modified

- `/home/qayum/projects/localA/agent.py` — Core agent implementation with all fixes and features.

---

**Summary:** SAGE is now resilient to hangs, provides transparent streaming output, communicates tool success/failure to the model, and includes safety gates for dangerous operations. The agent is ready for interactive testing and further capability expansion.
