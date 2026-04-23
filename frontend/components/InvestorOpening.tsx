import {
  FRAMEWORK_COLOUR,
  INVESTOR_ARCHETYPES,
  INVESTOR_FRAMEWORK,
  INVESTOR_NAMES,
  PERSONA_BORDER,
  PERSONA_TEXT,
  isAssessment,
  type AssessmentOrWithdrawn,
  type InvestorId,
} from "@/lib/api";
import { PositionBadge } from "./PositionBadge";
import { Typewriter } from "./Typewriter";

export function InvestorOpening({
  investorId,
  assessment,
  index,
  instant = false,
}: {
  investorId: InvestorId;
  assessment: AssessmentOrWithdrawn;
  index: number;
  instant?: boolean;
}) {
  const delay = `${index * 80}ms`;

  if (!isAssessment(assessment)) {
    return (
      <div
        className={`border ${PERSONA_BORDER[investorId]} bg-slate-900/40 rounded-lg p-5 opacity-50 animate-fade-in-up`}
        style={{ animationDelay: delay }}
      >
        <div className="flex items-baseline justify-between mb-2">
          <span className={`font-semibold ${PERSONA_TEXT[investorId]}`}>
            {INVESTOR_NAMES[investorId]}
          </span>
          <span className="text-xs text-slate-600">withdrew</span>
        </div>
        <p className="text-xs text-slate-500">
          {(assessment as { error?: string }).error || "no detail"}
        </p>
      </div>
    );
  }

  return (
    <div
      className={`border ${PERSONA_BORDER[investorId]} bg-slate-900/40 rounded-lg p-5 animate-fade-in-up`}
      style={{ animationDelay: delay }}
    >
      <div className="flex items-baseline justify-between mb-3">
        <div>
          <div className={`font-semibold ${PERSONA_TEXT[investorId]}`}>
            {INVESTOR_NAMES[investorId]}
          </div>
          <div className="text-xs text-slate-500 flex items-center gap-2">
            <span>{INVESTOR_ARCHETYPES[investorId]}</span>
            <FrameworkTag investorId={investorId} />
          </div>
        </div>
        <PositionBadge position={assessment.position} confidence={assessment.confidence} />
      </div>

      <p className="text-sm text-slate-300 leading-relaxed mb-4 whitespace-pre-line">
        <Typewriter text={assessment.reasoning} instant={instant} />
      </p>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div>
          <div className="text-slate-500 mb-1 uppercase tracking-wide">concerns</div>
          <ul className="space-y-1">
            {assessment.top_concerns.map((c, i) => (
              <li key={i} className="text-rose-200/70">
                · {c}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <div className="text-slate-500 mb-1 uppercase tracking-wide">strengths</div>
          <ul className="space-y-1">
            {assessment.top_strengths.map((s, i) => (
              <li key={i} className="text-emerald-200/70">
                · {s}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function FrameworkTag({ investorId }: { investorId: InvestorId }) {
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
