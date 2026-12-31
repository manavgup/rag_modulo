# RAG Modulo Frontend

React UI for RAG Modulo. The running app is the Lightweight interface: dashboard, collections, REST chat, podcasts, profile, and system pages.

## Features

- **Dashboard**: workspace overview
- **Collections**: create collections, upload documents, open chat
- **Chat**: REST conversation search with sources and PDF viewer
- **Podcasts**: list, generate, and play collection podcasts
- **Profile**: prompt templates and account pages
- **Help**: in-app help center

Agents, Workflows, and Analytics pages are prototypes with mock data.

## Technology Stack

- **React 18** with TypeScript
- **Create React App** (`react-scripts`) for local dev and production builds
- **Tailwind CSS** and **Heroicons**
- **React Router**
- **axios** (`src/services/apiClient.ts`)
- **TanStack React Query** for user settings
- **Playwright** for end-to-end tests

Search is REST-only:

- `POST /api/conversations/{id}/messages`
- `POST /api/search`

## Project Structure

```
frontend/
├── public/
├── src/
│   ├── components/
│   │   ├── auth/
│   │   ├── collections/
│   │   ├── dashboard/
│   │   ├── layout/
│   │   ├── podcasts/
│   │   ├── profile/
│   │   ├── search/
│   │   └── settings/
│   ├── contexts/
│   ├── features/search/
│   ├── hooks/
│   ├── services/
│   ├── App.tsx
│   └── index.tsx
├── e2e/
├── package.json
└── README.md
```

## Getting Started

### Prerequisites

- Node.js 24
- npm

### Installation

```bash
cd frontend
npm ci
```

From the repo root you can also run `make local-dev-frontend`.

### Development

```bash
npm start
```

Runs at [http://localhost:3000](http://localhost:3000). `npm run dev` starts the same Create React App server.

The dev server proxies API calls to `http://localhost:8000`.

### Building

```bash
npm run build
```

### Testing

```bash
npm test
```

## Configuration

```env
REACT_APP_API_URL=http://localhost:8000
```

Leave `REACT_APP_API_URL` empty to use the CRA proxy.

## CI verification

From `frontend/` with Node.js 24.24.0:

```bash
npm ci --no-audit --no-fund
CI=true npm run test:ci
CI=true npm run build
```

## License

MIT
