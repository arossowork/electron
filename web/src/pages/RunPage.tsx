import { useParams } from "react-router-dom";
import { useRunData } from "../workspace/useRunData";
import { Workspace } from "../workspace/Workspace";

/** `/runs/:runId`: the full-height workspace (rail with the conversation, canvas with the tabs). */
export function RunPage() {
  const { runId = "" } = useParams();
  const data = useRunData(runId);
  return <Workspace key={runId} runId={runId} data={data} />;
}
