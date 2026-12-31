import fs from 'fs';
import path from 'path';

describe('U14 honest saves', () => {
  const profile = fs.readFileSync(path.join(__dirname, 'LightweightUserProfile.tsx'), 'utf8');
  const profileTab = fs.readFileSync(path.join(__dirname, 'ProfileTab.tsx'), 'utf8');
  const config = fs.readFileSync(
    path.join(__dirname, '..', 'settings', 'LightweightSystemConfiguration.tsx'),
    'utf8',
  );

  it('does not toast success for unpersisted profile or system saves', () => {
    expect(profile).not.toContain("Your profile has been saved successfully.");
    expect(profile).not.toContain("Your password has been updated successfully.");
    expect(profile).not.toContain("LLM provider has been updated successfully.");
    expect(config).not.toContain("System configuration has been updated successfully.");
    expect(config).toContain('Save Configuration (not saved)');
    expect(profileTab).toContain('Edit (not saved)');
  });
});
