// Execute the real TypeScript modules without driving a browser.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const root = path.resolve(__dirname, '../apps/web');

function moduleAt(file, overrides = {}, globals = {}) {
  const output = ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true }
  }).outputText;
  const exports = {};
  const localRequire = name => {
    if (name in overrides) return overrides[name];
    const rooted = name.startsWith('@/')
      ? path.join(root, name.slice(2))
      : name.startsWith('.')
        ? path.resolve(root, path.dirname(file), name)
        : '';
    if (rooted) {
      const candidate = ['.ts', '.tsx', '.js', '.json', ''].map(ext => rooted + ext).find(item => fs.existsSync(item) && fs.statSync(item).isFile());
      if (!candidate) throw new Error(`Cannot find module ${name}`);
      if (candidate.endsWith('.json')) return JSON.parse(fs.readFileSync(candidate, 'utf8'));
      return moduleAt(path.relative(root, candidate).split(path.sep).join('/'), overrides, globals);
    }
    return require(name);
  };
  const context = { exports, require: localRequire,
    console, URLSearchParams, AbortSignal, AbortController, setTimeout, clearTimeout, ...globals };
  vm.runInNewContext(output, context, { filename: file });
  return exports;
}

function authModule(fetch) {
  return moduleAt('lib/serverAuth.ts', {
    'next/headers': { cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() },
    'next/server': { NextResponse: { json: (...args) => Response.json(...args) } },
  }, { fetch, Headers, process: { env: {} } });
}

test('spread cards describe signed model support without changing saved selections', () => {
  const {pickTickets, callCopy, spreadSupportLabel} = moduleAt('lib/calls.ts');
  const saved = {
    home_team:'Buffalo Bills', away_team:'New York Jets', game_status:'scheduled',
    ats_side:'home', ats_team:'Buffalo Bills', ats_line:-3.5, home_handicap:-3.5,
    ats_pick_label:'Buffalo Bills -3.5', ats_basis:'model', ats_cover_margin:8.5,
  };
  const original = JSON.stringify(saved);
  assert.equal(pickTickets(saved).spread.detail, 'Model support: 8.5 pts');
  assert.match(callCopy(saved).coverSentence, /model puts them 8.5 points past the spread/);
  assert.equal(JSON.stringify(saved), original);
  assert.equal(pickTickets({...saved, ats_close_swapped:true,
    ats_support_contract:'selected_side_v1'}).spread.detail, 'Model support: 8.5 pts');
  for (const row of [
    {...saved, ats_basis:'score', ats_cover_margin:-2.5},
    {...saved, ats_basis:'number', ats_cover_margin:8.5},
    {...saved, ats_basis:'score', ats_close_swapped:true, ats_cover_margin:2.5},
    {...saved, ats_basis:'short_number', ats_cover_margin:2.5, model_vs_market:-2.5},
    {...saved, ats_basis:'rookie_qb', ats_cover_margin:2.5, model_vs_market:-2.5},
  ]) {
    const before = JSON.stringify(row);
    const ticket = pickTickets(row).spread;
    assert.equal(ticket.detail, 'Model favors opponent');
    assert.equal(ticket.title, pickTickets(saved).spread.title);
    assert.equal(ticket.side, saved.ats_side);
    assert.match(callCopy(row).coverSentence, /model favors the other side/);
    assert.doesNotMatch(callCopy(row).coverSentence, /past the spread|with the number/);
    assert.equal(JSON.stringify(row), before);
  }
  for (const support of [null, undefined, NaN, Infinity, -Infinity]) {
    const row = {...saved, ats_cover_margin:support};
    assert.equal(pickTickets(row).spread.detail, 'Model support unavailable');
    assert.match(callCopy(row).coverSentence, /model support is unavailable/);
  }
  assert.equal(spreadSupportLabel(0), 'No model edge');
  assert.equal(pickTickets({...saved, ats_basis:'short_number'}).spread.detail, 'Model support unavailable');
  assert.equal(pickTickets({...saved, ats_basis:'rookie_qb'}).spread.detail, 'Model support unavailable');
  assert.equal(pickTickets({...saved, game_status:'final', ats_pick_result:'miss'}).spread.detail, 'Missed');
});

test('published spread cards retain model-opposed picks without advertising a positive edge', () => {
  const {QualifiedBoard} = moduleAt('components/QualifiedBoard.tsx', {
    'next/link': ({children, ...props}) => React.createElement('a', props, children),
  });
  const row = {game_id:'saved-game', ats_pick_label:'Buffalo Bills -3.5', edge_points:-8.5,
    game_status:'scheduled', away_team:'New York Jets', home_team:'Buffalo Bills'};
  const html = renderToStaticMarkup(React.createElement(QualifiedBoard, {spreads:[row], prices:[]}));
  assert.match(html, /Buffalo Bills -3.5/);
  assert.match(html, /Model favors opponent/);
  assert.doesNotMatch(html, /pt edge|Cover by/);
});

test('origin checks accept the real authority and reject foreign or spoofed forwarded hosts', () => {
  const {allowedOrigin} = moduleAt('lib/requestOrigin.ts', {}, {URL});
  const request = {headers: new Headers({host:'127.0.0.1:3119', origin:'http://127.0.0.1:3119'}),
    nextUrl:{protocol:'http:',origin:'http://localhost:3119'}};
  assert.equal(allowedOrigin(request), true);
  request.headers.set('origin','https://attacker.example');
  request.headers.set('x-forwarded-host','attacker.example');
  assert.equal(allowedOrigin(request), false);
  request.headers.set('origin','null');
  assert.equal(allowedOrigin(request), false);
});

test('public record totals expire and refreshes coalesce without leaking league values', async () => {
  let now = 1000, calls = 0, pending;
  // Exercise internal cache via a separately compiled export; production API remains private.
  const source = fs.readFileSync(path.join(root, 'components/PublicRecord.tsx'), 'utf8');
  const output = ts.transpileModule(source + '\nexport {loadYear, cachedYear};', {
    compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022},
  }).outputText;
  const ctx = {exports:{}, Date:class extends Date {static now(){return now;}},
    AbortSignal:{timeout:()=>undefined},
    fetch:()=>{calls++;return new Promise(resolve=>{pending=value=>resolve({ok:true,json:async()=>value});});},
    require:name => name==='next/link'?{default:()=>null}:name==='@/lib/authClient'?{}:require(name)};
  vm.runInNewContext(output,ctx);
  const first=ctx.exports.loadYear('nfl',2026), second=ctx.exports.loadYear('nfl',2026);
  assert.equal(calls,1);
  pending({year:'2026',win:3}); await Promise.all([first,second]);
  assert.equal(ctx.exports.cachedYear('2026:nfl').win,3);
  assert.equal(ctx.exports.cachedYear('2026:fbs'),null);
  now+=30001;
  assert.equal(ctx.exports.cachedYear('2026:nfl'),null);
});

test('account service outages return a retryable error without exposing network details', async () => {
  const auth = authModule(async () => { throw Error('private host or credential'); });
  const response = await auth.apiAuth('/v1/billing/checkout', { method: 'POST' });
  assert.equal(response.status, 503);
  assert.equal(response.headers.get('Retry-After'), '5');
  assert.match((await response.json()).detail, /temporarily unavailable/);
});

test('login, signup and reset reject successful responses without a usable session token', async () => {
  for (const name of ['login', 'signup', 'reset']) {
    for (const payload of [null, {}, { token: 123 }]) {
      const auth = authModule(async () => Response.json(payload));
      let sessionSet = false;
      auth.withSession = () => { sessionSet = true; };
      const route = moduleAt(`app/api/auth/${name}/route.ts`, {
        '@/lib/serverAuth': auth,
        'next/server': { NextResponse: { json: (...args) => Response.json(...args) } },
      });
      const response = await route.POST(new Request('https://example.test/api/auth/'+name, {
        method: 'POST', body: 'null', headers: { 'Content-Type': 'application/json' },
      }));
      assert.equal(response.status, 502);
      assert.equal(sessionSet, false);
    }
  }
});

test('billing and recovery routes reject missing success payloads', async () => {
  for (const name of ['checkout', 'portal', 'confirm', 'forgot']) {
    const auth = authModule(async () => Response.json(null));
    const route = moduleAt(`app/api/auth/${name}/route.ts`, {
      '@/lib/serverAuth': auth,
      'next/server': { NextResponse: { json: (...args) => Response.json(...args) } },
    });
    const response = await route.POST(new Request('https://example.test/api/auth/'+name, {
      method:'POST',body:'null',headers:{'Content-Type':'application/json'},
    }));
    assert.equal(response.status, 502);
  }
});

test('personal board responses are never reused as another response', async () => {
  let calls = 0;
  const api = moduleAt('lib/browserApi.ts', {}, { fetch: async () => ({ ok: true, json: async () => ({ rows: [++calls] }) }) });
  assert.equal((await api.browserGet('/v1/props')).rows[0], 1);
  assert.equal((await api.browserGet('/v1/props')).rows[0], 2);
  assert.equal(api.peekBrowserCache('/v1/props'), null);
});

test('failed refresh rejects instead of inventing an empty successful board', async () => {
  const api = moduleAt('lib/browserApi.ts', {}, { fetch: async () => ({ ok: false }) });
  await assert.rejects(api.browserGet('/v1/anytime-td/replay'), /temporarily unavailable/);
});

test('calendar filters reject impossible dates and repeated query values', () => {
  const { validDay, validMonth, validLeague } = moduleAt('lib/days.ts');
  assert.equal(validDay('2024-02-29'), '2024-02-29');
  for (const value of ['2026-02-29', '2026-02-31', '2026-13-01', 'garbage', ['2026-11-16']]) {
    assert.equal(validDay(value), undefined);
  }
  assert.equal(validMonth('2026-13'), undefined);
  assert.equal(validMonth('2026-11'), '2026-11');
  assert.equal(validLeague('nfl&date=garbage'), 'all');
});

test('ATS page reports a failed request and keeps its real filter values', async () => {
  const requests = [];
  const days = moduleAt('lib/days.ts');
  const { default: Page } = moduleAt('app/ats/page.tsx', {
    '@/components/AtsBoard': { AtsBoard: () => { throw Error('Failure rendered as a successful board'); } },
    '@/components/DayStrip': { DayStrip: () => null },
    '@/components/LeagueToggle': { LeagueToggle: () => null },
    '@/components/PageHeader': { PageHeader: () => null },
    '@/components/PublicRecord': { PublicRecord: () => null },
    '@/lib/days': days,
    '@/lib/atsDay': { callsForDate: async rows => rows },
    '@/lib/api': { apiGet: async path => { requests.push(path); throw Error('offline'); } },
    'next/link': { default: ({ children, ...props }) => React.createElement('a', props, children) },
  });
  const html = renderToStaticMarkup(await Page({ searchParams: Promise.resolve({ date: '2026-11-16', league: 'nfl', sort: 'cover_prob', side: 'favorites' }) }));
  assert.match(html, /Picks did not load/);
  assert.match(html, /Try again/);
  assert.ok(requests.some(path => path.includes('sort=cover_prob&side=favorites')));
});

test('rendered prop card preserves the actual saved wager and pending result', () => {
  let displayed;
  const { PropDeskPanel } = moduleAt('components/PropDeskPanel.tsx', {
    '@/components/LockedCall': { LockedCall: () => null },
    '@/components/PropDesk': { DeskRecord: () => null, PropDesk: ({ calls }) => { displayed = calls; return null; } },
    '@/lib/browserApi': { peekBrowserCache: () => null }
  });
  const original = { player_name: 'Cooper Kupp', market_id: 'receptions', line: 2.5,
    book_price: -120, p: .55, result: 'pending', game_status: 'scheduled' };
  renderToStaticMarkup(React.createElement(PropDeskPanel, { league: 'nfl', date: '2099-11-15', initial: [original] }));
  assert.deepEqual(displayed, [original]);
});

test('customer pages do not import server-independent grading or bundled pick overrides', () => {
  function scan(dir) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const file = path.join(dir, entry.name);
      if (entry.isDirectory()) scan(file);
      else if (/\.tsx?$/.test(file)) {
        const source = fs.readFileSync(file, 'utf8');
        assert.doesNotMatch(source, /from ["']@\/lib\/(?:shortCatch|gradeProps|ats\/board\.json|savedBoard|diskJson)["']/, file);
      }
    }
  }
  scan(path.join(root, 'app'));
  scan(path.join(root, 'components'));
});

test('verified record helpers never merge archive outcomes or include archive returns', () => {
  const saved = moduleAt('lib/savedLedger.ts');
  const verified = {record_status:'saved_pregame',rows:[{market_id:'anytime_td',sentence:'A anytime touchdown',result:'pending',units:null}]};
  const archive = {record_status:'archived_unverified',rows:[{market_id:'anytime_td',sentence:'A anytime touchdown',result:'win',units:12}]};
  assert.equal(saved.withSavedPlays(verified,'2026-11-27','all'),verified);
  assert.equal(saved.withSavedPlays(null,'2026-11-27','all'),null);
  const boardSpread={game_id:'later',ats_pick_label:'A +3',ats_pick_result:'correct',book_price:120};
  const boardProp={game_id:'later',market_id:'receptions',pick:'A over 4.5',result:'win',book_price:120};
  assert.equal(saved.withBoardPlays(verified,[boardSpread],[boardProp]),verified);
  assert.equal(saved.withBoardPlays(null,[boardSpread],[boardProp]),null);
  assert.equal(saved.unitsForCard(archive),null);
  const year=saved.yearFromCards('2026',[verified,archive,{rows:archive.rows}]);
  assert.equal(year.win,0); assert.equal(year.units,0); assert.equal(year.pending,1); assert.equal(year.days,1);
});

test('track record uses authoritative API totals with no annual archive reconstruction', async () => {
  const days=moduleAt('lib/days.ts'); let shown; const requested=[];
  const card={record_status:'archived_unverified',rows:[{sentence:'Historic win',result:'win',units:null}],dates:['2026-11-26','2026-11-25']};
  const year={year:'2026',days:1,win:0,loss:1,push:0,pending:0,units:-1,priced:1,markets:[]};
  const calendar={units:{'2026-11-26':-1}};
  const page=moduleAt('app/track-record/page.tsx',{
    'next/link':{default:({children})=>React.createElement('span',{},children)},
    '@/components/PageHeader':{PageHeader:()=>null},
    '@/components/LedgerRecord':{LedgerRecord:props=>{shown=props;return null;}},
    '@/lib/days':{...days,slateToday:()=> '2026-11-28'},
    '@/lib/api':{apiGet:async (url,timeout)=>{requested.push([url,timeout]);return url.includes('/day?')?card:url.includes('/year?')?year:calendar;}},
  }).default;
  renderToStaticMarkup(await page({searchParams:Promise.resolve({date:'2026-11-27'})}));
  assert.ok(requested.some(([url]) => url.includes('/day?')));
  assert.ok(requested.some(([url]) => url.includes('/year?')));
  assert.ok(requested.some(([url]) => url.includes('/calendar?')));
  assert.ok(requested.filter(([url]) => url.includes('/published/')).every(([, timeout]) => timeout === 20000));
  assert.equal(shown.card.record_status, card.record_status);
  assert.equal(shown.card.rows[0].sentence, card.rows[0].sentence);
  assert.equal(shown.year.loss, year.loss);
  assert.equal(shown.units['2026-11-26'], calendar.units['2026-11-26']);
});

test('current-day record still loads the API and partial failures never manufacture grades or totals', async () => {
  const days=moduleAt('lib/days.ts'); let shown; const requested=[];
  const card={record_status:'saved_pregame',rows:[{sentence:'Saved pending pick',result:'pending',units:null}],dates:['2026-11-27']};
  const page=moduleAt('app/track-record/page.tsx',{
    'next/link':{default:({children})=>React.createElement('span',{},children)},
    '@/components/PageHeader':{PageHeader:()=>null},
    '@/components/LedgerRecord':{LedgerRecord:props=>{shown=props;return null;}},
    '@/lib/days':{...days,slateToday:()=> '2026-11-28'},
    '@/lib/api':{apiGet:async url=>{requested.push(url);if(url.includes('/day?'))return card;throw new Error('temporary outage');}},
  }).default;
  const html=renderToStaticMarkup(await page({searchParams:Promise.resolve({date:'2026-11-28',league:'fbs'})}));
  assert.ok(requested.some(url=>url.includes('/day?date=2026-11-28&league=fbs')));
  assert.ok(requested.every(url=>url.startsWith('/v1/published/')));
  assert.equal(shown.card.record_status, card.record_status);
  assert.equal(shown.card.rows[0].sentence, card.rows[0].sentence);
  assert.equal(shown.year,null);
  assert.equal(Object.keys(shown.units).length,0);
  assert.ok(html.includes('Some records are temporarily unavailable'));
  assert.equal(shown.card.rows[0].result,'pending');
});

test('a saved prop remains in Results when a later board recommends another player', async () => {
  const days=moduleAt('lib/days.ts'); let shown;
  const page=moduleAt('app/track-record/page.tsx',{
    'next/link':{default:({children})=>React.createElement('span',{},children)},
    '@/components/PageHeader':{PageHeader:()=>null},
    '@/components/LedgerRecord':{LedgerRecord:props=>{shown=props;return null;}},
    '@/lib/days':{...days,slateToday:()=> '2026-12-03'},
    '@/lib/api':{apiGet:async url=>{
      if(url.includes('/day?')) return {record_status:'saved_pregame',rows:[{pick_id:'p1',game_id:'nfl:g',market_id:'rushing_yards',sentence:'Matthew Stafford over 0.5 rushing yards',result:'pending',units:null}],dates:['2026-12-03']};
      if(url.includes('/calendar?')) return {units:{}};
      if(url.includes('/year?')) return {year:'2026',days:0,win:0,loss:0,push:0,pending:0,units:0,priced:0,markets:[]};
      if(url.includes('/v1/ats?')) return {rows:[]};
      if(url.includes('/v1/props/desk?')) return {calls:[{outcome_id:'o1',game_id:'nfl:g',market_id:'rushing_yards',pick:'Kenneth Walker III over 58.5 rushing yards',player_name:'Kenneth Walker III',book_price:-140,bookmaker:'BetMGM',line:58.5,side:'over',kickoff_utc:'2026-12-04T01:15:00Z'}]};
      return null;
    }},
  }).default;
  renderToStaticMarkup(await page({searchParams:Promise.resolve({date:'2026-12-03'})}));
  assert.equal(shown.card.rows.length, 1);
  assert.equal(shown.card.rows[0].pick_id, 'p1');
  assert.equal(shown.card.rows[0].sentence, 'Matthew Stafford over 0.5 rushing yards');
  assert.equal(shown.card.rows[0].result, 'pending');
  assert.equal(shown.card.rows.some(row=>/Kenneth Walker III/.test(row.sentence)), false);
});

test('ledger opens on today and preserves an empty official record without inventing plays', async () => {
  const days=moduleAt('lib/days.ts'); let shown; const requested=[];
  const page=moduleAt('app/track-record/page.tsx',{
    'next/link':{default:({children})=>React.createElement('span',{},children)},
    '@/components/PageHeader':{PageHeader:()=>null},
    '@/components/LedgerRecord':{LedgerRecord:props=>{shown=props;return null;}},
    '@/lib/days':{...days,slateToday:()=> '2026-12-05'},
    '@/lib/api':{apiGet:async url=>{
      requested.push(url);
      if(url.includes('/day?')) return {record_status:'saved_pregame',rows:[],dates:['2026-12-03','2026-12-04','2026-12-05']};
      if(url.includes('/calendar?')) return {units:{}};
      if(url.includes('/year?')) return {year:'2026',days:0,win:0,loss:0,push:0,pending:0,units:0,priced:0,markets:[]};
      if(url.includes('/v1/ats?')) return {rows:[{game_id:'g1',league_id:'fbs',kickoff_utc:'2026-12-05T18:00:00Z',ats_pick_label:'Buffalo -3.5',ats_side:'home',ats_line:-3.5,home_team:'Buffalo',away_team:'Toledo',home_spread_price:-110,away_spread_price:-110}]};
      if(url.includes('/v1/props/desk?')) return {calls:[]};
      return null;
    }},
  }).default;
  renderToStaticMarkup(await page({searchParams:Promise.resolve({})}));
  assert.equal(shown.selected,'2026-12-05');
  assert.ok(requested.some(url=>url.includes('/day?date=2026-12-05')));
  assert.equal(shown.card.rows.length, 0);
  assert.ok(requested.every(url=>url.startsWith('/v1/published/')));
});

test('historical archive display strips any bundled units and identifies unverified provenance', () => {
  let displayed;
  const {LedgerRecord}=moduleAt('components/LedgerRecord.tsx',{
    '@/components/LedgerCalendar':{LedgerCalendar:()=>null},
    '@/components/LockedCall':{LockedCall:()=>null},
    '@/components/LedgerDay':{LedgerDay:props=>{displayed=props;return null;}},
  });
  const html=renderToStaticMarkup(React.createElement(LedgerRecord,{month:'2026-11',selected:'2026-11-27',league:'all',title:'Historic day',units:{},year:null,
    card:{record_status:'archived_unverified',rows:[{result:'win',units:12}]}}));
  assert.ok(html.includes('excluded from the verified record and returns'));
  assert.equal(displayed.rows[0].units,null);
  assert.match(html, /role="status"[^>]*>Historical archive: pregame publication is unverified/);
  assert.equal(displayed.title, 'Historic day');
});

test('a play sentence names the book chance and Caliber chance', () => {
  const { playSentence, matchGrade, profitDollars, slipId, spreadChance, slipShouldLead } = moduleAt('lib/playSentence.ts');
  assert.equal(spreadChance(null, 0.57, 0.62), 0.57);
  assert.equal(slipShouldLead(['pending', 'win']), true);
  assert.equal(slipShouldLead(['pending']), false);
  assert.equal(matchGrade(
    { game_id: 'g', player: 'Walker', pick: 'Walker anytime touchdown' },
    { touchdowns: [{ game_id: 'g', player_name: 'Walker', result: 'scored' }] },
  ), 'win');
  assert.equal(playSentence('Rams +1.5', -110, 0.55), 'Rams +1.5. The book has this around 52%. Caliber has it at 55%.');
  assert.equal(playSentence('Walker anytime touchdown', 140, 0.48), 'Walker anytime touchdown. The book has this around 42%. Caliber has it at 48%.');
  const grade = matchGrade(
    { game_id: 'g', player: 'Walker', pick: 'Anytime TD' },
    { prices: [{ game_id: 'g', player_name: 'Walker', pick: 'Anytime TD', result: 'win' }] },
  );
  assert.equal(grade, 'win');
  assert.equal(profitDollars(10, 140, 'win'), 14);
  assert.equal(profitDollars(10, -110, 'loss'), -10);
  assert.equal(slipId('nfl:2026_13_KC_LA|spread|Rams +1.5'), slipId('nfl:2026_13_KC_LA|spread|Rams +1.5'));
  assert.equal(slipId('one').length, 24);
});

test('results day keeps moneyline picks beside the spread', () => {
  const source = fs.readFileSync(path.join(__dirname, '../apps/web/lib/ledgerMarks.ts'), 'utf8');
  assert.match(source, /market_id: "moneyline"/);
  assert.match(source, /function moneylineLine/);
  assert.match(source, /withMoneylinePrices/);
});

test('the line under the numbers is one football fact', () => {
  const { spreadFact, propFact, scoreFact, playHref, cleanPlayQuery, firstSentence } = moduleAt('lib/playFact.ts');
  assert.equal(
    spreadFact({ ats_team: 'Carolina Panthers', ats_side: 'home', ats_line: -2.5, predicted_margin: 4.84 }),
    'Caliber has Carolina Panthers winning by 4.8. The book has them laying 2.5.',
  );
  assert.equal(
    spreadFact({ ats_team: 'Los Angeles Rams', ats_side: 'home', ats_line: 1, predicted_margin: -0.5 }),
    'Caliber has Los Angeles Rams losing by 0.5. The book has them getting 1.',
  );
  assert.equal(
    spreadFact({ ats_team: 'Baltimore Ravens', ats_side: 'away', ats_line: 2.5, predicted_margin: -4.8 }),
    'Caliber has Baltimore Ravens winning by 4.8. The book has them getting 2.5.',
  );
  assert.equal(spreadFact({ ats_team: 'X', ats_side: 'home', ats_line: -3 }), null);
  assert.equal(
    propFact({ projection: 58.3, projection_games: 6, projection_unit: 'receiving yards', projection_source: 'recent', line: 48.5 }),
    'Projects for 58.3 receiving yards over his last 6 games. The line is 48.5.',
  );
  assert.equal(propFact({ player_average: 2, market_id: 'receptions', line: 1.5 }), 'Averages 2 receptions. The line is 1.5.');
  assert.equal(propFact({ projection: 3, market_id: 'receptions' }), null);
  assert.equal(
    scoreFact({ desk_analysis: { scouting_report: { customer: { why: 'We project about 15 carries for Emmett Johnson and 4 passes thrown his way. More text.' } } } }),
    'We project about 15 carries for Emmett Johnson and 4 passes thrown his way.',
  );
  assert.equal(firstSentence('  '), null);
  assert.equal(playHref('nfl:g', { kind: 'prop', date: '2026-11-22', player: 'nfl:00-1', market: 'receptions' }),
    '/games/nfl%3Ag?play=prop&date=2026-11-22&player=nfl%3A00-1&market=receptions');
  assert.equal(cleanPlayQuery({ play: 'prop', date: '2026-11-22', player: 'nfl:00-1', market: 'receptions' }).market, 'receptions');
  assert.equal(cleanPlayQuery({ play: 'prop', date: '2026-11-22', player: '<script>', market: 'receptions' }), null);
  assert.equal(cleanPlayQuery({ play: 'spread', date: 'soon' }), null);
});

test('the home page leads with picks and keeps research secondary', () => {
  const source = fs.readFileSync(path.join(root, 'app/page.tsx'), 'utf8');
  const plays = source.indexOf('<HomeBoard');
  const research = source.indexOf('<TodayResearch');
  assert.ok(plays > 0 && research > plays);
  assert.equal(source.includes('<PublicRecord'), false);
  assert.equal(source.includes('Today, with context'), false);
});

test('ATS day preserves frozen winning selection and never fills an empty API response', async () => {
  const api = moduleAt('lib/atsDay.ts', { '@/lib/format': { kickoffDate: () => '2026-11-15' } });
  const row = { game_id: 'g', kickoff_utc: '2026-11-15T18:00:00Z', pick_side: 'away',
    spread: 3, result: 'win', locked: true };
  assert.equal((await api.callsForDate([row], '2026-11-15', 'all'))[0], row);
  assert.equal((await api.callsForDate([], '2026-11-15', 'all')).length, 0);
});
