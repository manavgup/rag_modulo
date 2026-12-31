import React, { useState, useEffect } from 'react';
import { useLocation } from 'react-router-dom';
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
} from '../../services/apiClient';
import { useConversation } from '../../features/search/useConversation';

const LightweightSearchInterface: React.FC = () => {
  const { addNotification } = useNotification();
  const location = useLocation();
  const [selectedCollection, setSelectedCollection] = useState('all');
  const [showSources, setShowSources] = useState<{ [key: string]: boolean }>({});
  const [showTokens, setShowTokens] = useState<{ [key: string]: boolean }>({});
  const [collections, setCollections] = useState<Collection[]>([]);
  const [currentCollectionId, setCurrentCollectionId] = useState<string>('');
  const [currentCollectionName, setCurrentCollectionName] = useState<string>('');

  const [showSummaryModal, setShowSummaryModal] = useState(false);
  const [conversationSummary, setConversationSummary] = useState<any>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);

  const [viewerContext, setViewerContext] = useState<{ messageId: string; source: Source } | null>(null);
  const viewerOpen = Boolean(viewerContext);

  const {
    query,
    setQuery,
    isLoading,
    messages,
    currentConversation,
    handleSearch,
  } = useConversation({
    currentCollectionId,
    currentCollectionName,
    selectedCollection,
    addNotification,
    setCurrentCollectionId,
    setCurrentCollectionName,
    setSelectedCollection,
  });

  useEffect(() => {
    if (!viewerContext) {
      return;
    }
    const t = window.setTimeout(() => {
      document.querySelector('[data-testid="source-pdf-viewer"]')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, 50);
    return () => window.clearTimeout(t);
  }, [viewerContext]);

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

  useEffect(() => {
    const loadCollections = async () => {
      try {
        const collectionsData = await apiClient.getCollections();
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
        setCollections([
          allCollectionsEntry,
          ...collectionsData
        ]);
      } catch (error) {
        addNotification('error', 'Loading Error', 'Failed to load collections.');
      }
    };

    loadCollections();
  }, [addNotification]);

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
