const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const ts = require('typescript');
const React = require('react');

// Exercise the real event handlers with persistent hook state and mocked API calls.
function mount(name, props) {
  const state = [];
  let cursor = 0;
  const calls = [];
  const react = {...React,
    useState(initial) {
      const i = cursor++;
      if (!(i in state)) state[i] = initial;
      return [state[i], value => { state[i] = typeof value === 'function' ? value(state[i]) : value; }];
    },
    useMemo: fn => fn(),
  };
  const mocked = {
    react,
    '@/lib/format': {},
    '@/lib/browserApi': {
      browserPost: async (path, body) => { calls.push({path, body}); return {run_id: 'run'}; },
      browserGet: async () => ({draw_count: 1000}),
    },
  };
  const context = {exports: {}, require: name => mocked[name] || require(name)};
  const compiled = ts.transpileModule(fs.readFileSync(`apps/web/components/${name}.tsx`, 'utf8'), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX},
  }).outputText;
  vm.runInNewContext(compiled, context);
  return {calls, render() { cursor = 0; return context.exports[name](props); }};
}
function nodes(tree, type) {
  if (!tree || typeof tree !== 'object') return [];
  if (Array.isArray(tree)) return tree.flatMap(child => nodes(child, type));
  return [...(tree.type === type ? [tree] : []), ...nodes(tree.props?.children, type)];
}
const change = (node, value) => node.props.onChange({target: {value}});
const games = ['A', 'B'].map(id => ({game_id: id, league_id: 'nfl',
  home: {name: id, abbreviation: id}, away: {name: 'Away', abbreviation: 'Away'}}));

(async () => {
  for (const name of ['ScenarioLab', 'ParlayForm']) {
    const form = mount(name, {games, props: []});
    change(nodes(form.render(), 'input')[0], 'B');
    let tree = form.render();
    assert.equal(nodes(tree, 'select')[0].props.value, '');
    assert.equal(nodes(tree, 'button')[0].props.disabled, true);
    await nodes(tree, 'button')[0].props.onClick();
    assert.equal(form.calls.length, 0, 'A filtered-out game must never be submitted');
    change(nodes(tree, 'select')[0], 'B');
    if (name === 'ScenarioLab') {
      await nodes(form.render(), 'button')[0].props.onClick();
      assert.equal(form.calls[0].body.game_id, 'B');
      assert.ok(form.render().props.children.at(-1));
      nodes(form.render(), 'fieldset')[0].props.onChange();
      assert.equal(form.render().props.children.at(-1), null, 'Changed inputs clear old results');
    }
  }
  const form = mount('ParlayForm', {games, props: [
    {game_id: 'A', player_id: 'p', player_name: 'Player', market_id: 'anytime_td'},
    {game_id: 'A', player_id: 'p', player_name: 'Player', market_id: 'anytime_td'},
    {game_id: 'A', player_id: 'q', player_name: 'Other', market_id: 'anytime_td'},
    {game_id: 'A', player_id: 'yards', player_name: 'Yards only', market_id: 'rushing_yards'},
  ]});
  let selects = nodes(form.render(), 'select');
  assert.equal(nodes(selects[1], 'option').length, 3, 'Only unique TD players plus placeholder');
  change(selects[1], 'p'); change(selects[2], 'q');
  change(nodes(form.render(), 'input')[1], 'invalid');
  await nodes(form.render(), 'button')[0].props.onClick();
  assert.equal(form.calls.length, 0);
  change(nodes(form.render(), 'input')[1], '+260');
  await nodes(form.render(), 'button')[0].props.onClick();
  assert.equal(form.calls[0].body.book_american, 260);
  console.log('Research forms passed: filtered game selection, stale results, unique TD players, odds validation.');
})().catch(error => { console.error(error); process.exitCode = 1; });
