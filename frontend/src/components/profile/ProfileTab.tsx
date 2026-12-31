import React from 'react';
import { CheckIcon, PencilIcon, XMarkIcon } from '@heroicons/react/24/outline';
import type { EditForm, UserProfile } from './profileTypes';

interface ProfileTabProps {
  profile: UserProfile;
  isEditing: boolean;
  editForm: EditForm;
  setIsEditing: (value: boolean) => void;
  setEditForm: React.Dispatch<React.SetStateAction<EditForm>>;
  onSave: () => void;
  onCancel: () => void;
}

const ProfileTab: React.FC<ProfileTabProps> = ({
  profile,
  isEditing,
  editForm,
  setIsEditing,
  setEditForm,
  onSave,
  onCancel,
}) => {
  return (
    <div className="card p-6">
      <div className="flex items-center justify-between mb-6">
        <h2 className="text-lg font-semibold text-gray-100">Profile Information</h2>
        {!isEditing ? (
          <button
            onClick={() => setIsEditing(true)}
            disabled
            title="Profile edits are not persisted"
            className="btn-secondary flex items-center space-x-2 disabled:opacity-50"
          >
            <PencilIcon className="w-4 h-4" />
            <span>Edit (not saved)</span>
          </button>
        ) : (
          <div className="flex space-x-2">
            <button
              onClick={onSave}
              className="btn-primary flex items-center space-x-2"
            >
              <CheckIcon className="w-4 h-4" />
              <span>Save</span>
            </button>
            <button
              onClick={onCancel}
              className="btn-secondary flex items-center space-x-2"
            >
              <XMarkIcon className="w-4 h-4" />
              <span>Cancel</span>
            </button>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label className="block text-sm font-medium text-gray-100 mb-2">Full Name</label>
          {isEditing ? (
            <input
              type="text"
              value={editForm.name}
              onChange={(e) => setEditForm(prev => ({ ...prev, name: e.target.value }))}
              className="input-field w-full"
            />
          ) : (
            <p className="text-gray-70 p-3 bg-gray-10 rounded-md">{profile.name}</p>
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-100 mb-2">Email</label>
          <p className="text-gray-70 p-3 bg-gray-10 rounded-md">{profile.email}</p>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-100 mb-2">Role</label>
          <p className="text-gray-70 p-3 bg-gray-10 rounded-md">{profile.role}</p>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-100 mb-2">Department</label>
          {isEditing ? (
            <input
              type="text"
              value={editForm.department}
              onChange={(e) => setEditForm(prev => ({ ...prev, department: e.target.value }))}
              className="input-field w-full"
            />
          ) : (
            <p className="text-gray-70 p-3 bg-gray-10 rounded-md">{profile.department}</p>
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-100 mb-2">Last Login</label>
          <p className="text-gray-70 p-3 bg-gray-10 rounded-md">{profile.lastLogin.toLocaleString()}</p>
        </div>
      </div>
    </div>
  );
};

export default ProfileTab;
