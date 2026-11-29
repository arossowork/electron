import { forwardRef } from "react";
import { IconX } from "../../components/icons";
import type { ChipData } from "./netmap";

/**
 * The label of the highlighted net: its name, the part under the pointer, and its pins (`R128.1, V4A.2, ...`). Under the
 * pointer while hovering (`mode="hover"`, the viewer moves it), docked at the top while a selection is pinned.
 */
export const SchChip = forwardRef<HTMLDivElement, { data: ChipData; mode: "hover" | "pinned"; onClear?: () => void }>(function SchChip({ data, mode, onClear }, ref) {
  return (
    <div ref={ref} className="sch-chip" data-mode={mode} role="status" aria-live="polite" data-testid="sch-chip">
      <div className="sch-chip-head">
        <span className="sch-chip-name">{data.title}</span>
        {data.sub && <span className="sch-chip-sub">{data.sub}</span>}
        {mode === "pinned" && (
          <button type="button" className="ghost icon-btn sch-chip-close" aria-label="Clear selection (Esc)" title="Clear (Esc)" onClick={onClear}>
            <IconX />
          </button>
        )}
      </div>
      {data.pins.length > 0 && (
        <div className="sch-chip-pins">
          {data.pins.join(", ")}
          {data.more > 0 && <span className="sch-chip-more">{`, +${data.more} more`}</span>}
        </div>
      )}
    </div>
  );
});
