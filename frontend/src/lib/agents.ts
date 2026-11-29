/** Derives the live agent pipeline from the recorded workflow events. Display only. */
import type { Case, Event } from '../api/client'

export type NodeId = 'fleet' | 'planner' | 'tools' | 'investigator' | 'risk' | 'economics' | 'decision' | 'policy' | 'single'
export type NodeState = 'idle' | 'active' | 'done' | 'error'

export interface AgentInfo { name: string; role: string; mark: string; working: string }

export const AGENTS: Record<NodeId, AgentInfo> = {
  fleet: { name: 'Fleet scout', role: 'Agent 1', mark: '1', working: 'screening every joint for unusual readings' },
  planner: { name: 'Test planner', role: 'Agent 2', mark: '2', working: 'choosing which numerical checks to run' },
  tools: { name: 'Sensor tools', role: 'Numerical code', mark: '∑', working: 'running numerical checks' },
  investigator: { name: 'Investigator', role: 'Agent 3', mark: '3', working: 'weighing every diagnosis against the evidence' },
  risk: { name: 'Risk forecaster', role: 'Agent 4', mark: '4', working: 'projecting the stress trend forward' },
  economics: { name: 'Cost analyst', role: 'Agent 5', mark: '5', working: 'comparing the cost of each maintenance action' },
  decision: { name: 'Decision maker', role: 'Agent 6', mark: '6', working: 'drafting a recommendation with cited evidence' },
  policy: { name: 'Safety gate', role: 'Fixed rules', mark: '§', working: 'checking the proposal against the safety rules' },
  single: { name: 'General agent', role: 'Single agent', mark: 'A', working: 'deciding its next step' },
}

export const PIPELINES: Record<Case['system'], NodeId[]> = {
  multi: ['fleet', 'planner', 'tools', 'investigator', 'risk', 'economics', 'decision', 'policy'],
  single: ['single', 'tools', 'policy'],
}

/** Event types the workflow emits in normal operation; any other agent event is a failure code. */
const KNOWN = new Set([
  'agent_started', 'agent_completed', 'model_response', 'transition', 'selection', 'test_plan', 'assessment',
  'forecast_interpreted', 'costs_interpreted', 'proposal', 'safety_reviewed', 'tool_requested', 'tool_completed',
  'plan_normalized', 'assessment_normalized', 'step_normalized', 'request_retry', 'case_started', 'case_finished',
])
export const isFailure = (event: Event) => !KNOWN.has(event.event_type)

/** The pipeline node an event belongs to; workflow-level system events have none. */
export function nodeOf(event: Event): NodeId | null {
  if (event.event_type === 'tool_requested' || event.event_type === 'tool_completed') return 'tools'
  const base = event.agent.replace(/_interpretation$/, '')
  return base in AGENTS ? (base as NodeId) : null
}

/** The role that owns an event: tool calls belong to the agent that requested them. */
export function roleOf(event: Event): NodeId | null {
  const base = event.agent.replace(/_interpretation$/, '')
  return base in AGENTS ? (base as NodeId) : null
}

export const requestedTool = (event: Event) => /Requested (\w+)/.exec(event.summary)?.[1] ?? null

export interface NodeView { state: NodeState; visits: number }
export interface Stage {
  nodes: Record<NodeId, NodeView>
  active: NodeId | null
  tool: string | null
  followups: number
  modelCalls: number
  toolCalls: number
  startedAt: number | null
  lastAt: number | null
  finished: boolean
}

export function deriveStage(events: Event[], system: Case['system']): Stage {
  const nodes = Object.fromEntries(
    PIPELINES[system].map(id => [id, { state: 'idle', visits: 0 }]),
  ) as Record<NodeId, NodeView>
  const stage: Stage = { nodes, active: null, tool: null, followups: 0, modelCalls: 0, toolCalls: 0, startedAt: null, lastAt: null, finished: false }
  const activate = (id: NodeId) => {
    if (!nodes[id]) return
    const previous = stage.active
    if (previous && previous !== id && nodes[previous].state === 'active') nodes[previous].state = 'done'
    stage.active = id
    nodes[id].state = 'active'
  }
  for (const event of events) {
    const at = Date.parse(event.timestamp ?? '')
    if (Number.isFinite(at)) {
      stage.startedAt ??= at
      stage.lastAt = at
    }
    if (event.event_type === 'case_finished') {
      stage.finished = true
      continue
    }
    const id = nodeOf(event)
    if (!id || !nodes[id]) continue
    switch (event.event_type) {
      case 'agent_started':
        activate(id)
        nodes[id].visits += 1
        break
      case 'model_response':
        stage.modelCalls += 1
        activate(id)
        break
      case 'tool_requested':
        activate('tools')
        stage.tool = requestedTool(event)
        break
      case 'tool_completed': {
        stage.toolCalls += 1
        stage.tool = null
        // Planned checks run back to back; any other role resumes reasoning after its tool.
        const role = roleOf(event)
        if (role && role !== 'planner') activate(role)
        break
      }
      case 'agent_completed':
        nodes[id].state = 'done'
        if (stage.active === id) stage.active = null
        break
      case 'transition':
        if (id === 'tools') {
          nodes.tools.state = 'done'
          if (stage.active === 'tools') stage.active = null
        }
        break
      case 'safety_reviewed':
        activate('policy')
        nodes.policy.state = 'done'
        nodes.policy.visits += 1
        stage.active = null
        break
      default:
        if (isFailure(event)) nodes[id].state = 'error'
    }
  }
  if (stage.finished) {
    for (const view of Object.values(nodes)) if (view.state === 'active') view.state = 'done'
    stage.active = null
    stage.tool = null
  }
  stage.followups = system === 'multi' ? Math.max(0, nodes.planner.visits - 1) : 0
  return stage
}

/**
 * Evidence handles in collection order (E1, E2, ...), the same order the agents cite.
 * Tool events give them live; stored evidence fills any gap.
 */
export function evidenceRefs(events: Event[], current: Case | null): Map<string, string> {
  const ids: string[] = []
  for (const event of events) {
    if (event.event_type === 'tool_completed') ids.push(...(event.evidence_ids ?? []))
  }
  const selection = current?.selection
  for (const item of current?.evidence ?? []) {
    if (selection && (item.robot_id !== selection.robot_id || item.joint_id !== selection.joint_id)) continue
    if (item.id) ids.push(item.id)
  }
  const refs = new Map<string, string>()
  for (const id of ids) if (!refs.has(id)) refs.set(id, `E${refs.size + 1}`)
  return refs
}
