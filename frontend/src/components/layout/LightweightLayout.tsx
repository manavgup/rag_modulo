import React, { useState } from 'react';
import { useAuth } from '../../contexts/AuthContext';
import { useNotification } from '../../contexts/NotificationContext';
import LightweightHeader from './LightweightHeader';
import LightweightSidebar from './LightweightSidebar';

interface LightweightLayoutProps {
  children: React.ReactNode;
}

const LightweightLayout: React.FC<LightweightLayoutProps> = ({ children }) => {
  const { user } = useAuth();
  const { notifications, removeNotification } = useNotification();
  const [isSideNavExpanded, setIsSideNavExpanded] = useState(false);

  const handleMenuClick = () => {
    setIsSideNavExpanded(!isSideNavExpanded);
  };

  // Mock user data for demonstration
  const mockUser = {
    id: user?.id || '1',
    username: user?.username || 'demo-user',
    email: user?.email || 'demo@example.com',
  };

  return (
    <div className="min-h-screen bg-gray-10">
      <LightweightHeader
        user={mockUser}
        onMenuClick={handleMenuClick}
        isSideNavExpanded={isSideNavExpanded}
      />

      <div className="fixed top-16 right-4 z-50 space-y-2 w-96 max-w-[calc(100vw-2rem)]" data-testid="notification-stack">
        {notifications.map((notification) => (
          <div
            key={notification.id}
            className={`rounded-lg border p-3 shadow-lg bg-white ${
              notification.type === 'error' ? 'border-red-50' : 'border-gray-20'
            }`}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className={`text-sm font-semibold ${notification.type === 'error' ? 'text-red-50' : 'text-gray-100'}`}>
                  {notification.title}
                </p>
                <p className="text-sm text-gray-70 mt-1">{notification.message}</p>
              </div>
              <button
                onClick={() => removeNotification(notification.id)}
                className="text-gray-60 hover:text-gray-100"
                aria-label="Dismiss notification"
              >
                ×
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="flex">
        <LightweightSidebar
          isExpanded={isSideNavExpanded}
          onClose={() => setIsSideNavExpanded(false)}
        />

        <main className={`flex-1 transition-all duration-300 ${
          isSideNavExpanded ? 'lg:ml-64' : 'ml-0'
        }`}>
          <div className="min-h-screen">
            {children}
          </div>
        </main>
      </div>
    </div>
  );
};

export default LightweightLayout;
