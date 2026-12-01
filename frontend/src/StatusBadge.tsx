import type { UploadStatus } from "./api";

const STAGE_LABEL: Record<string, string> = {
  parse: "parsing",
  chunk: "chunking",
  embed: "embedding",
  store: "storing",
};

export function statusLabel(upload: UploadStatus): string {
  if (upload.status === "queued") return "Queued";
  if (upload.status === "processing") {
    const stage = upload.stage ? STAGE_LABEL[upload.stage] ?? upload.stage : "";
    return stage ? `Processing: ${stage}` : "Processing";
  }
  if (upload.status === "ready") return "Ready";
  if (upload.status === "failed") {
    return upload.error ? `Failed: ${upload.error}` : "Failed";
  }
  return upload.status;
}

export function StatusBadge({ upload }: { upload: UploadStatus }) {
  return <span className={`badge badge-${upload.status}`}>{statusLabel(upload)}</span>;
}
