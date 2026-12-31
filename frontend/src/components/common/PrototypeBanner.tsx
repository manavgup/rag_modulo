import React from 'react';

const PrototypeBanner: React.FC = () => {
  return (
    <div
      className="mb-4 rounded-md border border-yellow-30 bg-yellow-10 px-4 py-3 text-sm text-gray-100"
      data-testid="prototype-banner"
      role="status"
    >
      Prototype page: this screen uses mock data and is not connected to the live backend.
    </div>
  );
};

export default PrototypeBanner;
