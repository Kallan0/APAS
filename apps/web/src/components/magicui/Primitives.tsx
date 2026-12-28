"use client";

import React, { useEffect, useId, useRef, useState } from "react";

/** Editorial section eyebrow matching hrise.ai uppercase wide-tracked rule + label. */
export function Eyebrow({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`flex items-center gap-3 font-display text-[11px] font-semibold uppercase tracking-[0.22em] text-terracotta ${className}`}
    >
      <span className="h-px w-7 bg-terracotta" />
      <span>{children}</span>
    </div>
  );
}

/** Magic UI inspired subtle SVG dot pattern with radial fade mask. */
export function DotPattern({ className = "" }: { className?: string }) {
  const id = useId();
  return (
    <svg
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 h-full w-full fill-ink/[0.08] [mask-image:radial-gradient(ellipse_at_center,white_35%,transparent_80%)] ${className}`}
    >
      <defs>
        <pattern id={id} width="20" height="20" patternUnits="userSpaceOnUse">
          <circle cx="1.5" cy="1.5" r="1.15" />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill={`url(#${id})`} />
    </svg>
  );
}

/** Magic UI inspired BlurFade entrance reveal with optional stagger delay (ms). */
export function BlurFade({
  children,
  delay = 0,
  className = "",
}: {
  children: React.ReactNode;
  delay?: number;
  className?: string;
}) {
  return (
    <div
      className={`animate-blur-fade ${className}`}
      style={{ animationDelay: `${delay}ms` }}
    >
      {children}
    </div>
  );
}

/** Magic UI inspired BorderBeam: subtle animated terracotta light tracing a featured card border. */
export function BorderBeam({ className = "" }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 overflow-hidden rounded-[inherit] ${className}`}
    >
      <div
        className="border-beam-dot absolute h-20 w-20 -translate-x-1/2 -translate-y-1/2 rounded-full opacity-75 blur-[1px]"
        style={{
          background:
            "radial-gradient(circle, rgba(196,92,62,0.85) 0%, rgba(196,92,62,0.2) 50%, transparent 75%)",
        }}
      />
    </div>
  );
}

/** Magic UI inspired MagicCard: clean white surface with delicate cursor-tracking spotlight. */
export function MagicCard({
  children,
  className = "",
  featured = false,
}: {
  children: React.ReactNode;
  className?: string;
  featured?: boolean;
}) {
  const cardRef = useRef<HTMLDivElement>(null);
  const [coords, setCoords] = useState<{ x: number; y: number; active: boolean }>({
    x: 0,
    y: 0,
    active: false,
  });

  function handleMouseMove(e: React.MouseEvent<HTMLDivElement>) {
    const rect = cardRef.current?.getBoundingClientRect();
    if (!rect) return;
    setCoords({ x: e.clientX - rect.left, y: e.clientY - rect.top, active: true });
  }

  return (
    <div
      ref={cardRef}
      onMouseMove={handleMouseMove}
      onMouseLeave={() => setCoords((prev) => ({ ...prev, active: false }))}
      className={`relative overflow-hidden rounded-2xl border border-stone bg-white transition-colors duration-300 hover:border-ink/25 ${className}`}
    >
      {featured && <BorderBeam />}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 transition-opacity duration-300"
        style={{
          opacity: coords.active ? 1 : 0,
          background: `radial-gradient(360px circle at ${coords.x}px ${coords.y}px, rgba(196, 92, 62, 0.065), transparent 65%)`,
        }}
      />
      <div className="relative z-10">{children}</div>
    </div>
  );
}

/** Magic UI inspired NumberTicker: smooth ease-out counter for KPI numbers. */
export function NumberTicker({
  value,
  suffix = "",
  decimals = 0,
}: {
  value: number;
  suffix?: string;
  decimals?: number;
}) {
  const [display, setDisplay] = useState(value);
  const prevValue = useRef(0);

  useEffect(() => {
    const start = prevValue.current;
    const end = value;
    const duration = 520;
    const startTime = performance.now();
    let frame = 0;

    const tick = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setDisplay(start + (end - start) * eased);
      if (t < 1) {
        frame = requestAnimationFrame(tick);
      } else {
        prevValue.current = end;
      }
    };

    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);

  return (
    <span className="tabular-nums">
      {display.toFixed(decimals)}
      {suffix}
    </span>
  );
}

/** Magic UI inspired ShimmerButton in editorial rounded-full pill form. */
export function ShimmerButton({
  children,
  variant = "terracotta",
  className = "",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "terracotta" | "ink" | "outline";
}) {
  const styles =
    variant === "terracotta"
      ? "bg-terracotta text-white hover:bg-terracotta/90 border border-transparent"
      : variant === "ink"
      ? "bg-ink text-white hover:bg-ink/90 border border-transparent"
      : "bg-white text-ink border border-stone hover:border-ink/40";

  return (
    <button
      {...props}
      className={`group relative inline-flex items-center justify-center gap-2 overflow-hidden rounded-full px-5 py-2.5 font-display text-[11px] font-semibold uppercase tracking-[0.16em] transition-all disabled:cursor-not-allowed disabled:opacity-45 ${styles} ${className}`}
    >
      {variant !== "outline" && (
        <span
          aria-hidden="true"
          className="animate-shimmer pointer-events-none absolute inset-y-0 left-0 w-1/3 bg-gradient-to-r from-transparent via-white/25 to-transparent"
        />
      )}
      <span className="relative z-10 inline-flex items-center gap-2">{children}</span>
    </button>
  );
}
