import { buildApiWebSocketUrl } from "../lib/api";

import type { RealtimeSocketMessage } from "./types";

type RealtimeSocketEventHandlers = {
  onClose?: (event: CloseEvent) => void;
  onError?: (event: Event) => void;
  onMessage?: (message: RealtimeSocketMessage) => void;
  onOpen?: (event: Event) => void;
};

type WebSocketFactory = new (url: string) => WebSocketLike;

export type WebSocketLike = {
  addEventListener(
    type: "open" | "close" | "error" | "message",
    listener: (event: Event) => void,
  ): void;
  close(code?: number, reason?: string): void;
  removeEventListener(
    type: "open" | "close" | "error" | "message",
    listener: (event: Event) => void,
  ): void;
};

export type RealtimeSocketConnection = {
  close: (code?: number, reason?: string) => void;
  socket: WebSocketLike;
  url: string;
};

type ConnectRealtimeSocketOptions = RealtimeSocketEventHandlers & {
  ticket: string;
  webSocketFactory?: WebSocketFactory;
};

export async function connectRealtimeSocket({
  onClose,
  onError,
  onMessage,
  onOpen,
  ticket,
  webSocketFactory = WebSocket as unknown as WebSocketFactory,
}: ConnectRealtimeSocketOptions): Promise<RealtimeSocketConnection> {
  const url = await buildApiWebSocketUrl(
    `/realtime/ws?ticket=${encodeURIComponent(ticket)}`,
  );
  const socket = new webSocketFactory(url);

  if (onOpen !== undefined) {
    socket.addEventListener("open", onOpen);
  }

  if (onClose !== undefined) {
    socket.addEventListener("close", onClose as (event: Event) => void);
  }

  if (onError !== undefined) {
    socket.addEventListener("error", onError);
  }

  if (onMessage !== undefined) {
    socket.addEventListener("message", (event: Event) => {
      const messageEvent = event as MessageEvent<string>;
      onMessage(JSON.parse(messageEvent.data) as RealtimeSocketMessage);
    });
  }

  return {
    close: (code?: number, reason?: string) => {
      socket.close(code, reason);
    },
    socket,
    url,
  };
}
