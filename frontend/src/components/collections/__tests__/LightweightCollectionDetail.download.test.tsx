import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import LightweightCollectionDetail from '../LightweightCollectionDetail';
import { NotificationProvider } from '../../../contexts/NotificationContext';
import apiClient from '../../../services/apiClient';

jest.mock('react-router-dom', () => ({
  useParams: () => ({ id: 'col-311' }),
  useNavigate: () => jest.fn(),
}));

jest.mock('../../../services/apiClient', () => ({
  __esModule: true,
  default: {
    getCollection: jest.fn(),
    getConversations: jest.fn(),
    getSuggestedQuestions: jest.fn(),
    downloadCollectionFile: jest.fn(),
  },
}));

const mockedApi = apiClient as jest.Mocked<typeof apiClient>;

const collection = {
  id: 'col-311',
  name: 'Issue 311 Collection',
  description: 'download auth',
  status: 'completed' as const,
  documents: [
    {
      id: 'doc-1',
      name: 'owner notes.txt',
      type: 'txt',
      size: 22,
      uploadedAt: new Date('2026-01-01'),
      status: 'ready' as const,
      chunks: 0,
    },
  ],
  createdAt: new Date('2026-01-01'),
  updatedAt: new Date('2026-01-01'),
  documentCount: 1,
};

function renderPage() {
  return render(
    <NotificationProvider>
      <LightweightCollectionDetail />
    </NotificationProvider>,
  );
}

describe('Issue 311 collection file download', () => {
  const createObjectURL = jest.fn();
  const revokeObjectURL = jest.fn();

  beforeEach(() => {
    mockedApi.getCollection.mockResolvedValue(collection);
    mockedApi.getConversations.mockResolvedValue([]);
    mockedApi.getSuggestedQuestions.mockResolvedValue([]);
    mockedApi.downloadCollectionFile.mockResolvedValue(new Blob(['issue-311-owner-bytes\n'], { type: 'text/plain' }));
    createObjectURL.mockReturnValue('blob:issue-311');
    Object.defineProperty(window.URL, 'createObjectURL', {
      configurable: true,
      writable: true,
      value: createObjectURL,
    });
    Object.defineProperty(window.URL, 'revokeObjectURL', {
      configurable: true,
      writable: true,
      value: revokeObjectURL,
    });
    jest.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });

  afterEach(() => {
    jest.restoreAllMocks();
    jest.clearAllMocks();
  });

  it('downloads through the authenticated API client and revokes the object URL', async () => {
    renderPage();
    const button = await screen.findByTitle('Download document');
    fireEvent.click(button);

    await waitFor(() => {
      expect(mockedApi.downloadCollectionFile).toHaveBeenCalledWith('col-311', 'owner notes.txt');
    });
    await waitFor(() => {
      expect(createObjectURL).toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(revokeObjectURL).toHaveBeenCalledWith('blob:issue-311');
    });
  });

  it('shows an error when download is refused', async () => {
    mockedApi.downloadCollectionFile.mockRejectedValue({ response: { status: 404 } });
    renderPage();
    const button = await screen.findByTitle('Download document');
    fireEvent.click(button);

    expect(await screen.findByText('Failed to download owner notes.txt.')).toBeInTheDocument();
  });
});
