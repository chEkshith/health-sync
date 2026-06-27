# Health-Sync — Submission Write-Up

## Problem Statement

Managing personal health is fragmented. People juggle separate apps to book doctor appointments, track medications, and log workouts — none of which talk to each other. Missed appointments, forgotten medications, and inconsistent fitness tracking are direct consequences.

**Health-Sync** addresses this by providing a single AI concierge that understands natural language requests across all three domains and takes real action: booking appointments, logging workouts, and surfacing a unified wellness plan — with a human-in-the-loop approval gate before committing.

---

## Solution Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        Health-Sync Workflow                         │
│                                                                     │
│  User Input                                                         │
│      │                                                              │
│      ▼                                                              │
│  ┌─────────────────────────────────────────────────────┐           │
│  │  🔒 Security Checkpoint  (app/agent.py)             │           │
│  │   • SSN PII redaction                               │           │
│  │   • Prompt injection detection                      │           │
│  │   • Minor consent rule                              │           │
│  └──────────┬────────────────────────────┬─────────────┘           │
│          ok │                    blocked │                          │
│             ▼                            ▼                          │
│  ┌────────────────────┐         ┌────────────────┐                 │
│  │   🤖 Orchestrator  │         │  Final Output  │                 │
│  │  (AgentTool delegation)      │  (blocked msg) │                 │
│  └─────────┬──────────┘         └────────────────┘                 │
│            │                                                        │
│     ┌──────┴──────┐                                                 │
│     │             │                                                 │
│     ▼             ▼                                                 │
│ ┌────────┐  ┌───────────┐   ┌──────────────────────┐              │
│ │Medical │  │ Fitness   │◄──│   🩺 MCP Server       │              │
│ │ Agent  │  │  Agent    │   │  book_appointment     │              │
│ └────────┘  └───────────┘   │  get_available_appts  │              │
│     │             │          │  log_workout          │              │
│     └──────┬──────┘          │  get_fitness_stats   │              │
│            ▼                 └──────────────────────┘              │
│  ┌──────────────────┐                                              │
│  │   🔀 Router Node │                                              │
│  └──┬───────────────┘                                              │
│     │ approval        │ done                                        │
│     ▼                  ▼                                            │
│ ┌──────────┐    ┌────────────┐                                     │
│ │ ✋ HITL  │    │   Final    │                                     │
│ │ Approval │    │   Output   │                                     │
│ └──────────┘    └────────────┘                                     │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Concepts Used

| Concept | Where | Details |
|---------|-------|---------|
| **ADK Workflow** | [`app/agent.py`](./app/agent.py) | `Workflow` with dict-based conditional edge routing |
| **LlmAgent** | [`app/agent.py`](./app/agent.py) | `orchestrator`, `medical_agent`, `fitness_agent` |
| **AgentTool** | [`app/agent.py`](./app/agent.py) | Orchestrator delegates to sub-agents via `AgentTool()` |
| **ctx.state** | [`app/agent.py`](./app/agent.py) | `router` node writes `current_plan` for `human_approval` |
| **MCP Server** | [`app/mcp_server.py`](./app/mcp_server.py) | FastMCP with stdio transport, 4 health-domain tools |
| **Security Checkpoint** | [`app/agent.py`](./app/agent.py) | First node in the graph; PII + injection + consent |
| **RequestInput (HITL)** | [`app/agent.py`](./app/agent.py) | `human_approval` node pauses for user confirmation |
| **Agents CLI** | [`agents-cli-manifest.yaml`](./agents-cli-manifest.yaml) | Scaffold, deploy to Agent Runtime |
| **Config** | [`app/config.py`](./app/config.py) | `AgentConfig` dataclass; reads `.env` via `python-dotenv` |

---

## Security Design

| Control | Implementation | Why It Matters |
|---------|---------------|----------------|
| **PII Scrubbing** | Regex strips US SSNs (`\b\d{3}-\d{2}-\d{4}\b`) | Health requests often include personal identifiers |
| **Prompt Injection Detection** | Keyword list: `ignore previous`, `system prompt`, `bypass`, `jailbreak` | Prevents adversarial prompts from hijacking agent behavior |
| **Minor Consent Rule** | Regex for `minor/child/kid` → blocked with consent message | Domain-specific: health data for minors requires parental consent |
| **Structured Audit Log** | Every decision emits `{"event": ..., "severity": "INFO/WARNING/CRITICAL", "reason": ...}` to stdout | Provides a complete, searchable record for compliance review |
| **Graph Position** | `security_checkpoint` is the **first node** after `START` | All inputs pass through it before reaching any LLM or tool |

---

## MCP Server Design

File: [`app/mcp_server.py`](./app/mcp_server.py) — uses `FastMCP` with stdio transport.

| Tool | Used By | Purpose |
|------|---------|---------|
| `get_available_appointments(date)` | `medical_agent` | Returns available time slots for a given date |
| `book_appointment(date, time, doctor)` | `medical_agent` | Confirms and records the appointment booking |
| `log_workout(exercise, duration_minutes, intensity)` | `fitness_agent` | Logs a workout session to the fitness tracker |
| `get_fitness_stats()` | `fitness_agent` | Returns weekly workout summary and goal progress |

---

## HITL Flow

The `human_approval` node uses ADK's `RequestInput` mechanism:

1. The `orchestrator` sets `needs_approval: true` in its structured output when the user asks to "finalize" a plan.
2. The `router` node reads this flag and routes to `human_approval`.
3. `human_approval` yields a `RequestInput(interrupt_id="approve_plan", message=...)` which pauses the workflow and displays a prompt in the UI.
4. The user types their response (e.g. `yes`).
5. On resume, `ctx.resume_inputs["approve_plan"]` is read and included in the final summary.

**Why HITL here?** Health plans have real-world consequences (actual appointments, medications). A human confirmation gate ensures the user consciously approves before the plan is committed.

---

## Demo Walkthrough

Refer to the three test cases in [README.md](./README.md#sample-test-cases):

1. **Happy Path** — Full booking flow with HITL approval
2. **PII Detection** — SSN is silently redacted, flow continues
3. **Injection Block** — Malicious prompt is stopped before reaching any LLM

---

## Impact / Value Statement

**Who benefits:** Anyone managing their own health — patients scheduling appointments, caregivers tracking medications, fitness enthusiasts logging workouts.

**Why it matters:**
- Reduces friction: one natural language request handles three separate tasks
- Increases safety: PII never reaches the LLM in raw form; malicious inputs are stopped at the gate
- Builds trust: the HITL approval step keeps humans in control of health decisions
- Scales easily: new health domains (nutrition, sleep, mental health) can be added as additional `LlmAgent` sub-agents with their own MCP tools
