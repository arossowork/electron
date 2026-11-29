import { describe, expect, it } from "vitest";
import type { Artifact, Run } from "../../api/api";
import { availability } from "./availability";

const run = (status: string, stages: Array<[string, string]>): Run => ({ id: "r1", status, stages: stages.map(([stage, st]) => ({ stage, status: st })) }) as unknown as Run;
const art = (name: string): Artifact => ({ name, stage_key: null, sha256: "0".repeat(64), size: 1, media_type: "x" }) as Artifact;
const base = { wanted: ["fab/sch_svg"], stages: ["fab"], label: "schematic drawing", raw: "sch/schematic" };

describe("availability", () => {
  it("is ready when the artifact exists", () => {
    const a = availability({ ...base, run: run("succeeded", [["fab", "succeeded"]]), artifacts: [art("fab/sch_svg")] });
    expect(a.kind).toBe("ready");
  });
  it("waits while the stage has not run, runs, or the run has not ended", () => {
    expect(availability({ ...base, run: run("running", []), artifacts: [] })).toMatchObject({ kind: "empty", state: "pending", message: "Available when the fab stage completes" });
    expect(availability({ ...base, run: run("running", [["fab", "running"]]), artifacts: [] })).toMatchObject({ state: "running" });
    const done = availability({ ...base, run: run("running", [["fab", "succeeded"]]), artifacts: [] });
    expect(done).toMatchObject({ state: "running" });
    expect((done as { message: string }).message).toMatch(/when the run ends/);
  });
  it("explains a run that failed before fab", () => {
    const a = availability({ ...base, run: run("failed", [["layout", "failed"]]), artifacts: [] });
    expect(a).toMatchObject({ kind: "empty", state: "failed" });
    expect((a as { message: string }).message).toMatch(/failed before the fab stage ran/);
  });
  it("explains a failed fab stage and offers the raw file", () => {
    const a = availability({ ...base, run: run("failed", [["fab", "failed"]]), artifacts: [art("sch/schematic")] });
    expect(a).toMatchObject({ kind: "empty", state: "failed" });
    expect((a as { raw?: Artifact }).raw?.name).toBe("sch/schematic");
  });
  it("names the missing artifact when fab ran without it", () => {
    const a = availability({ ...base, run: run("succeeded", [["fab", "succeeded"]]), artifacts: [art("sch/schematic")] });
    expect((a as { message: string }).message).toContain("fab/sch_svg");
    expect((a as { raw?: Artifact }).raw).toBeDefined();
  });
  it("takes the first wanted name that exists", () => {
    const a = availability({ ...base, wanted: ["fab/bom_csv", "fab/bom.csv"], run: run("succeeded", [["fab", "succeeded"]]), artifacts: [art("fab/bom.csv")] });
    expect(a).toMatchObject({ kind: "ready", name: "fab/bom.csv" });
  });
});
