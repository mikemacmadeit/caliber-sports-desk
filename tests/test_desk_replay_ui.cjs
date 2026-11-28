// Render the real card component without a browser or additional dependencies.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const ts = require('typescript');
const React = require('react');
const {renderToStaticMarkup} = require('react-dom/server');
const input = fs.readFileSync('apps/web/components/AnytimeTdBoard.tsx', 'utf8');
const compiled = ts.transpileModule(input, {compilerOptions: {
  module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020,
}}).outputText;
const mocked = {
  'next/link': {default: props => React.createElement('a', props)},
  '@/components/PropExplorer': {PropExplorer: () => null},
  '@/components/TeamMark': {TeamMark: () => null},
  '@/components/LockedCall': {LockedCall: () => null},
  '@/lib/days': {},
  '@/lib/browserApi': {},
  '@/lib/atdDeskTakes': {deskPickReason: () => 'Recorded pregame comparison'},
  '@/lib/format': {kickoffParts: () => ({day:'Nov 14',time:'11:00 AM'}), pct: p => `${Math.round(p*100)}%`, american: p => p == null ? '—' : p > 0 ? `+${p}` : String(p)},
  '@/lib/teams': {presentTeam: () => ({abbr:'TEST'})},
};
const context = {exports: {}, require: name => mocked[name] || require(name)};
vm.runInNewContext(compiled + '\nexports.TestCard = DeskPickCard; exports.TestDaily = DailyTdResults; exports.TestScoringCase = ScoringCase; exports.TestRecommendationResults = RecommendationResults; exports.TestCustomerDetails = CustomerDetails; exports.TestDecisionResults = DailyDecisionResults;', context);
const base = {game_id:'g', league_id:'fbs', player_name:'Runner', team:'TEST', forecast:{p_estimate:.6}, book_price:200, retrospective:true};
for (const [result, color, symbol] of [['scored','green','✓'], ['blank','red','✕']]) {
  const html = renderToStaticMarkup(React.createElement(context.exports.TestCard, {row:{...base,result,final_score:'14–21'}}));
  assert.ok(html.includes(`border-${color}-500`));
  assert.ok(html.includes(`bg-${color}-950/50`));
  assert.ok(html.includes('absolute right-3 top-3'));
  assert.ok(html.includes(symbol));
  assert.ok(html.includes('Final 14–21'));
  assert.ok(html.includes('Past-game rerun'));
}
for (const result of ['pending','awaiting_box']) {
  const html = renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...base,result}}));
  assert.ok(!html.includes('border-red-500'));
  assert.ok(!html.includes('border-green-500'));
  assert.ok(result === 'pending' ? !html.includes('Not settled yet') : html.includes('waiting for the player result'));
}
console.log('Replay card rendering passed: green/check, red/X, final score, replay labels, and ungraded states.');
const provisional = renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...base,retrospective:false,selection_readiness:{status:'provisional',reasons:['Starting quarterback role is not verified']}}}));
assert.ok(provisional.includes('Check playing status and role before kickoff'));
const evidenceRow = {...base, desk_analysis: {matchup_features_active:true,
  reasons:['Opponent allows +0.15 passing EPA per play.'],
  risks:['Player-level scoring-area opportunities remain unknown.'],
  current_context:{weather:{wind_mps:6,precip_probability:.2}}}};
const evidenceHtml = renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:evidenceRow}));
assert.ok(evidenceHtml.includes('Recorded pregame comparison'));
assert.ok(evidenceHtml.includes('More analysis'));
assert.ok(!evidenceHtml.includes('passing EPA'), 'Detailed research loads only on expansion');
const lockedHtml = renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...evidenceRow,locked:true}}));
assert.ok(!lockedHtml.includes('passing EPA'));
const scoutingRow = {...base, desk_analysis:{scouting_report:{headline:'Rushing-led scoring case',frozen_inputs_only:false,
  information_cutoff:'2026-11-14T16:00:00Z',role:['14 carries in the last two team games'],matchup:['Opponent allows 0.1 rushing EPA'],
  game_script:['Team expectation: 28 points'],checks:['Active status unconfirmed'],gaps:['Routes unavailable'],
  alternatives:[{player_id:'alt',name:'Other Runner',team:'OPP',probability:.52,team_implied_points:35,
    price:{american:120},role:'Last two team games: 12 carries'}],comparison:'Larger team total needs individual share',
  price:{fair_american:-150,american:200,break_even:1/3,estimated_edge:.6-1/3,note:'Not a validated betting advantage'},
  model_note:'Context only',sources:[{label:'nflverse',url:'https://github.com/nflverse/nflverse-data'}]}}};
const scoutingHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:scoutingRow}));
assert.ok(scoutingHtml.includes('<article') && scoutingHtml.includes('<details') && scoutingHtml.includes('<summary'));
assert.ok(!scoutingHtml.includes('Other Runner'), 'Full scouting stays unloaded initially');
const expandedScoutingHtml = renderToStaticMarkup(React.createElement(context.exports.TestScoringCase, {row:scoutingRow}));
assert.ok(expandedScoutingHtml.includes('Other Runner') && expandedScoutingHtml.includes('26.7 percentage points'));
assert.ok(!/<a\b[^>]*>(?:(?!<\/a>)[\s\S])*<details/.test(scoutingHtml),'Expanding analysis must not navigate through a wrapping link');
const lockedScoutingHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...scoutingRow,locked:true}}));
assert.ok(!lockedScoutingHtml.includes('<details') && !lockedScoutingHtml.includes('Other Runner'));
console.log('Scouting report rendering passed: expandable case, alternatives, value, no wrapping link, and subscription gate.');
const readable = {version:'customer_td_v1',label:'Most likely scorer',chance:'60% chance',
  evidence:['With the current quarterback he led the team in red-zone targets.'],
  why:'The runner gets most of the carries near the goal line.',matchup:'The opponent has allowed running backs to finish these chances.',
  caution:'A teammate also gets carries.',price:'A winning $10 bet earns $20 profit.',comparison:null,research_note:'Estimates are being evaluated.'};
const twoChoiceRow={...scoutingRow,retrospective:false,desk_analysis:{...scoutingRow.desk_analysis,
  scouting_report:{...scoutingRow.desk_analysis.scouting_report,customer:readable}},
  decision:{value_candidate:{player_id:'alt',name:'Other Receiver',team:'TEST',position:'TE',probability:.4,american:250,price_supported:true,
    research:{opponent_games:6,quarterback:{usable:true,name:'Current QB',games:6,player_redzone_targets:8,receiving_tds:4},
      opponent:{targets:60,receiving_yards:445,receiving_tds:3,carries:0,rushing_yards:0,rushing_tds:0}},
    customer:{...readable,label:'Better-priced alternative',why:'The receiver has recent end-zone targets.',matchup:'This defense has struggled with those throws.',caution:'He gets fewer opportunities.'}},alternatives:[]},
  decision_results:{value_candidate:{result:'blank'}}};
const readableHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:twoChoiceRow}));
assert.ok(readableHtml.includes('Estimated chance to score') && readableHtml.includes('Saved odds'));
assert.ok(readableHtml.includes('More analysis') && readableHtml.includes('most of the carries'));
// Native details stay closed initially. Verify useful facts are visible while
// the longer explanation, payout lesson and risk discussion remain available.
function collapsed(html) {
  let depth=0, visible='';
  for (const token of html.split(/(<\/?details\b[^>]*>)/)) {
    if (/^<details\b/.test(token)) depth++;
    else if (/^<\/details>/.test(token)) depth--;
    else if (!depth) visible+=token;
  }
  return visible;
}
const visible=collapsed(readableHtml);
assert.equal((visible.match(/aria-label="Key reasons"/g)||[]).length,2);
assert.equal((visible.match(/<li\b/g)||[]).length,4);
assert.ok(visible.includes('The receiver has recent end-zone targets.'));
assert.ok(visible.includes('This defense has struggled with those throws.'));
assert.ok(!visible.includes('74 yards per game'), 'Raw defensive totals must not override the saved matchup case');
assert.ok(!visible.includes('A winning $10 bet'));
assert.ok(!readableHtml.includes('<details open'));
const staleHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...twoChoiceRow,decision:{...twoChoiceRow.decision,
  value_candidate:{...twoChoiceRow.decision.value_candidate,price_supported:false,price_status:'no_fresh_price',minimum_american:190}}}}));
assert.ok(collapsed(staleHtml).includes('Other Receiver') && collapsed(staleHtml).includes('Check current odds') && collapsed(staleHtml).includes('+190'));
assert.ok(readableHtml.includes('Alternate pick') && readableHtml.includes('recent end-zone targets'));
assert.ok(readableHtml.includes('border-red-500'));
assert.ok(!readableHtml.includes('Touchdown ?') && !readableHtml.includes('chance ?'));
const lockedTwo=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...twoChoiceRow,locked:true}}));
assert.ok(!lockedTwo.includes('Other Receiver') && !lockedTwo.includes('recent end-zone targets'));
console.log('Two-choice card passed: four concise reasons, collapsed research, visible odds warnings, separate results, and protected pregame details.');
const favorite={player_id:'favorite',name:'Favorite Back',team:'TEST',position:'RB',probability:.72,american:-250,price_supported:true};
const receiver={player_id:'receiver',name:'Value Receiver',team:'TEST',position:'WR',probability:.46,american:160,price_supported:true,bet_qualified:true};
const v6={...base,player_id:'receiver',player_name:'Value Receiver',position:'WR',forecast:{p_estimate:.46},book_price:160,retrospective:false,
  desk_analysis:{scouting_report:{customer:{...readable,label:'Recommended bet',main_risk:'His teammate is returning and may reduce end-zone work.',
    matchup:'Opponent conversion is above the adjusted benchmark. The sample contains only 12 opportunities.'}}},
  decision:{version:'scoring_case_v6',selected:receiver,recommended_bet:receiver,research_candidate:receiver,most_likely:favorite,value_candidate:null,alternatives:[]}};
const v6Html=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:v6}));
assert.ok(v6Html.includes('Recommended bet') && v6Html.includes('Value Receiver') && v6Html.includes('46%') && v6Html.includes('+160'));
assert.ok(v6Html.includes('Most likely scorer: Favorite Back') && v6Html.includes('72%'));
assert.ok(v6Html.includes('Main risk: His teammate is returning') && v6Html.includes('only 12 opportunities'));
assert.ok(!v6Html.includes('No qualifying bet'));
const approvedWithOtherResearch=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...v6,
  decision:{...v6.decision,research_candidate:{...favorite,bet_qualified:false,research_basis:'point_estimate'}}}}));
assert.ok(approvedWithOtherResearch.includes('Recommended bet') && !approvedWithOtherResearch.includes('Football and price research using the saved point estimate'));
const unavailableHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...v6,
  decision:{...v6.decision,current_actionability:{status:'unavailable',checked_at:'2026-11-28T18:00:00Z',
    reasons:['The current quote is too old.'],current_price:125,current_bookmaker:'Latest book'}}}}));
assert.ok(unavailableHtml.includes('not currently actionable') && unavailableHtml.includes('current quote is too old'));
assert.ok(unavailableHtml.includes('Latest checked odds: +125') && unavailableHtml.includes('+160'));
const researchHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...v6,
  decision:{...v6.decision,recommended_bet:null,no_bet_reason:'The policy has not passed prospective validation.'}}}));
assert.ok(researchHtml.includes('Research pick') && researchHtml.includes('No qualifying bet') && researchHtml.includes('not passed prospective validation'));
const favoriteHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...v6,player_id:'favorite',player_name:'Favorite Back',forecast:{p_estimate:.72},book_price:-250,
  decision:{...v6.decision,selected:favorite,recommended_bet:favorite,research_candidate:favorite}}}));
assert.ok(favoriteHtml.includes('Recommended bet') && !favoriteHtml.includes('Most likely scorer:'));
const forecastHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...v6,
  decision:{...v6.decision,recommended_bet:null,research_candidate:null}}}));
assert.ok(forecastHtml.includes('Scorer forecast') && forecastHtml.includes('No qualifying bet'));
const collegeResearch={...receiver,bet_qualified:false,research_basis:'point_estimate',research_provisional:true,
  evidence_tier:'historical_supported',stress_low:null,stress_high:null,conservative_expected_return:null,
  minimum_american:null,price_status:'unvalidated_point_value'};
const v7={...v6,decision:{...v6.decision,version:'scoring_case_v7',selection_kind:'research_candidate',
  selected:collegeResearch,recommended_bet:null,research_candidate:collegeResearch,
  no_bet_reason:'A validated FBS scoring scenario range is unavailable',
  most_likely_comparison:{player_id:'favorite',name:'Favorite Back',reason:'price',text:'Favorite Back has the higher chance, but his saved price does not support the research case.'}}};
const collegeHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:v7}));
assert.ok(collegeHtml.includes('Research pick') && collegeHtml.includes('Value Receiver') && collegeHtml.includes('46%') && collegeHtml.includes('+160'));
assert.ok(collegeHtml.includes('Most likely scorer: Favorite Back'));
assert.ok(collegeHtml.includes('Favorite Back has the higher chance, but his saved price'));
assert.ok(collegeHtml.includes('No qualifying bet') && collegeHtml.includes('point-estimate price comparison is unvalidated'));
assert.ok(collegeHtml.includes('Playing status or current role still needs confirmation'));
assert.ok(!collegeHtml.includes('Recommended bet') && !collegeHtml.includes('Target odds:') && !collegeHtml.includes('No goal-line or red-zone role'));
const v8={...v7,player_id:'favorite',player_name:'Favorite Back',position:'RB',forecast:{p_estimate:.72},book_price:-250,
  desk_analysis:{scouting_report:{customer:{...readable,label:'Scorer forecast',main_risk:'The forecast still needs probability validation.'}}},
  decision:{...v7.decision,version:'scoring_case_v8',selection_kind:'forecast_only',
    selected:{...favorite,research_basis:'point_estimate',stress_low:null,minimum_american:null},
    most_likely_comparison:null,value_candidate:{...collegeResearch,customer:{...readable,label:'Research alternative',
      comparison:{heading:'Why Favorite Back remains the main choice',text:'The alternative has not demonstrated an improvement on untouched games.'}}}}};
const retainedHtml=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:v8}));
const retainedMain=retainedHtml.split('<section aria-label="Scorer and price decision"')[0];
assert.ok(retainedMain.includes('Scorer forecast') && retainedMain.includes('Favorite Back') && retainedMain.includes('72%'));
assert.ok(retainedMain.includes('original scorer forecast is retained') && retainedMain.includes('No qualifying bet'));
assert.ok(!retainedMain.includes('Research pick') && !retainedMain.includes('Recommended bet'));
assert.ok(!retainedMain.includes('Football and price research using the saved point estimate'));
assert.ok(!retainedMain.includes('Playing status or current role still needs confirmation'));
assert.ok(retainedHtml.includes('Research alternative') && retainedHtml.includes('Value Receiver') && retainedHtml.includes('46%'));
assert.ok(retainedHtml.includes('Football and price research using the saved point estimate'));
assert.ok(retainedHtml.includes('Playing status or current role still needs confirmation'));
const unpromotedSamePlayer=renderToStaticMarkup(React.createElement(context.exports.TestCard,{row:{...v8,
  decision:{...v8.decision,research_candidate:{...collegeResearch,player_id:'favorite'},value_candidate:null}}}));
assert.ok(unpromotedSamePlayer.includes('Scorer forecast') && !unpromotedSamePlayer.includes('Research pick'));
const collegeDetails=renderToStaticMarkup(React.createElement(context.exports.TestCustomerDetails,{name:'Value Receiver',copy:{...readable,
  main_risk:'Two recent games do not verify repeated goal-line work.',structured_evidence:{facts:[
    {kind:'scoring_area',text:'Measured 2.0 red-zone targets per game.',source:'Saved college play-by-play',window:'Four prior appearances'}]}}}));
assert.ok(collegeDetails.includes('Measured 2.0 red-zone targets') && collegeDetails.includes('Saved college play-by-play') && collegeDetails.includes('Four prior appearances'));
assert.ok(collegeDetails.includes('Two recent games do not verify') && !collegeDetails.includes('A teammate also gets carries'));
const collegeOutcomes=renderToStaticMarkup(React.createElement(context.exports.TestDecisionResults,{rows:[{...v7,
  decision_results:{research_candidate:{result:'scored',hypothetical_unit_profit:10},most_likely:{result:'blank',hypothetical_unit_profit:-1}}}]}));
assert.ok(collegeOutcomes.includes('Researched choice outcomes') && collegeOutcomes.includes('Research selections are not bets'));
assert.ok(!collegeOutcomes.includes('10u') && !collegeOutcomes.includes('hit rate'));
const recommendationHtml=renderToStaticMarkup(React.createElement(context.exports.TestRecommendationResults,{record:{wins:1,losses:1,pending:1,
  hypothetical_unit_profit:.6,roi:.3,total_staked:2,max_drawdown:1}}));
assert.ok(recommendationHtml.includes('+0.60u') && recommendationHtml.includes('30.0%') && recommendationHtml.includes('2u') && recommendationHtml.includes('1.00u'));
assert.ok(recommendationHtml.includes('Research picks, scorer forecasts, and past-game reruns are excluded'));
assert.equal(renderToStaticMarkup(React.createElement(context.exports.TestRecommendationResults,{})), '');
console.log('Decision contract passed: favorite and lower-chance recommendations, research/pass labels, saved evidence, and server-qualified financial records.');
const selectorSource = fs.readFileSync('apps/web/lib/atdDeskTakes.ts','utf8');
const selectors = {exports:{}};
vm.runInNewContext(ts.transpileModule(selectorSource,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText,selectors);
const candidate = { ...base, player_id:'p', price_freshness:{is_current_opportunity:true},
  forecast:{p_estimate:.6,availability_status:'active'}, desk_analysis:{eligible:true,combination_status:'active'},
  market_context:{usable:true}, team_implied_points:28 };
assert.equal(selectors.exports.selectDeskTakes([candidate]).length,1);
assert.equal(selectors.exports.selectDeskTakes([{...candidate,book_price:null}]).length,0);
assert.equal(selectors.exports.selectDeskTakes([{...candidate,team_implied_points:18}]).length,0);
assert.equal(selectors.exports.selectDeskTakes([{...candidate,market_context:{usable:false}}]).length,0);
console.log('Frontend selector passed: missing price, weak team total, and missing context all pass.');
const guarded = {...candidate, selection_safety:{eligible:true}, book_price:-250,forecast:{...candidate.forecast,p_estimate:.8}};
const cheaper = {...guarded,player_id:'cheap',book_price:110,forecast:{...guarded.forecast,p_estimate:.71}};
assert.equal(selectors.exports.selectDeskTakes([guarded,cheaper])[0].player_id,'p');
assert.equal(selectors.exports.selectDeskTakes([{...guarded,selection_safety:{eligible:false}}]).length,0);
console.log('Prospective selector passed: blocked candidates excluded, highest qualifying chance retained.');
const dailyHtml = renderToStaticMarkup(React.createElement(context.exports.TestDaily, {
  rows:[{...base,result:'scored',game_status:'final'},{...base,result:'blank',game_status:'final'},{...base,result:'awaiting_box',game_status:'final'}],
  date:'2026-11-14',filter:'all',onFilter:()=>{},
}));
assert.ok(dailyHtml.includes('1 winners') && dailyHtml.includes('1 losers'));
assert.ok(dailyHtml.includes('2 graded scorer selections') && dailyHtml.includes('not a betting return'));
assert.ok(dailyHtml.includes('1 final games await'));
console.log('Daily summary passed: ungraded players are excluded from hit rate.');

async function checkIndependentLoading() {
  const effects=[], updates=[], pending={}; let stateIndex=0;
  const hookReact={...React,useState:initial=>{const index=stateIndex++;return [index===9 ? true : initial,value=>updates.push([index,value])];},useEffect:fn=>effects.push(fn),useMemo:fn=>fn(),useRef:value=>({current:value})};
  const mockApi={peekBrowserCache:()=>null,rememberBrowserCache:()=>{},browserGet:path=>new Promise((resolve,reject)=>{pending[path]={resolve,reject};})};
  const isolated={exports:{},URLSearchParams,AbortController,require:name=>name==='react'?hookReact:name==='@/lib/browserApi'?mockApi:mocked[name]||require(name)};
  vm.runInNewContext(compiled,isolated);
  isolated.exports.AnytimeTdBoard({league:'all',date:'2026-11-14',today:'2026-11-14',candidateDates:[],emptyTitle:'Empty'});
  effects[1]();
  effects[2]();
  const replayPath=Object.keys(pending).find(p=>p.includes('/replay'));
  const pricesPath=Object.keys(pending).find(p=>p.includes('/props'));
  pending[replayPath].resolve({rows:[base]});
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(updates.some(([i,v])=>i===1&&v.length===1),'Scorer cards must load while prices remain pending');
  assert.ok(updates.some(([i,v])=>i===6&&v===false),'Price latency must not hold the loading screen');
  pending[pricesPath].reject(new Error('Price feed down'));
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(!updates.some(([i,v])=>i===1&&v.length===0),'Price failure must not clear scorer cards');
  console.log('Independent loading passed: slow/failed odds cannot hide successful scorer picks.');
}
checkIndependentLoading().catch(error=>{console.error(error);process.exitCode=1;});

async function checkSnapshotBoundAnalysis() {
  const effects=[], states=[true,null,false,0]; let stateIndex=0, resolveResponse;
  const hookReact={...React,useState:initial=>{const index=stateIndex++;if(states[index]===undefined)states[index]=initial;
    return [states[index],value=>{states[index]=typeof value==='function'?value(states[index]):value;}];},useEffect:fn=>effects.push(fn)};
  const isolated={exports:{},URLSearchParams,AbortController,
    require:name=>name==='react'?hookReact:name==='@/lib/browserApi'?{browserGet:()=>new Promise(resolve=>{resolveResponse=resolve;})}:
      name==='@/lib/format'?{...mocked[name],kickoffDate:()=> '2026-11-28'}:mocked[name]||require(name)};
  vm.runInNewContext(compiled+'\nexports.TestAnalysis=PickAnalysis; exports.TestSnapshotKey=analysisSnapshotKey;',isolated);
  const older={...v6,forecast:{...v6.forecast,prediction_as_of:'2026-11-28T10:00:00Z',data_cutoff:'2026-11-28T10:00:00Z'},
    desk_analysis:{scouting_report:{...scoutingRow.desk_analysis.scouting_report,customer:{...readable,why:'Old workload case.'}}}};
  const fresh={...older,book_price:125,forecast:{...older.forecast,prediction_as_of:'2026-11-28T11:00:00Z',data_cutoff:'2026-11-28T11:00:00Z'},
    desk_analysis:{scouting_report:{...scoutingRow.desk_analysis.scouting_report,customer:{...readable,why:'Updated workload case.'}}}};
  states[1]={snapshot:isolated.exports.TestSnapshotKey(older),row:older};
  const render=()=>{stateIndex=0;effects.length=0;return renderToStaticMarkup(isolated.exports.TestAnalysis({row:fresh}));};
  let html=render();
  assert.ok(html.includes('Loading analysis') && !html.includes('Old workload case'), 'A changed saved price/cutoff immediately hides old details');
  effects[0](); resolveResponse({rows:[older]}); await new Promise(resolve=>setImmediate(resolve));
  assert.equal(states[2],true,'An older response for the same player must be rejected');
  html=render(); assert.ok(html.includes('Analysis unavailable') && !html.includes('Old workload case'));
  states[3]++; render(); effects[0](); resolveResponse({rows:[fresh]}); await new Promise(resolve=>setImmediate(resolve));
  html=render();
  assert.ok(html.includes('Updated workload case') && !html.includes('Old workload case'));
  console.log('Analysis snapshots passed: same-player updates invalidate old evidence and reject stale detail responses.');
}
checkSnapshotBoundAnalysis().catch(error=>{console.error(error);process.exitCode=1;});
