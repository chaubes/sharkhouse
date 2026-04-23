"use client";

import { useEffect, useReducer, useRef, useState } from "react";
import Link from "next/link";
import {
  FRAMEWORK_COLOUR,
  INVESTOR_ARCHETYPES,
  INVESTOR_FRAMEWORK,
  INVESTOR_NAMES,
  PERSONA_BORDER,
  PERSONA_TEXT,
  isAssessment,
  isClosing,
  type InvestorId,
} from "@/lib/api";
import {
  INITIAL_STATE,
  openDebateStream,
  reduce,
  type DebateLiveState,
  type InvestorLiveState,
} from "@/lib/stream";
import { InvestorOpening } from "@/components/InvestorOpening";
import { PeerTurnCard } from "@/components/PeerTurn";
import { ClosingStatementCard } from "@/components/ClosingStatement";
import { VerdictPanel } from "@/components/VerdictPanel";

const INVESTORS: InvestorId[] = ["vera", "hiro", "mira", "derek", "priya"];

type Action =
  | { type: "event"; event: Parameters<typeof reduce>[1] }
  | { type: "error"; message: string };

function debateReducer(state: DebateLiveState, action: Action): DebateLiveState {
  if (action.type === "error") {
    return { ...state, live_error: action.message, live_complete: true };
  }
  return reduce(state, action.event);
}

export default function DebatePage({ params }: { params: Promise<{ id: string }> }) {
  const [debateId, setDebateId] = useState<string | null>(null);
  const [state, dispatch] = useReducer(debateReducer, INITIAL_STATE);
  // If the debate turns out to have already been complete at page-load
  // (permalink reload), skip typewriter animations — replaying a 90-second
  // type-out for a finished debate is not the vibe. Detect via wall-clock:
  // if `debate_complete` lands within ~1.2s of mount, it's a reload.
  const mountTimeRef = useRef<number>(0);
  const [instant, setInstant] = useState(false);

  useEffect(() => {
    mountTimeRef.current = performance.now();
  }, []);

  useEffect(() => {
    if (state.live_complete && !instant) {
      if (performance.now() - mountTimeRef.current < 1200) {
        setInstant(true);
      }
    }
  }, [state.live_complete, instant]);

  useEffect(() => {
    params.then((p) => setDebateId(p.id));
  }, [params]);

  useEffect(() => {
    if (!debateId) return;
    const close = openDebateStream(
      debateId,
      (event) => dispatch({ type: "event", event }),
      () => {
        // EventSource auto-retries on transient errors; only surface
        // if the stream definitively errors before completion. For v1,
        // we just log silently and let the user decide if nothing shows up.
      },
    );
    return close;
  }, [debateId]);

  if (state.live_error) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-16 text-center">
        <h1 className="text-2xl font-semibold text-rose-400 mb-2">Debate failed</h1>
        <p className="text-slate-500 mb-6">{state.live_error}</p>
        <Link href="/pitch" className="text-amber-400 hover:underline">
          ← try another pitch
        </Link>
      </div>
    );
  }

  const phaseNum = state.live_phase;
  const anyOpening = Object.values(state.assessments).length > 0;
  const anyClosing = Object.values(state.closings).length > 0;

  return (
    <div className="max-w-6xl mx-auto px-6 py-10">
      <header className="mb-8">
        <div className="flex items-baseline justify-between mb-2">
          <h1 className="text-2xl font-semibold">Debate</h1>
          <span className="text-xs text-slate-500 font-mono">{debateId}</span>
        </div>
        <PhaseIndicator phase={phaseNum} complete={state.live_complete} />
      </header>

      <InvestorLiveBar state={state} />

      {(phaseNum >= 1 || anyOpening) && (
        <section className="mt-10">
          <PhaseHeader number={1} label="Opening Assessments" active={phaseNum === 1} />
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {INVESTORS.map((id, i) => {
              const assessment = state.assessments[id];
              const investorState = state.live_investor_states[id];
              if (assessment !== undefined) {
                return (
                  <InvestorOpening
                    key={id}
                    investorId={id}
                    assessment={assessment}
                    index={i}
                    instant={instant}
                  />
                );
              }
              return (
                <ThinkingCard key={id} investorId={id} state={investorState} />
              );
            })}
          </div>
        </section>
      )}

      {(phaseNum >= 2 || state.peer_debate_turns.length > 0) && (
        <section className="mt-10">
          <PhaseHeader number={2} label="Peer Debate" active={phaseNum === 2} />
          {state.peer_debate_turns.length === 0 && phaseNum === 2 && (
            <div className="border border-slate-700/50 bg-slate-900/40 rounded-lg p-5 text-sm text-slate-500 italic animate-pulse">
              the sharks are pairing off…
            </div>
          )}
          <div className="space-y-3">
            {state.peer_debate_turns.map((t, i) => (
              <PeerTurnCard key={i} turn={t} index={i} instant={instant} />
            ))}
          </div>
          {state.live_peer_pair_active && (
            <div className="mt-3 text-xs text-slate-500 italic">
              <span className={PERSONA_TEXT[state.live_peer_pair_active[0]]}>
                {INVESTOR_NAMES[state.live_peer_pair_active[0]]}
              </span>
              {" × "}
              <span className={PERSONA_TEXT[state.live_peer_pair_active[1]]}>
                {INVESTOR_NAMES[state.live_peer_pair_active[1]]}
              </span>{" "}
              trading turns…
            </div>
          )}
        </section>
      )}

      {(phaseNum >= 3 || anyClosing) && (
        <section className="mt-10">
          <PhaseHeader number={3} label="Closing Statements" active={phaseNum === 3} />
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {INVESTORS.map((id, i) => {
              const closing = state.closings[id];
              const opening = state.assessments[id];
              const investorState = state.live_investor_states[id];
              if (closing !== undefined) {
                return (
                  <ClosingStatementCard
                    key={id}
                    investorId={id}
                    closing={closing}
                    openingPosition={
                      opening && isAssessment(opening) ? opening.position : undefined
                    }
                    index={i}
                    instant={instant}
                  />
                );
              }
              return (
                <ThinkingCard
                  key={id}
                  investorId={id}
                  state={investorState}
                  label="preparing closing…"
                />
              );
            })}
          </div>
        </section>
      )}

      {(phaseNum === 4 || state.verdict) && (
        <section className="mt-10">
          <PhaseHeader number={4} label="Verdict" active={phaseNum === 4} tone="amber" />
          {state.verdict ? (
            <VerdictPanel verdict={state.verdict} />
          ) : (
            <div className="border border-amber-500/30 bg-amber-500/5 rounded-lg p-6 text-sm text-amber-200/70 italic animate-pulse">
              The Chair is synthesising…
            </div>
          )}
        </section>
      )}

      {state.live_complete && (
        <div className="mt-12 pt-6 border-t border-slate-800/60 flex justify-between items-center">
          <Link href="/pitch" className="text-sm text-amber-400 hover:underline">
            ← pitch another company
          </Link>
          <button
            type="button"
            onClick={() => navigator.clipboard.writeText(window.location.href)}
            className="text-xs text-slate-500 hover:text-slate-300"
          >
            copy permalink
          </button>
        </div>
      )}
    </div>
  );
}

// ---------- sub-components ----------

function PhaseIndicator({ phase, complete }: { phase: number; complete: boolean }) {
  const phases = [
    { n: 1, label: "openings" },
    { n: 2, label: "peer debate" },
    { n: 3, label: "closings" },
    { n: 4, label: "verdict" },
  ];
  return (
    <div className="flex items-center gap-2 text-xs font-mono">
      {phases.map((p, i) => {
        const done = phase > p.n || complete;
        const active = phase === p.n && !complete;
        return (
          <span key={p.n} className="flex items-center gap-2">
            <span className={done ? "text-emerald-400" : active ? "text-amber-400" : "text-slate-600"}>
              {done ? "●" : active ? "◐" : "○"} {p.label}
            </span>
            {i < phases.length - 1 && (
              <span className={done ? "text-slate-600" : "text-slate-700"}>·</span>
            )}
          </span>
        );
      })}
    </div>
  );
}

function PhaseHeader({
  number,
  label,
  active = false,
  tone = "cyan",
}: {
  number: number;
  label: string;
  active?: boolean;
  tone?: "cyan" | "amber";
}) {
  const base = tone === "amber" ? "text-amber-400" : "text-cyan-400";
  const pulse = active ? "animate-pulse" : "";
  return (
    <div className="flex items-center gap-3 mb-4">
      <span className={`font-mono text-xs ${base} ${pulse}`}>Phase {number}</span>
      <span className={`text-sm font-semibold ${base}`}>{label}</span>
      <div className="flex-1 border-t border-slate-800/60 ml-2" />
    </div>
  );
}

const STATE_LABEL: Record<InvestorLiveState, { label: string; cls: string }> = {
  pending: { label: "waiting", cls: "text-slate-600" },
  thinking: { label: "thinking", cls: "text-amber-300 animate-pulse" },
  opening_done: { label: "opening done", cls: "text-emerald-400" },
  speaking: { label: "speaking", cls: "text-rose-300 animate-pulse" },
  peer_done: { label: "peer done", cls: "text-emerald-400" },
  closing: { label: "closing", cls: "text-amber-300 animate-pulse" },
  done: { label: "done", cls: "text-emerald-400" },
  withdrew: { label: "withdrew", cls: "text-slate-600" },
};

function InvestorLiveBar({ state }: { state: DebateLiveState }) {
  return (
    <div className="sticky top-0 z-10 bg-slate-950/80 backdrop-blur-sm border border-slate-800/60 rounded-lg p-3 flex flex-wrap gap-3">
      {INVESTORS.map((id) => {
        const live = state.live_investor_states[id];
        const label = STATE_LABEL[live];
        const isActive = state.live_peer_pair_active?.includes(id);
        const verdictHint = verdictOf(state, id);
        const fmwk = INVESTOR_FRAMEWORK[id];
        const fmwkCls =
          FRAMEWORK_COLOUR[fmwk] ||
          "text-slate-400 bg-slate-800/40 border-slate-700/40";
        return (
          <div
            key={id}
            className={`flex flex-col gap-1 px-3 py-1.5 rounded border ${
              isActive ? `${PERSONA_BORDER[id]} bg-slate-900/60` : "border-slate-800/50"
            } transition`}
          >
            <div className="flex items-center gap-2">
              <span className={`font-semibold text-sm ${PERSONA_TEXT[id]}`}>
                {INVESTOR_NAMES[id]}
              </span>
              <span className={`text-xs ${label.cls}`}>{label.label}</span>
              {verdictHint && (
                <span className="text-xs text-slate-500">· {verdictHint}</span>
              )}
            </div>
            <span
              className={`text-[10px] w-fit px-1.5 py-0.5 rounded border font-mono ${fmwkCls}`}
              title={`Built on ${fmwk}`}
            >
              {fmwk}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function verdictOf(state: DebateLiveState, id: InvestorId): string {
  const c = state.closings[id];
  if (c && isClosing(c)) return c.final_position;
  const a = state.assessments[id];
  if (a && isAssessment(a)) return a.position;
  return "";
}

function ThinkingCard({
  investorId,
  state,
  label = "thinking…",
}: {
  investorId: InvestorId;
  state: InvestorLiveState;
  label?: string;
}) {
  const cls =
    state === "withdrew"
      ? "opacity-50"
      : ["pending", "thinking", "closing", "speaking"].includes(state)
        ? "animate-pulse"
        : "";
  const text =
    state === "withdrew"
      ? "withdrew"
      : state === "pending"
        ? "waiting…"
        : label;
  return (
    <div
      className={`border ${PERSONA_BORDER[investorId]} bg-slate-900/20 rounded-lg p-5 ${cls}`}
    >
      <div className="flex items-baseline justify-between mb-3">
        <div>
          <div className={`font-semibold ${PERSONA_TEXT[investorId]}`}>
            {INVESTOR_NAMES[investorId]}
          </div>
          <div className="text-xs text-slate-500 flex items-center gap-2">
            <span>{INVESTOR_ARCHETYPES[investorId]}</span>
            <ThinkingFrameworkTag investorId={investorId} />
          </div>
        </div>
        <span className="text-xs text-slate-600 italic">{text}</span>
      </div>
      <div className="space-y-2">
        <div className="h-3 bg-slate-800/60 rounded w-5/6" />
        <div className="h-3 bg-slate-800/60 rounded w-4/6" />
        <div className="h-3 bg-slate-800/60 rounded w-3/6" />
      </div>
    </div>
  );
}

function ThinkingFrameworkTag({ investorId }: { investorId: InvestorId }) {
  const fmwk = INVESTOR_FRAMEWORK[investorId];
  const cls = FRAMEWORK_COLOUR[fmwk] || "text-slate-400 bg-slate-800/40 border-slate-700/40";
  return (
    <span
      className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${cls}`}
      title={`Built on ${fmwk}`}
    >
      {fmwk}
    </span>
  );
}
