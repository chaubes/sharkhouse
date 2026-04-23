"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  FRAMEWORK_COLOUR,
  GuardrailError,
  INVESTOR_FRAMEWORK,
  INVESTOR_NAMES,
  PERSONA_BORDER,
  PERSONA_TEXT,
  submitPitch,
  type GuardrailRejection,
  type InvestorId,
} from "@/lib/api";

const INVESTORS: InvestorId[] = ["vera", "hiro", "mira", "derek", "priya"];

const SAMPLES: Record<string, { title: string; body: string }> = {
  toothbase: {
    title: "ToothBase — dental CRM",
    body: `Company: ToothBase

We're building an AI-powered patient relationship CRM specifically for solo and small-group dental practices. Today, dentists rely on generic medical CRMs (Dentrix, Open Dental) that were built in the 2000s, are clunky, and treat every patient interaction the same.

What we do: ToothBase ingests appointment notes, intake forms, and insurance correspondence, and produces a per-patient timeline ("six-month follow-up overdue", "complained about cold sensitivity in March", "asked about whitening twice this year"). The hygienist sees the relevant history before the patient sits down. We auto-draft recall messages tuned to each patient's history.

Founder: I'm a former product manager at a dental insurance startup. I worked closely with two of the largest dental software companies on integrations. I am not a dentist. My co-founder is a software engineer out of Stripe.

Market: There are ~200,000 dental practices in the US. We target the ~70,000 solo and 2-doctor practices first. Estimated TAM: $5B.

Traction: We have signed 4 paying practices in beta at $300/month each. Two more in active pilot.

Ask: Raising a $1.2M pre-seed at $8M post.`,
  },
  pulseforge: {
    title: "Pulseforge — auto-rollback observability",
    body: `Company: Pulseforge

Pulseforge is a developer-first observability tool that turns API performance regressions into automated rollback decisions. We sit between your CI/CD system and your production traffic, watching every deploy and triggering an automatic revert if p95 latency or error rate crosses a threshold within the first 10 minutes post-deploy.

Why now: Code generation tools have made it 3x faster to ship and roughly 1.5x more likely to regress. Teams ship more, monitor less, and the gap widens. We close the loop.

Founder team: I (CEO) was the third engineer at LaunchDarkly and led the infra team at a 200-person dev tools company through Series C. My CTO co-founder built the autoscaling system at a major cloud provider.

Unit economics (real, signed contracts):
- ARR: $480k across 12 customers
- ACV: $40k
- CAC: ~$8k (mostly direct outbound)
- Gross margin: 78%
- Net revenue retention: 142% (1 year cohort)

Traction velocity: $0 -> $480k ARR in 11 months.

Market: Observability is a $14B market growing 22% annually. We specifically target the rollback-decisioning slice — call it $1.5B.

Ask: $6M Series A at $30M post. Lead committed; raising the rest.`,
  },
  pawsome: {
    title: "Pawsome — pet products platform",
    body: `Company: Pawsome

We're disrupting the pet industry with an AI-powered platform that connects pet owners with the perfect products and services for their furry friends. The pet care market is a $200B opportunity globally, growing 8% per year, and we're going to capture a meaningful share.

Our AI matches pet owners with curated recommendations — food, toys, grooming, vet referrals. We have a freemium model with premium tiers unlocking deeper personalization.

Team: I have a background in marketing and have always loved animals. My co-founder is an experienced operator. We're building a world-class team.

Status: We have a landing page and a Notion roadmap. We've validated the idea with 30 pet owners (informal survey).

Ask: $500k pre-seed.`,
  },
};

export default function PitchPage() {
  const router = useRouter();
  const [pitch, setPitch] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [guardrail, setGuardrail] = useState<GuardrailRejection | null>(null);

  const charCount = pitch.length;
  const valid = charCount >= 200 && charCount <= 5000 && !busy;

  async function doSubmit(text: string, opts: { confirmed?: boolean } = {}) {
    setBusy(true);
    setError(null);
    setGuardrail(null);
    try {
      // Guardrails run synchronously; the debate itself is spawned as
      // a background task on the orchestrator. We get a 202 back with a
      // debate_id and navigate immediately — the debate page opens the
      // SSE stream and renders live.
      const accepted = await submitPitch({
        pitch: text,
        title: title || undefined,
        confirmed_redacted: opts.confirmed,
      });
      router.push(`/debate/${accepted.debate_id}`);
    } catch (err) {
      if (err instanceof GuardrailError) {
        setGuardrail(err.detail);
      } else {
        setError((err as Error).message);
      }
      setBusy(false);
    }
  }

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    void doSubmit(pitch);
  }

  function onAcceptRedacted() {
    if (!guardrail?.redacted_pitch) return;
    setPitch(guardrail.redacted_pitch);
    void doSubmit(guardrail.redacted_pitch, { confirmed: true });
  }

  function onEditPitch() {
    setGuardrail(null);
  }

  function loadSample(key: keyof typeof SAMPLES) {
    setPitch(SAMPLES[key].body);
    setTitle(SAMPLES[key].title);
  }

  return (
    <div className="max-w-3xl mx-auto px-6 py-12">
      <div className="mb-8 border border-slate-800/70 bg-slate-900/40 rounded-lg p-4">
        <div className="text-[11px] text-slate-500 uppercase tracking-wide mb-3">
          Today&apos;s panel · 3 frameworks, 1 wire protocol
        </div>
        <div className="flex flex-wrap gap-2">
          {INVESTORS.map((id) => {
            const fmwk = INVESTOR_FRAMEWORK[id];
            const fmwkCls =
              FRAMEWORK_COLOUR[fmwk] ||
              "text-slate-400 bg-slate-800/40 border-slate-700/40";
            return (
              <div
                key={id}
                className={`flex flex-col items-start gap-0.5 px-3 py-1.5 rounded border ${PERSONA_BORDER[id]} bg-slate-950/40`}
              >
                <span className={`text-sm font-semibold ${PERSONA_TEXT[id]}`}>
                  {INVESTOR_NAMES[id]}
                </span>
                <span
                  className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${fmwkCls}`}
                  title={`Built on ${fmwk}`}
                >
                  {fmwk}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      <h1 className="text-3xl font-bold mb-2">Submit your pitch</h1>
      <p className="text-slate-400 mb-8">
        200–5,000 characters. Plain text. The sharks will read it independently,
        debate it peer-to-peer, then deliver a verdict.
      </p>

      <div className="mb-6">
        <div className="text-xs text-slate-500 mb-2">or load a sample:</div>
        <div className="flex flex-wrap gap-2">
          {Object.entries(SAMPLES).map(([key, sample]) => (
            <button
              key={key}
              type="button"
              onClick={() => loadSample(key as keyof typeof SAMPLES)}
              className="text-xs px-3 py-1.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 rounded transition"
            >
              {sample.title}
            </button>
          ))}
        </div>
      </div>

      <form onSubmit={onSubmit} className="space-y-4">
        <div>
          <label className="block text-sm text-slate-400 mb-1" htmlFor="title">
            Title (optional)
          </label>
          <input
            id="title"
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={200}
            disabled={busy}
            placeholder="e.g. Pulseforge Series A"
            className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-amber-400/50"
          />
        </div>

        <div>
          <label className="block text-sm text-slate-400 mb-1" htmlFor="pitch">
            Pitch{" "}
            <span
              className={`text-xs font-mono ${
                charCount < 200
                  ? "text-rose-400"
                  : charCount > 5000
                    ? "text-rose-400"
                    : "text-slate-500"
              }`}
            >
              {charCount}/5000
            </span>
          </label>
          <textarea
            id="pitch"
            value={pitch}
            onChange={(e) => setPitch(e.target.value)}
            rows={16}
            maxLength={5000}
            disabled={busy}
            placeholder="Company, problem, solution, traction, ask…"
            className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-slate-100 font-mono text-sm focus:outline-none focus:border-amber-400/50"
          />
        </div>

        {error && (
          <div className="text-sm text-rose-400 bg-rose-500/10 border border-rose-500/30 rounded px-3 py-2">
            {error}
          </div>
        )}

        {guardrail?.verdict === "reject" && (
          <div className="text-sm border border-rose-500/40 bg-rose-500/10 rounded p-4">
            <div className="text-rose-300 font-semibold mb-2">
              The sharks won&rsquo;t see this pitch.
            </div>
            <ul className="text-rose-200/80 text-sm space-y-1">
              {guardrail.reasons.map((r, i) => (
                <li key={i}>· {r}</li>
              ))}
            </ul>
            {guardrail.moderation_categories && guardrail.moderation_categories.length > 0 && (
              <div className="text-xs text-rose-300/60 mt-2">
                moderation flags: {guardrail.moderation_categories.join(", ")}
              </div>
            )}
          </div>
        )}

        {guardrail?.verdict === "needs_pii_confirmation" && guardrail.redacted_pitch && (
          <div className="text-sm border border-amber-500/40 bg-amber-500/10 rounded p-4 space-y-3">
            <div className="text-amber-300 font-semibold">
              Looks like personal data in there.
            </div>
            <p className="text-amber-100/80 text-xs leading-relaxed">
              We found{" "}
              {Object.entries(guardrail.pii_findings || {}).map(
                ([kind, n], i, arr) => (
                  <span key={kind}>
                    <strong>{n}</strong> {kind.replace("_", " ")}
                    {i < arr.length - 1 ? ", " : ""}
                  </span>
                )
              )}{" "}
              and redacted it. Review the version below; if it still says what
              you want it to, run with the redacted version. Otherwise edit
              your original pitch.
            </p>
            <pre className="bg-slate-900/60 border border-amber-500/20 rounded p-3 text-xs text-amber-100/90 font-mono whitespace-pre-wrap max-h-64 overflow-y-auto">
              {guardrail.redacted_pitch}
            </pre>
            <div className="flex gap-3">
              <button
                type="button"
                onClick={onAcceptRedacted}
                disabled={busy}
                className="px-4 py-2 bg-amber-400 text-slate-900 text-sm font-semibold rounded hover:bg-amber-300 transition disabled:opacity-30"
              >
                Use redacted version
              </button>
              <button
                type="button"
                onClick={onEditPitch}
                disabled={busy}
                className="px-4 py-2 bg-slate-800 text-slate-200 text-sm rounded hover:bg-slate-700 transition disabled:opacity-30"
              >
                Edit pitch
              </button>
            </div>
          </div>
        )}

        <div className="flex items-center justify-between pt-2">
          <span className="text-xs text-slate-500">
            {busy
              ? "the sharks are debating · 60–90 seconds"
              : "this will hit OpenAI; ~$0.05 per debate"}
          </span>
          <button
            type="submit"
            disabled={!valid}
            className="px-6 py-2.5 bg-amber-400 text-slate-900 font-semibold rounded-lg hover:bg-amber-300 transition disabled:opacity-30 disabled:cursor-not-allowed"
          >
            {busy ? "Debating…" : "Pitch the sharks →"}
          </button>
        </div>
      </form>
    </div>
  );
}
