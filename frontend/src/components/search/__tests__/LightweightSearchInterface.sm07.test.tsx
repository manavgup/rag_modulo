import fs from 'fs';
import path from 'path';

/**
 * SM-07 regression: session/URL/viewer guards must survive the useConversation extract.
 */
describe('SM-07 LightweightSearchInterface source contract', () => {
  const page = fs.readFileSync(
    path.join(__dirname, '..', 'LightweightSearchInterface.tsx'),
    'utf8',
  );
  const hook = fs.readFileSync(
    path.join(__dirname, '..', '..', '..', 'features', 'search', 'useConversation.ts'),
    'utf8',
  );

  it('keeps skipSessionReloadRef around first-message URL sync', () => {
    expect(hook).toContain('skipSessionReloadRef');
    expect(hook).toContain('Skip URL session reload while a first message is in flight (SM-07)');
  });

  it('sets loading before createConversation and clears viewer on Sources collapse', () => {
    expect(hook).toContain('disable submit before createConversation');
    expect(hook).toMatch(/setIsLoading\(true\);[\s\S]*createConversation/);
    expect(page).toContain('collapsing Sources clears orphaned viewer state');
    expect(page).toContain("urlParams.get('collection')");
  });
});
