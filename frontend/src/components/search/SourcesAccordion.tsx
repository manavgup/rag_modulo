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

            return (
              <button
                type="button"
                key={source.source_id || index}
                className="source-card source-card--clickable"
                data-testid="source-card"
                onClick={() => onSourceOpen?.(source)}
                disabled={!onSourceOpen}
              >
                <div className="source-card-header">
                  <div className="source-card-title-section">
                    <Document className="source-card-icon" />
                    <h3 className="source-card-title">{source.document_name}</h3>
                  </div>
                  <div className={`source-confidence-badge source-confidence-${confidenceLevel}`}>
                    <span className="source-confidence-value">
                      {formatConfidence(source.score)}
                    </span>
                  </div>
                </div>

                <div className="source-card-content">
                  <p className="source-card-text">{source.excerpt}</p>
                </div>

                <div className="source-card-footer">
                  <div className="source-card-metadata">
                    {source.page_number != null && (
                      <span className="metadata-tag">Page {source.page_number}</span>
                    )}
                    {source.chunk_id && (
                      <span className="metadata-tag">Chunk {source.chunk_id}</span>
                    )}
                    {source.document_id && (
                      <span className="metadata-tag">Doc {source.document_id}</span>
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