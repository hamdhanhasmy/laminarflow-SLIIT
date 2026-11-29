"""Sequential six-role workflow over the frozen state and agent interfaces."""

from importlib import import_module

from langgraph.graph import END, START, StateGraph
from pydantic import TypeAdapter

from app.core.contracts import Evidence
from app.core.errors import AppError, BudgetExceeded
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate
from app.modules.investigation.checks import unused_sensor_tools, validate_requests
from app.modules.orchestration.execution import execute_test, record_failure, remaining_tools

NODE_PATHS = {
    "fleet": "app.modules.fleet.agent",
    "planner": "app.modules.investigation.planner",
    "investigator": "app.modules.investigation.investigator",
    "risk": "app.modules.risk.agent",
    "economics": "app.modules.economics.agent",
    "decision": "app.modules.decision.agent",
}
UPDATE_ADAPTER = TypeAdapter(NodeUpdate)
NEXT_STEP = {
    "fleet": "Selected a joint; plan the initial sensor checks.",
    "planner": "Validated the plan; execute its numerical checks in order.",
    "risk": "Forecast recorded; compare maintenance costs.",
    "economics": "Action costs recorded; prepare a recommendation.",
    "decision": "Proposal recorded; apply the external safety policy.",
}


def validate_update(state: AgentState, patch: NodeUpdate) -> NodeUpdate:
    if not isinstance(patch, dict) or set(patch) - set(NodeUpdate.__annotations__):
        raise ValueError("Unknown or invalid agent state update")
    patch = UPDATE_ADAPTER.validate_python(patch)
    selection = patch.get("selection")
    observed = {(joint.robot_id, joint.joint_id) for joint in state["fleet"].joints}
    if selection and (selection.robot_id, selection.joint_id) not in observed:
        raise ValueError("Selected joint is not in observed fleet")
    known = {item.id for item in state["evidence"]}
    for item in patch.get("evidence", []):
        if item.id in known or (item.robot_id, item.joint_id) not in observed:
            raise ValueError("New evidence must have a unique ID and observed joint")
        known.add(item.id)
    if any(
        (test.robot_id, test.joint_id) not in observed for test in patch.get("requested_tests", [])
    ):
        raise ValueError("Requested joint is not in observed fleet")
    references = []
    for hypothesis in patch.get("hypotheses", []):
        references.extend(
            hypothesis.supporting_evidence_ids + hypothesis.contradicting_evidence_ids
        )
    for field in ("risk", "proposal", "recommendation"):
        item = patch.get(field)
        if item:
            references.extend(item.evidence_ids)
    if not set(references).issubset(known):
        raise ValueError("Agent cited evidence that has not been collected")
    return patch


def build_graph(runtime: AgentRuntime):
    graph = StateGraph(AgentState)

    def new_events(state: AgentState):
        after_seq = state["events"][-1].seq if state["events"] else 0
        return [event for event in runtime.events if event.seq > after_seq]

    def investigator_transition(state: AgentState, patch: NodeUpdate) -> str:
        if patch.get("investigation_complete"):
            return "Evidence is sufficient for a risk forecast."
        if state["investigation_round"] > state["budgets"].max_followup_rounds:
            error = AppError(
                "insufficient_evidence", "Follow-up limit reached with unresolved evidence.", 409
            )
        elif not remaining_tools(state, runtime):
            error = BudgetExceeded("tool-call")
        elif not unused_sensor_tools(state):
            error = AppError(
                "insufficient_evidence", "No new sensor check remains for this joint.", 409
            )
        else:
            return "Evidence remains unresolved; return to planning for a follow-up."
        patch["errors"] = state["errors"] + [record_failure(runtime, "investigator", error)]
        return "Investigation ended with unresolved evidence; request human review."

    for name, path in NODE_PATHS.items():

        async def invoke(state: AgentState, node=name, module_path=path):
            runtime.emit(node, "agent_started", f"Started {node} role.")
            patch = validate_update(state, await import_module(module_path).run(state, runtime))
            if {"events", "safety", "recommendation", "investigation_round"} & patch.keys():
                raise ValueError("Agent attempted to write workflow-owned state")
            runtime.emit(node, "agent_completed", f"Completed {node} role.")
            summary = (
                investigator_transition(state, patch) if node == "investigator" else NEXT_STEP[node]
            )
            runtime.emit(node, "transition", summary)
            patch["events"] = new_events(state)
            return patch

        graph.add_node(name, invoke)

    async def tools(state: AgentState) -> NodeUpdate:
        evidence: list[Evidence] = []
        patch: NodeUpdate = {"evidence": evidence, "requested_tests": []}
        try:
            if not state["requested_tests"]:
                raise AppError(
                    "missing_tests", "Planner did not request any numerical checks.", 422
                )
            validate_requests(
                state, state["requested_tests"], "planner", remaining_tools(state, runtime)
            )
            for request in state["requested_tests"]:
                context = {**state, "evidence": state["evidence"] + evidence}
                result = await execute_test(context, runtime, "planner", request)
                evidence.append(result.evidence)
        except Exception as error:
            patch["errors"] = state["errors"] + [record_failure(runtime, "tools", error)]
            runtime.emit("tools", "transition", "Tool execution stopped; request human review.")
        else:
            patch["investigation_round"] = state["investigation_round"] + 1
            runtime.emit(
                "tools",
                "transition",
                "Checks completed; assess the new evidence.",
                [item.id for item in evidence],
            )
        patch["events"] = new_events(state)
        return patch

    def after_tools(state: AgentState):
        return END if state["errors"] else "investigator"

    def after_investigation(state: AgentState):
        if state["errors"]:
            return END
        return "risk" if state["investigation_complete"] else "planner"

    graph.add_node("tools", tools)
    graph.add_edge(START, "fleet")
    graph.add_edge("fleet", "planner")
    graph.add_edge("planner", "tools")
    graph.add_conditional_edges("tools", after_tools, ["investigator", END])
    graph.add_conditional_edges("investigator", after_investigation, ["risk", "planner", END])
    graph.add_edge("risk", "economics")
    graph.add_edge("economics", "decision")
    graph.add_edge("decision", END)
    return graph.compile()
