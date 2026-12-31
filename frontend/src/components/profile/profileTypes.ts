import type { PromptTemplate as APIPromptTemplate } from '../../api/userSettings';

export interface LLMProvider {
  id: string;
  name: string;
  type: 'watsonx' | 'openai' | 'anthropic';
  description: string;
  isActive: boolean;
}

export type DisplayTemplateType =
  | 'rag_query'
  | 'question_generation'
  | 'podcast_generation'
  | 'reranking'
  | 'cot_reasoning'
  | 'custom';

export interface DisplayPromptTemplate {
  id: string;
  name: string;
  type: DisplayTemplateType;
  systemPrompt: string;
  templateFormat: string;
  isDefault: boolean;
}

export type PromptTemplate = APIPromptTemplate;

export interface DisplayLLMParameters {
  temperature: number;
  maxTokens: number;
  topP: number;
  topK: number;
  repetitionPenalty: number;
  stopSequences: string[];
}

export interface DisplayPipelineConfig {
  id: string;
  name: string;
  provider: string;
  model: string;
  embeddingModel: string;
  retrievalLimit: number;
  isDefault: boolean;
}

export interface UserProfile {
  id: string;
  name: string;
  email: string;
  role: string;
  department?: string;
  joined: Date;
  lastLogin: Date;
  avatar?: string;
  preferences: {
    notifications: {
      email: boolean;
      browser: boolean;
      mobile: boolean;
    };
    theme: 'light' | 'dark' | 'system';
    language: string;
    timezone: string;
  };
  security: {
    twoFactorEnabled: boolean;
    lastPasswordChange: Date;
    sessionTimeout: number;
  };
  aiPreferences: {
    currentProvider: LLMProvider;
    availableProviders: LLMProvider[];
    llmParameters: DisplayLLMParameters;
    promptTemplates: DisplayPromptTemplate[];
    pipelineConfig: DisplayPipelineConfig;
  };
}

export interface PasswordForm {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
  showCurrent: boolean;
  showNew: boolean;
  showConfirm: boolean;
}

export interface EditForm {
  name: string;
  department: string;
}
