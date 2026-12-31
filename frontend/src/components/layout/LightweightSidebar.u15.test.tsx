import fs from 'fs';
import path from 'path';

describe('U15 sidebar labels', () => {
  const source = fs.readFileSync(path.join(__dirname, 'LightweightSidebar.tsx'), 'utf8');

  it('labels mock Agents, Workflows, and Analytics pages as Prototype', () => {
    expect(source).toContain("label: 'Agents (Prototype)'");
    expect(source).toContain("label: 'Workflows (Prototype)'");
    expect(source).toContain("label: 'Analytics (Prototype)'");
    expect(source).toContain("label: 'Collections'");
    expect(source).toContain("label: 'Dashboard'");
  });
});
