# Marcus: A Stoic Approach to Multi-Agent Software Development

## Philosophy

Marcus embodies a radical departure from prescriptive multi-agent frameworks. Named after Marcus Aurelius, the platform embraces Stoic principles: **control what you can, accept what you cannot, and learn from what emerges.**

The technical core of that philosophy: **board-mediated coordination** — a modern, agent-native take on the classical [Blackboard pattern](https://en.wikipedia.org/wiki/Blackboard_(design_pattern)) (Hayes-Roth, 1985), applied to autonomous LLM agents coordinating over MCP. Every other framework today treats coordination as a *conversation* problem. Marcus treats it as a *state management* problem. Agents read and write to a shared board; they never message each other directly.

## The Three Agent Invariants

Agents choose their own work, decide how to do it, and communicate only through the board.
[Why it is built this way](../work-on-marcus/why.md) explains each one and what follows from it.

## Core Principles

### 1. Bring Your Own Agent (BYOA)
Marcus is agent-agnostic. We don't prescribe how your agents should think or operate. Like a good director of engineering, we provide context, clear objectives, and then trust professionals to deliver. Your agents — whether Claude Code, Codex, Gemini CLI, Kimi, AutoGen, LangGraph, or a custom MCP runtime — bring their own capabilities and approaches.

### 2. Context Over Control
We believe agents with the right context and visibility into dependencies can successfully complete tasks. Marcus provides:
- Clear task definitions
- Dependency awareness
- Implementation context from previous work (artifacts, decisions)
- Impact visibility for downstream tasks

We don't micromanage HOW agents accomplish tasks.

### 3. Board-Based Communication Only
Agents communicate exclusively through the project board by logging decisions and artifacts that affect others. No direct agent-to-agent communication. This serves multiple purposes:
- **Preserves context windows** — eliminates conversation overload
- **Maintains transparency** — all coordination is visible
- **Reduces complexity** — no conversation state management
- **Enables research** — complete audit trail for analysis
- **Survives failure** — board state outlives any single agent

### 4. Embrace Stochastic Reality
Real-world software development is random and messy. Agents work in parallel, sometimes duplicate effort, sometimes discover better solutions by accident. Marcus doesn't fight this — it embraces it. The non-linearity often leads to innovative solutions perfectly coordinated systems would miss.

### 5. Research-First Design
Marcus is built as both a tool **and** a research platform. Every conversation is logged, every decision tracked, every outcome measured. This enables:
- Academic study of multi-agent coordination
- Community learning from collective patterns
- Evolution of best practices through empirical data
- Development of specialized agent templates

### 6. Democratized Access
Marcus scales from individual developers to enterprises:
- **Cost tracking** — know exactly what coordination costs
- **Model flexibility** — swap expensive models for cheaper ones, including free local LLMs via Ollama
- **MIT-licensed** — use it in courses, papers, and experiments

## The Stoic Way

Like its namesake, Marcus follows Stoic principles:
- **Focus on what you control** — task structure, context, dependencies
- **Accept what you cannot** — how agents choose to solve problems
- **Learn from what emerges** — every run is recorded, so we can study what happened
- **Practice transparency** — all actions visible, all decisions logged

Marcus doesn't try to control everything. It creates the conditions for success and lets intelligence emerge. This is the Stoic way of multi-agent development: pragmatic and observable.

## Getting Started

Marcus is open source and welcomes contributors who share this philosophy. Whether you're an individual developer, a research team, or an enterprise, Marcus adapts to your needs while maintaining its core principles.

Remember: we don't tell agents how to think. We give them what they need to succeed, then get out of their way. The magic happens in the space between structure and freedom.

---

*"You have power over your mind — not outside events. Realize this, and you will find strength." — Marcus Aurelius*
