import { getAuthToken } from './client';
import type { WsMessage } from './contract-types';

export type SocketState = 'live' | 'reconnecting' | 'offline';

export interface RunSocketHandlers {
  onMessage: (msg: WsMessage) => void;
  onStateChange: (state: SocketState) => void;
  onReconnect?: () => void;
}

export function connectRunSocket(
  runId: string,
  handlers: RunSocketHandlers,
): () => void {
  let ws: WebSocket | null = null;
  let closedByCaller = false;
  let attempt = 0;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let hasConnectedOnce = false;

  const connect = () => {
    if (closedByCaller) return;
    const token = getAuthToken() ?? '';
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const url = `${proto}//${window.location.host}/ws/runs/${encodeURIComponent(runId)}?token=${encodeURIComponent(token)}`;

    try {
      ws = new WebSocket(url);
    } catch {
      scheduleReconnect();
      return;
    }

    ws.onopen = () => {
      const reconnected = hasConnectedOnce;
      hasConnectedOnce = true;
      attempt = 0;
      handlers.onStateChange('live');
      if (reconnected) {
        handlers.onReconnect?.();
      }
    };

    ws.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data as string) as WsMessage;
        handlers.onMessage(data);
      } catch {
        // Ignore malformed messages
      }
    };

    ws.onclose = () => {
      if (closedByCaller) {
        handlers.onStateChange('offline');
        return;
      }
      scheduleReconnect();
    };

    ws.onerror = () => {
      ws?.close();
    };
  };

  const scheduleReconnect = () => {
    if (closedByCaller) return;
    handlers.onStateChange('reconnecting');
    const delay = Math.min(1000 * 2 ** attempt, 15000);
    attempt += 1;
    reconnectTimer = setTimeout(connect, delay);
  };

  connect();

  return () => {
    closedByCaller = true;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    ws?.close();
    handlers.onStateChange('offline');
  };
}
