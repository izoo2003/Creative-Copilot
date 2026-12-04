import { createContext, useContext, useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";

import { ApiError, listUploads, uploadFile, type UploadStatus } from "./api";
import { StatusBadge } from "./StatusBadge";

const POLL_MS = 1500;

type UploadActions = {
  uploads: UploadStatus[];
  banner: string | null;
  send: (file: File | undefined) => Promise<void>;
};

const UploadContext = createContext<UploadActions | null>(null);

export function Uploads({
  conversationId,
  children,
}: {
  conversationId: string | null;
  children: ReactNode;
}) {
  const actions = useUploadActions(conversationId);
  return <UploadContext.Provider value={actions}>{children}</UploadContext.Provider>;
}

export function UploadStatus() {
  const { uploads, banner } = useUploads();
  return (
    <>
      {banner ? (
        <p className="banner" role="alert">
          {banner}
        </p>
      ) : null}
      {uploads.length ? (
        <ul className="file-chips" aria-label="Uploads">
          {uploads.map((upload) => (
            <li key={upload.document_id}>
              <span className="filename">{upload.filename}</span>
              <StatusBadge upload={upload} />
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

export function AttachButton({ disabled }: { disabled: boolean }) {
  const { send } = useUploads();
  const input = useRef<HTMLInputElement>(null);

  return (
    <>
      <button
        type="button"
        className="attach"
        disabled={disabled}
        onClick={() => input.current?.click()}
      >
        Attach
      </button>
      <input
        ref={input}
        className="sr"
        tabIndex={-1}
        type="file"
        accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
        disabled={disabled}
        onChange={(event) => {
          void send(event.target.files?.[0]);
          event.target.value = "";
        }}
      />
    </>
  );
}

export function useUploads(): UploadActions {
  const actions = useContext(UploadContext);
  if (!actions) throw new Error("Uploads are missing around this chat.");
  return actions;
}

export function onComposerDrop(
  event: DragEvent<HTMLFormElement>,
  send: (file: File | undefined) => Promise<void>,
) {
  event.preventDefault();
  void send(event.dataTransfer.files[0]);
}

function useUploadActions(conversationId: string | null): UploadActions {
  const [uploads, setUploads] = useState<UploadStatus[]>([]);
  const [banner, setBanner] = useState<string | null>(null);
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

  return { uploads, banner, send };
}

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The upload could not be started.";
}
