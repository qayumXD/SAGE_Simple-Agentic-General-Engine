# SAGE

SAGE (Simple Agentic General Engine) is a local AI assistant CLI that runs against an Ollama model and provides a terminal-based chat loop with tools, session persistence, context-file injection, streaming output, and basic safety checks.

## What it does

- Chat with a local Ollama model from the terminal.
- Load and save sessions to JSON files under `~/.local/share/sage/sessions`.
- Add files into the session context with `/context add <path>`.
- Use built-in tools for file I/O, directory listing, shell commands, Pandoc conversion, and draw.io export.
- Stream responses in the terminal.
- Cancel long-running generations with `Esc`.
- Stop safely with `Ctrl+C` without crashing the session.

## Requirements

- Python 3
- Ollama running locally
- An available Ollama model, such as `gemma4:e2b`
- Python packages:
  - `rich`
  - `prompt_toolkit`
  - `ollama`

Install dependencies with:

```bash
pip install rich prompt_toolkit ollama --break-system-packages
```

## Run

From the project directory:

```bash
python3 agent.py
```

Or install it with the setup script:

```bash
bash setup.sh
```

That copies the agent to `~/.local/bin/sage`.

## Commands

Inside SAGE, these slash commands are available:

- `/help` - show available commands
- `/clear` - clear current session memory
- `/save [name]` - save the current session
- `/load <name>` - load a saved session
- `/sessions` - list saved sessions
- `/delete <name>` - delete a saved session
- `/context add <path>` - add a file to session context
- `/context remove <path>` - remove a context file
- `/context list` - list active context files
- `/tools` - list built-in tools
- `/model [name]` - show or change the model
- `/history [n]` - show recent messages
- `/exit` or `/quit` - exit the app

## Current implementation notes

- SAGE currently uses the `ollama` Python client directly.
- Context summarization is not implemented yet.
- LangChain and LangGraph are not wired into the runtime yet.
- Tool results are structured internally with `ToolResult` objects.
- Dangerous shell commands are blocked by default and require user confirmation.

## Project files

- `agent.py` - main CLI application
- `setup.sh` - install script
- `requirements.txt` - runtime dependencies
- `SAGE_build_report.md` - build/report and roadmap
- `IMPROVEMENTS.md` - summary of the stability and usability improvements already made

## Notes

The project is intentionally lightweight. If you want the next phase, the most likely additions are context summarization, semantic memory, and a LangChain/LangGraph-based agent pipeline.
