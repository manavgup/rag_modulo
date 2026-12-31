# Frontend Development

## Stack

- React 18 with Carbon Design System
- Create React App / `react-scripts` (dev server on port 3000)
- axios for API calls (`src/services/apiClient.ts`)
- Search UI is REST-only: `sendConversationMessage` and `search`

## Patterns

- Components in `src/components/` grouped by feature (e.g., `search/`)
- Services in `src/services/` for API and external communication
- Types in `src/types/` for TypeScript definitions
- CSS modules co-located with components

## Commands

- Dev server: `npm run dev` or `make local-dev-frontend` (port 3000)
- Install: `npm install`
- Lint: ESLint (`07-frontend-lint.yml` in CI)
- Backend URL: `REACT_APP_API_URL` environment variable

WebSocket support exists but is disabled unless `REACT_APP_WEBSOCKET_ENABLED=true`. Search does not use a WebSocket fallback.
