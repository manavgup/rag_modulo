import React from 'react';
import { ChevronDown, ChevronUp, Document } from '@carbon/icons-react';
import type { SourceItem } from '../../services/apiClient';
import './SearchInterface.scss';

/** Chat UI source row (REST SourceItem plus optional legacy `content` alias). */
export type Source = SourceItem & { content?: string };

interface SourcesAccordionProps {
  sources: Source[];
  isOpen: boolean;
  onToggle: () => void;
  onSourceOpen?: (source: Source) => void;
}

const EXCERPT_CLAMP = 280;

function displayFilename(source: Source): string {
  const raw = source.document_name || source.original_document_name || 'document';
  // Never show a chunk UUID as the card title.
  if (source.chunk_id && raw === source.chunk_id) {
    return 'document';
  }
  return raw;
}

function clampExcerpt(text: string): string {
  const trimmed = (text || '').replace(/\s+/g, ' ').trim();
  if (trimmed.length <= EXCERPT_CLAMP) return trimmed;
  return `${trimmed.slice(0, EXCERPT_CLAMP).trimEnd()}…`;
}

const SourcesAccordion: React.FC<SourcesAccordionProps> = ({ sources, isOpen, onToggle, onSourceOpen }) => {
  const getConfidenceLevel = (score: number): 'high' | 'medium' | 'low' => {
    if (score >= 0.7) return 'high';
    if (score >= 0.5) return 'medium';
    return 'low';
  };

  const formatConfidence = (score: number): string => {
    return `${Math.round(score * 100)}%`;
  };

  return (
    <div className="source-accordion">
      <button
        className="source-accordion-header"
        onClick={onToggle}
        aria-expanded={isOpen}
      >
        <div className="source-accordion-title-section">
          <Document className="source-accordion-icon" size={20} />
          <span className="source-accordion-title">Sources ({sources.length})</span>
        </div>
        {isOpen ? (
          <ChevronUp className="source-accordion-chevron" size={20} />
        ) : (
          <ChevronDown className="source-accordion-chevron" size={20} />
        )}
      </button>

      {isOpen && (
        <div className="source-accordion-content">
          {sources.map((source, index) => {
            const confidenceLevel = getConfidenceLevel(source.score);
            const filename = displayFilename(source);
            const pageLabel =
              source.page_number != null
                ? `Page ${source.page_number}`
                : source.page_numbers?.length
                  ? `Pages ${source.page_numbers.join(', ')}`
                  : null;

            return (
              <button
                type="button"
                key={source.source_id || index}
                className="source-card source-card--clickable"
                data-testid="source-card"
                data-source-index={index}
                data-document-id={source.document_id || ''}
                data-chunk-id={source.chunk_id || ''}
                data-page-number={source.page_number ?? ''}
                data-document-name={filename}
                onClick={() => onSourceOpen?.(source)}
                disabled={!onSourceOpen}
              >
                <div className="source-card-header">
                  <div className="source-card-title-section">
                    <Document className="source-card-icon" />
                    <h3 className="source-card-title">{filename}</h3>
                  </div>
                  <div className={`source-confidence-badge source-confidence-${confidenceLevel}`}>
                    <span className="source-confidence-value">
                      {formatConfidence(source.score)}
                    </span>
                  </div>
                </div>

                <div className="source-card-content">
                  <p className="source-card-text">{clampExcerpt(source.excerpt || source.content || '')}</p>
                </div>

                <div className="source-card-footer">
                  <div className="source-card-metadata">
                    {source.section_title && (
                      <span className="metadata-tag" data-testid="source-section-title">
                        {source.section_title}
                      </span>
                    )}
                    {pageLabel && (
                      <span className="metadata-tag">{pageLabel}</span>
                    )}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default SourcesAccordion;
