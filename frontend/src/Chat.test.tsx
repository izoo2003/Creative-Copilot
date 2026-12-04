import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Chat } from "./Chat";

vi.mock("./api", () => ({
  ApiError: class ApiError extends Error {
    status = 0;
  },
  listUploads: vi.fn(() => Promise.resolve([])),
  uploadFile: vi.fn(),
  sendMessage: vi.fn(),
  traceUrl: (id: string) => id,
}));

describe("Chat empty state", () => {
  it("tells you to create a chat", async () => {
    render(<Chat conversationId={null} messages={[]} onMessages={() => {}} />);
    expect(await screen.findByText("No chat yet.")).toBeInTheDocument();
    expect(screen.getByText("Use New chat, then ask about the brand guide or the ads.")).toBeInTheDocument();
  });

  it("tells you what to ask in an empty conversation", async () => {
    render(<Chat conversationId="chat-1" messages={[]} onMessages={() => {}} />);
    expect(await screen.findByText("Nothing in this chat yet.")).toBeInTheDocument();
    expect(screen.getByText("Ask about the brand guide or the ads, or attach a file.")).toBeInTheDocument();
  });
});
