import React from 'react';
import {
  AdjustmentsHorizontalIcon,
  CpuChipIcon,
  DocumentTextIcon,
  ExclamationCircleIcon,
  ShareIcon,
} from '@heroicons/react/24/outline';
import { Skeleton } from '../ui/Skeleton';
import type { DisplayPromptTemplate, UserProfile } from './profileTypes';

interface AIPreferencesTabProps {
  profile: UserProfile;
  templatesLoading: boolean;
  templatesError: Error | null;
  allTemplates: DisplayPromptTemplate[];
  onConfigureProvider: () => void;
  onAdjustParameters: () => void;
  onManageTemplates: () => void;
  onConfigurePipeline: () => void;
}

const AIPreferencesTab: React.FC<AIPreferencesTabProps> = ({
  profile,
  templatesLoading,
  templatesError,
  allTemplates,
  onConfigureProvider,
  onAdjustParameters,
  onManageTemplates,
  onConfigurePipeline,
}) => {
  return (
    <div className="space-y-6">
      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4 flex items-center space-x-2">
          <CpuChipIcon className="w-5 h-5" />
          <span>LLM Provider</span>
        </h3>
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm font-medium text-gray-100">{profile.aiPreferences.currentProvider.name}</p>
            <p className="text-xs text-gray-60">{profile.aiPreferences.currentProvider.description}</p>
          </div>
          <button
            onClick={onConfigureProvider}
            className="btn-secondary"
          >
            Configure Provider
          </button>
        </div>
      </div>

      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4 flex items-center space-x-2">
          <AdjustmentsHorizontalIcon className="w-5 h-5" />
          <span>LLM Parameters</span>
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-3 gap-4 mb-4">
          <div>
            <p className="text-sm text-gray-70">Temperature</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.llmParameters.temperature}</p>
          </div>
          <div>
            <p className="text-sm text-gray-70">Max Tokens</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.llmParameters.maxTokens}</p>
          </div>
          <div>
            <p className="text-sm text-gray-70">Top P</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.llmParameters.topP}</p>
          </div>
        </div>
        <button
          onClick={onAdjustParameters}
          className="btn-secondary"
        >
          Adjust Parameters
        </button>
      </div>

      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4 flex items-center space-x-2">
          <DocumentTextIcon className="w-5 h-5" />
          <span>Prompt Templates</span>
        </h3>
        <div className="space-y-3 mb-4">
          {templatesLoading ? (
            <div className="space-y-2">
              <Skeleton variant="rounded" height="h-16" />
              <Skeleton variant="rounded" height="h-16" />
              <Skeleton variant="rounded" height="h-16" width="3/4" />
            </div>
          ) : templatesError ? (
            <div className="p-4 bg-red-10 border border-red-20 rounded-lg flex items-start space-x-2">
              <ExclamationCircleIcon className="w-5 h-5 text-red-50 flex-shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="text-sm font-medium text-red-50 mb-1">Failed to load templates</p>
                <p className="text-xs text-red-60">{templatesError.message}</p>
              </div>
            </div>
          ) : allTemplates.length === 0 ? (
            <div className="p-4 bg-gray-10 rounded-lg text-center">
              <p className="text-sm text-gray-60">No templates found</p>
            </div>
          ) : (
            allTemplates.map((template) => (
              <div key={template.id} className="flex items-center justify-between p-3 bg-gray-10 rounded-md">
                <div>
                  <p className="text-sm font-medium text-gray-100">{template.name}</p>
                  <p className="text-xs text-gray-60 capitalize">{template.type.replace('_', ' ')}</p>
                </div>
                {template.isDefault && (
                  <span className="text-xs bg-blue-60 text-white px-2 py-1 rounded">Default</span>
                )}
              </div>
            ))
          )}
        </div>
        <button
          onClick={onManageTemplates}
          className="btn-secondary"
        >
          Manage Templates
        </button>
      </div>

      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4 flex items-center space-x-2">
          <ShareIcon className="w-5 h-5" />
          <span>Pipeline Configuration</span>
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
          <div>
            <p className="text-sm text-gray-70">Pipeline Name</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.pipelineConfig.name}</p>
          </div>
          <div>
            <p className="text-sm text-gray-70">Model</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.pipelineConfig.model}</p>
          </div>
          <div>
            <p className="text-sm text-gray-70">Embedding Model</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.pipelineConfig.embeddingModel}</p>
          </div>
          <div>
            <p className="text-sm text-gray-70">Retrieval Limit</p>
            <p className="font-medium text-gray-100">{profile.aiPreferences.pipelineConfig.retrievalLimit}</p>
          </div>
        </div>
        <button
          onClick={onConfigurePipeline}
          className="btn-secondary"
        >
          Configure Pipeline
        </button>
      </div>
    </div>
  );
};

export default AIPreferencesTab;
