import React from 'react';
import { BellIcon } from '@heroicons/react/24/outline';
import type { UserProfile } from './profileTypes';

interface PreferencesTabProps {
  profile: UserProfile;
  onPreferenceChange: (category: string, key: string, value: any) => void;
}

const PreferencesTab: React.FC<PreferencesTabProps> = ({ profile, onPreferenceChange }) => {
  return (
    <div className="space-y-6">
      <p className="text-sm text-yellow-30" data-testid="preferences-not-persisted">
        Preference controls are disabled because these settings are not persisted.
      </p>
      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4 flex items-center space-x-2">
          <BellIcon className="w-5 h-5" />
          <span>Notifications</span>
        </h3>
        <div className="space-y-4">
          {Object.entries(profile.preferences.notifications).map(([key, value]) => (
            <div key={key} className="flex items-center justify-between">
              <label className="text-sm font-medium text-gray-100 capitalize">
                {key} Notifications
              </label>
              <input
                type="checkbox"
                checked={value}
                onChange={(e) => onPreferenceChange('notifications', key, e.target.checked)}
                disabled
                title="Preference changes are not persisted"
                className="rounded border-gray-40"
              />
            </div>
          ))}
        </div>
      </div>

      <div className="card p-6">
        <h3 className="text-lg font-semibold text-gray-100 mb-4">Display Settings</h3>
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <label className="text-sm font-medium text-gray-100">Theme</label>
            <select
              value={profile.preferences.theme}
              onChange={(e) => onPreferenceChange('theme', '', e.target.value)}
              disabled
              title="Preference changes are not persisted"
              className="input-field w-32"
            >
              <option value="light">Light</option>
              <option value="dark">Dark</option>
              <option value="system">System</option>
            </select>
          </div>

          <div className="flex items-center justify-between">
            <label className="text-sm font-medium text-gray-100">Language</label>
            <select
              value={profile.preferences.language}
              onChange={(e) => onPreferenceChange('language', '', e.target.value)}
              disabled
              title="Preference changes are not persisted"
              className="input-field w-32"
            >
              <option value="en">English</option>
              <option value="es">Español</option>
              <option value="fr">Français</option>
            </select>
          </div>

          <div className="flex items-center justify-between">
            <label className="text-sm font-medium text-gray-100">Timezone</label>
            <select
              value={profile.preferences.timezone}
              onChange={(e) => onPreferenceChange('timezone', '', e.target.value)}
              disabled
              title="Preference changes are not persisted"
              className="input-field w-32"
            >
              <option value="UTC-8">UTC-8</option>
              <option value="UTC-5">UTC-5</option>
              <option value="UTC+0">UTC+0</option>
              <option value="UTC+1">UTC+1</option>
            </select>
          </div>
        </div>
      </div>
    </div>
  );
};

export default PreferencesTab;
