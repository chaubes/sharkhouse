"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Typewriter reveal. When `text` changes, we re-start the reveal from 0.
 * `instant=true` skips the animation entirely (used when loading a
 * completed debate's history — replaying a 90-second typewriter for
 * every card is not the vibe).
 *
 * `cps` is characters-per-second. 120 ≈ ~1440 wpm reading speed — fast
 * enough that a 400-char peer turn finishes in ~3s, slow enough that
 * the eye registers motion.
 */
export function Typewriter({
  text,
  instant = false,
  cps = 120,
  className,
}: {
  text: string;
  instant?: boolean;
  cps?: number;
  className?: string;
}) {
  const [shown, setShown] = useState(instant ? text : "");
  const latestText = useRef(text);
  latestText.current = text;

  useEffect(() => {
    if (instant) {
      setShown(text);
      return;
    }
    setShown("");
    if (!text) return;

    const stepMs = Math.max(5, Math.round(1000 / cps));
    let i = 0;
    let cancelled = false;

    const tick = () => {
      if (cancelled) return;
      i = Math.min(i + 2, latestText.current.length);
      setShown(latestText.current.slice(0, i));
      if (i < latestText.current.length) {
        timer = setTimeout(tick, stepMs);
      }
    };
    let timer = setTimeout(tick, stepMs);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [text, instant, cps]);

  const typing = !instant && shown.length < text.length;

  return (
    <span className={className}>
      {shown}
      {typing && (
        <span
          aria-hidden
          className="inline-block w-[0.5ch] bg-current ml-0.5 animate-pulse"
          style={{ height: "0.95em", verticalAlign: "text-bottom" }}
        />
      )}
    </span>
  );
}
