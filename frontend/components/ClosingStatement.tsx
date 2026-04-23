import {
  FRAMEWORK_COLOUR,
  INVESTOR_FRAMEWORK,
  INVESTOR_NAMES,
  PERSONA_BORDER,
  PERSONA_TEXT,
  isClosing,
  type ClosingOrWithdrawn,
  type InvestorId,
  type Position,
} from "@/lib/api";
import { PositionBadge } from "./PositionBadge";
import { Typewriter } from "./Typewriter";

export function ClosingStatementCard({
  investorId,
  closing,
  openingPosition,
  index,
  instant = false,
}: {
  investorId: InvestorId;
  closing: ClosingOrWithdrawn;
  openingPosition?: Position;
  index: number;
  instant?: boolean;
}) {
  const delay = `${index * 80}ms`;

  if (!isClosing(closing)) {
    return (
      <div
        className={`border ${PERSONA_BORDER[investorId]} bg-slate-900/40 rounded-lg p-5 opacity-50 animate-fade-in-up`}
        style={{ animationDelay: delay }}
      >
        <div className={`font-semibold ${PERSONA_TEXT[investorId]}`}>
          {INVESTOR_NAMES[investorId]}
        </div>
        <p className="text-xs text-slate-500 mt-1">
          withdrew: {(closing as { error?: string }).error || "no detail"}
        </p>
      </div>
    );
  }

  const moved = openingPosition && openingPosition !== closing.final_position;
  const delta = closing.final_confidence_delta;
  const deltaCls =
    delta > 0.05 ? "text-sky-400" : delta < -0.05 ? "text-amber-400" : "text-slate-500";
  const deltaLabel = delta >= 0 ? `+${delta.toFixed(2)}` : delta.toFixed(2);

  return (
    <div
      className={`border ${PERSONA_BORDER[investorId]} bg-slate-900/40 rounded-lg p-5 animate-fade-in-up`}
      style={{ animationDelay: delay }}
    >
      <div className="flex items-center justify-between mb-3">
        <div className="flex flex-col gap-1">
          <span className={`font-semibold ${PERSONA_TEXT[investorId]}`}>
            {INVESTOR_NAMES[investorId]}
          </span>
          <ClosingFrameworkTag investorId={investorId} />
        </div>
        <PositionBadge
          position={closing.final_position}
          confidence={closing.confidence}
          size="sm"
        />
      </div>

      <div className="flex items-center gap-3 text-xs mb-3">
        <span className={`font-mono ${deltaCls}`}>
          Δconfidence {deltaLabel}
        </span>
        {moved && (
          <span className="px-2 py-0.5 bg-amber-500/20 text-amber-300 rounded uppercase tracking-wide">
            moved from {openingPosition}
          </span>
        )}
      </div>

      <p className="text-sm text-slate-300 leading-relaxed whitespace-pre-line">
        <Typewriter text={closing.narrative} instant={instant} />
      </p>
    </div>
  );
}

function ClosingFrameworkTag({ investorId }: { investorId: InvestorId }) {
  const fmwk = INVESTOR_FRAMEWORK[investorId];
  const cls = FRAMEWORK_COLOUR[fmwk] || "text-slate-400 bg-slate-800/40 border-slate-700/40";
  return (
    <span
      className={`text-[10px] w-fit px-1.5 py-0.5 rounded border font-mono ${cls}`}
      title={`Built on ${fmwk}`}
    >
      {fmwk}
    </span>
  );
}
