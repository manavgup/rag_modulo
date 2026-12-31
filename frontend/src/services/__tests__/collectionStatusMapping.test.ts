import { mapCollectionDocument } from '../apiClient';

describe('mapCollectionDocument', () => {
  it('keeps an explicit file error and message', () => {
    const mapped = mapCollectionDocument(
      {
        id: '1',
        filename: 'corrupt.pdf',
        status: 'error',
        error_message: 'Error processing document corrupt.pdf',
        chunk_count: 0,
      },
      'error'
    );
    expect(mapped.status).toBe('error');
    expect(mapped.errorMessage).toBe('Error processing document corrupt.pdf');
  });

  it('marks a zero-chunk file as error when the collection failed', () => {
    const mapped = mapCollectionDocument(
      { id: '1', filename: 'corrupt.pdf', chunk_count: 0 },
      'error'
    );
    expect(mapped.status).toBe('error');
  });

  it('marks files processing while the collection is processing', () => {
    const mapped = mapCollectionDocument(
      { id: '1', filename: 'handbook.txt', chunk_count: 0 },
      'processing'
    );
    expect(mapped.status).toBe('processing');
  });
});
