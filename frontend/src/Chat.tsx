import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ApiError, sendMessage, traceUrl, type Citation, type Evidence, type ModelCall, type Usage } from "./api";
import { CitationChip } from "./CitationChip";
import { EvidencePanel } from "./Evidence";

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
  onMessages: (messages: UiMessage[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, sending]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || !conversationId || sending) return;
    setDraft("");
    setBanner(null);
    setSending(true);
    const next = [...messages, { role: "user" as const, content: text }];
    onMessages(next);
    try {
      const reply = await sendMessage(conversationId, text);
      onMessages([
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
    <section className="chat" aria-label="Chat">
      <div className="thread">
        {messages.length === 0 ? (
          <p className="muted">Ask about the brand guide or the ads.</p>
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
        <div ref={end} />
      </div>
      {banner ? (
        <p className="banner" role="alert">
          {banner}
        </p>
      ) : null}
      <form className="composer" onSubmit={(event) => void submit(event)}>
        <label className="sr" htmlFor="chat-input">
          Message
        </label>
        <textarea
          id="chat-input"
          rows={3}
          value={draft}
          placeholder="Ask a question"
          disabled={!conversationId || sending}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" disabled={!conversationId || sending || !draft.trim()}>
          Send
        </button>
      </form>
    </section>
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
      {citations.length ? (
        <div className="chips">
          {citations.map((citation) => (
            <CitationChip key={citation.cite_id} citation={citation} />
          ))}
        </div>
      ) : null}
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
