import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ApiError, sendMessage, traceUrl, type Citation, type Evidence, type ModelCall, type Usage } from "./api";
import { Citations } from "./CitationChip";
import { EvidencePanel } from "./Evidence";
import { AttachButton, onComposerDrop, UploadStatus, Uploads, useUploads } from "./UploadPanel";

export type UiMessage = {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  tools_used?: string[];
  trace_id?: string | null;
  usage?: Usage;
  evidence?: Evidence;
  calls?: ModelCall[];
};

const TOOL_LABEL: Record<string, string> = {
  query_ad_data: "ad data",
  search_documents: "documents",
};

export function Chat({
  conversationId,
  messages,
  onMessages,
}: {
  conversationId: string | null;
  messages: UiMessage[];
  onMessages: (conversationId: string, messages: UiMessage[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const chat = useRef<HTMLElement>(null);

  useEffect(() => {
    chat.current?.scrollIntoView({ block: "end" });
  }, [messages, sending]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || !conversationId || sending) return;
    setDraft("");
    setBanner(null);
    setSending(true);
    const next = [...messages, { role: "user" as const, content: text }];
    onMessages(conversationId, next);
    try {
      const reply = await sendMessage(conversationId, text);
      onMessages(conversationId, [
        ...next,
        {
          role: "assistant",
          content: reply.answer,
          citations: reply.citations,
          tools_used: reply.tools_used,
          trace_id: reply.trace_id,
          usage: reply.usage,
          evidence: reply.evidence,
          calls: reply.calls,
        },
      ]);
    } catch (error) {
      setBanner(error instanceof ApiError ? error.message : "The answer could not be completed.");
    } finally {
      setSending(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <Uploads conversationId={conversationId}>
    <section className="chat" aria-label="Chat" ref={chat}>
      <div className="thread">
        {messages.length === 0 ? (
          <div className="empty-thread">
            <p>{conversationId ? "Nothing in this chat yet." : "No chat yet."}</p>
            <p className="muted">
              {conversationId
                ? "Ask about the brand guide or the ads, or attach a file."
                : "Use New chat, then ask about the brand guide or the ads."}
            </p>
          </div>
        ) : null}
        {messages.map((message, index) => (
          <article key={index} className={`bubble bubble-${message.role}`}>
            {message.role === "assistant" ? (
              <div className="markdown">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
              </div>
            ) : (
              <p>{message.content}</p>
            )}
            <AnswerMeta message={message} openEvidence={index === lastAssistant(messages)} />
          </article>
        ))}
        {sending ? <p className="muted">Working on an answer…</p> : null}
      </div>
      {banner ? (
        <p className="banner" role="alert">
          {banner}
        </p>
      ) : null}
      <Composer
        draft={draft}
        sending={sending}
        conversationId={conversationId}
        onDraft={setDraft}
        onKeyDown={onKeyDown}
        onSubmit={(event) => void submit(event)}
      />
    </section>
    </Uploads>
  );
}

function Composer({
  draft,
  sending,
  conversationId,
  onDraft,
  onKeyDown,
  onSubmit,
}: {
  draft: string;
  sending: boolean;
  conversationId: string | null;
  onDraft: (value: string) => void;
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
  onSubmit: (event: FormEvent) => void;
}) {
  const { send } = useUploads();
  const locked = !conversationId || sending;

  return (
    <form
      className="composer"
      onSubmit={onSubmit}
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => onComposerDrop(event, send)}
    >
      <UploadStatus />
      <div className="composer-bar">
        <AttachButton disabled={!conversationId} />
        <label className="sr" htmlFor="chat-input">
          Message
        </label>
        <textarea
          id="chat-input"
          rows={3}
          value={draft}
          placeholder="Ask a question"
          disabled={locked}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" disabled={locked || !draft.trim()}>
          Send
        </button>
      </div>
    </form>
  );
}

function lastAssistant(messages: UiMessage[]): number {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role === "assistant") return index;
  }
  return -1;
}

function AnswerMeta({ message, openEvidence }: { message: UiMessage; openEvidence: boolean }) {
  if (message.role !== "assistant") return null;
  const tools = message.tools_used ?? [];
  const citations = message.citations ?? [];
  const usage = usageLine(message.usage);
  const hasEvidence = Boolean(message.evidence?.steps.length || message.calls?.length);
  if (!tools.length && !citations.length && !message.trace_id && !usage && !hasEvidence) return null;
  return (
    <div className="meta">
      {citations.length ? <Citations citations={citations} /> : null}
      {tools.length ? (
        <div className="chips">
          {tools.map((tool) => (
            <span key={tool} className="tag">
              {TOOL_LABEL[tool] ?? tool}
            </span>
          ))}
        </div>
      ) : null}
      <div className="meta-line">
        {usage ? <span>{usage}</span> : null}
        {message.trace_id ? (
          <a href={traceUrl(message.trace_id)} target="_blank" rel="noreferrer">
            Open in Phoenix
          </a>
        ) : null}
      </div>
      <EvidencePanel evidence={message.evidence} calls={message.calls} open={openEvidence} />
    </div>
  );
}

function usageLine(usage: Usage | undefined): string | null {
  if (!usage) return null;
  const tokens = `${usage.input_tokens + usage.output_tokens} tokens`;
  if (usage.cost_usd == null) return tokens;
  return `${tokens} · $${usage.cost_usd.toFixed(4)}`;
}
