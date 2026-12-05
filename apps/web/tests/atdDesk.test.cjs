const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const ts = require('typescript');
const Module = require('node:module');
const m = new Module(__filename);
m._compile(ts.transpileModule(fs.readFileSync('apps/web/lib/atdDeskTakes.ts', 'utf8'), {
  compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022},
}).outputText, __filename);
const {deskPickReason, deskScoringLine} = m.exports;
const row = (overrides = {}) => ({forecast: {p_estimate: .6}, book_price: 150, ...overrides});

test('retired browser picker cannot promote a filtered or expired alternative', () => {
  // The dormant calls view contradicted server-selected identities. It was removed,
  // not repaired into a second selection authority. Live card contracts run separately.
  assert.equal(m.exports.selectDeskTakes, undefined);
  assert.equal(m.exports.valueAtPrice, undefined);
  const browser = fs.readFileSync('apps/web/components/PropExplorer.tsx', 'utf8');
  assert.doesNotMatch(browser, /selectDeskTakes|mode === "calls"/);
  assert.match(browser, /<PropTable rows=\{visible\}/);
});

test('display explanation describes the saved price and measured scoring work', () => {
  const saved = row({usage: {gl_carries: 2, rz_targets: .5}});
  assert.equal(deskScoringLine(saved), '2 goal-line carries, 0.5 red-zone targets a game');
  assert.match(deskPickReason(saved), /Chance is 60%\. \+150 means the book has this around 40%/);
  assert.match(deskPickReason(saved), /Our chance is 20 points higher/);
  assert.equal(deskScoringLine(row()), null);
});

test('an unpriced player is never described as a pick by the display helper', () => {
  assert.match(deskPickReason(row({book_price: null})), /No posted price, so this player is not a pick/);
});
