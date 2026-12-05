const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const cache = new Map();
function load(file) {
  if (cache.has(file)) return cache.get(file);
  const exports = {};
  cache.set(file, exports);
  const output = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  vm.runInNewContext(output, { exports, require: name => name.startsWith('@/') ? load(`apps/web/${name.slice(2)}.ts`) : require(name), AbortController, AbortSignal, fetch }, { filename: file });
  return exports;
}
const { profitDollars, matchGrade, slipId } = load('apps/web/lib/playSentence.ts');
const { createWatchlistStore } = load('apps/web/lib/watchlistStore.ts');
const { findBookmark } = load('apps/web/lib/bookmarkIdentity.ts');
const selection = { id: 'a'.repeat(24), game_id: 'g', player: 'Runner', pick: 'Anytime TD', kickoff: '2099-01-02T18:00:00Z', book: 'Original book', price: 160, saved_at: '2026-12-05T12:00:00Z' };
const response = saved => ({ ok: true, status: 200, json: async () => ({ saved }) });
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };

test('saved returns exclude missing or invalid odds and ungraded results', () => {
  for (const price of [null, undefined, 0, 99, -99, NaN, Infinity, 110.5]) {
    for (const grade of ['win', 'loss', 'push']) assert.equal(profitDollars(10, price, grade), null);
  }
  assert.equal(profitDollars(10, 160, 'win'), 16);
  assert.equal(profitDollars(10, -120, 'win'), 8.33);
  assert.equal(profitDollars(10, -120, 'loss'), -10);
  assert.equal(profitDollars(10, 160, 'push'), 0);
  for (const grade of ['void', 'pending']) assert.equal(profitDollars(10, 160, grade), null);
});

test('research and Home TD labels grade consistently without guessing ambiguous players', () => {
  const card = { touchdowns: [{ game_id: 'g', player_name: 'Runner', selection_id: selection.id, result: 'scored' }] };
  for (const pick of ['Anytime TD', 'Anytime Touchdown', 'Runner anytime touchdown']) assert.equal(matchGrade({ ...selection, pick }, card), 'win');
  assert.equal(matchGrade({ ...selection, pick: 'Under 0.5 anytime touchdowns' }, card), null);
  assert.equal(matchGrade(selection, { prices: [{ game_id: 'g', player_name: 'Runner', pick: 'Anytime TD', result: 'win' }] }), null);
  assert.equal(matchGrade(selection, { prices: [{ game_id: 'g', selection_id: selection.id, player_name: 'Runner', pick: 'Anytime TD', result: 'win' }] }), 'win');
  const duplicate = { touchdowns: [...card.touchdowns, { game_id: 'g', player_name: 'Runner', selection_id: 'b'.repeat(24), result: 'blank' }] };
  assert.equal(matchGrade(selection, duplicate), 'win');
  assert.equal(matchGrade({ ...selection, id: 'legacy' }, duplicate), null);
  assert.equal(matchGrade({ ...selection, id: 'b'.repeat(24) }, card), null);
  assert.equal(matchGrade({ ...selection, id: 'legacy' }, { touchdowns: [{ ...card.touchdowns[0], legacy_selection_ids: ['legacy'] }] }), 'win');
});

test('spread evidence requires the exact side and line and never ambiguous or newer forecasts', () => {
  const { matchingSpread } = load('apps/web/lib/spreadIdentity.ts');
  const pick = { game_id: 'g', ats_side: 'away', ats_line: 7.5, prediction_at: '2026-12-05T12:00:00Z' };
  const right = { ...pick, ats_probability: .55 };
  assert.equal(matchingSpread(pick, [{ ...right, ats_side: 'home', ats_line: -7.5 }]), undefined);
  assert.equal(matchingSpread(pick, [{ ...right, ats_line: 7 }]), undefined);
  assert.equal(matchingSpread(pick, [right, right]), undefined);
  assert.equal(matchingSpread({ ...pick, model_version: 'frozen' }, [{ ...right, model_version: 'new' }]), undefined);
  assert.equal(matchingSpread(pick, [{ ...right, prediction_at: '2026-12-05T13:00:00Z' }]), undefined);
  assert.equal(matchingSpread({ ...pick, prediction_at: null }, [right]), undefined);
  assert.equal(matchingSpread(pick, [right]), right);
});

test('legacy aliases match explicit keys, never unrelated same-name selections', () => {
  const legacyId = slipId('g|anytime_td|Runner');
  const legacy = { ...selection, id: legacyId, price: 190 };
  assert.equal(findBookmark([legacy], { id: selection.id, legacy_selection_ids: [legacyId] }), legacy);
  assert.equal(findBookmark([legacy], { id: selection.id, legacy_selection_ids: [] }), undefined);
  assert.equal(findBookmark([legacy], { id: 'other' }), undefined);
});

test('Home and Research subscribers see one save/remove snapshot and original prices survive', async () => {
  const requests = [];
  const store = createWatchlistStore(async (_url, options = {}) => {
    if (options.method !== 'POST') return response([]);
    const body = JSON.parse(options.body); requests.push(body);
    return response(body.action === 'save' ? [body.selection] : []);
  });
  let home, research;
  store.subscribe(() => { home = store.getSnapshot(); });
  store.subscribe(() => { research = store.getSnapshot(); });
  await store.refresh();
  await store.change(selection, false);
  assert.equal(home, research);
  assert.equal(home.saved[0].price, 160);
  await store.change({ ...selection, price: 500, book: 'New book' }, false);
  assert.equal(requests.length, 1);
  assert.equal(home.saved[0].price, 160);
  await store.change(selection, true);
  assert.equal(home.saved.length, 0);
  assert.equal(research.saved.length, 0);
});

test('legacy bookmarks keep their original IDs and prices, including removal', async () => {
  const legacy = { ...selection, id: slipId('g|anytime_td|Runner'), price: 190 };
  const candidate = { ...selection, legacy_selection_ids: [legacy.id] };
  const writes = [];
  const store = createWatchlistStore(async (_url, options = {}) => {
    if (options.method !== 'POST') return response([legacy]);
    writes.push(JSON.parse(options.body)); return response([]);
  });
  await store.refresh();
  await store.change(candidate, false);
  assert.equal(writes.length, 0);
  assert.equal(store.getSnapshot().saved[0].price, 190);
  await store.change(candidate, true);
  assert.equal(writes[0].id, legacy.id);
  assert.equal(writes[0].selection, undefined);
});

test('a late GET cannot erase a completed save', async () => {
  const slow = deferred(); let reads = 0;
  const store = createWatchlistStore(async (_url, options = {}) => options.method === 'POST' ? response([selection]) : ++reads === 1 ? response([]) : slow.promise);
  await store.refresh();
  const loading = store.refresh();
  await store.change(selection, false);
  slow.resolve(response([])); await loading;
  assert.equal(store.getSnapshot().saved.length, 1);
});

test('failed or malformed refreshes retain saved bookmarks; expired auth clears them', async () => {
  let mode = 'ok';
  const store = createWatchlistStore(async () => {
    if (mode === 'failed') throw new Error('offline');
    if (mode === 'malformed') return { ok: true, status: 200, json: async () => ({}) };
    if (mode === 'guest') return { ok: false, status: 401 };
    return response([selection]);
  });
  await store.refresh();
  for (mode of ['failed', 'malformed']) {
    await store.refresh(); assert.equal(store.getSnapshot().saved[0].price, 160); assert.equal(store.getSnapshot().error, true);
  }
  mode = 'ok'; await store.refresh(); assert.equal(store.getSnapshot().error, false);
  mode = 'guest'; await store.refresh(); assert.equal(store.getSnapshot().saved.length, 0); assert.equal(store.getSnapshot().mode, 'guest');
});


test('Home resources reject old-date responses and retain independent retry state', async () => {
  const source = fs.readFileSync('apps/web/lib/useBoardResource.ts', 'utf8');
  const slots = [], effects = [], pending = [];
  let cursor = 0;
  const same = (a, b) => a && b && a.length === b.length && a.every((v, i) => v === b[i]);
  const react = {
    useState(value) { const i = cursor++; if (!(i in slots)) slots[i] = value; return [slots[i], next => { slots[i] = typeof next === 'function' ? next(slots[i]) : next; }]; },
    useRef(value) { const i = cursor++; return slots[i] ||= { current: value }; },
    useCallback(fn, deps) { const i = cursor++; if (!same(slots[i]?.deps, deps)) slots[i] = { fn, deps }; return slots[i].fn; },
    useEffect(fn, deps) { const i = cursor++; if (!same(slots[i]?.deps, deps)) effects.push(() => { slots[i]?.cleanup?.(); slots[i] = { deps, cleanup: fn() }; }); },
  };
  const context = { exports: {}, AbortController, setInterval: () => 1, clearInterval() {},
    document: { visibilityState: 'visible', addEventListener() {}, removeEventListener() {} },
    require: name => name === 'react' ? react : { browserGet: (url, signal) => { const item = deferred(); pending.push({ ...item, url, signal }); return item.promise; } } };
  vm.runInNewContext(ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, context);
  function render(url) { cursor = 0; const result = context.exports.useBoardResource(url); while (effects.length) effects.shift()(); return result; }
  render('/old'); render('/new');
  assert.equal(pending[0].signal.aborted, true);
  pending[1].resolve({ rows: ['new'] }); await new Promise(setImmediate);
  pending[0].resolve({ rows: ['old'] }); await new Promise(setImmediate);
  assert.equal(render('/new').data.rows[0], 'new');
  const current = render('/new'); current.retry(); render('/new');
  pending[2].resolve({ rows: ['fresh'] }); await new Promise(setImmediate);
  assert.equal(render('/new').data.rows[0], 'fresh');
});


test('the last consumer leaving clears account data before a later visit renders', async () => {
  const store = createWatchlistStore(async () => response([selection]));
  const home = store.subscribe(() => {}), research = store.subscribe(() => {});
  await store.refresh();
  home(); assert.equal(store.getSnapshot().saved.length, 1);
  research(); assert.equal(store.getSnapshot().saved.length, 0); assert.equal(store.getSnapshot().mode, 'loading');
  const nextVisit = store.subscribe(() => {});
  assert.equal(store.getSnapshot().saved.length, 0);
  nextVisit();
});

test('an expired mutation from a previous visit cannot clear the next account', async () => {
  const slow = deferred(); let reads = 0;
  const other = { ...selection, id: 'b'.repeat(24), player: 'Different account' };
  const store = createWatchlistStore(async (_url, options = {}) => options.method === 'POST' ? slow.promise : response(++reads === 1 ? [] : [other]));
  const leave = store.subscribe(() => {});
  await store.refresh();
  const saving = store.change(selection, false);
  leave(); const nextVisit = store.subscribe(() => {});
  await store.refresh();
  slow.resolve({ ok: false, status: 401 }); await saving;
  assert.equal(store.getSnapshot().mode, 'account');
  assert.equal(store.getSnapshot().saved[0].player, 'Different account');
  nextVisit();
});
