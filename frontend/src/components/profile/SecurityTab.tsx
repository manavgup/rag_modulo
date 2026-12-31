import React from 'react';
import { KeyIcon } from '@heroicons/react/24/outline';
import type { UserProfile } from './profileTypes';

interface SecurityTabProps {
  profile: UserProfile;
  onChangePassword: () => void;
  onToggleTwoFactor: () => void;
  onSessionTimeoutChange: (hours: number) => void;
}

const SecurityTab: React.FC<SecurityTabProps> = ({
  profile,
  onChangePassword,
  onToggleTwoFactor,
  onSessionTimeoutChange,
}) => {
  return (
    <div className="space-y-6">
      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4 flex items-center space-x-2">
          <KeyIcon className="w-5 h-5" />
          <span>Password</span>
        </h3>
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-medium text-gray-100">Password</p>
              <p className="text-xs text-gray-60">
                Last changed: {profile.security.lastPasswordChange.toLocaleDateString()}
              </p>
            </div>
            <button
              onClick={onChangePassword}
              disabled
              title="Password changes are not persisted"
              className="btn-secondary disabled:opacity-50"
            >
              Change Password (not saved)
            </button>
          </div>
        </div>
      </div>

      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4">Two-Factor Authentication</h3>
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm font-medium text-gray-100">Status</p>
            <p className="text-xs text-gray-60">
              {profile.security.twoFactorEnabled ? 'Enabled' : 'Disabled'}
            </p>
          </div>
          <button
            onClick={onToggleTwoFactor}
            disabled
            title="Two-factor authentication is not persisted"
            className={`btn-secondary disabled:opacity-50 ${
              profile.security.twoFactorEnabled
                ? 'text-red-50 hover:bg-red-50 hover:text-white'
                : 'text-green-50 hover:bg-green-50 hover:text-white'
            }`}
          >
            {profile.security.twoFactorEnabled ? 'Disable' : 'Enable'}
          </button>
        </div>
      </div>

      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4">Session Settings</h3>
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm font-medium text-gray-100">Session Timeout</p>
            <p className="text-xs text-gray-60">{profile.security.sessionTimeout} hours</p>
          </div>
          <select
            value={profile.security.sessionTimeout}
            onChange={(e) => onSessionTimeoutChange(parseInt(e.target.value))}
            disabled
            title="Session timeout is not persisted"
            className="input-field w-24"
          >
            <option value={1}>1h</option>
            <option value={4}>4h</option>
            <option value={8}>8h</option>
            <option value={24}>24h</option>
          </select>
        </div>
      </div>
    </div>
  );
};

export default SecurityTab;
