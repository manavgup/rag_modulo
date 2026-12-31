import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  PlusIcon,
  DocumentIcon,
  CheckIcon,
  ChatBubbleLeftIcon,
  ClockIcon,
  ExclamationTriangleIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';
import { useNotification } from '../../contexts/NotificationContext';
import LightweightCreateCollectionModal from '../modals/LightweightCreateCollectionModal';
import apiClient, { Collection } from '../../services/apiClient';

const COLLECTIONS_QUERY_KEY = ['collections'];

const LightweightCollections: React.FC = () => {
  const { addNotification } = useNotification();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const previousStatuses = useRef<Record<string, string>>({});

  const { data: collections = [], isLoading, isError } = useQuery({
    queryKey: COLLECTIONS_QUERY_KEY,
    queryFn: () => apiClient.getCollections(),
    refetchInterval: (query) => {
      const current = query.state.data ?? [];
      return current.some((collection) => collection.status === 'processing' || collection.status === 'created')
        ? 3000
        : false;
    },
  });

  useEffect(() => {
    if (isError) {
      addNotification('error', 'Loading Error', 'Failed to load collections.');
    }
  }, [isError, addNotification]);

  useEffect(() => {
    collections.forEach((collection) => {
      const previous = previousStatuses.current[collection.id];
      if (previous && previous !== 'error' && collection.status === 'error') {
        addNotification(
          'error',
          'Ingestion Failed',
          collection.errorMessage || `Document ingestion failed for ${collection.name}.`,
        );
      }
      previousStatuses.current[collection.id] = collection.status;
    });
  }, [collections, addNotification]);

  const handleCollectionCreated = (newCollection: Collection) => {
    queryClient.setQueryData<Collection[]>(COLLECTIONS_QUERY_KEY, (current = []) => [
      ...current,
      newCollection,
    ]);
    setIsCreateModalOpen(false);
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'ready':
      case 'completed':
        return <CheckIcon className="w-5 h-5 text-green-50" />;
      case 'processing':
        return <ClockIcon className="w-5 h-5 text-yellow-30" />;
      case 'error':
        return <XMarkIcon className="w-5 h-5 text-red-50" />;
      case 'warning':
        return <ExclamationTriangleIcon className="w-5 h-5 text-yellow-30" />;
      default:
        return null;
    }
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'ready':
      case 'completed':
        return 'bg-green-50 text-white';
      case 'processing':
        return 'bg-yellow-30 text-gray-100';
      case 'error':
        return 'bg-red-50 text-white';
      case 'warning':
        return 'bg-yellow-30 text-gray-100';
      default:
        return 'bg-gray-50 text-white';
    }
  };

  const handleChatWithCollection = (collection: Collection, e: React.MouseEvent) => {
    e.stopPropagation();
    if (collection.status === 'ready' || collection.status === 'completed') {
      addNotification('info', 'Starting Chat', `Opening chat with ${collection.name}`);
      navigate('/search', {
        state: {
          collectionId: collection.id,
          collectionName: collection.name,
          collectionDescription: collection.description
        }
      });
    } else {
      addNotification('warning', 'Collection Not Ready', 'This collection is not ready for chatting yet.');
    }
  };

  const handleViewCollection = (collection: Collection) => {
    navigate(`/collections/${collection.id}`);
  };

  const handleAddCollection = () => {
    setIsCreateModalOpen(true);
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-60 mx-auto mb-4"></div>
          <p className="text-gray-70">Loading collections...</p>
          <p className="text-sm text-gray-50 mt-2">Fetching from backend API...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-10 p-6">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-3xl font-semibold text-gray-100 mb-2">My Collections</h1>
          <p className="text-gray-70">Manage and organize your document collections</p>
        </div>
        <button
          onClick={handleAddCollection}
          className="btn-primary flex items-center space-x-2"
        >
          <PlusIcon className="w-5 h-5" />
          <span>Add a collection</span>
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {collections.map((collection) => (
          <div
            key={collection.id}
            onClick={() => handleViewCollection(collection)}
            className="card p-6 cursor-pointer hover:border-blue-60 transition-all duration-200 group"
          >
            <div className="flex items-start justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-100 group-hover:text-blue-60 transition-colors duration-200">
                {collection.name}
              </h3>
              <div className="flex items-center space-x-2">
                {getStatusIcon(collection.status)}
                <span className={`px-2 py-1 rounded-full text-xs font-medium ${getStatusBadge(collection.status)}`}>
                  {collection.status}
                </span>
              </div>
            </div>
            {collection.status === 'error' && (
              <p className="text-sm text-red-50 mb-4" data-testid="collection-error-message">
                {collection.errorMessage || 'Document ingestion failed.'}
              </p>
            )}

            {collection.description && (
              <p className="text-gray-70 text-sm mb-4">{collection.description}</p>
            )}

            <div className="space-y-2 mb-4">
              {collection.documents.slice(0, 3).map((doc) => (
                <div key={doc.id} className="flex items-center space-x-2 text-sm">
                  <DocumentIcon className="w-4 h-4 text-gray-60 flex-shrink-0" />
                  <span className="text-gray-100 truncate">{doc.name}</span>
                </div>
              ))}
              {collection.documentCount > 3 && (
                <div className="text-sm text-gray-70 pl-6">
                  +{collection.documentCount - 3} more documents
                </div>
              )}
            </div>

            <div className="flex items-center justify-between pt-4 border-t border-gray-20">
              <div className="text-sm text-gray-70">
                <div>{collection.documentCount} documents</div>
                <div>Updated {collection.updatedAt.toLocaleDateString()}</div>
              </div>
              <button
                onClick={(e) => handleChatWithCollection(collection, e)}
                disabled={collection.status !== 'ready'}
                className={`p-2 rounded-lg transition-colors duration-200 ${
                  collection.status === 'ready'
                    ? 'hover:bg-blue-60 hover:text-white text-blue-60'
                    : 'text-gray-40 cursor-not-allowed'
                }`}
                title="Chat with collection"
              >
                <ChatBubbleLeftIcon className="w-5 h-5" />
              </button>
            </div>
          </div>
        ))}
      </div>

      <LightweightCreateCollectionModal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        onCollectionCreated={handleCollectionCreated}
      />
    </div>
  );
};

export default LightweightCollections;
