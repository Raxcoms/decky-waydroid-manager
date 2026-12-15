import { type LaunchMode } from "./backend";

// The top screen is the rectangle and the bottom screen is the square. The screens a mode uses are filled.
const FILLED: Record<LaunchMode, { top: boolean; bottom: boolean }> = {
  top: { top: true, bottom: false },
  bottom: { top: false, bottom: true },
  dual: { top: true, bottom: true },
};

export function ScreenIcon({ mode }: { mode: LaunchMode }) {
  const { top, bottom } = FILLED[mode];
  return <svg width={24} height={24} viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5} aria-hidden="true">
    <rect x={3.5} y={1.5} width={17} height={9} rx={1.5} fill={top ? "currentColor" : "none"} />
    <rect x={7} y={12.5} width={10} height={10} rx={1.5} fill={bottom ? "currentColor" : "none"} />
  </svg>;
}
