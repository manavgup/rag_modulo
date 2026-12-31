# Frontend interface

The UI is React 18 with Carbon. Dev server: http://localhost:3000.

## Main screens

- Dashboard
- Collections and document upload
- Search / conversation
- Podcasts and voices
- Settings

## Search

Search is REST-only.

- Conversation: `apiClient.sendConversationMessage` → `POST /api/conversations/{id}/messages`
- Stateless search: `apiClient.search` → `POST /api/search`

Answers can show `[S#]` citations and source locations, including the PDF viewer.

WebSocket support is off unless `REACT_APP_WEBSOCKET_ENABLED=true`. Search does not fall back to WebSocket.
