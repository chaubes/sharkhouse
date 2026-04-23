import { POSITION_COLOURS, type Position } from "@/lib/api";

export function PositionBadge({
  position,
  confidence,
  size = "md",
}: {
  position: Position;
  confidence?: number;
  size?: "sm" | "md" | "lg";
}) {
  const colour = POSITION_COLOURS[position];
  const sizing =
    size === "lg"
      ? "px-4 py-2 text-base"
      : size === "sm"
        ? "px-2 py-0.5 text-xs"
        : "px-3 py-1 text-sm";
  return (
    <span
      className={`inline-flex items-baseline gap-2 border rounded font-semibold uppercase tracking-wide ${colour} ${sizing}`}
    >
      {position}
      {confidence !== undefined && (
        <span className="font-mono font-normal opacity-70">
          @ {confidence.toFixed(2)}
        </span>
      )}
    </span>
  );
}
