import Link from "next/link";
import {
  FRAMEWORK_COLOUR,
  INVESTOR_ARCHETYPES,
  INVESTOR_FRAMEWORK,
  INVESTOR_NAMES,
  type InvestorId,
} from "@/lib/api";

const SHARKS: InvestorId[] = ["vera", "hiro", "mira", "derek", "priya"];

const SHARK_BLURB: Record<InvestorId, string> = {
  vera: "Founder-market fit obsessive. Has Vera lived the problem? If not, pass.",
  hiro: "Cold deep-tech skeptic. \"This isn't a moat. Anyone with a weekend and an API key could ship this.\"",
  mira: "Distribution hawk. \"No channel, no deal. Show me one channel that works at $50 CAC.\"",
  derek: "Contrarian grump. Quotes 19th-century economists. Default pass; when he concedes, the others notice.",
  priya: "Mission investor. \"And then what?\" Leans invest where others lean pass.",
};

const SHARK_COLOUR: Record<InvestorId, string> = {
  vera: "border-vera/30 text-vera",
  hiro: "border-hiro/30 text-hiro",
  mira: "border-mira/30 text-mira",
  derek: "border-derek/30 text-derek",
  priya: "border-priya/30 text-priya",
};

export default function Home() {
  return (
    <div className="max-w-5xl mx-auto px-6 py-16">
      <section className="mb-16">
        <h1 className="text-5xl font-bold tracking-tight mb-4">
          Pitch to the <span className="text-amber-400">sharks.</span>
        </h1>
        <p className="text-xl text-slate-300 max-w-2xl mb-8">
          Submit a startup pitch. Watch five distinct AI investor personas debate
          it peer-to-peer. Each shark has a sharp opinion. Most of them disagree.
          The Chair synthesises a verdict you can share.
        </p>
        <div className="flex gap-4 items-center">
          <Link
            href="/pitch"
            className="inline-flex items-center px-6 py-3 bg-amber-400 text-slate-900 font-semibold rounded-lg hover:bg-amber-300 transition"
          >
            Pitch the sharks →
          </Link>
          <span className="text-sm text-slate-500">
            ~$0.05 per debate · 60–90 seconds end-to-end
          </span>
        </div>
      </section>

      <section className="mb-16">
        <h2 className="text-2xl font-semibold mb-6">Meet the sharks</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {SHARKS.map((id) => {
            const fmwk = INVESTOR_FRAMEWORK[id];
            const fmwkCls =
              FRAMEWORK_COLOUR[fmwk] ||
              "text-slate-400 bg-slate-800/40 border-slate-700/40";
            return (
              <div
                key={id}
                className={`border ${SHARK_COLOUR[id]} bg-slate-900/40 rounded-lg p-5 hover:bg-slate-900/70 transition`}
              >
                <div className="flex items-baseline justify-between mb-1">
                  <span className="text-lg font-semibold">{INVESTOR_NAMES[id]}</span>
                  <span className="text-xs text-slate-500">
                    {INVESTOR_ARCHETYPES[id]}
                  </span>
                </div>
                <div className="mb-3">
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${fmwkCls}`}
                    title={`Built on ${fmwk}`}
                  >
                    {fmwk}
                  </span>
                </div>
                <p className="text-sm text-slate-400 leading-relaxed">
                  {SHARK_BLURB[id]}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      <section className="mb-16">
        <h2 className="text-2xl font-semibold mb-6">How it works</h2>
        <ol className="space-y-4 text-slate-300">
          <li className="flex gap-4">
            <span className="text-amber-400 font-mono text-sm pt-1">01</span>
            <div>
              <strong className="text-slate-100">Submit a pitch.</strong>{" "}
              <span className="text-slate-400">200–5,000 characters of plain text.</span>
            </div>
          </li>
          <li className="flex gap-4">
            <span className="text-amber-400 font-mono text-sm pt-1">02</span>
            <div>
              <strong className="text-slate-100">Five openings, in parallel.</strong>{" "}
              <span className="text-slate-400">
                Each shark reads independently. Some call MCP tools to verify TAM,
                CAC, and comparables.
              </span>
            </div>
          </li>
          <li className="flex gap-4">
            <span className="text-amber-400 font-mono text-sm pt-1">03</span>
            <div>
              <strong className="text-slate-100">Peer debate.</strong>{" "}
              <span className="text-slate-400">
                The Chair picks the two most-divergent pairs. Investors call each
                other directly over A2A — the Chair drops out of the message path.
              </span>
            </div>
          </li>
          <li className="flex gap-4">
            <span className="text-amber-400 font-mono text-sm pt-1">04</span>
            <div>
              <strong className="text-slate-100">Closings + verdict.</strong>{" "}
              <span className="text-slate-400">
                Each shark closes with a final position and confidence delta.
                The Chair synthesises an overall verdict.
              </span>
            </div>
          </li>
        </ol>
      </section>

      <section className="mb-16 border-t border-slate-800/60 pt-12">
        <h2 className="text-lg font-semibold mb-3 text-slate-300">A note on what this is</h2>
        <p className="text-sm text-slate-500 leading-relaxed max-w-3xl">
          The five investors are FICTIONAL composites built for a simulation. They
          do not represent real people, real funds, or real capital. The verdicts
          you see here are entertainment, not investment advice — even when they
          sound confident. The Chair will say PASS on perfectly good companies and
          INVEST on bad ones; the spectacle is in the disagreement, not the
          accuracy. Run it, share the transcript, take what's useful, ignore the
          rest.
        </p>
      </section>
    </div>
  );
}
