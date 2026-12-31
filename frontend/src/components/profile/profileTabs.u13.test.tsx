import ProfileTab from './ProfileTab';
import PreferencesTab from './PreferencesTab';
import AIPreferencesTab from './AIPreferencesTab';
import SecurityTab from './SecurityTab';

describe('U13 profile tab modules', () => {
  it('exports one module per profile tab', () => {
    expect(typeof ProfileTab).toBe('function');
    expect(typeof PreferencesTab).toBe('function');
    expect(typeof AIPreferencesTab).toBe('function');
    expect(typeof SecurityTab).toBe('function');
  });
});
