"""Working graph wiring; member-owned agent entry points are explicit stubs."""

import json
from importlib import import_module

from langgraph.graph import END, START, StateGraph
from pydantic import TypeAdapter

from app.core.errors import AppError
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate

NODE_PATHS = {
    "fleet": "app.modules.fleet.agent",
    "planner": "app.modules.investigation.planner",
    "investigator": "app.modules.investigation.investigator",
    "risk": "app.modules.risk.agent",
    "economics": "app.modules.economics.agent",
    "decision": "app.modules.decision.agent",
}
UPDATE_ADAPTER = TypeAdapter(NodeUpdate)


def validate_update(state: AgentState, patch: NodeUpdate) -> NodeUpdate:
    if not isinstance(patch, dict) or set(patch) - set(NodeUpdate.__annotations__):
        raise ValueError("Unknown or invalid agent state update")
    patch = UPDATE_ADAPTER.validate_python(patch)
    selection = patch.get("selection")
    if selection and (selection.robot_id, selection.joint_id) not in {
        (joint.robot_id, joint.joint_id) for joint in state["fleet"].joints
    }:
        raise ValueError("Selected joint is not in observed fleet")
    known = {item.id for item in state["evidence"] + patch.get("evidence", [])}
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

    for name, path in NODE_PATHS.items():

        async def invoke(state: AgentState, node=name, module_path=path):
            runtime.emit(node, "agent_started", f"Started {node} role.")
            patch = validate_update(state, await import_module(module_path).run(state, runtime))
            event = runtime.emit(node, "agent_completed", f"Completed {node} role.")
            # Runtime owns monotonic event numbering; agents must use runtime.emit.
            patch["events"] = [event]
            return patch

        graph.add_node(name, invoke)

    async def tools(state: AgentState):
        evidence, patch = [], {}
        if not state["requested_tests"]:
            raise AppError("missing_tests", "Planner did not request any numerical checks.", 422)
        fingerprints = set()
        for request in state["requested_tests"]:
            signature = json.dumps(request.model_dump(exclude={"reason"}), sort_keys=True)
            if signature in fingerprints:
                raise AppError("duplicate_test", "Planner requested an identical test twice.", 422)
            fingerprints.add(signature)
            result = await runtime.run_tool(request, state)
            evidence.append(result.evidence)
        patch.update(
            evidence=evidence,
            requested_tests=[],
            investigation_round=state["investigation_round"] + 1,
        )
        return patch

    def route(state: AgentState):
        if state["investigation_complete"]:
            return "risk"
        if state["investigation_round"] <= state["budgets"].max_followup_rounds:
            return "planner"
        raise AppError(
            "insufficient_evidence", "Follow-up limit reached with unresolved evidence.", 409
        )

    graph.add_node("tools", tools)
    graph.add_edge(START, "fleet")
    graph.add_edge("fleet", "planner")
    graph.add_edge("planner", "tools")
    graph.add_edge("tools", "investigator")
    graph.add_conditional_edges("investigator", route, {"risk": "risk", "planner": "planner"})
    graph.add_edge("risk", "economics")
    graph.add_edge("economics", "decision")
    graph.add_edge("decision", END)
    return graph.compile()
