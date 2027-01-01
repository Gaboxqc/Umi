// What her windows share: her logo, the voice line and the icons, all drawn with the logo's round stroke.

const ICONS = {
  mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21",
  micOff: "M9 9v2a3 3 0 0 0 4.6 2.5M15 10.5V6a3 3 0 0 0-5.7-1.3M5.5 11a6.5 6.5 0 0 0 10 5.5M18.5 11a6.5 6.5 0 0 1-.6 2.7M12 17.5V21M4 3.5l16 17",
  moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5",
  sun: "M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8M12 2.5v1.5M12 20v1.5M2.5 12H4M20 12h1.5M5.3 5.3l1 1M17.7 17.7l1 1M5.3 18.7l1-1M17.7 6.3l1-1",
  chat: "M20 11.5a7.5 7.5 0 0 1-11 6.6L4 19.5l1.4-4.6A7.5 7.5 0 1 1 20 11.5",
  send: "M12 19V5M6 11l6-6l6 6",
  close: "M6 6l12 12M18 6L6 18",
  minimize: "M6 12h12",
  check: "M5 12.5l4.5 4.5L19 7.5",
} as const;

export function Icon({ name, className = "size-5" }: { name: keyof typeof ICONS; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={`shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth="2"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={ICONS[name]} />
    </svg>
  );
}

/** Her logo, as in tools/installer/icon.svg. With ``drawn`` (0 to 1) only that much of the stroke is purple yet. */
export function Logo({ drawn = 1, className = "" }: { drawn?: number; className?: string }) {
  const stroke = "M309.378 234.678L576.72 35.0002L35.002 851.228L633.002 364.294L35.002 1156";
  return (
    <svg viewBox="-7 -7 682 1205" className={`shrink-0 ${className}`} fill="none" strokeWidth="84" strokeLinecap="round"
         strokeLinejoin="round" aria-hidden>
      <path d={stroke} className="stroke-line" />
      {drawn > 0 ? (
        <path d={stroke} pathLength="1" strokeDasharray={`${drawn} 2`}
              className="stroke-violet transition-[stroke-dasharray] duration-700" />
      ) : null}
    </svg>
  );
}

/** The line between what was said and what comes next: her logo lying down, as tall as the voice she hears or speaks
 *  with, and flat in a quiet room. ``level`` (0 to 1) is that voice right now; ``awake`` is false when she can't hear you and isn't talking. */
export function VoiceLine({ level, thinking, awake }: { level: number; thinking: boolean; awake: boolean }) {
  const tall = thinking || level < 0.15 ? 0.01 : Math.min(1, level);     // at 0 the browser draws no line at all
  return (
    <div className="voice-line relative h-8 min-w-0 flex-1 overflow-hidden" aria-hidden>
      <svg viewBox="0 0 200 32" preserveAspectRatio="none" fill="none" strokeWidth="2.5" strokeLinecap="round"
           strokeLinejoin="round" className="h-full w-full">
        <path d="M1 16H74L68 8L92 2L80 30L110 6L98 30L122 16H199" vectorEffect="non-scaling-stroke"
              className={awake && !thinking ? "stroke-violet" : "stroke-line"}
              style={{ transform: `scaleY(${tall})` }} />
      </svg>
      {thinking ? <span className="voice-thought absolute top-1/2 left-0 h-[2.5px] w-1/5 -translate-y-1/2 rounded-full bg-violet" /> : null}
    </div>
  );
}
