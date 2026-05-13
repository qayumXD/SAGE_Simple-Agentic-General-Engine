# SAGE — Build Report

> *What was built, where it falls short, and where it can go next.*

## Update (May 2026)

Some items described as gaps later in this report have since been implemented in `agent.py` (notably: streaming output, structured `ToolResult` tool responses, basic session summarization/pruning, and an interactive safety confirmation gate for dangerous shell commands). For the most up-to-date “what changed” summary, see `IMPROVEMENTS.md`.

---

## 1. What Was Built

SAGE (Simple Agentic General Engine) is a local, offline-capable AI agent CLI written in Python. It wraps an Ollama-hosted model (Gemma 4) in an interactive terminal session with session memory, context file injection, a tool-calling loop, and session persistence.

### Architecture Overview

```
User Input (prompt_toolkit REPL)
        │
        ▼
Conversation History (sliding window, injected into prompt)
        │
        ▼
Ollama Inference (Gemma 4 via ollama Python library)
        │
        ▼
Response Parser (regex scans for ```tool JSON blocks)
        │
        ▼
Tool Executor (runs Python functions: pandoc, draw.io, shell, file I/O)
        │
        ▼
Result fed back into conversation → model continues
        │
        ▼
Rich Markdown output rendered in terminal
```

### Components Built

| Component | Implementation |
|---|---|
| **REPL** | `prompt_toolkit` with persistent arrow-key history, auto-suggest |
| **Session Memory** | Sliding window list of `{role, content}` dicts, injected as plain text into each prompt |
| **Context Injection** | `/context add <file>` reads file content into system prompt at session level |
| **Tool Calling** | Regex parser reads ` ```tool ` JSON blocks from model output, dispatches to Python functions |
| **Tool Loop** | Up to 6 sequential tool rounds per user message |
| **Tool Registry** | Decorator-based: `@tool(name, description, args_hint)` auto-registers and auto-documents |
| **Session Persistence** | Save/load as JSON to `~/.local/share/sage/sessions/` |
| **Registered Tools** | `create_file`, `read_file`, `list_directory`, `run_command`, `pandoc_convert`, `drawio_export`, `append_file` |
| **Slash Commands** | `/help`, `/clear`, `/save`, `/load`, `/sessions`, `/delete`, `/context`, `/tools`, `/model`, `/history`, `/exit` |

---

## 2. Where It Falls Short

These are honest, unambiguous gaps — not edge cases.

---

### 2.1 Tool Calling Is Fragile

**The core problem:** Gemma 4 (and most local models) were not trained to reliably emit structured tool calls. The agent depends entirely on the model consistently outputting a ` ```tool ` fenced JSON block in the exact expected format.

In practice this means:
- The model sometimes narrates what it *would* do instead of emitting the block
- It sometimes emits malformed JSON (trailing commas, unescaped characters)
- It sometimes wraps the JSON in extra text that breaks the regex
- Multi-tool sequences are inconsistent — the model may forget it can call more tools after receiving a result

**Impact:** The agent silently fails. It outputs a nice paragraph explaining it made a file. The file doesn't exist.

---

### 2.2 Memory Is Shallow and Dumb

The sliding window approach (last 20 messages injected as plain text) has three compounding problems:

**Context window overflow:** Gemma 4's default context is 2048–8192 tokens depending on the Ollama config. A long session with file reads, command outputs, and tool results fills the window fast. When the prompt overflows, Ollama silently truncates from the start — the model loses older context with no warning to the user.

**No summarization:** Old messages just drop off the sliding window. There is no mechanism to summarize or compress older conversation into durable facts. A session from yesterday is either fully loaded (verbatim) or lost entirely.

**No semantic memory:** There is no vector store, embedding, or retrieval. The agent cannot say "you mentioned a quadratic guide earlier in this project." It only knows what's in the last 20 messages of the current session.

---

### 2.3 Context Files Are Naive

`/context add myfile.py` reads the entire file and dumps it raw into the system prompt at the top of every single request. This means:

- A 500-line Python file costs ~1000–2000 tokens on *every single inference call*
- There is no chunking or retrieval — the whole file or nothing
- Adding 3–4 large files makes the context window unusable
- No awareness of which parts of the file are relevant to the current question

---

### 2.4 No Real Agentic Planning

The current "agent loop" is reactive, not proactive. The model generates a response, optionally calls tools, gets results, and finishes. There is no:

- **Task decomposition:** Breaking "build me a REST API" into subtasks before starting
- **Planning step:** Deciding upfront which tools are needed and in what order
- **Goal tracking:** Knowing when a multi-step task is actually complete
- **Backtracking:** If a tool call fails, the model just notes it in text — it does not retry with corrected parameters

This is a chatbot with tools bolted on, not a true agent.

---

### 2.5 Tool Results Are Unstructured

Tool results are returned as raw strings and injected back into the conversation as plain text. This means:

- The model sees `stdout: error: command not found` the same way it sees `✓ File created`
- There is no structured success/failure signal the model can reason about reliably
- Large command outputs (e.g. a directory listing of 200 files) are dumped verbatim, burning tokens

---

### 2.6 No Streaming Output

The current implementation waits for the full response before printing anything. For a 500-token reply that takes 30 seconds, the user sees a spinner and then the whole response at once. Claude Code and Gemini CLI stream token by token — the UX difference is significant.

---

### 2.7 Security: `run_command` Is Unrestricted

The `run_command` tool executes any shell command with `shell=True` and no sandboxing. If the model hallucinates a destructive command (`rm -rf`, `dd`, `chmod 777`) or a prompt injection attack tricks it, there is nothing stopping execution. This is the most serious gap for production use.

---

### 2.8 No Cross-Session Memory

Loading a session restores the conversation verbatim. But there is no concept of project-level memory — facts, decisions, file paths, and preferences discovered in one session are not automatically available in new sessions unless the user manually loads the old one.

---

## 3. How It Can Be Improved

These are concrete, implementable improvements in rough priority order.

---

### 3.1 Reliable Tool Calling — Use Function Calling Models or ReAct

**Option A — Switch to a model with native function calling support.**

Ollama supports models that have been fine-tuned for tool use. These emit structured outputs natively:
- `mistral-nemo` — strong function calling, small footprint
- `llama3.1:8b` — Meta's official tool-call support
- `qwen2.5-coder:7b` — excellent for code tasks, tool calling support
- `hermes-3` — specifically fine-tuned for agentic use

These models output JSON tool calls reliably instead of relying on prompt-engineered text blocks.

**Option B — Implement a proper ReAct loop.**

ReAct (Reasoning + Acting) is a prompting strategy that alternates between explicit `Thought:`, `Action:`, `Action Input:`, and `Observation:` steps. It is more robust than a single-block format because it structures the model's reasoning before the action. LangChain has a built-in `create_react_agent` that implements this.

---

### 3.2 Real Memory — LangChain + Vector Store

Replace the sliding window with a two-tier memory system:

**Tier 1 — Short-term:** Current session conversation (last 10 turns, verbatim). Fast, always included.

**Tier 2 — Long-term semantic memory:** A local vector store (ChromaDB or FAISS) that stores embeddings of past messages, tool results, and session summaries. Before each inference, retrieve the top-k most semantically relevant past memories and inject only those.

```
pip install langchain chromadb sentence-transformers
```

Implementation sketch:
```python
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import OllamaEmbeddings

# Embed with the same local model — no internet needed
embeddings = OllamaEmbeddings(model="nomic-embed-text")
store = Chroma(persist_directory="~/.local/share/sage/memory", embedding_function=embeddings)

# On each message: retrieve relevant past context
docs = store.similarity_search(user_input, k=5)
# Inject docs into prompt alongside recent turns

# After each exchange: store new turns
store.add_texts([user_input, response])
```

This gives SAGE actual memory that persists across sessions and scales beyond the context window.

---

### 3.3 Smart Context — Chunked RAG for Files

Instead of dumping entire files into the system prompt, use Retrieval-Augmented Generation:

1. When the user does `/context add myfile.py`, chunk the file into 200-token overlapping segments
2. Embed each chunk and store in the vector store
3. On each user message, retrieve only the chunks most relevant to the current question
4. Inject those chunks (not the whole file) into the prompt

This means `/context add` can handle a 10,000-line codebase — the agent only loads what's relevant.

---

### 3.4 Structured Tool Results + Error Recovery

Define a standard return type for all tools:

```python
from dataclasses import dataclass

@dataclass
class ToolResult:
    success: bool
    output: str
    truncated: bool = False

def run_command(args):
    # ...
    return ToolResult(success=True, output=stdout[:2000], truncated=len(stdout) > 2000)
```

Serialize this as structured JSON back to the model. The model can then branch on `success: false` and retry with corrected parameters — a basic form of self-correction.

---

### 3.5 Streaming Output

Ollama supports streaming responses. Switch from `stream=False` to a streaming generator and print tokens as they arrive using Rich's `Live` display:

```python
from rich.live import Live

with Live(console=console, refresh_per_second=10) as live:
    buffer = ""
    for chunk in ollama.generate(model=MODEL, prompt=prompt, stream=True):
        buffer += chunk["response"]
        live.update(Markdown(buffer))
```

This makes the agent feel instant and responsive even for long outputs.

---

### 3.6 Tool Safety — Sandboxing and Confirmation

Add a safety layer before executing any `run_command` call:

- **Allowlist mode:** Only permit commands matching a configurable set of patterns
- **Confirmation prompt:** For destructive operations (anything with `rm`, `mv`, `chmod`, `dd`, `sudo`), pause and ask the user `[y/N]` before executing
- **Dry-run flag:** `--dry-run` mode shows what commands would run without running them

```python
DANGEROUS_PATTERNS = ["rm ", "sudo ", "chmod ", "dd ", "mkfs", "> /dev/"]

def is_dangerous(cmd):
    return any(p in cmd for p in DANGEROUS_PATTERNS)

if is_dangerous(args["command"]):
    confirm = input(f"⚠ Run '{cmd}'? [y/N] ")
    if confirm.lower() != "y":
        return "Cancelled by user."
```

---

### 3.7 Planning Layer — Two-Phase Execution

Add an optional planning step before tool execution for complex tasks:

1. **Phase 1 — Plan:** Send the user request to the model with a special system prompt: "Output a step-by-step numbered plan. Do not execute anything yet."
2. **Show the plan to the user and ask for confirmation.**
3. **Phase 2 — Execute:** Run the plan step by step, calling tools as needed.

This prevents the model from diving into a 10-file refactor before the user has confirmed the approach.

---

### 3.8 Project Context — `.sage/` Per-Directory Config

Add project-aware initialization. When SAGE starts, check for a `.sage/` directory in the current working directory:

```
.sage/
  context.md        ← Project description, always injected
  tools.py          ← Project-specific tool definitions
  memory.json       ← Project-scoped session history
  ignore.txt        ← Files/patterns to exclude from context
```

This means `cd ~/projects/txntrust && sage` automatically knows about the TxnTrust project without manual `/context add` calls.

---

## 4. Alternative Paths Worth Considering

These are complete alternative architectures, not just improvements to the current one.

---

### 4.1 Use LangChain Properly — Full Agent Pipeline

The current implementation uses the `ollama` library directly and bypasses LangChain's agent system. A full LangChain implementation would give you:

- `create_react_agent` — proper ReAct prompting, tested against many models
- `ConversationSummaryBufferMemory` — automatically summarizes old turns before they fall off the context window
- `AgentExecutor` — handles the tool loop, retries, max iterations, and error handling
- LangChain Tool ecosystem — hundreds of pre-built tools (file system, shell, web, APIs)

**Trade-off:** LangChain adds significant abstraction complexity and has changed its API substantially across versions. Works best if you invest time in understanding the library rather than fighting it.

---

### 4.2 LM Studio + LocalAI — OpenAI-Compatible API Layer

LM Studio exposes a local OpenAI-compatible REST API (`http://localhost:1234/v1`). This means:

- Any tool that works with the OpenAI SDK works with a local model
- You can use `openai` Python library, `llama-index`, `guidance`, or any OpenAI-compatible agent framework
- Models with native function calling (JSON schema-defined tools) work properly
- No custom parser needed — structured outputs are handled by the API layer

You can then swap SAGE's ollama calls for standard OpenAI client calls and get access to the entire OpenAI-ecosystem tooling, locally, offline.

---

### 4.3 Open-Source Agent Frameworks — CrewAI, AutoGen, LlamaIndex

These are purpose-built agent orchestration frameworks that support local models:

**CrewAI** — Multi-agent framework. Define a crew of agents with different roles (Researcher, Coder, Writer) that collaborate on a task. Each agent can use tools. Supports Ollama via LangChain. Best for complex tasks with distinct phases.

**Microsoft AutoGen** — Conversation-based multi-agent framework. Agents communicate with each other in a group chat until the task is resolved. Good for tasks requiring review/critique cycles (e.g. write code → review code → fix code → verify).

**LlamaIndex** — RAG-first framework. Best fit if the majority of your use cases involve querying documents, codebases, or structured data rather than executing actions.

**Trade-off:** All of these add significant dependencies and learning curve. They shine for multi-agent workflows but are overkill for a single developer's local assistant.

---

### 4.4 Shell-Native Approach — `fabric` + Ollama

`fabric` (by Daniel Miessler) is a lightweight CLI tool that pipes text through AI prompts. Combined with Ollama, it can be scripted into shell pipelines:

```bash
cat guide.md | fabric --pattern explain_code | pandoc -o guide.docx
```

**Trade-off:** No memory, no planning, no tool calling — just text transformation. Extremely simple and composable with existing Unix tools. Good as a complement to SAGE, not a replacement.

---

### 4.5 VS Code Extension — Continue.dev

Continue is an open-source VS Code extension that supports local Ollama models. It gives you:

- Code-aware context (open files, selected code, terminal output)
- Inline code completion and diff-based edits
- Chat with the model about your code
- Custom slash commands (similar to SAGE's `/context`)

**Trade-off:** Tied to VS Code. No terminal agent loop, no tool calling for arbitrary tasks. But for pure code generation and editing within a project, it is significantly better than a terminal CLI because it has direct access to the editor state.

---

## 5. Summary

| Area | Current State | Target State |
|---|---|---|
| Tool calling | Regex-parsed text blocks (fragile) | Native function calling model or ReAct |
| Memory | 20-message sliding window (dumb) | Vector store with semantic retrieval |
| Context files | Full file dump (token-expensive) | Chunked RAG retrieval |
| Planning | None (reactive only) | Two-phase plan-then-execute |
| Output | Blocking, batch | Streaming token-by-token |
| Safety | None on `run_command` | Allowlist + confirmation prompts |
| Project awareness | Manual `/context` each session | `.sage/` directory auto-loading |
| Cross-session memory | Manual `/load` | Automatic semantic retrieval |

SAGE as built is a working proof of concept — useful for straightforward tasks, instructive as a foundation, and honest about its limits. The improvements above are additive; none require a full rewrite. The biggest single ROI improvement is switching to a model with native tool calling support, which removes the most critical point of failure.
