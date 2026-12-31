import type { ConversationMessage } from '../../services/apiClient';
import { toChatMessage, type ChatSource } from './toChatMessage';

export interface ChatMessage {
  id: string;
  type: 'user' | 'assistant';
  content: string;
  timestamp: Date;
  metadata?: ConversationMessage['metadata'];
  sources?: ChatSource[];
  token_warning?: ConversationMessage['token_warning'];
}

export function mapHistoryMessage(msg: ConversationMessage): ChatMessage {
  if (msg.role === 'user') {
    return {
      id: msg.id,
      type: 'user',
      content: msg.content,
      timestamp: new Date(msg.created_at),
    };
  }
  const mapped = toChatMessage({
    id: msg.id,
    content: msg.content,
    sources: msg.sources,
    role: msg.role,
  });
  return {
    id: msg.id,
    type: 'assistant',
    content: mapped.content,
    timestamp: new Date(msg.created_at),
    sources: mapped.sources,
    metadata: msg.metadata,
    token_warning: msg.token_warning,
  };
}
