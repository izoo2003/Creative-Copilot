import { useEffect, useState } from "react";

import { AdsPanel } from "./AdsPanel";
import { ApiError, createConversation, getMessages } from "./api";
import { Chat, type UiMessage } from "./Chat";
import { UploadPanel } from "./UploadPanel";

const STORAGE_KEY = "copilot.conversationId";

export function App() {
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [banner, setBanner] = useState<string | null>(null);
  const [view, setView] = useState<"chat" | "ads">("chat");

  useEffect(() => {
    let stopped = false;

    async function load() {
      const stored = localStorage.getItem(STORAGE_KEY);
      try {
        if (stored) {
          try {
            const history = await getMessages(stored);
            if (stopped) return;
            setConversationId(stored);
            setMessages(history);
            return;
          } catch (error) {
            if (!(error instanceof ApiError && error.status === 404)) throw error;
            localStorage.removeItem(STORAGE_KEY);
          }
        }
        const id = await createConversation();
        if (stopped) return;
        localStorage.setItem(STORAGE_KEY, id);
        setConversationId(id);
        setMessages([]);
      } catch (error) {
        if (!stopped) {
          setBanner(error instanceof ApiError ? error.message : "The conversation could not be opened.");
        }
      }
    }

    void load();
    return () => {
      stopped = true;
    };
  }, []);

  return (
    <main className="shell">
      <UploadPanel conversationId={conversationId} />
      <div className="chat-column">
        <header className="topbar">
          <div>
            <h1>Creative Copilot</h1>
            <p className="muted">Izoo2003 ads and uploaded files.</p>
          </div>
          <div className="view-switch" role="tablist" aria-label="Section">
            <button
              type="button"
              role="tab"
              aria-selected={view === "chat"}
              className={view === "chat" ? "switch-on" : "switch-off"}
              onClick={() => setView("chat")}
            >
              Chat
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "ads"}
              className={view === "ads" ? "switch-on" : "switch-off"}
              onClick={() => setView("ads")}
            >
              Ads
            </button>
          </div>
        </header>
        {banner ? (
          <p className="banner" role="alert">
            {banner}
          </p>
        ) : null}
        {view === "chat" ? (
          <Chat conversationId={conversationId} messages={messages} onMessages={setMessages} />
        ) : (
          <AdsPanel />
        )}
      </div>
    </main>
  );
}
