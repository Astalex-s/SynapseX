"use client";

import { useRef, useState } from "react";

export function PaneDivider({ label, width, minimum, maximum, direction = 1, onResize, className }: {
  label: string;
  width: number;
  minimum: number;
  maximum: number;
  direction?: 1 | -1;
  onResize: (width: number, commit: boolean) => void;
  className: string;
}) {
  const drag = useRef<{ pointer: number; x: number; width: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const clamp = (value: number) => Math.min(maximum, Math.max(minimum, value));
  return <div
    className={className} role="separator" aria-label={label} aria-orientation="vertical"
    aria-valuemin={minimum} aria-valuemax={maximum} aria-valuenow={width} tabIndex={0} data-dragging={dragging}
    onPointerDown={(event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.currentTarget.focus();
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { pointer: event.pointerId, x: event.clientX, width };
      setDragging(true);
    }}
    onPointerMove={(event) => {
      const start = drag.current;
      if (start?.pointer === event.pointerId) onResize(clamp(start.width + direction * (event.clientX - start.x)), false);
    }}
    onPointerUp={(event) => {
      const start = drag.current;
      if (start?.pointer !== event.pointerId) return;
      onResize(clamp(start.width + direction * (event.clientX - start.x)), true);
      drag.current = null;
      setDragging(false);
    }}
    onLostPointerCapture={() => {
      if (!drag.current) return;
      onResize(drag.current.width, true);
      drag.current = null;
      setDragging(false);
    }}
    onKeyDown={(event) => {
      const steps: Record<string, number> = {
        ArrowLeft: width - 12 * direction, ArrowRight: width + 12 * direction, Home: minimum, End: maximum,
      };
      if (!Object.hasOwn(steps, event.key)) return;
      event.preventDefault();
      onResize(clamp(steps[event.key]), true);
    }}
  />;
}
