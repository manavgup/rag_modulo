// Fail closed if Jest did not execute the intended suite or write its evidence.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const coverage = path.resolve(__dirname, '../coverage');
const report = JSON.parse(fs.readFileSync(path.join(coverage, 'jest-results.json'), 'utf8'));

assert.equal(report.success, true, 'Jest must report success');
assert.ok(report.numTotalTestSuites > 0, 'At least one test suite must execute');
assert.ok(report.numTotalTests > 0, 'At least one test must execute');
assert.equal(report.numPassedTests, report.numTotalTests, 'Every discovered test must pass (no skipped or failing tests)');
assert.equal(report.numPassedTestSuites, report.numTotalTestSuites, 'Every discovered suite must pass');

for (const name of ['coverage-summary.json', 'lcov.info', 'cobertura-coverage.xml']) {
  assert.ok(fs.statSync(path.join(coverage, name)).size > 0, `Missing or empty coverage evidence: ${name}`);
}

const summary = JSON.parse(fs.readFileSync(path.join(coverage, 'coverage-summary.json'), 'utf8'));
assert.ok(summary.total?.lines?.total > 0, 'Coverage must record source lines');
assert.ok(Number.isFinite(summary.total.lines.pct), 'Line coverage must be numeric');

console.log(`Verified ${report.numPassedTests} tests across ${report.numPassedTestSuites} suites; line coverage ${summary.total.lines.pct}%.`);
