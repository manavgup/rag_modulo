import React, { useState, useEffect, useCallback } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { PaperAirplaneIcon } from '@heroicons/react/24/outline';
import { useNotification } from '../../contexts/NotificationContext';
import MessageMetadataFooter from './MessageMetadataFooter';
import SourcesAccordion, { type Source } from './SourcesAccordion';
import SourcePdfViewer, { type ChunkLocation } from './SourcePdfViewer';
import TokenAnalysisAccordion from './TokenAnalysisAccordion';
import './SearchInterface.scss';

import apiClient, {
  Collection,
  ConversationMessage,
  ConversationSession,
  CreateConversationInput,
  SearchResponse,
} from '../../services/apiClient';
import { toChatMessage, type ChatSource } from '../../features/search/toChatMessage';

/** REST-only chat message shape (no WebSocket search path). */
interface ChatMessage {
  id: string;
  type: 'user' | 'assistant';
  content: string;
  timestamp: Date;
  metadata?: ConversationMessage['metadata'];
  sources?: ChatSource[];
  token_warning?: ConversationMessage['token_warning'];
}

function mapHistoryMessage(msg: ConversationMessage): ChatMessage {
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

const LightweightSearchInterface: React.FC = () => {
  const { addNotification } = useNotification();
  const location = useLocation();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [selectedCollection, setSelectedCollection] = useState('all');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [showSources, setShowSources] = useState<{ [key: string]: boolean }>({});
  const [showTokens, setShowTokens] = useState<{ [key: string]: boolean }>({});
  const [collections, setCollections] = useState<Collection[]>([]);
  const [currentCollectionId, setCurrentCollectionId] = useState<string>('');
  const [currentCollectionName, setCurrentCollectionName] = useState<string>('');

  // Summary state
  const [showSummaryModal, setShowSummaryModal] = useState(false);
  const [conversationSummary, setConversationSummary] = useState<any>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);

  // Conversation management state
  const [currentConversation, setCurrentConversation] = useState<ConversationSession | null>(null);

  const [viewerContext, setViewerContext] = useState<{ messageId: string; source: Source } | null>(null);
  const viewerOpen = Boolean(viewerContext);

  useEffect(() => {
    if (!viewerContext) {
      return;
    }
    const t = window.setTimeout(() => {
      document.querySelector('[data-testid="source-pdf-viewer"]')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, 50);
    return () => window.clearTimeout(t);
  }, [viewerContext]);

  // Load specific conversation - wrapped in useCallback to fix exhaustive-deps
  const loadSpecificConversation = useCallback(async (sessionId: string) => {
    try {
      const conversation = await apiClient.getConversation(sessionId);
      setCurrentConversation(conversation);
      setCurrentCollectionId(conversation.collection_id);

      // Load messages for this conversation
      const messages = await apiClient.getConversationMessages(sessionId);
      setMessages(messages.map(mapHistoryMessage));

      // Load collection info
      try {
        const collection = await apiClient.getCollection(conversation.collection_id);
        setCurrentCollectionName(collection.name);
        setSelectedCollection(conversation.collection_id);
      } catch (error) {
        // Collection load failed - non-critical, continue
      }
    } catch (error) {
      addNotification('error', 'Error', 'Failed to load conversation');
    }
  }, [addNotification]);

  // Load collection data from location state (passed from collections page)
  useEffect(() => {
    if (location.state) {
      const { collectionId, collectionName, newConversation } = location.state as {
        collectionId?: string;
        collectionName?: string;
        newConversation?: boolean;
      };

      if (collectionId && collectionName) {
        setCurrentCollectionId(collectionId);
        setCurrentCollectionName(collectionName);
        setSelectedCollection(collectionId);

        // If newConversation flag is set, clear any existing conversation
        if (newConversation) {
          setCurrentConversation(null);
          setMessages([]);
          localStorage.removeItem(`lastConversation_${collectionId}`);
          addNotification('info', 'New Conversation', `Starting fresh conversation with ${collectionName}`);
        } else {
          addNotification('info', 'Collection Loaded', `Now chatting with ${collectionName}`);
        }
      }
    }
  }, [location.state, addNotification]);

  // SM-07: honor ?collection= when navigating from collection pages / Stage 7 harness.
  useEffect(() => {
    const urlParams = new URLSearchParams(location.search);
    const collectionId = urlParams.get('collection');
    if (!collectionId || currentCollectionId === collectionId) {
      return;
    }
    const match = collections.find((c) => c.id === collectionId);
    if (match) {
      setSelectedCollection(match.id);
      setCurrentCollectionId(match.id);
      setCurrentCollectionName(match.name);
    }
  }, [location.search, collections, currentCollectionId]);

  // Skip URL session reload while a first message is in flight (SM-07).
  const skipSessionReloadRef = React.useRef(false);

  // Check for session parameter in URL
  useEffect(() => {
    const urlParams = new URLSearchParams(location.search);
    const sessionId = urlParams.get('session');

    if (sessionId) {
      if (skipSessionReloadRef.current) {
        skipSessionReloadRef.current = false;
        return;
      }
      loadSpecificConversation(sessionId);
    }
  }, [location.search, loadSpecificConversation]);

  // Load conversations for current collection
  useEffect(() => {
    const loadConversations = async () => {
      if (!currentCollectionId || currentCollectionId === 'all') return;

      try {
        const conversationsData = await apiClient.getConversations(undefined, currentCollectionId);

        // Check if we're in "new conversation" mode from location state
        const isNewConversationMode = location.state?.newConversation === true;

        // Only auto-load conversation if NOT in new conversation mode
        if (!isNewConversationMode) {
          // Try to restore last selected conversation from localStorage
          const lastConversationId = localStorage.getItem(`lastConversation_${currentCollectionId}`);
          let conversationToSelect = null;

          if (lastConversationId) {
            conversationToSelect = conversationsData.find(c => c.id === lastConversationId);
          }

          // If no stored conversation or it doesn't exist, select the first one
          if (!conversationToSelect && conversationsData.length > 0) {
            conversationToSelect = conversationsData[0];
          }

          // If no current conversation is selected, load the selected conversation
          if (!currentConversation && conversationToSelect) {
            setCurrentConversation(conversationToSelect);
            // Store the selection for persistence
            localStorage.setItem(`lastConversation_${currentCollectionId}`, conversationToSelect.id);

            // Load messages for this conversation
            const messages = await apiClient.getConversationMessages(conversationToSelect.id);
            setMessages(messages.map(mapHistoryMessage));
          }
        }
      } catch (error) {
        addNotification('error', 'Loading Error', 'Failed to load conversations.');
      }
    };

    loadConversations();
  }, [currentCollectionId, addNotification, currentConversation, location.state?.newConversation]);

  // Update URL when conversation changes (for page refresh persistence)
  useEffect(() => {
    if (currentConversation?.id) {
      const currentParams = new URLSearchParams(location.search);
      const urlSessionId = currentParams.get('session');

      // Only update if session ID in URL doesn't match current conversation
      if (urlSessionId !== currentConversation.id) {
        const newParams = new URLSearchParams(location.search);
        newParams.set('session', currentConversation.id);
        navigate({
          pathname: location.pathname,
          search: `?${newParams.toString()}`,
        }, { replace: true }); // Use replace to not add to history
      }
    }
  }, [currentConversation?.id, location.pathname, location.search, navigate]);

  // Load collections (search uses REST API only — slice 3f)
  useEffect(() => {
    const loadCollections = async () => {
      try {
        const collectionsData = await apiClient.getCollections();
        // Create a proper "All Collections" entry
        const allCollectionsEntry: Collection = {
          id: 'all',
          name: 'All Collections',
          description: 'Virtual collection containing all documents',
          status: 'ready',
          documents: [],
          createdAt: new Date(),
          updatedAt: new Date(),
          documentCount: 0
        };
        const formattedCollections = [
          allCollectionsEntry,
          ...collectionsData
        ];
        setCollections(formattedCollections);
      } catch (error) {
        addNotification('error', 'Loading Error', 'Failed to load collections.');
      }
    };

    loadCollections();
  }, [addNotification]);

  const handleRestApiSearch = async (query: string, collectionId: string, conversation?: ConversationSession | null) => {
    try {
      // Get user ID from auth endpoint
      let userId: string;

      try {
        const currentUser = await apiClient.getCurrentUser();
        userId = currentUser.id;
      } catch (authError) {
        // If auth fails, the search will likely fail too, but let's try anyway
        // The backend should handle the auth properly
        throw new Error('Authentication required. Please ensure you are logged in.');
      }

      const activeConversation = conversation || currentConversation;
      const requestMetadata = {
        timestamp: new Date().toISOString(),
        source: 'rest_api',
      };

      let assistantId = Date.now().toString();
      let mappedAssistant: ReturnType<typeof toChatMessage>;
      let metadata: ConversationMessage['metadata'];
      let tokenWarning: ConversationMessage['token_warning'];

      if (activeConversation) {
        const conversationMessage = await apiClient.sendConversationMessage(
          activeConversation.id,
          query,
          requestMetadata,
        );
        assistantId = conversationMessage.id;
        mappedAssistant = toChatMessage({
          content: conversationMessage.content,
          sources: conversationMessage.sources,
          role: 'assistant',
        });
        metadata = conversationMessage.metadata;
        tokenWarning = conversationMessage.token_warning;
      } else {
        const searchResponse: SearchResponse = await apiClient.search({
          question: query,
          collection_id: collectionId,
          user_id: userId,
          config_metadata: requestMetadata,
        });
        mappedAssistant = toChatMessage({
          answer: searchResponse.answer,
          sources: searchResponse.sources,
        });
        metadata = searchResponse.metadata as ConversationMessage['metadata'];
        tokenWarning = searchResponse.token_warning;
      }

      const assistantMessage: ChatMessage = {
        id: assistantId,
        type: 'assistant',
        content: mappedAssistant.content,
        timestamp: new Date(),
        sources: mappedAssistant.sources,
        metadata,
        token_warning: tokenWarning,
      };

      setMessages(prev => [...prev, assistantMessage]);
      setIsLoading(false);
      addNotification('success', 'Search Complete', 'Search completed successfully via REST API.');
    } catch (error) {
      setIsLoading(false);
      throw error;
    }
  };

  const loadConversationSummary = async (conversationId: string, summaryType: string = 'brief') => {
    setSummaryLoading(true);
    try {
      const summary = await apiClient.getConversationSummary(conversationId, summaryType);
      setConversationSummary(summary);
      setShowSummaryModal(true);
      addNotification('success', 'Summary Generated', `Generated ${summaryType} summary for conversation.`);
    } catch (error) {
      addNotification('error', 'Summary Error', 'Failed to generate conversation summary.');
    } finally {
      setSummaryLoading(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!query.trim()) {
      addNotification('warning', 'Empty Query', 'Please enter a search query.');
      return;
    }

    const collectionId = currentCollectionId || selectedCollection;
    if (!collectionId || collectionId === 'all') {
      addNotification('warning', 'No Collection Selected', 'Please select a specific collection to chat with.');
      return;
    }

    // SM-07: disable submit before createConversation so URL sync cannot wipe optimistic messages.
    setIsLoading(true);

    // Ensure we have a conversation for this collection
    let activeConversation = currentConversation;
    if (!currentConversation) {
      // Create a new conversation automatically
      try {
        const conversationData: CreateConversationInput = {
          collection_id: collectionId,
          session_name: `Chat with ${currentCollectionName || 'Collection'} - ${new Date().toLocaleTimeString()}`,
          context_window_size: 4000,
          max_messages: 50,
          is_archived: false,
          is_pinned: false,
          metadata: {
            created_from: 'auto_search',
            collection_name: currentCollectionName
          }
        };

        const newConversation = await apiClient.createConversation(conversationData);
        activeConversation = newConversation;  // Use local variable
        skipSessionReloadRef.current = true;
        setCurrentConversation(newConversation);
        addNotification('info', 'Conversation Created', `Created new conversation for your chat.`);
      } catch (error) {
        addNotification('error', 'Conversation Error', 'Failed to create conversation. Using temporary session.');
        setIsLoading(false);
        return;
      }
    }

    // Add user message locally
    const userMessage: ChatMessage = {
      id: Date.now().toString(),
      type: 'user',
      content: query,
      timestamp: new Date(),
    };

    setMessages(prev => [...prev, userMessage]);

    setQuery('');

    try {
      await handleRestApiSearch(query, collectionId, activeConversation);
    } catch {
      addNotification('error', 'Search Error', 'Search failed. Please try again.');
      setIsLoading(false);
    }
  };

  const toggleSources = (messageId: string) => {
    setShowSources(prev => {
      const opening = !prev[messageId];
      // SM-07: collapsing Sources clears orphaned viewer state.
      if (!opening) {
        setViewerContext((current) => (current?.messageId === messageId ? null : current));
      }
      return {
        ...prev,
        [messageId]: opening,
      };
    });
  };

  const toggleTokens = (messageId: string) => {
    setShowTokens(prev => ({
      ...prev,
      [messageId]: !prev[messageId]
    }));
  };

  return (
    <div className="flex flex-col h-screen bg-white">
      {/* Fixed Header */}
      <div className="sticky top-0 z-10 bg-white border-b border-gray-200 px-4 py-3">
        <div className="max-w-3xl mx-auto flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold text-gray-900">
              {currentCollectionName || 'Chat with Documents'}
            </h1>
          </div>
          <span className="text-xs text-gray-500">REST search</span>
        </div>
      </div>

      {/* Messages Area */}
      <div className={`flex-1 overflow-y-auto ${viewerOpen ? 'pb-[22rem]' : ''}`}>
        <div className="px-6 py-6 space-y-6">
                {messages.map((message) => (
                  <div key={message.id} className="py-4">
                    <div className="max-w-7xl mx-auto">
                      {/* Message content and accordions stacked vertically */}
                      <div className="space-y-4">
                        {/* Main message content */}
                        <div className="max-w-3xl">
                          <div className="prose max-w-none text-gray-900">
                            {message.type === 'assistant' ? (
                              <ReactMarkdown
                                remarkPlugins={[remarkGfm]}
                                components={{
                                  h2: ({node, ...props}) => <h2 className="text-2xl font-bold mt-6 mb-4 text-gray-900" {...props} />,
                                  h3: ({node, ...props}) => <h3 className="text-xl font-semibold mt-5 mb-3 text-gray-800" {...props} />,
                                  p: ({node, ...props}) => <p className="mb-4 leading-relaxed text-gray-700" {...props} />,
                                  ul: ({node, ...props}) => <ul className="list-disc ml-6 mb-4 space-y-2" {...props} />,
                                  ol: ({node, ...props}) => <ol className="list-decimal ml-6 mb-4 space-y-2" {...props} />,
                                  li: ({node, ...props}) => <li className="text-gray-700" {...props} />,
                                  strong: ({node, ...props}) => <strong className="font-bold text-gray-900" {...props} />,
                                  em: ({node, ...props}) => <em className="italic text-gray-700" {...props} />,
                                  table: ({node, ...props}) => (
                                    <div className="overflow-x-auto my-6">
                                      <table className="min-w-full border-collapse border border-gray-300" {...props} />
                                    </div>
                                  ),
                                  thead: ({node, ...props}) => <thead className="bg-gray-50" {...props} />,
                                  th: ({node, ...props}) => <th className="border border-gray-300 px-4 py-2 text-left font-semibold text-gray-900" {...props} />,
                                  td: ({node, ...props}) => <td className="border border-gray-300 px-4 py-2 text-gray-700" {...props} />,
                                  code: ({node, inline, ...props}: any) =>
                                    inline ?
                                      <code className="bg-gray-100 px-2 py-1 rounded text-sm font-mono text-gray-800" {...props} /> :
                                      <code className="block bg-gray-900 text-gray-100 p-4 rounded my-4 overflow-x-auto font-mono text-sm" {...props} />,
                                  blockquote: ({node, ...props}) => <blockquote className="border-l-4 border-gray-300 pl-4 my-4 italic text-gray-600" {...props} />,
                                }}
                              >
                                {message.content}
                              </ReactMarkdown>
                            ) : (
                              <div className="whitespace-pre-wrap">{message.content}</div>
                            )}
                          </div>

                          {/* Message Metadata Footer with Click Handlers */}
                          {message.type === 'assistant' && (
                            <MessageMetadataFooter
                              sourcesCount={message.sources?.length || 0}
                              tokenCount={
                                message.metadata?.token_analysis?.total_this_turn ??
                                (message.token_warning?.current_tokens as number | undefined)
                              }
                              responseTime={message.metadata?.execution_time}
                              messageContent={message.content}
                              onSourcesClick={() => toggleSources(message.id)}
                              onTokensClick={() => toggleTokens(message.id)}
                            />
                          )}
                        </div>

                        {/* Accordions below message - Only show when opened */}
                        {message.type === 'assistant' && (showSources[message.id] || showTokens[message.id]) && (
                          <div className="space-y-2">
                            {showSources[message.id] && message.sources && message.sources.length > 0 && (
                              <SourcesAccordion
                                sources={message.sources}
                                isOpen={true}
                                onToggle={() => toggleSources(message.id)}
                                onSourceOpen={(source) => setViewerContext({ messageId: message.id, source })}
                              />
                            )}

                            {viewerContext?.messageId === message.id &&
                              currentCollectionId &&
                              viewerContext.source.document_id && (
                                <SourcePdfViewer
                                  embedded
                                  collectionId={currentCollectionId}
                                  documentId={String(viewerContext.source.document_id)}
                                  pageNumber={
                                    Number(viewerContext.source.page_number) ||
                                    (viewerContext.source.page_numbers?.length
                                      ? Math.min(...viewerContext.source.page_numbers.map(Number))
                                      : 1)
                                  }
                                  pageNumbers={
                                    Array.isArray(viewerContext.source.page_numbers)
                                      ? viewerContext.source.page_numbers.map(Number)
                                      : undefined
                                  }
                                  locations={(viewerContext.source.locations as ChunkLocation[] | undefined) ?? []}
                                  documentLabel={
                                    viewerContext.source.original_document_name ||
                                    viewerContext.source.document_name
                                  }
                                  onClose={() => setViewerContext(null)}
                                />
                              )}

                            {showTokens[message.id] && message.metadata?.token_analysis && (
                              <TokenAnalysisAccordion
                                tokenAnalysis={message.metadata.token_analysis}
                                isOpen={true}
                                onToggle={() => toggleTokens(message.id)}
                              />
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                ))}

                {isLoading && (
                  <div className="bg-gray-50 py-6">
                    <div className="max-w-3xl mx-auto px-4">
                      <div className="flex items-center space-x-2">
                        <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-gray-900"></div>
                        <span className="text-gray-600">
                          Searching your collections...
                        </span>
                      </div>
                    </div>
                  </div>
                )}
        </div>
      </div>

      {/* Fixed Input Area */}
      <div className="sticky bottom-0 bg-white border-t border-gray-200 px-4 py-4">
        <div className="max-w-3xl mx-auto">
                <form onSubmit={handleSearch} className="flex items-end space-x-3">
                  <div className="flex-1 flex items-center bg-white rounded-md px-4 py-3 border border-gray-300 focus-within:border-blue-500 focus-within:ring-1 focus-within:ring-blue-500">
                    <input
                      type="text"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Ask a question about your documents..."
                      disabled={isLoading}
                      className="flex-1 bg-transparent outline-none text-gray-900 placeholder-gray-400 disabled:opacity-50"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={isLoading || !query.trim()}
                    className="bg-blue-600 text-white rounded-md px-4 py-3 hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                  >
                    <PaperAirplaneIcon className="w-5 h-5" />
                  </button>
                </form>
        </div>
      </div>

      {/* Conversation Summary Modal */}
      {showSummaryModal && conversationSummary && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg p-6 w-full max-w-2xl mx-4 max-h-[80vh] overflow-y-auto">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-100">
                  Conversation Summary: {conversationSummary.session_name}
                </h3>
                <button
                  onClick={() => {
                    setShowSummaryModal(false);
                    setConversationSummary(null);
                  }}
                  className="text-gray-60 hover:text-gray-100"
                >
                  ×
                </button>
              </div>

              <div className="space-y-4">
                {/* Summary Stats */}
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 p-4 bg-gray-10 rounded-md">
                  <div className="text-center">
                    <div className="text-lg font-semibold text-gray-100">{conversationSummary.message_count}</div>
                    <div className="text-xs text-gray-60">Total Messages</div>
                  </div>
                  <div className="text-center">
                    <div className="text-lg font-semibold text-gray-100">{conversationSummary.user_messages}</div>
                    <div className="text-xs text-gray-60">Questions</div>
                  </div>
                  <div className="text-center">
                    <div className="text-lg font-semibold text-gray-100">{conversationSummary.total_tokens?.toLocaleString() || 0}</div>
                    <div className="text-xs text-gray-60">Total Tokens</div>
                  </div>
                  <div className="text-center">
                    <div className="text-lg font-semibold text-gray-100">{conversationSummary.cot_usage_count || 0}</div>
                    <div className="text-xs text-gray-60">CoT Reasoning</div>
                  </div>
                </div>

                {/* Summary Type Selector */}
                <div className="flex space-x-2">
                  {['brief', 'detailed', 'key_points'].map((type) => (
                    <button
                      key={type}
                      onClick={() => loadConversationSummary(currentConversation?.id || '', type)}
                      className={`px-3 py-1 text-sm rounded ${
                        conversationSummary.summary_type === type
                          ? 'bg-blue-60 text-white'
                          : 'bg-gray-20 text-gray-70 hover:bg-gray-30'
                      }`}
                      disabled={summaryLoading}
                    >
                      {type.charAt(0).toUpperCase() + type.slice(1).replace('_', ' ')}
                    </button>
                  ))}
                </div>

                {/* Summary Content */}
                <div className="p-4 bg-gray-10 rounded-md">
                  <h4 className="font-medium text-gray-100 mb-2">
                    {conversationSummary.summary_type === 'key_points' ? 'Key Points' : 'Summary'}
                  </h4>
                  <div className="text-sm text-gray-70 whitespace-pre-wrap">
                    {summaryLoading ? (
                      <div className="flex items-center space-x-2">
                        <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-blue-60"></div>
                        <span>Generating summary...</span>
                      </div>
                    ) : (
                      conversationSummary.summary
                    )}
                  </div>
                </div>

                {/* Topics */}
                {conversationSummary.topics && conversationSummary.topics.length > 0 && (
                  <div>
                    <h4 className="font-medium text-gray-100 mb-2">Topics Discussed</h4>
                    <div className="flex flex-wrap gap-2">
                      {conversationSummary.topics.map((topic: string, index: number) => (
                        <span
                          key={index}
                          className="px-2 py-1 bg-blue-10 text-blue-70 text-xs rounded-full"
                        >
                          {topic}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Metadata */}
                <div className="text-xs text-gray-50 pt-2 border-t border-gray-20">
                  <div>Created: {new Date(conversationSummary.created_at).toLocaleDateString()}</div>
                  <div>Summary generated: {new Date(conversationSummary.generated_at).toLocaleString()}</div>
                </div>
              </div>

              <div className="flex justify-end mt-6">
                <button
                  onClick={() => {
                    setShowSummaryModal(false);
                    setConversationSummary(null);
                  }}
                  className="px-4 py-2 bg-gray-20 text-gray-70 rounded-md hover:bg-gray-30"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        )}

    </div>
  );
};

export default LightweightSearchInterface;
