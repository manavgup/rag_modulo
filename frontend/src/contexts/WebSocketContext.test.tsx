/**
 * Guards WebSocketProvider connection gating (REACT_APP_WEBSOCKET_ENABLED).
 * System notifications flow through this provider when the socket is enabled.
 */

import React from 'react';
import { render, waitFor } from '@testing-library/react';
import { WebSocketProvider } from './WebSocketContext';
import { NotificationProvider } from './NotificationContext';

const mockWebSocketInstances: Array<{ close: jest.Mock; readyState: number }> = [];

class MockWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  readyState = MockWebSocket.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: ((event: { code: number; reason: string; wasClean: boolean }) => void) | null = null;

  close = jest.fn();

  constructor(_url: string) {
    mockWebSocketInstances.push(this);
  }

  send = jest.fn();
}

jest.mock('./AuthContext', () => ({
  useAuth: () => ({
    user: { token: 'test-token', id: 'user-1' },
  }),
}));

describe('WebSocketProvider', () => {
  const originalWebSocket = global.WebSocket;
  const originalEnabled = process.env.REACT_APP_WEBSOCKET_ENABLED;

  beforeEach(() => {
    mockWebSocketInstances.length = 0;
    global.WebSocket = MockWebSocket as unknown as typeof WebSocket;
  });

  afterEach(() => {
    global.WebSocket = originalWebSocket;
    if (originalEnabled === undefined) {
      delete process.env.REACT_APP_WEBSOCKET_ENABLED;
    } else {
      process.env.REACT_APP_WEBSOCKET_ENABLED = originalEnabled;
    }
  });

  it('does not open a socket when REACT_APP_WEBSOCKET_ENABLED is not true', async () => {
    delete process.env.REACT_APP_WEBSOCKET_ENABLED;

    render(
      <NotificationProvider>
        <WebSocketProvider>
          <span>child</span>
        </WebSocketProvider>
      </NotificationProvider>,
    );

    await waitFor(() => {
      expect(mockWebSocketInstances).toHaveLength(0);
    });
  });

  it('opens a socket when REACT_APP_WEBSOCKET_ENABLED is true and a user is present', async () => {
    process.env.REACT_APP_WEBSOCKET_ENABLED = 'true';

    render(
      <NotificationProvider>
        <WebSocketProvider>
          <span>child</span>
        </WebSocketProvider>
      </NotificationProvider>,
    );

    await waitFor(() => {
      expect(mockWebSocketInstances.length).toBeGreaterThanOrEqual(1);
    });
  });
});