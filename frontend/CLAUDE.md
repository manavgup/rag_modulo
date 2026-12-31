# Frontend Development

## Stack

- React 18 with TypeScript
- Create React App (`react-scripts`) for the dev server and production build
- Tailwind CSS and Heroicons for the Lightweight UI
- axios for API calls (`src/services/apiClient.ts`)
- TanStack React Query for user settings
- WebSocket client: `src/services/websocketClient.ts` (podcast/progress; search chat is REST-only)

Search UI is REST-only: `sendConversationMessage` and `search`.

## Patterns

- Components in `src/components/` grouped by feature (e.g., `search/`)
- Search helpers in `src/features/search/` (`toChatMessage.ts`, `useConversation.ts`)
- Services in `src/services/` for API and external communication
- User settings hooks in `src/hooks/useUserSettings.ts`
- Chat uses `POST /api/conversations/{id}/messages`

## Commands

- Dev server: `npm start` or `npm run dev` (port 3000), or `make local-dev-frontend`
- Install: `npm ci`
- Tests: `CI=true npm run test:ci`
- Build: `npm run build`
- Lint: ESLint (`07-frontend-lint.yml` in CI)
- Backend URL: `REACT_APP_API_URL` (dev server also proxies to `http://localhost:8000`)

WebSocket support exists but is disabled unless `REACT_APP_WEBSOCKET_ENABLED=true`. Search does not use a WebSocket fallback.
