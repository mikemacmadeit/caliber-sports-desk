const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup: render } = require('react-dom/server');

function load(file) {
  const source = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  const context = { exports: {}, URLSearchParams, require: id => id === 'next/link' ? { default: 'a' } : require(id) };
  vm.runInNewContext(source, context);
  return context.exports;
}

test('daily results display moneylines and unfamiliar markets without hiding saved picks', () => {
  const { LedgerDay } = load('apps/web/components/LedgerDay.tsx');
  const rows = ['moneyline', 'point_spread', 'anytime_td', 'receptions', 'rushing_yards', 'receiving_yards', 'future_market'].map((market, index) => ({
    pick_id: String(index), market_id: market, league_id: 'nfl', sentence: `Saved pick ${index}`, result: index % 2 ? 'loss' : 'win', units: null,
  }));
  const html = render(React.createElement(LedgerDay, { title: 'Selected day', rows }));
  for (const row of rows) assert.ok(html.includes(row.sentence), `${row.market_id} pick must be visible`);
  assert.match(html, /Moneyline/);
  assert.match(html, /No prices graded/);
  assert.doesNotMatch(html, /\+0\.00u/);
});

test('daily results show full names and keep pending, push and void distinguishable', () => {
  const { LedgerDay } = load('apps/web/components/LedgerDay.tsx');
  const rows = ['pending', 'push', 'void'].map((result, index) => ({
    pick_id: String(index), market_id: 'anytime_td', league_id: 'fbs',
    sentence: `Long player and team name ${index}`, detail: 'Saved before kickoff · Recorded outcome', result, units: null,
  }));
  const html = render(React.createElement(LedgerDay, { title: 'Selected day', rows }));
  for (const label of ['Pending', 'Push', 'Void']) assert.match(html, new RegExp(`aria-label="${label}"`));
  assert.match(html, /Saved before kickoff/);
  assert.doesNotMatch(html, /truncate/);
});

test('calendar accessibility does not announce win-loss records as units', () => {
  const { LedgerCalendar } = load('apps/web/components/LedgerCalendar.tsx');
  const html = render(React.createElement(LedgerCalendar, {
    month: '2026-11', selected: '2026-11-15', league: 'nfl', units: { '2026-11-16': 1.5 }, records: { '2026-11-15': '3–2' },
  }));
  assert.match(html, /November 2026 15, record 3–2/);
  assert.match(html, /November 2026 16, \+1\.50 units/);
  assert.doesNotMatch(html, /3–2 units/);
  assert.match(html, /aria-current="date"/);
});
