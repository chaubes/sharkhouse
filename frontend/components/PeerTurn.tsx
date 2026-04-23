import {
  FRAMEWORK_COLOUR,
  INVESTOR_FRAMEWORK,
  INVESTOR_NAMES,
  PERSONA_TEXT,
  isChallenge,
  type InvestorId,
  type PeerTurn,
  type PositionChange,
} from "@/lib/api";
import { Typewriter } from "./Typewriter";

const POSITION_CHANGE_BADGE: Record<PositionChange, { label: string; cls: string }> = {
  hold: { label: "held", cls: "bg-slate-700/40 text-slate-300" },
  soften: { label: "softened", cls: "bg-amber-500/20 text-amber-300" },
  harden: { label: "hardened", cls: "bg-sky-500/20 text-sky-300" },
  flip: { label: "flipped", cls: "bg-fuchsia-500/20 text-fuchsia-300" },
};

export function PeerTurnCard({
  turn,
  index,
  instant = false,
}: {
  turn: PeerTurn;
  index: number;
  instant?: boolean;
}) {
  const delay = `${index * 100}ms`;

  if (isChallenge(turn)) {
    const speaker = turn.challenger_id as InvestorId;
    const target = turn.target_id as InvestorId;
    return (
      <div
        className="border border-rose-500/30 bg-rose-500/5 rounded-lg p-5 animate-fade-in-up"
        style={{ animationDelay: delay }}
      >
        <div className="flex items-center gap-2 mb-3 text-sm flex-wrap">
          <span className={`font-semibold ${PERSONA_TEXT[speaker]}`}>
            {INVESTOR_NAMES[speaker]}
          </span>
          <SpeakerFrameworkTag investorId={speaker} />
          <span className="text-rose-400">⤳ challenges</span>
          <span className={`font-semibold ${PERSONA_TEXT[target]}`}>
            {INVESTOR_NAMES[target]}
          </span>
          <SpeakerFrameworkTag investorId={target} />
          <span className="ml-auto text-xs text-slate-500 font-mono">
            turn {index + 1}
          </span>
        </div>
        {turn.attack_points.length > 0 && (
          <ul className="text-xs text-rose-200/70 space-y-1 mb-3">
            {turn.attack_points.map((a, i) => (
              <li key={i}>· {a}</li>
            ))}
          </ul>
        )}
        <p className="text-sm text-slate-300 leading-relaxed whitespace-pre-line">
          <Typewriter text={turn.narrative} instant={instant} />
        </p>
      </div>
    );
  }

  const speaker = turn.responder_id as InvestorId;
  const target = turn.responding_to as InvestorId;
  const change = POSITION_CHANGE_BADGE[turn.position_change];

  return (
    <div
      className="border border-slate-700/50 bg-slate-900/40 rounded-lg p-5 animate-fade-in-up"
      style={{ animationDelay: delay }}
    >
      <div className="flex items-center gap-2 mb-3 text-sm flex-wrap">
        <span className={`font-semibold ${PERSONA_TEXT[speaker]}`}>
          {INVESTOR_NAMES[speaker]}
        </span>
        <SpeakerFrameworkTag investorId={speaker} />
        <span className="text-slate-400">→ responds to</span>
        <span className={`font-semibold ${PERSONA_TEXT[target]}`}>
          {INVESTOR_NAMES[target]}
        </span>
        <SpeakerFrameworkTag investorId={target} />
        <span className={`ml-2 text-xs px-2 py-0.5 rounded ${change.cls}`}>
          {change.label}
        </span>
        <span className="ml-auto text-xs text-slate-500 font-mono">
          turn {turn.turn_number}
        </span>
      </div>
      <p className="text-sm text-slate-300 leading-relaxed whitespace-pre-line">
        <Typewriter text={turn.narrative} instant={instant} />
      </p>
    </div>
  );
}

function SpeakerFrameworkTag({ investorId }: { investorId: InvestorId }) {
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
