# U15: label mock sidebar pages

Issue: [#902](https://github.com/manavgup/rag_modulo/issues/902)

## What is wrong

Agents, Workflows, and Analytics look like production pages. They render hardcoded mock data.

## Target

```mermaid
flowchart LR
  NAV["Sidebar"] --> A["Agents · Prototype"]
  NAV --> W["Workflows · Prototype"]
  NAV --> Y["Analytics · Prototype"]
  A --> BANNER["Prototype banner"]
  W --> BANNER
  Y --> BANNER
```

## Steps

1. Label those three sidebar items as Prototype.
2. Show a banner on each page: mock data, not a live backend.
3. Leave Dashboard, Collections, Chat, and Podcasts unlabeled.

## Components

- `LightweightSidebar.tsx`
- `LightweightAgentOrchestration.tsx`
- `LightweightWorkflowDesigner.tsx`
- `LightweightAnalyticsDashboard.tsx`
- `PrototypeBanner.tsx`

## Acceptance

- Sidebar text includes Prototype for the three mock pages.
- Each mock page shows the banner.
- Jest and Playwright against the running app check the labels.
