/**
 * Map unified SearchResponse / conversation assistant payloads to chat UI messages.
 */

export interface ChatSource {
  document_name: string;
  content: string;
  metadata?: Record<string, unknown>;
  source_id?: string;
  cited?: boolean;
}

export interface ChatMessage {
  id?: string;
  session_id?: string;
  content: string;
  role: string;
  message_type?: string;
  created_at?: string;
  sources?: ChatSource[];
}

export function toChatMessage(payload: {
  answer?: string;
  content?: string;
  sources?: ChatSource[];
  id?: string;
  session_id?: string;
  role?: string;
  message_type?: string;
  created_at?: string;
}): ChatMessage {
  const content = payload.answer ?? payload.content ?? '';
  const sources =
    payload.sources?.map((source) => ({
      document_name: source.document_name,
      content: source.excerpt ?? source.content ?? '',
      metadata: {
        chunk_id: (source as { chunk_id?: string }).chunk_id ?? source.metadata?.chunk_id,
        page_number: (source as { page_number?: number }).page_number ?? source.metadata?.page_number,
        source_id: source.source_id ?? source.metadata?.source_id,
        ...source.metadata,
      },
      source_id: source.source_id,
      cited: source.cited,
    })) ?? [];

  return {
    id: payload.id,
    session_id: payload.session_id,
    content,
    role: payload.role ?? 'assistant',
    message_type: payload.message_type ?? 'answer',
    created_at: payload.created_at,
    sources,
  };
}