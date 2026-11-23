import { useMemo, useState } from "react";
import { artifactPath, download, runs, type Artifact, type Run } from "../api/api";
import { IconDownload, IconSearch, IconSortDown, IconSortUp } from "../components/icons";
import { errText, useLoad } from "../components/ui";
import type { TabProps } from "./types";
import { ART, EXPORT_STAGE } from "./viewers/artifactNames";
import { availability } from "./viewers/availability";
import { BOM_STAGES, FIG } from "./viewers/tabMeta";
import { EXT_COL, extPrice, filterRows, groupRows, parseBom, sortRows, totals, type Bom, type BomRow, type Sort } from "./viewers/bom";
import { ViewerError, ViewerLoading } from "./CanvasStates";
import { ViewerEmpty } from "./viewers/ViewerStates";
import "../styles/viewers.css";


export function BomTab({ run, artifacts }: TabProps) {
  const avail = availability({ run, artifacts, wanted: [ART.bomCsv], stages: [EXPORT_STAGE, ...BOM_STAGES.filter((s) => s !== EXPORT_STAGE)], label: "bill of materials" });
  if (avail.kind === "empty") return <ViewerEmpty fig={FIG.bom} title="Bill of materials" run={run} avail={avail} rawLabel=".csv" />;
  return <BomViewer run={run} artifact={avail.artifact} />;
}

const money = (n: number, digits = 2): string => n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
/** Unit prices run from 0.002 to 9: four decimals everywhere keeps the column aligned. */
const unitMoney = (n: number): string => money(n, 4);

function BomViewer({ run, artifact }: { run: Run; artifact: Artifact }) {
  const csv = useLoad(() => runs.artifactText(run.id, artifact.name), `bom:${run.id}:${artifact.sha256}`);
  const parsed = useMemo(() => {
    if (csv.data === undefined) return undefined;
    try {
      const bom = parseBom(String(csv.data));
      return bom.columns.header.length ? { bom } : { error: new Error("The BOM file is empty") };
    } catch (e) {
      return { error: e };
    }
  }, [csv.data]);

  if (csv.error && csv.data === undefined) return <ViewerError fig={FIG.bom} what="bill of materials" error={csv.error} onRetry={() => void csv.reload()} />;
  if (!parsed) return <ViewerLoading fig={FIG.bom} what="bill of materials" phase="download" />;
  if ("error" in parsed) return <ViewerError fig={FIG.bom} what="bill of materials" error={parsed.error} onRetry={() => void csv.reload()} />;
  return <BomTable run={run} artifact={artifact} bom={parsed.bom} />;
}

function BomTable({ run, artifact, bom }: { run: Run; artifact: Artifact; bom: Bom }) {
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState(true);
  const [sort, setSort] = useState<Sort | null>(null);
  const [err, setErr] = useState<unknown>();
  const c = bom.columns;
  const hasPrice = c.price >= 0;

  const base = useMemo(() => (group ? groupRows(bom) : bom.rows), [bom, group]);
  const shown = useMemo(() => sortRows(filterRows(base, query), sort, c), [base, query, sort, c]);
  const all = useMemo(() => totals(base, hasPrice), [base, hasPrice]);
  const sub = useMemo(() => totals(shown, hasPrice), [shown, hasPrice]);
  const filtered = shown.length !== base.length;

  const numericCols = new Set([c.qty, c.price].filter((i) => i >= 0));
  const toggle = (col: number) =>
    setSort((s) => (s?.col !== col ? { col, dir: "asc" } : s.dir === "asc" ? { col, dir: "desc" } : null));
  const ariaSort = (col: number) => (sort?.col === col ? (sort.dir === "asc" ? "ascending" : "descending") : "none");

  const head = (col: number, text: string, right: boolean) => (
    <th key={col} scope="col" aria-sort={ariaSort(col)} className={right ? "num" : undefined}>
      <button type="button" className="ghost th-btn" onClick={() => toggle(col)}>
        {text}
        <span className="sort-ind" aria-hidden="true">
          {sort?.col === col ? sort.dir === "asc" ? <IconSortUp /> : <IconSortDown /> : null}
        </span>
      </button>
    </th>
  );

  const roles = c.header.map((_, i) =>
    i === c.designator ? "refs" : i === c.comment ? "comment" : i === c.footprint ? "footprint" : i === c.mpn ? "mpn" : i === c.lcsc ? "lcsc" : i === c.qty ? "qty" : i === c.price ? "price" : "other",
  );
  const cell = (r: BomRow, i: number) => {
    const v = r.cells[i];
    if (i === c.price) return r.price === undefined ? <span className="dash">—</span> : unitMoney(r.price);
    if (v === "") return <span className="dash">—</span>;
    if (i === c.designator && r.designators.length > 1) return r.designators.join(", "); // wraps between designators
    return v;
  };

  return (
    <div className="bom">
      <div className="bom-bar">
        <div className="bom-search">
          <IconSearch />
          <input type="search" aria-label="Filter parts" placeholder="Filter by value, designator, MPN…" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <label className="bom-group">
          <input type="checkbox" checked={group} onChange={(e) => setGroup(e.target.checked)} />
          Group identical parts
        </label>
        <span className="spacer" />
        <dl className="bom-stats">
          <div>
            <dt className="label">Lines</dt>
            <dd>{filtered ? `${sub.lines} / ${all.lines}` : all.lines}</dd>
          </div>
          <div>
            <dt className="label">Parts</dt>
            <dd>{filtered ? `${sub.parts} / ${all.parts}` : all.parts}</dd>
          </div>
          {all.cost !== undefined && (
            <div>
              <dt className="label">Cost</dt>
              <dd>${money(filtered ? (sub.cost ?? 0) : all.cost)}</dd>
            </div>
          )}
        </dl>
        <button
          type="button"
          onClick={async () => {
            setErr(undefined);
            try {
              await download(artifactPath(run.id, artifact.name), "bom.csv");
            } catch (e) {
              setErr(e);
            }
          }}
        >
          <IconDownload />
          Download CSV
        </button>
      </div>
      {err ? (
        <div className="err" role="alert">
          {errText(err)}
        </div>
      ) : null}
      <div className="bom-scroll" tabIndex={0} role="region" aria-label="Bill of materials table">
        <table className="bom-table">
          <colgroup>
            {roles.map((role, i) => (
              <col key={i} className={`col-${role}`} />
            ))}
            {hasPrice && <col className="col-ext" />}
          </colgroup>
          <thead>
            <tr>
              {c.header.map((h, i) => head(i, i === c.price && /^unit.?price/i.test(h) ? "Unit USD" : h, numericCols.has(i)))}
              {hasPrice && head(EXT_COL, "Ext.", true)}
            </tr>
          </thead>
          <tbody>
            {shown.map((r, k) => (
              <tr key={k} className={r.price === undefined && hasPrice ? "unpriced" : undefined}>
                {c.header.map((_, i) => (
                  <td key={i} className={numericCols.has(i) ? "num" : i === c.designator ? "refs" : undefined} title={i === c.designator || numericCols.has(i) ? undefined : r.cells[i] || undefined}>
                    {cell(r, i)}
                  </td>
                ))}
                {hasPrice && <td className="num">{extPrice(r) === undefined ? <span className="dash">—</span> : unitMoney(extPrice(r)!)}</td>}
              </tr>
            ))}
            {!shown.length && (
              <tr>
                <td className="bom-none" colSpan={c.header.length + (hasPrice ? 1 : 0)}>
                  No parts match “{query}”
                </td>
              </tr>
            )}
          </tbody>
          <tfoot>
            <tr>
              {c.header.map((_, i) => (
                <td key={i} className={numericCols.has(i) ? "num" : undefined}>
                  {i === 0 ? (
                    <span className="label">
                      Total · {sub.lines} {sub.lines === 1 ? "line" : "lines"}
                    </span>
                  ) : i === c.qty ? (
                    sub.parts
                  ) : null}
                </td>
              ))}
              {hasPrice && <td className="num total-cost">{sub.cost !== undefined ? `$${money(sub.cost)}` : ""}</td>}
            </tr>
            {hasPrice && sub.unpriced > 0 && (
              <tr className="foot-note">
                <td colSpan={c.header.length + 1}>{sub.unpriced} {sub.unpriced === 1 ? "line has" : "lines have"} no price and {sub.unpriced === 1 ? "is" : "are"} not in the total.</td>
              </tr>
            )}
          </tfoot>
        </table>
      </div>
    </div>
  );
}
