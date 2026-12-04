import { useEffect, useRef, useState } from "react";

import { AdsPanel } from "./AdsPanel";
import {
  ApiError,
  createConversation,
  deleteConversation,
  getMessages,
  listConversations,
  type Conversation,
} from "./api";
import { Chat, type UiMessage } from "./Chat";
import { CHAT_LIMIT, ChatList } from "./ChatList";

const STORAGE_KEY = "copilot.conversationId";
const CAPACITY_MESSAGE = "Delete one first. Five is the maximum.";

export function App() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [banner, setBanner] = useState<string | null>(null);
  const [listBanner, setListBanner] = useState<string | null>(null);
  const [view, setView] = useState<"chat" | "ads">("chat");
  const activeId = useRef<string | null>(null);
  const chats = useRef<Conversation[]>([]);
  const openToken = useRef(0);
  const creating = useRef(false);

  useEffect(() => {
    chats.current = conversations;
  }, [conversations]);

  useEffect(() => {
    let stopped = false;

    async function load() {
      try {
        const items = await listConversations();
        if (stopped) return;
        if (items.length === 0) {
          chats.current = [];
          setConversations([]);
          activeId.current = null;
          setConversationId(null);
          setMessages([]);
          localStorage.removeItem(STORAGE_KEY);
          return;
        }
        chats.current = items;
        setConversations(items);
        const stored = localStorage.getItem(STORAGE_KEY);
        const chosen = items.find((item) => item.id === stored) ?? items[0];
        await showChat(chosen.id, ++openToken.current);
      } catch (error) {
        if (!stopped) setBanner(messageFrom(error, "The conversation could not be opened."));
      }
    }

    void load();
    return () => {
      stopped = true;
      openToken.current += 1;
    };
  }, []);

  async function showChat(id: string, token: number) {
    activeId.current = id;
    setConversationId(id);
    localStorage.setItem(STORAGE_KEY, id);
    setMessages([]);
    try {
      const history = await getMessages(id);
      if (openToken.current !== token) return;
      setMessages(history);
    } catch (error) {
      if (openToken.current === token) {
        setBanner(messageFrom(error, "The conversation could not be opened."));
      }
    }
  }

  function applyMessages(id: string, next: UiMessage[]) {
    if (activeId.current !== id) return;
    setMessages(next);
    const first = next.find((message) => message.role === "user");
    if (!first) return;
    setConversations((items) =>
      items.map((item) =>
        item.id === id && !item.title ? { ...item, title: shortTitle(first.content) } : item,
      ),
    );
  }

  async function openChat(id: string) {
    setBanner(null);
    setView("chat");
    await showChat(id, ++openToken.current);
  }

  async function newChat() {
    if (creating.current) return;
    if (chats.current.length >= CHAT_LIMIT) {
      setListBanner(CAPACITY_MESSAGE);
      return;
    }
    creating.current = true;
    setListBanner(null);
    setBanner(null);
    try {
      const id = await createConversation();
      const created = blankConversation(id);
      const next = [created, ...chats.current];
      chats.current = next;
      setConversations(next);
      setView("chat");
      await showChat(id, ++openToken.current);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        setListBanner(error.message);
        return;
      }
      setBanner(messageFrom(error, "The conversation could not be opened."));
    } finally {
      creating.current = false;
    }
  }

  async function removeChat(id: string) {
    setListBanner(null);
    try {
      await deleteConversation(id);
    } catch (error) {
      setListBanner(messageFrom(error, "The chat could not be deleted."));
      return;
    }
    const remaining = chats.current.filter((item) => item.id !== id);
    chats.current = remaining;
    setConversations(remaining);
    if (activeId.current !== id) return;
    if (remaining.length === 0) {
      activeId.current = null;
      setConversationId(null);
      setMessages([]);
      localStorage.removeItem(STORAGE_KEY);
      return;
    }
    await showChat(remaining[0].id, ++openToken.current);
  }

  return (
    <main className={view === "chat" ? "shell shell-grow" : "shell"}>
      <ChatList
        conversations={conversations}
        activeId={conversationId}
        banner={listBanner}
        onNew={() => void newChat()}
        onOpen={(id) => void openChat(id)}
        onDelete={(id) => void removeChat(id)}
      />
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
          <Chat
            key={conversationId ?? "none"}
            conversationId={conversationId}
            messages={messages}
            onMessages={applyMessages}
          />
        ) : (
          <AdsPanel />
        )}
      </div>
    </main>
  );
}

function blankConversation(id: string): Conversation {
  return { id, title: null, created_at: null, updated_at: null };
}

function shortTitle(message: string): string {
  const text = message.split(/\s+/).join(" ").trim();
  if (text.length <= 80) return text;
  return `${text.slice(0, 79).trimEnd()}…`;
}

function messageFrom(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message;
  return fallback;
}
