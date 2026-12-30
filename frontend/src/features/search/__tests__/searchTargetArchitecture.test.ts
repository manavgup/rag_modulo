/**
 * Executable API-client regressions that must survive the target search refactor.
 * Future UI mapper and REST-only UI tests belong in their implementation PR;
 * do not encode "module missing" or source-text assertions as green tests.
 */
const mockAxiosInstance = {
  post: jest.fn(),
  get: jest.fn(),
  interceptors: {
    request: { use: jest.fn() },
    response: { use: jest.fn() },
  },
};

jest.mock('axios', () => ({
  __esModule: true,
  default: { create: () => mockAxiosInstance },
}));

const apiClient = require('../../../services/apiClient').default;

const sessionId = '40000000-0000-4000-8000-000000000001';
const question = 'What about 2025?';
const source = {
  document_name: 'atlas.pdf - Page 2',
  content: 'Atlas FY2025 net income was CAD 14 million.',
  metadata: { chunk_id: 'atlas-25', page_number: 2 },
};
const assistantMessage = {
  id: '40000000-0000-4000-8000-000000000002',
  session_id: sessionId,
  content: 'CAD 14 million.',
  role: 'assistant',
  message_type: 'answer',
  created_at: '2026-01-01T00:00:00Z',
  sources: [source],
};

describe('shared search API regressions', () => {
  beforeEach(() => jest.clearAllMocks());

  it('submits the unchanged follow-up through one conversation REST request and preserves evidence', async () => {
    mockAxiosInstance.post.mockResolvedValueOnce({ data: assistantMessage });
    const answer = await apiClient.sendConversationMessage(sessionId, question);

    expect(mockAxiosInstance.post).toHaveBeenCalledTimes(1);
    expect(mockAxiosInstance.post).toHaveBeenCalledWith(
      '/api/conversations/' + sessionId + '/messages',
      expect.objectContaining({ session_id: sessionId, content: question, role: 'user' }),
    );
    expect(answer.content).toBe(assistantMessage.content);
    expect(answer.sources).toEqual([source]);
  });

  it('loads persisted history with the same source reference as the live response', async () => {
    mockAxiosInstance.get.mockResolvedValueOnce({ data: [assistantMessage] });
    const history = await apiClient.getConversationMessages(sessionId);

    expect(mockAxiosInstance.get).toHaveBeenCalledWith(
      '/api/conversations/' + sessionId + '/messages?limit=50&offset=0',
    );
    expect(history).toHaveLength(1);
    expect(history[0].content).toBe(assistantMessage.content);
    expect(history[0].sources).toEqual([source]);
  });

  it('preserves stateless returned provenance without making a chat write request', async () => {
    const input = { question, collection_id: 'atlas', user_id: 'fixture' };
    const response = { answer: assistantMessage.content, sources: [source],
      chunk_provenance: [{ chunk_id: 'atlas-25', used_in_prompt: true }] };
    mockAxiosInstance.post.mockResolvedValueOnce({ data: response });

    expect(await apiClient.search(input)).toEqual(response);
    expect(mockAxiosInstance.post).toHaveBeenCalledTimes(1);
    expect(mockAxiosInstance.post).toHaveBeenCalledWith('/api/search', input);
  });
});
