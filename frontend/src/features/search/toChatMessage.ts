/**
 * Map unified SearchResponse / conversation assistant payloads to chat UI messages.
 */

import type { SourceItem } from '../../services/apiClient';

export type ChatSource = SourceItem & { content: string };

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
  sources?: SourceItem[];
  id?: string;
  session_id?: string;
  role?: string;
  message_type?: string;
  created_at?: string;
}): ChatMessage {
  const content = payload.answer ?? payload.content ?? '';
  const sources: ChatSource[] =
    payload.sources?.map((source) => ({
      ...source,
      content: source.excerpt,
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