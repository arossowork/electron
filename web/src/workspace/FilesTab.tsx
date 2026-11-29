import { useState } from "react";
import { artifactPath, download } from "../api/api";
import { ErrorBox, fmtBytes } from "../components/ui";
import { IconDownload } from "../components/icons";
import { CanvasEmpty } from "./CanvasStates";
import type { TabProps } from "./types";
import { FIG } from "./viewers/tabMeta";

export function FilesTab({ run, artifacts }: TabProps) {
  const [err, setErr] = useState<unknown>();
  if (!artifacts.length)
    return (
      <CanvasEmpty
        fig={FIG.files}
        title="No files yet"
        state={run.status === "running" ? "running" : "pending"}
        message="Artifacts are listed when the run ends"
      />
    );
  return (
    <div className="tab-scroll pad">
      <ErrorBox error={err} />
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Stage</th>
              <th>Size</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {artifacts.map((a) => (
              <tr key={a.name}>
                <td>
                  <code>{a.name}</code>
                </td>
                <td className="muted">{a.stage_key ?? ""}</td>
                <td className="muted">{fmtBytes(a.size)}</td>
                <td className="right">
                  <button
                    type="button"
                    aria-label={`Download ${a.name}`}
                    onClick={async () => {
                      setErr(undefined);
                      try {
                        await download(artifactPath(run.id, a.name), a.name.split("/").pop() ?? a.name);
                      } catch (x) {
                        setErr(x);
                      }
                    }}
                  >
                    <IconDownload />
                    Download
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
