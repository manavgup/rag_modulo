import { mapHistoryMessage } from '../mapHistoryMessage';

describe('U10 useConversation mapper', () => {
  it('maps persisted assistant history through toChatMessage sources', () => {
    const mapped = mapHistoryMessage({
      id: 'm1',
      session_id: 's1',
      content: 'CAD 14 million.',
      role: 'assistant',
      message_type: 'answer',
      created_at: new Date('2026-01-01T00:00:00Z'),
      sources: [
        {
          source_id: 'S1',
          document_name: 'atlas-fy2025.txt',
          excerpt: 'Atlas FY2025 net income was CAD 14 million.',
          page_number: null,
          chunk_id: 'c1',
          document_id: 'd1',
          score: 0.9,
        },
      ],
    } as any);

    expect(mapped.type).toBe('assistant');
    expect(mapped.content).toBe('CAD 14 million.');
    expect(mapped.sources?.[0].source_id).toBe('S1');
    expect(mapped.sources?.[0].content).toBe('Atlas FY2025 net income was CAD 14 million.');
  });

  it('maps user history without sources', () => {
    const mapped = mapHistoryMessage({
      id: 'm0',
      session_id: 's1',
      content: 'What was Atlas FY2025 net income?',
      role: 'user',
      message_type: 'question',
      created_at: new Date('2026-01-01T00:00:00Z'),
    } as any);
    expect(mapped.type).toBe('user');
    expect(mapped.sources).toBeUndefined();
  });
});
