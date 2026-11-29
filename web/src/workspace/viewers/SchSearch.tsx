import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type Ref } from "react";
import { IconSearch } from "../../components/icons";
import type { NetIndex, SearchResult } from "./netmap";

/** Find a part by its reference or a net by its name; the list shows the best matches, Enter takes the first. */
export function SchSearch({ index, inputRef, onPick }: { index: NetIndex; inputRef: Ref<HTMLInputElement>; onPick: (r: SearchResult) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();
  const box = useRef<HTMLDivElement>(null);
  const results = useMemo(() => index.search(q, 8), [index, q]);
  useEffect(() => setActive(0), [q]);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const pick = (r: SearchResult) => {
    setQ(r.name);
    setOpen(false);
    onPick(r);
  };
  const onKeyDown = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    e.stopPropagation(); // the viewport's key shortcuts (+ - 0 1, arrows) are not for the search box
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      if (results.length) setActive((a) => (a + (e.key === "ArrowDown" ? 1 : results.length - 1)) % results.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const r = results[active];
      if (r) pick(r);
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (open || q) {
        setOpen(false);
        setQ("");
      } else (e.target as HTMLInputElement).blur();
    }
  };

  return (
    <div ref={box} className="sch-search" role="search">
      <IconSearch />
      <input
        ref={inputRef}
        type="search"
        className="sch-search-input"
        placeholder="Find part or net"
        aria-label="Find a part or a net (press / to focus)"
        role="combobox"
        aria-expanded={open && results.length > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && results[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
        spellCheck={false}
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onFocus={() => q && setOpen(true)}
        onKeyDown={onKeyDown}
      />
      <kbd className="sch-search-key" aria-hidden="true">
        /
      </kbd>
      {open && q.trim() !== "" && (
        <ul id={listId} className="sch-search-list" role="listbox" aria-label="Matches">
          {results.length === 0 && (
            <li className="sch-search-none" role="presentation">
              No part or net matches
            </li>
          )}
          {results.map((r, i) => (
            <li
              key={`${r.kind}|${r.name}`}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              data-active={i === active || undefined}
              onPointerDown={(e) => e.preventDefault()}
              onClick={() => pick(r)}
              onPointerMove={() => setActive(i)}
            >
              <span className="sch-search-kind">{r.kind === "ref" ? "PART" : "NET"}</span>
              <span className="sch-search-name">{r.name}</span>
              <span className="sch-search-detail">{r.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
