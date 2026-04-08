import { buildApiWebSocketUrl } from "../lib/api";

import type {
  RealtimeDashboardSnapshotRefreshedMessage,
  RealtimeSocketMessage,
} from "./types";

type RealtimeSocketEventHandlers = {
  onClose?: (event: CloseEvent) => void;
  onError?: (event: Event) => void;
  onMalformedMessage?: (payload: {
    error: Error;
    rawData: string;
  }) => void;
  onMessage?: (message: RealtimeSocketMessage) => void;
  onOpen?: (event: Event) => void;
  onSnapshotRefreshRequired?: (payload: {
    message?: RealtimeDashboardSnapshotRefreshedMessage;
    reason: "reconnected" | "server-requested";
  }) => void;
  onStaleStateChange?: (isStale: boolean) => void;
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
  reconnectDelayMs?: number;
  ticket: string;
  webSocketFactory?: WebSocketFactory;
};

function asError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error));
}

export async function connectRealtimeSocket({
  onClose,
  onError,
  onMalformedMessage,
  onMessage,
  onOpen,
  onSnapshotRefreshRequired,
  onStaleStateChange,
  reconnectDelayMs = 1_000,
  ticket,
  webSocketFactory = WebSocket as unknown as WebSocketFactory,
}: ConnectRealtimeSocketOptions): Promise<RealtimeSocketConnection> {
  const url = await buildApiWebSocketUrl(
    `/realtime/ws?ticket=${encodeURIComponent(ticket)}`,
  );
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let refreshOnNextOpen = false;
  let socket = new webSocketFactory(url);
  let isStale = false;
  let isManuallyClosed = false;
  let reconnectAttempt = 0;

  const updateStaleState = (nextIsStale: boolean) => {
    if (isStale === nextIsStale) {
      return;
    }

    isStale = nextIsStale;
    onStaleStateChange?.(nextIsStale);
  };

  const scheduleReconnect = () => {
    if (isManuallyClosed || reconnectTimer !== null) {
      return;
    }

    const delay = Math.min(
      reconnectDelayMs * Math.pow(2, reconnectAttempt),
      30_000,
    );
    reconnectAttempt++;

    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      socket = openSocket();
    }, delay);
  };

  const handleMessage = (event: Event) => {
    const messageEvent = event as MessageEvent<string>;
    const rawData = String(messageEvent.data ?? "");
    let parsedMessage: RealtimeSocketMessage;

    try {
      parsedMessage = JSON.parse(rawData) as RealtimeSocketMessage;
    } catch (error) {
      console.warn(
        "[RealtimeSocket] malformed message:",
        rawData.slice(0, 200),
      );
      onMalformedMessage?.({
        error: asError(error),
        rawData,
      });
      return;
    }

    if (parsedMessage.type === "dashboard.snapshot.refreshed") {
      onSnapshotRefreshRequired?.({
        message: parsedMessage,
        reason: "server-requested",
      });
    }

    onMessage?.(parsedMessage);
  };

  const attachSocketListeners = (nextSocket: WebSocketLike) => {
    nextSocket.addEventListener("open", (event: Event) => {
      reconnectAttempt = 0;
      updateStaleState(false);
      onOpen?.(event);

      if (refreshOnNextOpen) {
        refreshOnNextOpen = false;
        onSnapshotRefreshRequired?.({
          reason: "reconnected",
        });
      }
    });

    nextSocket.addEventListener("close", (event: Event) => {
      onClose?.(event as CloseEvent);

      if (isManuallyClosed) {
        return;
      }

      refreshOnNextOpen = true;
      updateStaleState(true);
      scheduleReconnect();
    });

    if (onError !== undefined) {
      nextSocket.addEventListener("error", onError);
    }

    nextSocket.addEventListener("message", handleMessage);
  };

  const openSocket = () => {
    const nextSocket = new webSocketFactory(url);
    attachSocketListeners(nextSocket);
    return nextSocket;
  };

  attachSocketListeners(socket);

  return {
    close: (code?: number, reason?: string) => {
      isManuallyClosed = true;
      if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      socket.close(code, reason);
    },
    get socket() {
      return socket;
    },
    url,
  };
}
