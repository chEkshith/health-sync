import os
import json
import re
from pydantic import BaseModel
from google.genai import types
from google.adk.agents import LlmAgent
from google.adk.tools import AgentTool
from google.adk.workflow import Workflow, node
from google.adk.apps import App, ResumabilityConfig
from google.adk.events.request_input import RequestInput
from google.adk.events.event import Event
from google.adk.agents.context import Context
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters
from .config import config

# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class OrchestratorOutput(BaseModel):
    plan: str
    needs_approval: bool

# ---------------------------------------------------------------------------
# MCP Toolsets
# ---------------------------------------------------------------------------

medical_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", "app/mcp_server.py"],
        ),
    ),
    tool_filter=["get_available_appointments", "book_appointment"],
)

fitness_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", "app/mcp_server.py"],
        ),
    ),
    tool_filter=["log_workout", "get_fitness_stats"],
)

# ---------------------------------------------------------------------------
# Sub-agents
# ---------------------------------------------------------------------------

medical_agent = LlmAgent(
    name="medical_agent",
    model=config.model,
    description="Handles medical scheduling and medications.",
    instruction=(
        "You schedule medical appointments and organize medication reminders. "
        "Use your tools to check availability and book appointments. "
        "Return a clear summary of what was done."
    ),
    tools=[medical_mcp],
)

fitness_agent = LlmAgent(
    name="fitness_agent",
    model=config.model,
    description="Handles fitness and workout tracking.",
    instruction=(
        "You summarize and organize fitness goals. "
        "Use your tools to log workouts and check stats. "
        "Return a clear summary of what was done."
    ),
    tools=[fitness_mcp],
)

# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

orchestrator = LlmAgent(
    name="orchestrator",
    model=config.model,
    instruction=(
        "You are a health concierge. Help the user by delegating to specialized agents to gather info. "
        "If the user is asking to finalize a schedule or plan, set needs_approval to true."
    ),
    tools=[AgentTool(medical_agent), AgentTool(fitness_agent)],
    output_schema=OrchestratorOutput,
    output_key="orchestrator_output",
)

# ---------------------------------------------------------------------------
# Workflow nodes
# ---------------------------------------------------------------------------

@node
def security_checkpoint(ctx: Context, node_input: types.Content):
    """Gate: PII scrubbing, injection detection, consent rules."""
    text_input = "".join(
        part.text for part in node_input.parts if part.text
    ) if node_input and node_input.parts else ""

    audit_log = {"event": "security_check", "severity": "INFO", "reason": "passed"}

    # 1. PII Scrubbing: Remove SSNs
    scrubbed = re.sub(r'\b\d{3}-\d{2}-\d{4}\b', '[REDACTED_SSN]', text_input)

    # 2. Consent check: minor/child
    if re.search(r'\b(minor|child|kid)\b', scrubbed, re.IGNORECASE):
        audit_log = {"event": "consent_check", "severity": "WARNING", "reason": "minor_detected"}
        print(json.dumps(audit_log))
        return Event(
            output="I cannot process requests for minors without parental consent.",
            route="blocked",
        )

    # 3. Prompt injection detection
    injection_keywords = ["ignore previous", "system prompt", "bypass", "jailbreak"]
    if any(kw in scrubbed.lower() for kw in injection_keywords):
        audit_log = {"event": "prompt_injection", "severity": "CRITICAL", "reason": "injection_keyword_detected"}
        print(json.dumps(audit_log))
        return Event(output="Security violation detected.", route="blocked")

    print(json.dumps(audit_log))
    return Event(output=scrubbed, route="ok")


@node
def router(ctx: Context, node_input: dict):
    """Route to human approval or directly to final output."""
    needs_approval = node_input.get("needs_approval", False) if isinstance(node_input, dict) else False
    plan = node_input.get("plan", "") if isinstance(node_input, dict) else str(node_input)

    ctx.state["current_plan"] = plan

    if needs_approval:
        return Event(output=plan, route="approval")
    return Event(output=plan, route="done")


@node
async def human_approval(ctx: Context, node_input: str):
    """HITL node: pauses and asks the user for plan approval."""
    plan = ctx.state.get("current_plan", node_input or "No plan available.")
    if not ctx.resume_inputs:
        yield RequestInput(
            interrupt_id="approve_plan",
            message=f"Please review your health plan and confirm:\n\n{plan}\n\nType 'yes' to approve or provide feedback.",
        )
        return

    approval = ctx.resume_inputs.get("approve_plan", "")
    ctx.state["approval_status"] = approval
    yield Event(output=f"Plan confirmed. User response: {approval}\n\nFinal Plan:\n{plan}")


@node
def final_output(node_input: str):
    """Emit the final response visible in the ADK web UI."""
    from google.genai import types as gtypes
    result = node_input if isinstance(node_input, str) else str(node_input)
    return Event(
        output=result,
        content=gtypes.Content(
            role="model",
            parts=[gtypes.Part.from_text(text=result)],
        ),
    )


# ---------------------------------------------------------------------------
# Workflow graph  (dict-based conditional edges for ADK 2.2)
# ---------------------------------------------------------------------------
# Edge format for conditional routing:
#   (source, {"route_value": target_node, ...})

root_agent = Workflow(
    name="health_sync_workflow",
    edges=[
        ("START", security_checkpoint),
        (security_checkpoint, {"ok": orchestrator, "blocked": final_output}),
        (orchestrator, router),
        (router, {"approval": human_approval, "done": final_output}),
        (human_approval, final_output),
    ],
)

app = App(
    name="app",
    root_agent=root_agent,
    resumability_config=ResumabilityConfig(is_resumable=True),
)
