/**
 * Client-side SSE consumer + debate state reducer.
 *
 * Opens an EventSource against the orchestrator's stream endpoint,
 * accumulates events into a progressively-filling DebateResponse-
 * shaped object. The UI renders whatever's there; as more events
 * arrive, more of the debate is visible.
 */

import type {
  AssessmentOrWithdrawn,
  ClosingOrWithdrawn,
  DebateResponse,
  InvestorAssessment,
  InvestorId,
  PeerTurn,
  Verdict,
} from "./api";
import { ORCHESTRATOR_URL } from "./api";

export type InvestorLiveState =
  | "pending"
  | "thinking"
  | "opening_done"
  | "speaking"
  | "peer_done"
  | "closing"
  | "done"
  | "withdrew";

export interface DebateLiveState extends DebateResponse {
  live_phase: 0 | 1 | 2 | 3 | 4;
  live_investor_states: Record<InvestorId, InvestorLiveState>;
  live_peer_pair_active: [InvestorId, InvestorId] | null;
  live_complete: boolean;
  live_error: string | null;
}

export const INITIAL_STATE: DebateLiveState = {
  debate_id: "",
  status: "running",
  assessments: {},
  peer_debate_turns: [],
  closings: {},
  verdict: null,
  events: [],
  live_phase: 0,
  live_investor_states: {
    vera: "pending",
    hiro: "pending",
    mira: "pending",
    derek: "pending",
    priya: "pending",
  },
  live_peer_pair_active: null,
  live_complete: false,
  live_error: null,
};

interface EventEnvelope {
  event_type: string;
  timestamp?: string;
  debate_id?: string;
  [k: string]: unknown;
}

export function reduce(
  state: DebateLiveState,
  event: EventEnvelope,
): DebateLiveState {
  const next: DebateLiveState = { ...state, events: [...state.events, event] };

  switch (event.event_type) {
    case "debate_started": {
      if (event.debate_id) next.debate_id = event.debate_id as string;
      return next;
    }

    case "phase_started": {
      const p = event.phase as number;
      if (p >= 1 && p <= 4) next.live_phase = p as 1 | 2 | 3 | 4;
      return next;
    }

    case "investor_state": {
      const inv = event.investor_id as InvestorId;
      const s = event.state as InvestorLiveState;
      if (inv) {
        next.live_investor_states = { ...state.live_investor_states, [inv]: s };
      }
      return next;
    }

    case "investor_opening_complete": {
      const inv = event.investor_id as InvestorId;
      const a = event.assessment as InvestorAssessment;
      next.assessments = { ...state.assessments, [inv]: a as AssessmentOrWithdrawn };
      return next;
    }

    case "investor_withdrew": {
      const inv = event.investor_id as InvestorId;
      next.assessments = {
        ...state.assessments,
        [inv]: { status: "withdrew", error: (event.reason as string) || "unknown" },
      };
      return next;
    }

    case "peer_pair_started": {
      const i = event.initiator as InvestorId;
      const t = event.target as InvestorId;
      next.live_peer_pair_active = [i, t];
      return next;
    }

    case "peer_pair_complete": {
      next.live_peer_pair_active = null;
      return next;
    }

    case "peer_turn_complete": {
      const turn = event.turn as PeerTurn;
      next.peer_debate_turns = [...state.peer_debate_turns, turn];
      return next;
    }

    case "investor_closing_complete": {
      const inv = event.investor_id as InvestorId;
      const c = event.closing as ClosingOrWithdrawn;
      next.closings = { ...state.closings, [inv]: c };
      return next;
    }

    case "verdict_ready": {
      next.verdict = event.verdict as Verdict;
      return next;
    }

    case "verdict_failed": {
      next.verdict = { status: "failed", error: (event.error as string) || "unknown" };
      return next;
    }

    case "debate_complete": {
      next.status = "completed";
      next.live_complete = true;
      return next;
    }

    case "debate_failed": {
      next.status = "failed";
      next.live_complete = true;
      next.live_error = (event.reason as string) || "unknown";
      return next;
    }

    default:
      return next;
  }
}

export function openDebateStream(
  debateId: string,
  onEvent: (e: EventEnvelope) => void,
  onError: (err: Event) => void,
): () => void {
  const url = `${ORCHESTRATOR_URL}/api/debates/${debateId}/stream`;
  const es = new EventSource(url);

  // We register listeners for every named event type we expect. A default
  // `message` handler catches anything without an event: header.
  const EVENTS = [
    "debate_started",
    "phase_started",
    "phase_complete",
    "investor_state",
    "investor_opening_complete",
    "investor_withdrew",
    "peer_pairs_selected",
    "peer_pair_started",
    "peer_pair_complete",
    "peer_turn_complete",
    "investor_closing_complete",
    "verdict_ready",
    "verdict_failed",
    "debate_complete",
    "debate_failed",
    "_stream_closed",
  ];

  for (const kind of EVENTS) {
    es.addEventListener(kind, (ev: MessageEvent) => {
      try {
        const data = JSON.parse(ev.data);
        if (kind === "_stream_closed") {
          es.close();
          return;
        }
        onEvent({ ...data, event_type: kind });
      } catch {
        // malformed payload — ignore
      }
    });
  }

  es.onerror = (err) => {
    onError(err);
  };

  return () => es.close();
}
