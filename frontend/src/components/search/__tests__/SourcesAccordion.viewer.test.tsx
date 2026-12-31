import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import SourcesAccordion from '../SourcesAccordion';

const sampleSource = {
  source_id: 'S1',
  document_name: 'Fixture.pdf - Thermal Control Subsystem',
  original_document_name: 'Fixture.pdf',
  excerpt: 'chunk text',
  content: 'chunk text',
  page_number: 2,
  chunk_id: 'chunk-1',
  document_id: 'doc-1',
  score: 0.9,
  cited: false,
  section_title: 'Thermal Control Subsystem',
  metadata: {
    score: 0.9,
    page_number: 2,
    document_id: 'doc-1',
    chunk_id: 'chunk-1',
  },
};

describe('SourcesAccordion source viewer wiring', () => {
  it('invokes onSourceOpen when a source card is clicked', () => {
    const onSourceOpen = jest.fn();
    render(
      <SourcesAccordion
        sources={[sampleSource]}
        isOpen
        onToggle={() => {}}
        onSourceOpen={onSourceOpen}
      />
    );
    fireEvent.click(screen.getByTestId('source-card'));
    expect(onSourceOpen).toHaveBeenCalledWith(sampleSource);
  });

  it('shows the document name with section heading on the source card', () => {
    render(
      <SourcesAccordion
        sources={[sampleSource]}
        isOpen
        onToggle={() => {}}
      />
    );
    expect(screen.getByText('Fixture.pdf - Thermal Control Subsystem')).toBeTruthy();
    expect(screen.getByTestId('source-section-title').textContent).toBe('Thermal Control Subsystem');
  });
});