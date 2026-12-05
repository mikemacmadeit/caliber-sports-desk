const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const root = path.resolve(__dirname, '../apps/web');

function load(file, overrides = {}, globals = {}, suffix = '') {
  const output = ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  const exports = {};
  const localRequire = name => {
    if (name in overrides) return overrides[name];
    // Presentation components are leaves; the actual page and data helpers run.
    if (name.startsWith('@/components/')) return new Proxy({}, { get: (_, key) => String(key) });
    if (name.startsWith('@/') || name.startsWith('.')) {
      const relative = name.startsWith('@/') ? name.slice(2) : path.join(path.dirname(file), name);
      const found = ['', '.ts', '.tsx'].map(ext => relative + ext).find(p => fs.existsSync(path.join(root, p)) && fs.statSync(path.join(root, p)).isFile());
      if (found.endsWith('.json')) return JSON.parse(fs.readFileSync(path.join(root, found), 'utf8'));
      return load(found, overrides, globals);
    }
    return require(name);
  };
  vm.runInNewContext(output + suffix, { exports, require: localRequire, console, URL, URLSearchParams,
    Headers, Response, AbortController, AbortSignal, setTimeout, clearTimeout, process: { env: {} }, ...globals }, { filename: file });
  return exports;
}

function find(element, type) {
  if (!element || typeof element !== 'object') return null;
  if (element.type === type) return element;
  for (const child of [].concat(element.props?.children ?? [])) {
    const hit = find(child, type);
    if (hit) return hit;
  }
  return null;
}

test('customer pages cannot reactivate retired browser grading and quote replacement', () => {
  function scan(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const file = path.join(directory, entry.name);
      if (entry.isDirectory()) scan(file);
      else if (/\.tsx?$/.test(file)) assert.doesNotMatch(fs.readFileSync(file, 'utf8'),
        /from ["']@\/lib\/(?:closeLedger|gradeCalls|ledgerMarks|moneylinePrices|moneylineYear)["']/, file);
    }
  }
  scan(path.join(root, 'app'));
  scan(path.join(root, 'components'));
});

test('results page keeps API pending grades, quotes and aggregates without consulting boards', async () => {
  const calls = [];
  const card = { rows: [{ sentence: 'Quarterback anytime touchdown', result: 'pending', units: null, detail: '+150' }], dates: ['2026-11-15'] };
  const calendar = { units: { '2026-11-15': 1.2 }, records: { '2026-11-15': '1–0' } };
  const year = { win: 1, loss: 0, push: 0, pending: 1, units: 1.2, priced: 1, markets: [{ label: 'Moneyline', win: 1, units: 1.2 }] };
  const page = load('app/track-record/page.tsx', { '@/lib/api': { apiGet: async url => {
    calls.push(url);
    if (url.startsWith('/v1/published/day?')) return card;
    if (url.startsWith('/v1/published/calendar?')) return calendar;
    if (url.startsWith('/v1/published/year?')) return year;
    throw Error(`Unexpected source: ${url}`);
  } } });
  const tree = await page.default({ searchParams: Promise.resolve({ date: '2026-11-15', league: 'nfl' }) });
  const shown = find(tree, 'LedgerRecord').props;
  assert.equal(shown.card, card);
  assert.equal(shown.year, year);
  assert.equal(shown.units, calendar.units);
  assert.equal(shown.records, calendar.records);
  assert.equal(calls.length, 3);
  assert.equal(find(tree, 'PageHeader').props.title, 'Caliber Results');
});

test('year totals count moneylines once and reflect a subsequent correction', async () => {
  let official = { win: 1, loss: 0, units: 1.2, markets: [{ label: 'Moneyline', win: 1, units: 1.2 }] };
  const requests = [];
  const { fullYear } = load('lib/fullYear.ts', { '@/lib/api': { apiGet: async url => {
    requests.push(url); return official;
  } } });
  assert.equal(await fullYear('nfl', '2026'), official);
  official = { win: 0, loss: 0, pending: 1, units: 0, markets: [] };
  assert.equal(await fullYear('nfl', '2026'), official);
  assert.deepEqual(requests, Array(2).fill('/v1/published/year?year=2026&league=nfl'));
});

test('prop proxy preserves pending outcomes for passing-only QBs, absent players and missing stats', async () => {
  const payload = { calls: [
    { player_name: 'Quarterback', market_id: 'anytime_td', result: 'pending', units: null, book_price: 150 },
    { player_name: 'Absent receiver', market_id: 'anytime_td', result: 'pending', units: null },
    { player_name: 'Incomplete receiver', market_id: 'receiving_yards', result: 'pending', units: null, line: 45.5 },
  ] };
  const urls = [];
  class NextResponse extends Response { static json(...args) { return Response.json(...args); } }
  const route = load('app/api/backend/[...path]/route.ts', { 'next/server': { NextResponse } }, {
    fetch: async url => { urls.push(String(url)); return Response.json(payload); },
  });
  const request = { method: 'GET', cookies: { get: () => undefined }, headers: new Headers(),
    nextUrl: new URL('http://site.local/api/backend/v1/props/desk?date=2026-11-15'), signal: new AbortController().signal };
  const response = await route.GET(request, { params: Promise.resolve({ path: ['v1', 'props', 'desk'] }) });
  assert.deepEqual(await response.json(), payload);
  assert.deepEqual(urls, ['http://localhost:8000/v1/props/desk?date=2026-11-15']);
  assert.equal(response.headers.get('cache-control'), 'private, no-store');
});

test('spread board retains the original side, line, price and outcome', async () => {
  const row = { game_id: 'nfl:test', league_id: 'nfl', kickoff_utc: '2026-11-15T18:00:00Z',
    home_team: 'Home', away_team: 'Away', home_record: '6-3', away_record: '5-4',
    ats_side: 'away', ats_team: 'Away', ats_line: 2, ats_pick_label: 'Away +2', ats_pick_result: 'push',
    home_handicap: -2, home_ml_price: 120, away_ml_price: -130, game_status: 'final' };
  const duplicate = { ...row, game_id: 'espn:test', home_record: '', away_record: '', home_handicap: -2.5,
    home_ml_price: -250, ats_line: 2.5, ats_pick_label: 'Away +2.5', ats_pick_result: 'correct' };
  const page = load('app/ats/page.tsx', { '@/lib/api': { apiGet: async url => url.startsWith('/v1/days')
    ? { today: '2026-11-15', dates: ['2026-11-15'] } : { rows: [row, duplicate], disclaimer: '' } } });
  const tree = await page.default({ searchParams: Promise.resolve({ date: '2026-11-15', league: 'nfl' }) });
  const rows = find(tree, 'AtsBoard').props.rows;
  assert.equal(rows.length, 1);
  for (const field of ['ats_side', 'ats_line', 'ats_pick_label', 'ats_pick_result', 'home_handicap', 'home_ml_price']) {
    assert.equal(rows[0][field], row[field], field);
  }
});

test('historical game details request that game date and do not rewrite the card', async () => {
  const requests = [];
  const row = { game_id: 'nfl:test', league_id: 'nfl', kickoff_utc: '2026-11-15T18:00:00Z', home_team: 'Home', away_team: 'Away', ats_line: 2, ats_pick_result: 'push' };
  const page = load('app/games/[id]/page.tsx', { '@/lib/api': { apiGet: async url => { requests.push(url); return { rows: [row] }; } } }, {},
    '\nexports.loadCard = loadCard; exports.CardReadout = CardReadout;');
  const card = await page.loadCard('nfl', 'nfl:test', '2026-11-15');
  assert.deepEqual(requests, ['/v1/ats?league=nfl&date=2026-11-15']);
  const shown = find(page.CardReadout({ row: card, awayColor: '#000', homeColor: '#fff' }), 'PickPair');
  assert.equal(shown.props.row, card);
  assert.equal(card.ats_pick_result, 'push');
});
