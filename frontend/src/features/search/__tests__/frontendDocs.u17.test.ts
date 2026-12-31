import fs from 'fs';
import path from 'path';

const frontendRoot = path.join(__dirname, '..', '..', '..', '..');

function readDoc(name: string): string {
  return fs.readFileSync(path.join(frontendRoot, name), 'utf8');
}

describe('U17 frontend docs', () => {
  const readme = readDoc('README.md');
  const claude = readDoc('CLAUDE.md');

  it('describes Create React App and Tailwind in README and CLAUDE.md', () => {
    for (const doc of [readme, claude]) {
      expect(doc).toMatch(/Create React App|react-scripts/);
      expect(doc).toMatch(/Tailwind/);
    }
  });

  it('does not describe Vite or Carbon as the current stack', () => {
    for (const doc of [readme, claude]) {
      expect(doc).not.toMatch(/Vite for dev server|Vite HMR/);
      expect(doc).not.toMatch(/Carbon Design System/);
    }
  });

  it('documents REST conversation chat', () => {
    expect(readme).toMatch(/REST/);
    expect(claude).toMatch(/\/api\/conversations/);
  });
});
