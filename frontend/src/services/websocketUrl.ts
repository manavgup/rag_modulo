/**
 * Resolve the chat WebSocket URL.
 *
 * Prefer an explicit REACT_APP_WS_URL when set (local docker-compose, Helm).
 * Otherwise derive from the active page origin so browser traffic stays on
 * same-origin `ws:`/`wss:` `/ws`, which Nginx can proxy to the backend.
 *
 * Issue: #872
 */
export function resolveWebSocketUrl(
  envWsUrl: string | undefined = process.env.REACT_APP_WS_URL,
  location: Pick<Location, 'protocol' | 'host'> =
    typeof window !== 'undefined' ? window.location : { protocol: 'http:', host: 'localhost' },
): string {
  const configured = envWsUrl?.trim();
  if (configured) {
    return configured.replace(/\/$/, '');
  }

  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${location.host}/ws`;
}
