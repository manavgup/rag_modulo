import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import apiClient, {
  ConversationSession,
  CreateConversationInput,
} from '../../services/apiClient';
import { toChatMessage } from './toChatMessage';
import { mapHistoryMessage, type ChatMessage } from './mapHistoryMessage';

export type { ChatMessage };
export { mapHistoryMessage };

interface UseConversationArgs {
  currentCollectionId: string;
  currentCollectionName: string;
  selectedCollection: string;
  addNotification: (type: 'success' | 'error' | 'warning' | 'info', title: string, message: string) => void;
  setCurrentCollectionId: (id: string) => void;
  setCurrentCollectionName: (name: string) => void;
  setSelectedCollection: (id: string) => void;
}

export function useConversation({
  currentCollectionId,
  currentCollectionName,
  selectedCollection,
  addNotification,
  setCurrentCollectionId,
  setCurrentCollectionName,
  setSelectedCollection,
}: UseConversationArgs) {
  const location = useLocation();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [currentConversation, setCurrentConversation] = useState<ConversationSession | null>(null);
  const skipSessionReloadRef = useRef(false);

  const loadSpecificConversation = useCallback(async (sessionId: string) => {
    try {
      const conversation = await apiClient.getConversation(sessionId);
      setCurrentConversation(conversation);
      setCurrentCollectionId(conversation.collection_id);

      const history = await apiClient.getConversationMessages(sessionId);
      setMessages(history.map(mapHistoryMessage));

      try {
        const collection = await apiClient.getCollection(conversation.collection_id);
        setCurrentCollectionName(collection.name);
        setSelectedCollection(conversation.collection_id);
      } catch {
        // Collection load failed - non-critical, continue
      }
    } catch {
      addNotification('error', 'Error', 'Failed to load conversation');
    }
  }, [addNotification, setCurrentCollectionId, setCurrentCollectionName, setSelectedCollection]);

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
  }, [location.state, addNotification, setCurrentCollectionId, setCurrentCollectionName, setSelectedCollection]);

  useEffect(() => {
    const urlParams = new URLSearchParams(location.search);
    const sessionId = urlParams.get('session');

    if (sessionId) {
      // Skip URL session reload while a first message is in flight (SM-07)
      if (skipSessionReloadRef.current) {
        skipSessionReloadRef.current = false;
        return;
      }
      loadSpecificConversation(sessionId);
    }
  }, [location.search, loadSpecificConversation]);

  useEffect(() => {
    const loadConversations = async () => {
      if (!currentCollectionId || currentCollectionId === 'all') return;

      try {
        const conversationsData = await apiClient.getConversations(undefined, currentCollectionId);
        const isNewConversationMode = (location.state as { newConversation?: boolean } | null)?.newConversation === true;

        if (!isNewConversationMode) {
          const lastConversationId = localStorage.getItem(`lastConversation_${currentCollectionId}`);
          let conversationToSelect = lastConversationId
            ? conversationsData.find(c => c.id === lastConversationId)
            : undefined;

          if (!conversationToSelect && conversationsData.length > 0) {
            conversationToSelect = conversationsData[0];
          }

          if (!currentConversation && conversationToSelect) {
            setCurrentConversation(conversationToSelect);
            localStorage.setItem(`lastConversation_${currentCollectionId}`, conversationToSelect.id);
            const history = await apiClient.getConversationMessages(conversationToSelect.id);
            setMessages(history.map(mapHistoryMessage));
          }
        }
      } catch {
        addNotification('error', 'Loading Error', 'Failed to load conversations.');
      }
    };

    loadConversations();
  }, [currentCollectionId, addNotification, currentConversation, location.state, location.search]);

  useEffect(() => {
    if (currentConversation?.id) {
      const currentParams = new URLSearchParams(location.search);
      const urlSessionId = currentParams.get('session');

      if (urlSessionId !== currentConversation.id) {
        const newParams = new URLSearchParams(location.search);
        newParams.set('session', currentConversation.id);
        navigate({
          pathname: location.pathname,
          search: `?${newParams.toString()}`,
        }, { replace: true });
      }
    }
  }, [currentConversation?.id, location.pathname, location.search, navigate]);

  const handleRestApiSearch = async (question: string, conversation: ConversationSession) => {
    const conversationMessage = await apiClient.sendConversationMessage(
      conversation.id,
      question,
      {
        timestamp: new Date().toISOString(),
        source: 'rest_api',
      },
    );
    const mappedAssistant = toChatMessage({
      content: conversationMessage.content,
      sources: conversationMessage.sources,
      role: 'assistant',
    });

    setMessages(prev => [...prev, {
      id: conversationMessage.id,
      type: 'assistant',
      content: mappedAssistant.content,
      timestamp: new Date(),
      sources: mappedAssistant.sources,
      metadata: conversationMessage.metadata,
      token_warning: conversationMessage.token_warning,
    }]);
    setIsLoading(false);
    addNotification('success', 'Search Complete', 'Search completed successfully via REST API.');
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

    let activeConversation = currentConversation;
    if (!currentConversation) {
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
        activeConversation = newConversation;
        skipSessionReloadRef.current = true;
        setCurrentConversation(newConversation);
        addNotification('info', 'Conversation Created', 'Created new conversation for your chat.');
      } catch {
        addNotification('error', 'Conversation Error', 'Failed to create conversation. Using temporary session.');
        setIsLoading(false);
        return;
      }
    }

    const userMessage: ChatMessage = {
      id: Date.now().toString(),
      type: 'user',
      content: query,
      timestamp: new Date(),
    };

    setMessages(prev => [...prev, userMessage]);
    const question = query;
    setQuery('');

    try {
      await handleRestApiSearch(question, activeConversation as ConversationSession);
    } catch {
      addNotification('error', 'Search Error', 'Search failed. Please try again.');
      setIsLoading(false);
    }
  };

  return {
    query,
    setQuery,
    isLoading,
    messages,
    currentConversation,
    handleSearch,
  };
}
