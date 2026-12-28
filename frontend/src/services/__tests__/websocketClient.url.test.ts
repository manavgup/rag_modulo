/**
 * Unit tests for WebSocket URL derivation and Nginx /ws proxy config.
 *
 * Issue: #872 — chat UI showed Disconnected because the client defaulted to
 * ws://localhost:8000/ws while Nginx only proxied /api/.
 */

import fs from 'fs';
import path from 'path';

import { resolveWebSocketUrl } from '../websocketUrl';

describe('resolveWebSocketUrl', () => {
  const originalEnv = process.env.REACT_APP_WS_URL;

  afterEach(() => {
    if (originalEnv === undefined) {
      delete process.env.REACT_APP_WS_URL;
    } else {
      process.env.REACT_APP_WS_URL = originalEnv;
    }
  });

  it('uses an explicit REACT_APP_WS_URL when provided', () => {
    expect(
      resolveWebSocketUrl('ws://localhost:8000/ws', { protocol: 'https:', host: 'app.example.com' }),
    ).toBe('ws://localhost:8000/ws');
  });

  it('trims whitespace and trailing slashes from an explicit URL', () => {
    expect(
      resolveWebSocketUrl('  wss://chat.example.com/ws/  ', { protocol: 'http:', host: 'localhost' }),
    ).toBe('wss://chat.example.com/ws');
  });

  it('derives ws:// from an http page origin when env is unset', () => {
    expect(
      resolveWebSocketUrl(undefined, { protocol: 'http:', host: 'localhost:3000' }),
    ).toBe('ws://localhost:3000/ws');
  });

  it('derives wss:// from an https page origin when env is unset', () => {
    expect(
      resolveWebSocketUrl(undefined, { protocol: 'https:', host: 'rag.example.com' }),
    ).toBe('wss://rag.example.com/ws');
  });

  it('treats blank env values as unset and falls back to the page origin', () => {
    expect(
      resolveWebSocketUrl('   ', { protocol: 'https:', host: 'edge.example.com:8443' }),
    ).toBe('wss://edge.example.com:8443/ws');
  });

  it('does not hardcode localhost:8000 when deriving from the active origin', () => {
    const url = resolveWebSocketUrl(undefined, { protocol: 'http:', host: '10.0.0.5:3000' });
    expect(url).toBe('ws://10.0.0.5:3000/ws');
    expect(url).not.toContain('localhost:8000');
  });
});

describe('Nginx WebSocket proxy config', () => {
  const nginxConfPath = path.resolve(__dirname, '../../../default.conf');
  let nginxConf: string;

  beforeAll(() => {
    nginxConf = fs.readFileSync(nginxConfPath, 'utf8');
  });

  it('proxies /ws to the backend', () => {
    expect(nginxConf).toMatch(/location\s+\/ws\s*\{/);
    expect(nginxConf).toMatch(/location\s+\/ws\s*\{[^}]*proxy_pass\s+http:\/\/backend:8000;/s);
  });

  it('sets WebSocket upgrade headers on /ws', () => {
    const wsBlock = nginxConf.match(/location\s+\/ws\s*\{([\s\S]*?)\n\s*\}/);
    expect(wsBlock).not.toBeNull();
    const body = wsBlock![1];
    expect(body).toMatch(/proxy_set_header\s+Upgrade\s+\$http_upgrade;/);
    expect(body).toMatch(/proxy_set_header\s+Connection\s+'upgrade';/);
    expect(body).toMatch(/proxy_http_version\s+1\.1;/);
  });

  it('keeps a single 86400s WebSocket timeout in /ws (cloud-e2e must not duplicate it)', () => {
    const wsBlock = nginxConf.match(/location\s+\/ws\s*\{([\s\S]*?)\n\s*\}/);
    expect(wsBlock).not.toBeNull();
    const body = wsBlock![1];
    expect(body.match(/proxy_read_timeout\s+86400s;/g)).toHaveLength(1);
    expect(body.match(/proxy_send_timeout\s+86400s;/g)).toHaveLength(1);
    expect(body).not.toMatch(/proxy_read_timeout\s+300s;/);
    expect(body).not.toMatch(/proxy_send_timeout\s+300s;/);
  });
});
