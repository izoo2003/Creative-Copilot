import { useEffect, useState, type DragEvent } from "react";

import { ApiError, listUploads, uploadFile, type UploadStatus } from "./api";
import { StatusBadge } from "./StatusBadge";

const POLL_MS = 1500;

export function UploadPanel({ conversationId }: { conversationId: string | null }) {
  const [uploads, setUploads] = useState<UploadStatus[]>([]);
  const [banner, setBanner] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let stopped = false;
    let timer = 0;

    async function tick() {
      try {
        const items = await listUploads();
        if (stopped) return;
        setUploads(items);
        const active = items.some((item) => item.status === "queued" || item.status === "processing");
        if (active) timer = window.setTimeout(tick, POLL_MS);
      } catch (error) {
        if (!stopped) setBanner(messageFrom(error));
      }
    }

    void tick();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [refreshKey]);

  async function send(file: File | undefined) {
    if (!file) return;
    setBanner(null);
    try {
      await uploadFile(file, conversationId);
      setRefreshKey((value) => value + 1);
    } catch (error) {
      setBanner(messageFrom(error));
    }
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    void send(event.dataTransfer.files[0]);
  }

  return (
    <section className="panel" aria-label="Uploads">
      <h2>Uploads</h2>
      <label
        className={dragging ? "drop drop-hot" : "drop"}
        htmlFor="upload-file"
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <input
          id="upload-file"
          type="file"
          accept=".pdf,.txt,application/pdf,text/plain"
          onChange={(event) => {
            void send(event.target.files?.[0]);
            event.target.value = "";
          }}
        />
        Drop a PDF or text file, or choose one
      </label>
      {banner ? (
        <p className="banner" role="alert">
          {banner}
        </p>
      ) : null}
      <ul className="upload-list">
        {uploads.length === 0 ? <li className="muted">No files yet.</li> : null}
        {uploads.map((upload) => (
          <li key={upload.document_id}>
            <span className="filename">{upload.filename}</span>
            <StatusBadge upload={upload} />
            {uploadFacts(upload) ? <span className="muted">{uploadFacts(upload)}</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function uploadFacts(upload: UploadStatus): string | null {
  const parts: string[] = [];
  if (upload.page_count != null) parts.push(`${upload.page_count} pages`);
  if (upload.chunk_count != null) parts.push(`${upload.chunk_count} chunks`);
  if (upload.embed_tokens) parts.push(`${upload.embed_tokens} embed tokens`);
  if (upload.embed_cost_usd) parts.push(`$${upload.embed_cost_usd.toFixed(4)}`);
  return parts.length ? parts.join(" · ") : null;
}

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The upload could not be started.";
}
