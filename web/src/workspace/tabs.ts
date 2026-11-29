import { createElement, lazy, type ReactNode } from "react";
import type { Run } from "../api/api";
import {
  IconCube,
  IconFiles,
  IconList,
  IconOverview,
  IconPcb,
  IconReport,
  IconSchematic,
  IconTerminal,
} from "../components/icons";
import { FilesTab } from "./FilesTab";
import { LogTab } from "./LogTab";
import { OverviewTab } from "./OverviewTab";
import { ReportTab } from "./ReportTab";
import { stageState } from "./stages";
import type { TabId, TabProps } from "./types";
import { BOM_STAGES, FIG, PCB_STAGES, SCHEMATIC_STAGES, THREE_D_STAGES } from "./viewers/tabMeta";

export interface TabContext extends TabProps {
  /** Log lines (Log tab). */
  log: string[];
  /** Reload the run after an action such as cancel (Overview tab). */
  onChanged: () => Promise<void>;
}

export interface TabDef {
  id: TabId;
  label: string;
  icon: ReactNode;
  /** The tab shows a live dot while a stage with one of these names runs (`true`: while the run is active). */
  live: (run: Run) => boolean;
  render: (ctx: TabContext) => ReactNode;
  /** Lazy tabs: the figure caption and the noun of the skeleton shown while the chunk loads. */
  loading?: { fig: string; what: string };
  /** Keep the tab mounted (hidden) after its first visit, so zoom, camera and filters survive a switch. */
  keepAlive?: boolean;
}

// The viewers are separate chunks: the schematic, PCB and BOM viewers (pan and zoom, SVG processing) and the 3D tab.
// The three.js engine is a further chunk that the 3D tab itself loads on first use (workspace/viewers/threeScene.ts).
const SchematicTab = lazy(() => import("./SchematicTab").then((m) => ({ default: m.SchematicTab })));
const PcbTab = lazy(() => import("./PcbTab").then((m) => ({ default: m.PcbTab })));
const ThreeDTab = lazy(() => import("./ThreeDTab").then((m) => ({ default: m.ThreeDTab })));
const BomTab = lazy(() => import("./BomTab").then((m) => ({ default: m.BomTab })));

const running =
  (...names: string[]) =>
  (run: Run) =>
    stageState(run, ...names) === "running";

/** The canvas tabs in display order. Each tab is a component in its own file; this list is the only place that knows them all. */
export const TABS: TabDef[] = [
  {
    id: "overview",
    label: "Overview",
    icon: createElement(IconOverview),
    live: (run) => run.status === "running",
    render: ({ run, artifacts, onChanged }) => createElement(OverviewTab, { run, artifacts, onChanged }),
  },
  {
    id: "schematic",
    label: "Schematic",
    icon: createElement(IconSchematic),
    live: running(...SCHEMATIC_STAGES),
    render: ({ run, artifacts }) => createElement(SchematicTab, { run, artifacts }),
    loading: { fig: FIG.schematic, what: "schematic viewer" },
    keepAlive: true,
  },
  {
    id: "pcb",
    label: "PCB",
    icon: createElement(IconPcb),
    live: running(...PCB_STAGES),
    render: ({ run, artifacts }) => createElement(PcbTab, { run, artifacts }),
    loading: { fig: FIG.pcb, what: "board viewer" },
    keepAlive: true,
  },
  {
    id: "3d",
    label: "3D",
    icon: createElement(IconCube),
    live: running(...THREE_D_STAGES),
    render: ({ run, artifacts }) => createElement(ThreeDTab, { run, artifacts }),
    loading: { fig: FIG.threeD, what: "3D viewer" },
    keepAlive: true,
  },
  {
    id: "bom",
    label: "BOM",
    icon: createElement(IconList),
    live: running(...BOM_STAGES),
    render: ({ run, artifacts }) => createElement(BomTab, { run, artifacts }),
    loading: { fig: FIG.bom, what: "bill of materials" },
    keepAlive: true,
  },
  {
    id: "report",
    label: "Report",
    icon: createElement(IconReport),
    live: () => false,
    render: ({ run, artifacts }) => createElement(ReportTab, { run, artifacts }),
  },
  {
    id: "files",
    label: "Files",
    icon: createElement(IconFiles),
    live: () => false,
    render: ({ run, artifacts }) => createElement(FilesTab, { run, artifacts }),
  },
  {
    id: "log",
    label: "Log",
    icon: createElement(IconTerminal),
    live: (run) => run.status === "running",
    render: ({ run, artifacts, log }) => createElement(LogTab, { run, artifacts, lines: log }),
  },
];

export const DEFAULT_TAB: TabId = "overview";

export function parseTab(v: string | null | undefined): TabId {
  return TABS.find((t) => t.id === v)?.id ?? DEFAULT_TAB;
}
