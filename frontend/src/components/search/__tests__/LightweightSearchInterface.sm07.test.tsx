import fs from 'fs';
import path from 'path';

/**
 * SM-07 regression: LightweightSearchInterface must keep the session/URL/viewer guards.
 * Full mount coverage is covered by Stage 7 Playwright; this guards against the 6c
 * restack dropping the skipSessionReloadRef / early setIsLoading / viewer clear again.
 */
describe('SM-07 LightweightSearchInterface source contract', () => {
  const source = fs.readFileSync(
    path.join(__dirname, '..', 'LightweightSearchInterface.tsx'),
    'utf8',
  );

  it('keeps skipSessionReloadRef around first-message URL sync', () => {
    expect(source).toContain('skipSessionReloadRef');
    expect(source).toContain('Skip URL session reload while a first message is in flight (SM-07)');
  });

  it('sets loading before createConversation and clears viewer on Sources collapse', () => {
    expect(source).toContain('disable submit before createConversation');
    expect(source).toMatch(/setIsLoading\(true\);[\s\S]*createConversation/);
    expect(source).toContain('collapsing Sources clears orphaned viewer state');
    expect(source).toContain("urlParams.get('collection')");
  });
});
