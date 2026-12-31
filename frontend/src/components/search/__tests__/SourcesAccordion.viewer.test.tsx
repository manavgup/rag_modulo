import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import SourcesAccordion from '../SourcesAccordion';

const sampleSource = {
  document_name: 'Fixture.pdf - Page 2',
  content: 'chunk text',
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
});