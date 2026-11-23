import { useEffect, useRef } from "react";
import type { TabProps } from "./types";
import { CanvasEmpty } from "./CanvasStates";

export interface LogTabProps extends TabProps {
  /** The last 200 lines of the run's event stream (see eventLine). */
  lines: string[];
}

const tone = (l: string) => (/\bfailed\b|\bFAIL\b|blocked/.test(l) ? "ln-bad" : /\bPASS\b|completed/.test(l) ? "ln-ok" : "");

export function LogTab({ lines }: LogTabProps) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (el.current) el.current.scrollTop = el.current.scrollHeight;
  }, [lines]);
  if (!lines.length)
    return <CanvasEmpty fig="LOG · EVENT STREAM" title="Nothing logged yet" message="Lines appear here as the run reports progress" />;
  return (
    <div className="tab-scroll pad">
      <div className="log log-full" ref={el} tabIndex={0} role="log" aria-label="Run log">
        {lines.map((l, i) => (
          <div key={i} className={tone(l)}>
            {l}
          </div>
        ))}
      </div>
    </div>
  );
}
