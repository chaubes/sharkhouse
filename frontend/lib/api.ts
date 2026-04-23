/**
 * Typed HTTP client for the sharkhouse orchestrator.
 *
 * Runs entirely client-side (React Client Components). The orchestrator URL
 * is exposed via NEXT_PUBLIC_ORCHESTRATOR_URL so the browser knows where
 * to POST.
 */

export const ORCHESTRATOR_URL =
  process.env.NEXT_PUBLIC_ORCHESTRATOR_URL || "http://localhost:8000";

// ---------- shared protocol types (mirror sharkhouse_core.models) ----------

export type InvestorId = "vera" | "hiro" | "mira" | "derek" | "priya";
export type Position = "invest" | "pass" | "revise";
export type PositionChange = "hold" | "soften" | "harden" | "flip";

export interface InvestorAssessment {
  investor_id: InvestorId;
  position: Position;
  confidence: number;
  top_concerns: string[];
  top_strengths: string[];
  reasoning: string;
}

export interface InvestorChallenge {
  challenger_id: InvestorId;
  target_id: InvestorId;
  attack_points: string[];
  narrative: string;
}

export interface InvestorResponse {
  responder_id: InvestorId;
  responding_to: InvestorId;
  turn_number: number;
  position_change: PositionChange;
  narrative: string;
}

export type PeerTurn = InvestorChallenge | InvestorResponse;

export interface ClosingStatement {
  investor_id: InvestorId;
  final_position: Position;
  confidence: number;
  final_confidence_delta: number;
  narrative: string;
}

export interface Verdict {
  verdict: Position;
  consensus_strength: number;
  summary: string;
  per_investor: ClosingStatement[];
  notable_moments: string[];
  shareable_headline: string;
}

export interface WithdrawnInvestor {
  status: "withdrew";
  error: string;
}

export type AssessmentOrWithdrawn = InvestorAssessment | WithdrawnInvestor;
export type ClosingOrWithdrawn = ClosingStatement | WithdrawnInvestor;

export interface DebateResponse {
  debate_id: string;
  status: "running" | "completed" | "failed";
  assessments: Record<string, AssessmentOrWithdrawn>;
  peer_debate_turns: PeerTurn[];
  closings: Record<string, ClosingOrWithdrawn>;
  verdict: Verdict | null | { status: "failed"; error: string };
  events: unknown[];
}

// ---------- helpers ----------

export function isAssessment(v: AssessmentOrWithdrawn | undefined): v is InvestorAssessment {
  return !!v && (v as InvestorAssessment).position !== undefined;
}

export function isClosing(v: ClosingOrWithdrawn | undefined): v is ClosingStatement {
  return !!v && (v as ClosingStatement).final_position !== undefined;
}

export function isVerdict(v: DebateResponse["verdict"]): v is Verdict {
  return !!v && (v as Verdict).verdict !== undefined;
}

export function isChallenge(t: PeerTurn): t is InvestorChallenge {
  return (t as InvestorChallenge).attack_points !== undefined;
}

// ---------- guardrail responses ----------

export interface GuardrailRejection {
  verdict: "reject" | "needs_pii_confirmation";
  reasons: string[];
  redacted_pitch?: string | null;
  pii_findings?: Record<string, number>;
  moderation_categories?: string[];
}

export class GuardrailError extends Error {
  detail: GuardrailRejection;
  constructor(detail: GuardrailRejection) {
    super(detail.reasons.join(" "));
    this.name = "GuardrailError";
    this.detail = detail;
  }
}

// ---------- API ----------

export interface SubmitPitchAccepted {
  debate_id: string;
  status: "running";
  stream_url: string;
  snapshot_url: string;
}

export async function submitPitch(input: {
  pitch: string;
  title?: string;
  confirmed_redacted?: boolean;
}): Promise<SubmitPitchAccepted> {
  const r = await fetch(`${ORCHESTRATOR_URL}/api/pitches`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (r.status === 400 || r.status === 422) {
    // Guardrail rejection / needs_pii_confirmation. Surface as a typed
    // error so the form can render the right UI.
    const body = await r.json().catch(() => ({}));
    const detail = (body?.detail || body) as GuardrailRejection;
    if (
      detail &&
      (detail.verdict === "reject" || detail.verdict === "needs_pii_confirmation")
    ) {
      throw new GuardrailError(detail);
    }
  }
  if (!r.ok) {
    const text = await r.text();
    throw new Error(`HTTP ${r.status}: ${text || r.statusText}`);
  }
  // Accepted (202) — returns { debate_id, status, stream_url, snapshot_url }
  return r.json();
}

export async function getDebate(debateId: string): Promise<DebateResponse> {
  const r = await fetch(`${ORCHESTRATOR_URL}/api/debates/${debateId}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

// ---------- presentation helpers ----------

export const INVESTOR_NAMES: Record<InvestorId, string> = {
  vera: "Vera",
  hiro: "Hiro",
  mira: "Mira",
  derek: "Derek",
  priya: "Priya",
};

export const INVESTOR_ARCHETYPES: Record<InvestorId, string> = {
  vera: "The YC Believer",
  hiro: "The Deep-Tech Skeptic",
  mira: "The Distribution Hawk",
  derek: "The Contrarian Grump",
  priya: "The Mission Investor",
};

export const INVESTOR_FRAMEWORK: Record<InvestorId, string> = {
  vera: "OpenAI SDK",
  hiro: "LangGraph",
  mira: "OpenAI SDK",
  derek: "Google ADK",
  priya: "OpenAI SDK",
};

export const FRAMEWORK_COLOUR: Record<string, string> = {
  "OpenAI SDK": "text-emerald-400/80 bg-emerald-500/10 border-emerald-500/20",
  LangGraph: "text-sky-400/90 bg-sky-500/10 border-sky-500/20",
  "Google ADK": "text-fuchsia-400/90 bg-fuchsia-500/10 border-fuchsia-500/20",
};

export const POSITION_COLOURS: Record<Position, string> = {
  invest: "text-emerald-400 bg-emerald-500/10 border-emerald-500/30",
  pass: "text-rose-400 bg-rose-500/10 border-rose-500/30",
  revise: "text-amber-400 bg-amber-500/10 border-amber-500/30",
};

export const PERSONA_BORDER: Record<InvestorId, string> = {
  vera: "border-vera/40",
  hiro: "border-hiro/40",
  mira: "border-mira/40",
  derek: "border-derek/40",
  priya: "border-priya/40",
};

export const PERSONA_TEXT: Record<InvestorId, string> = {
  vera: "text-vera",
  hiro: "text-hiro",
  mira: "text-mira",
  derek: "text-derek",
  priya: "text-priya",
};
