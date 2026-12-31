import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LightweightCollections from './LightweightCollections';
import apiClient from '../../services/apiClient';

jest.mock('react-router-dom', () => ({
  useNavigate: () => jest.fn(),
}));

jest.mock('../../services/apiClient', () => ({
  __esModule: true,
  default: {
    getCollections: jest.fn(),
  },
}));

jest.mock('../../contexts/NotificationContext', () => ({
  useNotification: () => ({ addNotification: jest.fn() }),
}));

jest.mock('../modals/LightweightCreateCollectionModal', () => () => null);

const collection = {
  id: 'col-1',
  name: 'Atlas Reports',
  description: 'FY2025',
  status: 'completed',
  documents: [],
  createdAt: new Date('2026-01-01'),
  updatedAt: new Date('2026-01-02'),
  documentCount: 1,
};

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <LightweightCollections />
    </QueryClientProvider>,
  );
}

describe('U16 collections React Query', () => {
  beforeEach(() => {
    (apiClient.getCollections as jest.Mock).mockResolvedValue([collection]);
  });

  it('loads collections through useQuery and renders the live list', async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByText('Atlas Reports')).toBeTruthy();
    });
    expect(apiClient.getCollections).toHaveBeenCalledTimes(1);
  });
});
