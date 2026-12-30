import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SourcePdfViewer from '../SourcePdfViewer';
import apiClient from '../../../services/apiClient';

jest.mock('pdfjs-dist', () => {
  const renderTask = { promise: Promise.resolve() };
  return {
    version: '4.0.0',
    GlobalWorkerOptions: { workerSrc: '' },
    getDocument: () => ({
      promise: Promise.resolve({
        numPages: 55,
        getPage: async () => ({
          getViewport: () => ({
            height: 400,
            width: 300,
            transform: [1.25, 0, 0, 1.25, 0, 0],
            convertToViewportRectangle: (r: number[]) => [r[0], 400 - r[3], r[2], 400 - r[1]],
          }),
          getTextContent: async () => ({ items: [] }),
          render: () => renderTask,
        }),
      }),
    }),
  };
});

jest.mock('../../../services/apiClient', () => ({
  __esModule: true,
  default: {
    fetchDocumentContent: jest.fn(),
  },
}));

const fetchDocumentContent = apiClient.fetchDocumentContent as jest.Mock;

describe('SourcePdfViewer acceptance behaviors', () => {
  beforeEach(() => {
    fetchDocumentContent.mockResolvedValue(new Blob(['%PDF'], { type: 'application/pdf' }));
    jest.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      canvas: document.createElement('canvas'),
    } as unknown as CanvasRenderingContext2D);
  });

  it('renders embedded viewer and switches pages for multi-page chunk locations', async () => {
    render(
      <SourcePdfViewer
        embedded
        collectionId="col-1"
        documentId="doc-a"
        pageNumber={1}
        pageNumbers={[1, 2]}
        locations={[
          { page_no: 1, bbox: { l: 0, t: 1, r: 2, b: 0, coord_origin: 'BOTTOMLEFT' } },
          { page_no: 2, bbox: { l: 0, t: 1, r: 2, b: 0, coord_origin: 'BOTTOMLEFT' } },
        ]}
        documentLabel="appendix_b.pdf"
        onClose={() => {}}
      />
    );

    expect(await screen.findByTestId('source-pdf-page-tabs')).toBeTruthy();
    expect(screen.getByTestId('source-pdf-viewer-title').textContent).toMatch(/Page 1/);
    fireEvent.click(screen.getByRole('button', { name: 'Page 2' }));
    await waitFor(() => expect(screen.getByTestId('source-pdf-viewer-title').textContent).toMatch(/Page 2/));
    expect(fetchDocumentContent).toHaveBeenCalledWith('col-1', 'doc-a', 2);
  });

  it('reloads when documentId changes (cross-document source click)', async () => {
    const { rerender } = render(
      <SourcePdfViewer
        embedded
        collectionId="col-1"
        documentId="doc-a"
        pageNumber={45}
        locations={[{ page_no: 45, bbox: { l: 0, t: 1, r: 2, b: 0, coord_origin: 'BOTTOMLEFT' } }]}
        onClose={() => {}}
      />
    );
    await waitFor(() => expect(fetchDocumentContent).toHaveBeenCalledWith('col-1', 'doc-a', 45));

    rerender(
      <SourcePdfViewer
        embedded
        collectionId="col-1"
        documentId="doc-b"
        pageNumber={1}
        locations={[{ page_no: 1, bbox: { l: 0, t: 1, r: 2, b: 0, coord_origin: 'BOTTOMLEFT' } }]}
        onClose={() => {}}
      />
    );
    await waitFor(() => expect(fetchDocumentContent).toHaveBeenCalledWith('col-1', 'doc-b', 1));
  });
});