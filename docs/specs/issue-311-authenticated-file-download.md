# Issue 311: authenticated collection file download

## Problem

The collection page downloads a file with a plain `<a href>` to
`GET /api/collections/{id}/files/{filename}/download`.
That navigation does not send `Authorization: Bearer <token>`.
The API client interceptor does send that header on axios calls.

The backend download route already authenticates the request and calls
`UserCollectionService.verify_user_access`. A browser link therefore either
fails (401 when auth is on) or skips the normal authenticated API path.

## Goal

Owner downloads the original bytes. Other users get 404. Unauthenticated
callers get 401. The collection page uses the authenticated API client.

## Flow

```mermaid
sequenceDiagram
    participant UI as Collection page
    participant API as apiClient
    participant MW as Auth middleware
    participant DL as download_file
    participant ACL as verify_user_access

    UI->>API: downloadCollectionFile(collectionId, filename)
    API->>MW: GET /files/{filename}/download + Bearer token
    alt no/invalid token
        MW-->>UI: 401
    else authenticated
        MW->>DL: request.state.user
        DL->>ACL: user uuid + collection id
        alt no access
            ACL-->>UI: 404
        else owner/member
            DL-->>API: file bytes
            API-->>UI: Blob
            UI->>UI: object URL download, then revoke
        end
    end
```

## Steps

1. Collection page calls `apiClient.downloadCollectionFile(collection.id, file.name)`.
2. `apiClient` GETs `/api/collections/{id}/files/{encodeURIComponent(filename)}/download` with `responseType: 'blob'`. The request interceptor attaches `Authorization` from `localStorage.access_token`.
3. Middleware requires a valid Bearer token (`SKIP_AUTH=false`). Missing token: 401.
4. `download_file` reads `request.state.user.uuid`, converts it to UUID, and calls `verify_user_access`. No membership: `NotFoundError` → 404.
5. On 200, the page creates a blob URL, clicks a temporary `<a download>`, then revokes the URL.
6. On failure, the page shows `Failed to download {filename}.`

## Calls / code

- Frontend handler: `LightweightCollectionDetail.handleDownloadDocument`
- Client: `apiClient.downloadCollectionFile`
- Backend: `collection_router.download_file`
- Access: `UserCollectionService.verify_user_access`

## Acceptance

- Owner GET download returns 200 and the original file bytes.
- Other authenticated user GET download returns 404.
- Request with no Authorization returns 401.
- Collection page download uses the authenticated client, encodes the filename, and revokes the object URL.
