import type { Conversation } from "./api";

export const CHAT_LIMIT = 5;

export function ChatList({
  conversations,
  activeId,
  banner,
  onNew,
  onOpen,
  onDelete,
}: {
  conversations: Conversation[];
  activeId: string | null;
  banner: string | null;
  onNew: () => void;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  return (
    <section className="panel" aria-label="Chats">
      <div className="chat-rail">
        <div className="chat-list-head">
          <h2>Chats</h2>
          <button type="button" onClick={onNew}>
            New chat
          </button>
        </div>
        {banner ? (
          <p className="banner" role="alert">
            {banner}
          </p>
        ) : null}
        <ul className="chat-list">
          {conversations.length === 0 ? <li className="muted">No chats yet.</li> : null}
          {conversations.map((chat) => {
            const label = chat.title || "New chat";
            const active = chat.id === activeId;
            return (
              <li key={chat.id}>
                <button
                  type="button"
                  className={active ? "chat-row chat-row-on" : "chat-row"}
                  aria-current={active ? "true" : undefined}
                  title={label}
                  onClick={() => onOpen(chat.id)}
                >
                  {label}
                </button>
                <button
                  type="button"
                  className="chat-delete"
                  aria-label={`Delete ${label}`}
                  onClick={() => onDelete(chat.id)}
                >
                  Delete
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
