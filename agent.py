#!/usr/bin/env python3
"""
SAGE — Simple Agentic General Engine
Context-aware, session-persistent AI CLI powered by Ollama + LangChain
"""

import json
import os
import re
import subprocess
import sys
import datetime
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, TypedDict

# ─── Third-party ───────────────────────────────────────────────────────────────
try:
    from langchain_core._api.deprecation import LangChainPendingDeprecationWarning

    warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)

    from rich.console import Console
    from rich.markdown import Markdown
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.rule import Rule
    from rich.syntax import Syntax
    from rich.live import Live
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory
    from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
    from prompt_toolkit.styles import Style as PTStyle
    from prompt_toolkit.key_binding import KeyBindings
    import threading
    from langchain_ollama import ChatOllama
    from langgraph.graph import END, StateGraph
except ImportError as e:
    print(f"Missing dependency: {e}")
    print("Run: pip install -r requirements.txt --break-system-packages")
    sys.exit(1)

# ─── Config ────────────────────────────────────────────────────────────────────
MODEL        = os.getenv("SAGE_MODEL", "gemma4:e2b")
SAGE_DIR     = Path.home() / ".local" / "share" / "sage"
SESSIONS_DIR = SAGE_DIR / "sessions"
INPUT_HIST   = SAGE_DIR / "input_history"
MEMORY_WINDOW = 20          # Max messages kept in sliding window
SUMMARY_TRIGGER_MESSAGES = 28
SUMMARY_KEEP_MESSAGES = 12
SUMMARY_MAX_CHARS = 4000
DANGEROUS_COMMAND_PATTERNS = ["rm ", "sudo ", "chmod ", "dd ", "mkfs", "> /dev/"]
MAX_INFER_SECONDS = 30      # Max seconds to wait for a streaming inference round

SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
INPUT_HIST.parent.mkdir(parents=True, exist_ok=True)

console = Console()
STOP_EVENT = threading.Event()

# ─── Tool Result Structure ─────────────────────────────────────────────────────

@dataclass
class ToolResult:
    """Structured result from tool execution."""
    success: bool
    output: str
    truncated: bool = False
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "output": self.output,
            "truncated": self.truncated,
            "error": self.error,
        }

# ─── Tool registry ─────────────────────────────────────────────────────────────

TOOLS: dict[str, dict] = {}

def tool(name: str, description: str, args_hint: str):
    """Decorator to register a function as an agent tool."""
    def decorator(fn):
        TOOLS[name] = {
            "description": description,
            "args_hint": args_hint,
            "func": fn,
        }
        return fn
    return decorator


# ─── Interactive confirmation for dangerous commands ──────────────────────────

def confirm_dangerous_command(cmd: str) -> bool:
    """Prompt user to confirm before executing a dangerous command."""
    console.print(f"\n[red]⚠️ Dangerous command detected:[/red] {cmd}")
    console.print("[yellow]Run this command? Type 'yes' to confirm or 'no' to cancel:[/yellow]")
    try:
        response = input("  › ").strip().lower()
        return response == "yes"
    except (KeyboardInterrupt, EOFError):
        console.print("[red]Cancelled.[/red]")
        return False


@tool("create_file",
      "Create or overwrite a file with given content.",
      '{"path": "file.md", "content": "# Hello"}')
def create_file(args: dict) -> ToolResult:
    path    = args.get("path") or args.get("filename")
    content = args.get("content", "")
    if not path:
        return ToolResult(success=False, output="", error="create_file: missing 'path'")
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return ToolResult(success=True, output=f"File created: {path} ({len(content)} chars)")
    except Exception as e:
        return ToolResult(success=False, output="", error=f"create_file failed: {e}")


@tool("read_file",
      "Read and return the contents of a file.",
      '{"path": "file.md"}')
def read_file(args: dict) -> ToolResult:
    path = args.get("path") or args.get("filename")
    if not path:
        return ToolResult(success=False, output="", error="read_file: missing 'path'")
    try:
        content = Path(path).read_text(encoding="utf-8")
        truncated = len(content) > 5000
        output = content if not truncated else content[:5000] + "\n... (truncated)"
        return ToolResult(success=True, output=output, truncated=truncated)
    except FileNotFoundError:
        return ToolResult(success=False, output="", error=f"File not found: {path}")
    except Exception as e:
        return ToolResult(success=False, output="", error=f"read_file failed: {e}")


@tool("list_directory",
      "List files and folders in a directory.",
      '{"path": "."}')
def list_directory(args: dict) -> ToolResult:
    path = args.get("path", ".")
    if not path:
        return ToolResult(success=False, output="", error="list_directory: missing 'path'")
    try:
        entries = sorted(Path(path).iterdir(), key=lambda e: (e.is_file(), e.name))
        lines   = [f"{'📁' if e.is_dir() else '📄'} {e.name}" for e in entries]
        output = f"Directory: {path}\n" + "\n".join(lines)
        return ToolResult(success=True, output=output)
    except Exception as e:
        return ToolResult(success=False, output="", error=f"list_directory failed: {e}")


@tool("run_command",
      "Execute a shell command and return stdout/stderr.",
      '{"command": "ls -la", "cwd": "."}')
def run_command(args: dict) -> ToolResult:
    cmd = args.get("command")
    cwd = args.get("cwd", ".")
    confirm = args.get("confirm", False)
    if not cmd:
        return ToolResult(success=False, output="", error="run_command: missing 'command'")
    try:
        # Block obviously dangerous commands unless explicitly confirmed
        if cmd and any(p in cmd for p in DANGEROUS_COMMAND_PATTERNS):
            # If confirm flag not set, ask user interactively
            if not confirm:
                if not confirm_dangerous_command(cmd):
                    return ToolResult(
                        success=False,
                        output="",
                        error="Command cancelled by user."
                    )
        result = subprocess.run(
            cmd, shell=True, capture_output=True,
            text=True, cwd=cwd, timeout=60
        )
        out = result.stdout.strip()
        err = result.stderr.strip()
        parts = []
        if out: parts.append(out)
        if err: parts.append(f"stderr: {err}")
        output = "\n".join(parts) or "(no output)"
        truncated = len(output) > 5000
        if truncated:
            output = output[:5000] + "\n... (truncated)"
        return ToolResult(success=result.returncode == 0, output=output, truncated=truncated)
    except subprocess.TimeoutExpired:
        return ToolResult(success=False, output="", error="Command timed out (60s)")
    except Exception as e:
        return ToolResult(success=False, output="", error=f"run_command failed: {e}")


@tool("pandoc_convert",
      "Convert a file using pandoc (e.g. markdown → docx, html → pdf).",
      '{"input": "guide.md", "output": "guide.docx"}')
def pandoc_convert(args: dict) -> ToolResult:
    inp = args.get("input")
    out = args.get("output")
    extra_args = args.get("extra_args", "")
    if not inp or not out:
        return ToolResult(success=False, output="", error="pandoc_convert: missing 'input' or 'output'")
    cmd = ["pandoc", inp, "-o", out]
    if extra_args:
        cmd += extra_args.split()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            return ToolResult(success=True, output=f"pandoc: {inp} → {out}")
        return ToolResult(success=False, output="", error=f"pandoc error:\n{r.stderr}")
    except FileNotFoundError:
        return ToolResult(success=False, output="", error="pandoc not found. Install: sudo apt install pandoc")
    except Exception as e:
        return ToolResult(success=False, output="", error=f"pandoc_convert failed: {e}")


@tool("drawio_export",
      "Export a draw.io file to PNG, SVG or PDF using the draw.io CLI.",
      '{"input": "diagram.drawio", "output": "diagram.png", "format": "png"}')
def drawio_export(args: dict) -> ToolResult:
    inp    = args.get("input")
    fmt    = args.get("format", "png")
    if not inp:
        return ToolResult(success=False, output="", error="drawio_export: missing 'input'")
    out    = args.get("output", inp.replace(".drawio", f".{fmt}"))
    # draw.io Desktop CLI flags
    cmd = ["draw.io", "--export", f"--format={fmt}", f"--output={out}", inp]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            return ToolResult(success=True, output=f"draw.io exported: {inp} → {out}")
        return ToolResult(success=False, output="", error=f"draw.io error:\n{r.stderr or r.stdout}")
    except FileNotFoundError:
        return ToolResult(success=False, output="", error="draw.io CLI not found. Ensure draw.io Desktop is installed and in PATH.")
    except subprocess.TimeoutExpired:
        return ToolResult(success=False, output="", error="draw.io timed out.")
    except Exception as e:
        return ToolResult(success=False, output="", error=f"drawio_export failed: {e}")


@tool("append_file",
      "Append content to the end of an existing file.",
      '{"path": "notes.md", "content": "## New section"}')
def append_file(args: dict) -> ToolResult:
    path    = args.get("path")
    content = args.get("content", "")
    if not path:
        return ToolResult(success=False, output="", error="append_file: missing 'path'")
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + content)
        return ToolResult(success=True, output=f"Appended {len(content)} chars to {path}")
    except Exception as e:
        return ToolResult(success=False, output="", error=f"append_file failed: {e}")


# ─── Tool descriptions for system prompt ───────────────────────────────────────

def build_tools_block() -> str:
    lines = []
    for name, meta in TOOLS.items():
        lines.append(f"  • {name}: {meta['description']}")
        lines.append(f"    args example: {meta['args_hint']}")
    return "\n".join(lines)


# ─── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are SAGE — a smart, local AI assistant with persistent memory and tool access.

PERSONALITY: Direct, precise, and helpful. You think through complex tasks step by step
and always confirm what actions you took.

TOOL CALLING:
When you need to call a tool, output a fenced JSON block like this:

```tool
{{"tool": "tool_name", "args": {{"key": "value"}}}}
```

You can call multiple tools in sequence. Wait for each result before the next.
Only call tools when you actually need to perform an action.

AVAILABLE TOOLS:
{tools}

MEMORY: You have access to recent conversation turns plus a durable summary of older turns when available.
CONTEXT FILES: Any files the user added via /context are part of your knowledge for this session.

Always confirm at the end what you created/changed/ran.
"""

# ─── LangChain / LangGraph runtime ─────────────────────────────────────────────

class AgentGraphState(TypedDict):
    prompt: str
    model: str
    response: str


def build_llm(model_name: str, temperature: float = 0.4, num_ctx: int = 8192) -> ChatOllama:
    return ChatOllama(
        model=model_name,
        temperature=temperature,
        num_ctx=num_ctx,
    )


def message_to_text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content)


def build_agent_graph():
    def generate_node(state: AgentGraphState) -> dict:
        llm = build_llm(state["model"])
        buffer = ""
        interrupted_by_timeout = False
        start = __import__("time").monotonic()

        with Live(Markdown(buffer), console=console, refresh_per_second=10) as live:
            try:
                for chunk in llm.stream(state["prompt"]):
                    if __import__("time").monotonic() - start > MAX_INFER_SECONDS:
                        interrupted_by_timeout = True
                        STOP_EVENT.set()
                        break

                    part = message_to_text(chunk)
                    if part:
                        buffer += part
                        try:
                            live.update(Markdown(buffer))
                        except Exception:
                            console.print(part, end="")

                    if STOP_EVENT.is_set():
                        break
            except KeyboardInterrupt:
                STOP_EVENT.set()

        if interrupted_by_timeout:
            return {"response": "✗ Inference timed out."}
        return {"response": buffer.strip()}

    graph = StateGraph(AgentGraphState)
    graph.add_node("generate", generate_node)
    graph.set_entry_point("generate")
    graph.add_edge("generate", END)
    return graph.compile()


AGENT_GRAPH = build_agent_graph()


def format_messages_for_summary(messages: list[dict]) -> str:
    lines = []
    for msg in messages:
        role = "USER" if msg.get("role") == "user" else "SAGE"
        lines.append(f"{role}: {msg.get('content', '')}")
    return "\n\n".join(lines)


def extractive_summary(existing_summary: str, transcript: str) -> str:
    clipped = transcript[-2500:] if len(transcript) > 2500 else transcript
    parts = []
    if existing_summary:
        parts.append(existing_summary)
    parts.append("Recent older-session extract retained because model summarization failed:")
    parts.append(clipped)
    return "\n\n".join(parts)

# ─── Memory ────────────────────────────────────────────────────────────────────

class SessionMemory:
    """Conversation memory with summarized older turns and context file injection."""

    def __init__(self, window: int = MEMORY_WINDOW):
        self.window   = window
        self.messages: list[dict] = []    # {"role": "user"|"assistant", "content": "..."}
        self.context_files: dict[str, str] = {}   # path → content
        self.summary: str = ""

    def add(self, role: str, content: str):
        self.messages.append({"role": role, "content": content})

    def add_context_file(self, path: str) -> str:
        try:
            content = Path(path).read_text(encoding="utf-8")
            self.context_files[path] = content
            return f"✓ Added context: {path} ({len(content)} chars)"
        except Exception as e:
            return f"✗ Could not read {path}: {e}"

    def remove_context_file(self, path: str) -> str:
        if path in self.context_files:
            del self.context_files[path]
            return f"✓ Removed context: {path}"
        return f"Context file not found: {path}"

    def build_prompt(self) -> str:
        """Build the full prompt string to send to Ollama."""
        parts = []

        # System block
        parts.append(SYSTEM_PROMPT.format(tools=build_tools_block()))

        # Injected context files
        if self.context_files:
            parts.append("\n--- CONTEXT FILES (added by user) ---")
            for path, content in self.context_files.items():
                parts.append(f"\n[File: {path}]\n```\n{content}\n```")
            parts.append("--- END CONTEXT FILES ---\n")

        # Durable summary of turns that have been compressed out of the live window.
        if self.summary:
            parts.append("\n--- CONVERSATION SUMMARY (older turns) ---")
            parts.append(self.summary)
            parts.append("--- END CONVERSATION SUMMARY ---\n")

        # Sliding window of recent messages
        recent = self.messages[-self.window:]
        for msg in recent:
            tag = "USER" if msg["role"] == "user" else "SAGE"
            parts.append(f"\n{tag}: {msg['content']}")

        parts.append("\nSAGE:")
        return "\n".join(parts)

    def to_dict(self) -> dict:
        return {
            "messages":     self.messages,
            "context_files": self.context_files,
            "summary":       self.summary,
        }

    def from_dict(self, data: dict):
        self.messages      = data.get("messages", [])
        self.context_files = data.get("context_files", {})
        self.summary       = data.get("summary", "")

    def should_summarize(self) -> bool:
        return len(self.messages) > SUMMARY_TRIGGER_MESSAGES

    def summarize_if_needed(self, model_name: str) -> Optional[str]:
        """Compress older turns into a durable summary before they overflow context."""
        if not self.should_summarize():
            return None

        old_messages = self.messages[:-SUMMARY_KEEP_MESSAGES]
        recent_messages = self.messages[-SUMMARY_KEEP_MESSAGES:]
        transcript = format_messages_for_summary(old_messages)

        prompt = f"""\
Summarize the older part of this SAGE terminal assistant session.

Keep durable facts only:
- user goals, preferences, and constraints
- files created, edited, read, or discussed
- commands run and important outcomes
- decisions, unresolved tasks, and mistakes to avoid

Merge with the existing summary if present. Be concise but specific.

Existing summary:
{self.summary or "(none)"}

Older transcript:
{transcript}

Updated summary:
"""
        try:
            llm = build_llm(model_name, temperature=0.2, num_ctx=8192)
            response = llm.invoke(prompt)
            self.summary = message_to_text(response).strip()[:SUMMARY_MAX_CHARS]
        except Exception:
            fallback = extractive_summary(self.summary, transcript)
            self.summary = fallback[:SUMMARY_MAX_CHARS]

        self.messages = recent_messages
        return f"✓ Summarized older context; kept {len(recent_messages)} recent messages."


# ─── Tool parser & executor ────────────────────────────────────────────────────

TOOL_BLOCK_RE = re.compile(r"```tool\s*\n(.*?)\n```", re.DOTALL)

def extract_and_run_tools(text: str) -> tuple[str, list[str]]:
    """Find all ```tool blocks, execute them, replace with results."""
    results = []
    def replacer(match):
        raw = match.group(1).strip()
        name = "(unknown)"
        try:
            call = json.loads(raw)
            name = call.get("tool")
            args = call.get("args", {})
            if name not in TOOLS:
                result_obj = ToolResult(success=False, output="", error=f"Unknown tool: {name}")
            else:
                result_obj = TOOLS[name]["func"](args)
                # Ensure it's a ToolResult
                if not isinstance(result_obj, ToolResult):
                    result_obj = ToolResult(success=True, output=str(result_obj))
        except json.JSONDecodeError as e:
            result_obj = ToolResult(success=False, output="", error=f"Invalid tool JSON: {e}\nRaw: {raw}")
        
        # Format for user (pretty status)
        status = "✓" if result_obj.success else "✗"
        user_msg = f"{status} {name}: {result_obj.output or result_obj.error}"
        results.append(user_msg)
        
        # Send structured JSON to model (for reasoning about success/failure)
        json_result = json.dumps(result_obj.to_dict())
        return f"[Tool result: {json_result}]"
    
    cleaned = TOOL_BLOCK_RE.sub(replacer, text)
    return cleaned, results


# ─── Inference loop ────────────────────────────────────────────────────────────

def infer(memory: SessionMemory, model_name: str, max_tool_rounds: int = 6) -> str:
    """Run the model with a tool-calling loop until no more tools are emitted."""
    full_output_parts = []

    for round_num in range(max_tool_rounds):
        prompt = memory.build_prompt()

        STOP_EVENT.clear()
        console.print("[bold cyan]Thinking...", end="\r")
        try:
            state = AGENT_GRAPH.invoke({
                "prompt": prompt,
                "model": model_name,
                "response": "",
            })
            raw = state.get("response", "").strip()
        except KeyboardInterrupt:
            STOP_EVENT.set()
            return "✗ Inference interrupted by user (Ctrl+C)."
        except Exception as e:
            return f"✗ LangGraph/Ollama error: {e}"

        if STOP_EVENT.is_set() and raw == "✗ Inference timed out.":
            console.print(f"[red]Inference timed out after {MAX_INFER_SECONDS}s.[/red]")
            return "✗ Inference timed out."

        # Check for tool calls
        tool_blocks = TOOL_BLOCK_RE.findall(raw)
        if not tool_blocks:
            # No tools — done
            full_output_parts.append(raw)
            break

        # Execute tools, show intermediate output
        cleaned, tool_results = extract_and_run_tools(raw)
        full_output_parts.append(cleaned)

        for tr in tool_results:
            console.print(f"  [dim]→ {tr}[/dim]")

        # Feed tool results back as part of the assistant turn
        tool_result_block = "\n".join(tool_results)
        # Append assistant turn with tool results injected
        combined = cleaned + f"\n[Tool results received. Continuing...]\n"
        # If the user cancelled mid-inference, do not inject tool results back
        if STOP_EVENT.is_set():
            console.print("[yellow]Tool results discarded due to user cancel.[/yellow]")
            break
        memory.add("assistant", combined)
        memory.add("user", f"[Tool execution results]\n{tool_result_block}\n[Continue with your response]")

        if STOP_EVENT.is_set():
            console.print("[red]Execution cancelled by user.[/red]")
            break
    else:
        console.print("[yellow]⚠ Max tool rounds reached.[/yellow]")

    return "\n".join(full_output_parts)


# ─── Session persistence ───────────────────────────────────────────────────────

def session_path(name: str) -> Path:
    return SESSIONS_DIR / f"{name}.json"

def save_session(memory: SessionMemory, name: str, model_name: str) -> str:
    data = {
        "name":      name,
        "saved_at":  datetime.datetime.now().isoformat(),
        "model":     model_name,
        "memory":    memory.to_dict(),
    }
    p = session_path(name)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return f"✓ Session saved: {p}"

def load_session(memory: SessionMemory, name: str) -> str:
    p = session_path(name)
    if not p.exists():
        return f"✗ Session not found: {name}"
    data = json.loads(p.read_text(encoding="utf-8"))
    memory.from_dict(data["memory"])
    saved = data.get("saved_at", "?")
    msgs  = len(memory.messages)
    return f"✓ Loaded session '{name}' ({msgs} messages, saved {saved})"

def list_sessions() -> str:
    files = sorted(SESSIONS_DIR.glob("*.json"))
    if not files:
        return "No saved sessions."
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("Name")
    table.add_column("Messages")
    table.add_column("Saved")
    table.add_column("Model")
    for f in files:
        try:
            d = json.loads(f.read_text())
            msgs = len(d.get("memory", {}).get("messages", []))
            table.add_row(
                f.stem,
                str(msgs),
                d.get("saved_at", "?")[:19],
                d.get("model", "?"),
            )
        except Exception:
            table.add_row(f.stem, "?", "?", "?")
    with console.capture() as cap:
        console.print(table)
    return cap.get()

def delete_session(name: str) -> str:
    p = session_path(name)
    if not p.exists():
        return f"✗ Session not found: {name}"
    p.unlink()
    return f"✓ Deleted session: {name}"


# ─── Commands ──────────────────────────────────────────────────────────────────

HELP_TEXT = """
[bold cyan]SAGE Commands[/bold cyan]

  [green]/help[/green]                    Show this help
  [green]/clear[/green]                   Clear current session memory
  [green]/save [name][/green]             Save session (default: timestamp)
  [green]/load <name>[/green]             Load a saved session
  [green]/sessions[/green]                List saved sessions
  [green]/delete <name>[/green]           Delete a saved session
  [green]/context add <path>[/green]      Inject a file into context
  [green]/context remove <path>[/green]   Remove a file from context
  [green]/context list[/green]            Show active context files
  [green]/tools[/green]                   List available tools
  [green]/model [name][/green]            Show or change the Ollama model
  [green]/history [n][/green]             Show last n messages (default 6)
  [green]/summary[/green]                 Show summarized older context
  [green]/exit[/green]  [green]/quit[/green]            Exit SAGE
"""

def handle_command(line: str, memory: SessionMemory, current_model: list) -> Optional[str]:
    """Handle / commands. Returns a message to print, or None if not a command."""
    parts = line.strip().split(maxsplit=2)
    cmd   = parts[0].lower()

    if cmd in ("/exit", "/quit"):
        console.print("\n[dim]Goodbye.[/dim]")
        sys.exit(0)

    elif cmd == "/help":
        console.print(Panel(HELP_TEXT, border_style="dim"))
        return None

    elif cmd == "/clear":
        memory.messages.clear()
        memory.context_files.clear()
        memory.summary = ""
        return "✓ Session cleared."

    elif cmd == "/save":
        name = parts[1] if len(parts) > 1 else datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        return save_session(memory, name, current_model[0])

    elif cmd == "/load":
        if len(parts) < 2:
            return "Usage: /load <session_name>"
        return load_session(memory, parts[1])

    elif cmd == "/sessions":
        return list_sessions()

    elif cmd == "/delete":
        if len(parts) < 2:
            return "Usage: /delete <session_name>"
        return delete_session(parts[1])

    elif cmd == "/context":
        sub = parts[1].lower() if len(parts) > 1 else "list"
        if sub == "list":
            if not memory.context_files:
                return "No context files loaded."
            return "\n".join(f"  📄 {p}" for p in memory.context_files)
        elif sub == "add":
            if len(parts) < 3:
                return "Usage: /context add <path>"
            return memory.add_context_file(parts[2])
        elif sub == "remove":
            if len(parts) < 3:
                return "Usage: /context remove <path>"
            return memory.remove_context_file(parts[2])
        else:
            return "Usage: /context [list|add <path>|remove <path>]"

    elif cmd == "/tools":
        table = Table(show_header=True, header_style="bold cyan", show_lines=True)
        table.add_column("Tool", style="green")
        table.add_column("Description")
        table.add_column("Args Example", style="dim")
        for name, meta in TOOLS.items():
            table.add_row(name, meta["description"], meta["args_hint"])
        console.print(table)
        return None

    elif cmd == "/model":
        if len(parts) > 1:
            current_model[0] = parts[1]
            return f"✓ Model switched to: {parts[1]}"
        return f"Current model: {current_model[0]}"

    elif cmd == "/history":
        n = int(parts[1]) if len(parts) > 1 else 6
        recent = memory.messages[-n:]
        if not recent:
            return "No history yet."
        for msg in recent:
            label = "[cyan]YOU[/cyan]" if msg["role"] == "user" else "[green]SAGE[/green]"
            console.print(f"\n{label}: {msg['content'][:300]}{'…' if len(msg['content']) > 300 else ''}")
        return None

    elif cmd == "/summary":
        return memory.summary or "No summarized context yet."

    # Not a recognized command
    return "__NOT_A_COMMAND__"


# ─── Main REPL ─────────────────────────────────────────────────────────────────

def main():
    current_model = [MODEL]
    memory        = SessionMemory(window=MEMORY_WINDOW)

    # prompt_toolkit session (persistent input history)
    # Add key binding: Escape will cancel any ongoing model execution
    key_bindings = KeyBindings()

    @key_bindings.add('escape')
    def _(event):
        STOP_EVENT.set()
        console.print("\n[red]Execution cancelled (Esc).[/red]")

    pt_session = PromptSession(
        history=FileHistory(str(INPUT_HIST)),
        auto_suggest=AutoSuggestFromHistory(),
        style=PTStyle.from_dict({"prompt": "bold ansicyan"}),
        key_bindings=key_bindings,
    )

    # ── Banner ────────────────────────────────────────────────────────────────
    console.print(Panel(
        f"[bold cyan]SAGE[/bold cyan]  [dim]Simple Agentic General Engine[/dim]\n"
        f"Model: [green]{current_model[0]}[/green]   "
        f"Memory: [yellow]{SUMMARY_KEEP_MESSAGES} recent messages + summary[/yellow]\n"
        f"Type [green]/help[/green] for commands  •  [green]/exit[/green] to quit",
        border_style="cyan",
        expand=False,
    ))

    # ── Auto-load last session if available ───────────────────────────────────
    sessions = sorted(SESSIONS_DIR.glob("*.json"))
    if sessions:
        latest = sessions[-1]
        console.print(f"[dim]Last session: {latest.stem} — /load {latest.stem} to restore[/dim]")

    console.print()

    # ── REPL loop ─────────────────────────────────────────────────────────────
    while True:
        try:
            user_input = pt_session.prompt("you › ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Ctrl+C — input cancelled. Type /exit to quit.[/dim]")
            continue

        if not user_input:
            continue

        # ── Handle commands ───────────────────────────────────────────────────
        if user_input.startswith("/"):
            result = handle_command(user_input, memory, current_model)
            if result is None:
                pass  # command printed its own output
            elif result == "__NOT_A_COMMAND__":
                console.print("[yellow]Unknown command. Type /help[/yellow]")
            else:
                console.print(result)
            continue

        # ── Normal message → inference ────────────────────────────────────────
        memory.add("user", user_input)
        try:
            response = infer(memory, current_model[0])
        except Exception as e:
            console.print(f"[red]Inference failed: {e}[/red]")
            continue

        # Strip leftover tool blocks from display (already shown inline)
        display = TOOL_BLOCK_RE.sub("", response).strip()

        console.print()
        console.print(Rule(style="dim"))
        console.print(Markdown(display))
        console.print(Rule(style="dim"))
        console.print()

        # Store assistant turn (clean, no tool blocks)
        memory.add("assistant", display)
        summary_msg = memory.summarize_if_needed(current_model[0])
        if summary_msg:
            console.print(f"[dim]{summary_msg}[/dim]")


if __name__ == "__main__":
    main()
