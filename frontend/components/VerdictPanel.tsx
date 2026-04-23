import { isVerdict, POSITION_COLOURS, type DebateResponse } from "@/lib/api";

export function VerdictPanel({ verdict }: { verdict: DebateResponse["verdict"] }) {
  if (!verdict) {
    return (
      <div className="border border-slate-700/50 bg-slate-900/40 rounded-lg p-6 text-slate-500 text-sm">
        Waiting for verdict…
      </div>
    );
  }

  if (!isVerdict(verdict)) {
    return (
      <div className="border border-rose-500/30 bg-rose-500/5 rounded-lg p-6">
        <div className="text-rose-400 font-semibold mb-2">Verdict synthesis failed</div>
        <p className="text-sm text-slate-400">
          {(verdict as { error?: string }).error || "no detail"}
        </p>
      </div>
    );
  }

  const colour = POSITION_COLOURS[verdict.verdict];

  return (
    <div className="border-2 border-amber-400/40 bg-gradient-to-br from-amber-500/5 via-slate-900/30 to-slate-900/30 rounded-xl p-8 animate-fade-in-up">
      <div className="flex items-baseline justify-between mb-4">
        <div className="text-xs text-amber-400/80 uppercase tracking-widest font-mono">
          The Chair
        </div>
        <div className="text-xs text-slate-500 font-mono">
          consensus {verdict.consensus_strength.toFixed(2)}
        </div>
      </div>

      <div
        className={`inline-flex items-center px-5 py-3 border-2 rounded-lg text-2xl font-bold uppercase tracking-wide ${colour} mb-4`}
      >
        {verdict.verdict}
      </div>

      {verdict.shareable_headline && (
        <p className="text-lg text-slate-200 italic mb-6 leading-snug">
          “{verdict.shareable_headline}”
        </p>
      )}

      <p className="text-slate-300 leading-relaxed mb-6 whitespace-pre-line">
        {verdict.summary}
      </p>

      {verdict.notable_moments.length > 0 && (
        <div>
          <div className="text-xs text-amber-400/80 uppercase tracking-widest mb-2">
            notable moments
          </div>
          <ul className="space-y-2">
            {verdict.notable_moments.map((m, i) => (
              <li key={i} className="text-sm text-slate-300 leading-relaxed">
                <span className="text-amber-400 mr-2">·</span>
                {m}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
