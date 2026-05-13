# SAGE Test Cases

Run these from the repo root:

```bash
cd /home/qayum/projects/localA
```

## 1. Dependency Install

Command:

```bash
python3 -m pip install -r requirements.txt --break-system-packages
```

Expected:

- Installs or reports already-installed packages.
- No missing package errors for `langchain_ollama` or `langgraph`.

## 2. Syntax Check

Command:

```bash
python3 -m py_compile agent.py
```

Expected:

- Command exits with no output.

## 3. LangGraph Runtime Import

Command:

```bash
python3 - <<'PY'
from agent import AGENT_GRAPH
print(type(AGENT_GRAPH).__name__)
PY
```

Expected:

```text
CompiledStateGraph
```

## 4. Summary Prompt Injection

Command:

```bash
python3 - <<'PY'
from agent import SessionMemory

m = SessionMemory()
m.summary = "User prefers concise answers."
m.add("user", "hello")
prompt = m.build_prompt()

assert "CONVERSATION SUMMARY" in prompt
assert "User prefers concise answers." in prompt
assert "USER: hello" in prompt
print("summary prompt injection ok")
PY
```

Expected:

```text
summary prompt injection ok
```

## 5. Automatic Summarization Pruning

Command:

```bash
python3 - <<'PY'
import agent

class FakeLLM:
    def invoke(self, prompt):
        return type("Msg", (), {"content": "summarized facts"})()

agent.build_llm = lambda *args, **kwargs: FakeLLM()

m = agent.SessionMemory()
for i in range(agent.SUMMARY_TRIGGER_MESSAGES + 1):
    role = "user" if i % 2 == 0 else "assistant"
    m.add(role, f"message {i}")

result = m.summarize_if_needed("fake-model")

assert result
assert m.summary == "summarized facts"
assert len(m.messages) == agent.SUMMARY_KEEP_MESSAGES
print("summarization pruning ok")
PY
```

Expected:

```text
summarization pruning ok
```

## 6. LangGraph Inference Path Without Ollama

Command:

```bash
python3 - <<'PY'
import agent

class FakeChunk:
    def __init__(self, content):
        self.content = content

class FakeLLM:
    def stream(self, prompt):
        yield FakeChunk("hello from graph")

agent.build_llm = lambda *args, **kwargs: FakeLLM()

m = agent.SessionMemory()
m.add("user", "test")
response = agent.infer(m, "fake-model")

assert response == "hello from graph"
print("langgraph inference path ok")
PY
```

Expected:

```text
langgraph inference path ok
```

## 7. Session Save/Load Includes Summary

Command:

```bash
python3 - <<'PY'
from agent import SessionMemory, save_session, load_session, delete_session

name = "test_summary_session"

m = SessionMemory()
m.summary = "Important saved summary."
m.add("user", "remember this")

save_session(m, name, "test-model")

loaded = SessionMemory()
message = load_session(loaded, name)

assert "Loaded session" in message
assert loaded.summary == "Important saved summary."
assert loaded.messages[0]["content"] == "remember this"

delete_session(name)
print("session summary persistence ok")
PY
```

Expected:

```text
session summary persistence ok
```

## 8. Interactive CLI Smoke Test

Prerequisites:

- Ollama is running.
- The configured model exists locally, or set `SAGE_MODEL` to one that exists.

Command:

```bash
python3 agent.py
```

Inside SAGE, run:

```text
/help
/summary
hello, respond with one short sentence
/save smoke_test
/sessions
/load smoke_test
/delete smoke_test
/exit
```

Expected:

- `/help` shows the command list and includes `/summary`.
- `/summary` says no summarized context yet in a new session.
- The normal message streams a response through LangGraph/LangChain.
- Save, list, load, and delete session commands work.

## 9. Context File Injection

Command:

```bash
python3 agent.py
```

Inside SAGE, run:

```text
/context add README.md
/context list
Based on the loaded context, what is SAGE in one sentence?
/exit
```

Expected:

- `/context add README.md` reports success.
- `/context list` shows `README.md`.
- The response references SAGE as a local AI assistant CLI.

## 10. Tool Calling Smoke Test

Command:

```bash
python3 agent.py
```

Inside SAGE, ask:

```text
Use your read_file tool to read hello.txt, then summarize it in one sentence.
```

Expected:

- SAGE emits and executes a `read_file` tool call.
- The terminal shows a tool result line.
- The final answer summarizes `hello.txt`.

## 11. Manual Long-Session Summary Test

Command:

```bash
python3 agent.py
```

Inside SAGE:

- Send more than 14 short user messages and let SAGE answer each one.
- Continue until the combined user and assistant message count exceeds 28.
- Run `/summary`.

Expected:

- After the threshold is crossed, SAGE prints that older context was summarized.
- `/summary` shows durable facts from earlier turns.
- Recent conversation still appears in `/history`.

