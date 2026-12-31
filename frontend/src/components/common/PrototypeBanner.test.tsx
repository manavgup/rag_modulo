import React from 'react';
import { render, screen } from '@testing-library/react';
import PrototypeBanner from './PrototypeBanner';

describe('PrototypeBanner', () => {
  it('tells the user the page is mock data', () => {
    render(<PrototypeBanner />);
    expect(screen.getByTestId('prototype-banner').textContent).toContain(
      'Prototype page: this screen uses mock data and is not connected to the live backend.',
    );
  });
});
