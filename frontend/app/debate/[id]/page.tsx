"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  getDebate,
  isAssessment,
  type DebateResponse,
  type InvestorId,
} from "@/lib/api";
import { InvestorOpening } from "@/components/InvestorOpening";
import { PeerTurnCard } from "@/components/PeerTurn";
import { ClosingStatementCard } from "@/components/ClosingStatement";
import { VerdictPanel } from "@/components/VerdictPanel";

const INVESTORS: InvestorId[] = ["vera", "hiro", "mira", "derek", "priya"];

export default function DebatePage({ params }: { params: Promise<{ id: string }> }) {
  const [debateId, setDebateId] = useState<string | null>(null);
  const [debate, setDebate] = useState<DebateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Resolve the async params (Next.js 15 pattern).
  useEffect(() => {
    params.then((p) => setDebateId(p.id));
  }, [params]);

  useEffect(() => {
    if (!debateId) return;
    // First try the sessionStorage stash from the submit flow — avoids a
    // second round-trip when arriving fresh from /pitch.
    const stashed = sessionStorage.getItem(`debate:${debateId}`);
    if (stashed) {
      try {
        setDebate(JSON.parse(stashed));
        return;
      } catch {
        sessionStorage.removeItem(`debate:${debateId}`);
      }
    }
    getDebate(debateId)
      .then(setDebate)
      .catch((e: Error) => setError(e.message));
  }, [debateId]);

  if (error) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-16 text-center">
        <h1 className="text-2xl font-semibold text-rose-400 mb-2">
          Couldn&rsquo;t load this debate
        </h1>
        <p className="text-slate-500 mb-6">{error}</p>
        <Link href="/pitch" className="text-amber-400 hover:underline">
          ← submit a new pitch
        </Link>
      </div>
    );
  }

  if (!debate) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-24 text-center">
        <div className="inline-flex items-center gap-3 text-slate-400">
          <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
          <span>The sharks are reading…</span>
        </div>
        <p className="text-xs text-slate-600 mt-4 font-mono">debate {debateId}</p>
      </div>
    );
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-10">
      <header className="mb-10">
        <div className="flex items-baseline justify-between mb-2">
          <h1 className="text-2xl font-semibold">Debate</h1>
          <span className="text-xs text-slate-500 font-mono">{debateId}</span>
        </div>
        <p className="text-sm text-slate-500">
          status: <span className="text-slate-300">{debate.status}</span>
        </p>
      </header>

      {/* Phase 1 */}
      <PhaseHeader number={1} label="Opening Assessments" />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-12">
        {INVESTORS.map((id, i) => (
          <InvestorOpening
            key={id}
            investorId={id}
            assessment={debate.assessments[id]}
            index={i}
          />
        ))}
      </div>

      {/* Phase 2 */}
      {debate.peer_debate_turns.length > 0 && (
        <>
          <PhaseHeader number={2} label="Peer Debate" />
          <div className="space-y-3 mb-12">
            {debate.peer_debate_turns.map((t, i) => (
              <PeerTurnCard key={i} turn={t} index={i} />
            ))}
          </div>
        </>
      )}

      {/* Phase 3 */}
      {Object.keys(debate.closings).length > 0 && (
        <>
          <PhaseHeader number={3} label="Closing Statements" />
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-12">
            {INVESTORS.map((id, i) => {
              const opening = debate.assessments[id];
              return (
                <ClosingStatementCard
                  key={id}
                  investorId={id}
                  closing={debate.closings[id]}
                  openingPosition={isAssessment(opening) ? opening.position : undefined}
                  index={i}
                />
              );
            })}
          </div>
        </>
      )}

      {/* Phase 4 */}
      <PhaseHeader number={4} label="Verdict" tone="amber" />
      <VerdictPanel verdict={debate.verdict} />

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
    </div>
  );
}

function PhaseHeader({
  number,
  label,
  tone = "cyan",
}: {
  number: number;
  label: string;
  tone?: "cyan" | "amber";
}) {
  const cls = tone === "amber" ? "text-amber-400" : "text-cyan-400";
  return (
    <div className="flex items-center gap-3 mb-4">
      <span className={`font-mono text-xs ${cls}`}>Phase {number}</span>
      <span className={`text-sm font-semibold ${cls}`}>{label}</span>
      <div className="flex-1 border-t border-slate-800/60 ml-2" />
    </div>
  );
}
