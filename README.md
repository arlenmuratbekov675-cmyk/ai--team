# 🤖 ai-team — Multi-Agent AI Platform

A lightweight, provider-agnostic platform where multiple AI agents collaborate as a team to solve coding tasks — plan, write, review, test, and self-improve.

```
Planner → Coder → Tester → Critic → (loop) → Final
```

## ✨ Features

- **5 specialized agents** — Planner, Coder, Critic, Tester, Final, each with a distinct role
- **Real code execution** — the Tester *actually runs* generated code in an isolated subprocess (detects `input()`, timeouts, infinite loops) and returns structured feedback
- **Iterative refinement** — code loops back to the Coder until tests pass AND the Critic approves
- **ModelRouter** — provider-agnostic: Groq, OpenAI, OpenRouter, or local (Ollama). Each agent can use a different model
- **Shared memory** — agents share context across the pipeline (`memory.json`)
- **Safe self-improvement** — the platform can read and improve its own source code, writing a tested candidate to a *new* file without ever overwriting the working version (human approves the swap)

## 🚀 Quick Start

```bash
# 1. Add your free Groq API key (https://console.groq.com)
echo "gsk_your_key_here" > .groq_key

# 2. Run a task
python team.py "Write a function that checks if a string is a palindrome, with tests"
```

## 🧠 Self-Improvement Mode

```bash
python team.py --self-improve
```

The platform reads its own code, proposes an improved version in a new file
(`team_improved_<timestamp>.py`), runs a safety test, and tells you how to swap it
in — **the working file is never touched automatically.**

## 🔀 Using Multiple Models

Each agent can run on a different provider/model. Example:

```python
router = ModelRouter()
planner = Agent("Planner", "...", router, provider="groq",   model="llama-3.3-70b-versatile")
coder   = Agent("Coder",   "...", router, provider="openai", model="gpt-4o")
critic  = Agent("Critic",  "...", router, provider="openrouter", model="anthropic/claude-3.5-sonnet")
```

Supported providers: `groq`, `openai`, `openrouter`, `local` (Ollama).

## 🏗️ Architecture

```
              User
               │
          Coordinator
   ┌──────┬──────┬──────┬──────┐
Planner Coder Critic Tester Final
   └──────┴──────┴──────┴──────┘
               │
        Shared Memory (memory.json)
               │
          ModelRouter → {Groq, OpenAI, OpenRouter, Local}
```

## 📂 Project Structure

```
ai-team/
├── team.py          # the whole platform
├── .groq_key        # your API key (gitignored)
└── memory.json      # shared agent memory (auto-generated)
```

## ⚠️ Notes

- Keep your API keys private — never commit `.groq_key`
- Built as a learning project to explore multi-agent orchestration

---

Built with Python. No heavy frameworks — just the standard library + any OpenAI-compatible API.
