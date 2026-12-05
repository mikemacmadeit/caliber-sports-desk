const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const ts = require('typescript');
const React = require('react');

function mount(file, { name, props = {}, token = '', state = [], api = async () => ({ ok: true, json: async () => ({}) }), extra = {} } = {}) {
  let cursor = 0;
  const mocked = {
    react: { ...React, useState(initial) { const i = cursor++; if (!(i in state)) state[i] = initial; return [state[i], value => { state[i] = typeof value === 'function' ? value(state[i]) : value; }]; }, useEffect() {}, useCallback(callback) { return callback; } },
    'next/link': { __esModule: true, default: 'a' },
    'next/navigation': { useRouter: () => ({ push() {}, replace() {}, refresh() {} }), useSearchParams: () => new URLSearchParams(token ? { token } : {}) },
    '@/lib/authClient': { accountFetch: api },
    '@/components/MembershipPrice': { MembershipPrice: () => null },
    '@/lib/membership': { membershipState: user => ({ title: user.subscribed ? 'Active membership' : 'No active membership', detail: '', canChoose: !user.subscribed }) },
    '@/components/PageHeader': { PageHeader: ({ title }) => React.createElement('h1', null, title) },
    '@/lib/format': { pct: value => `${Math.round(value * 100)}%`, evPct: String, marketLabel: String, american: String },
    ...extra,
  };
  const context = { exports: {}, require: id => mocked[id] || require(id), URLSearchParams, AbortSignal };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX } }).outputText, context);
  let component = context.exports[name || 'default'];
  if (file.endsWith('/account/page.tsx')) component = component().props.children.type;
  return { render() { cursor = 0; return component(props); } };
}
function nodes(tree, type) {
  if (!tree || typeof tree !== 'object') return [];
  if (Array.isArray(tree)) return tree.flatMap(child => nodes(child, type));
  return [...(tree.type === type ? [tree] : []), ...nodes(tree.props?.children, type)];
}
function words(tree) {
  if (tree == null || typeof tree === 'boolean') return '';
  if (Array.isArray(tree)) return tree.map(words).join(' ');
  if (typeof tree !== 'object') return String(tree);
  if (typeof tree.type === 'function') return words(tree.type(tree.props));
  return words(tree.props?.children);
}

test('missing and expired reset links show recovery without a password form', async () => {
  const missing = mount('apps/web/components/ResetForm.tsx', { name: 'ResetForm' });
  assert.equal(nodes(missing.render(), 'input').length, 0);
  assert.equal(nodes(missing.render(), 'a')[0].props.href, '/forgot');
  const expired = mount('apps/web/components/ResetForm.tsx', { name: 'ResetForm', token: 'expired', api: async () => ({ ok: false, json: async () => ({ detail: 'That reset link is no longer valid.' }) }) });
  await nodes(expired.render(), 'form')[0].props.onSubmit({ preventDefault() {} });
  assert.equal(nodes(expired.render(), 'input').length, 0);
  assert.match(words(expired.render()), /expired or was already used/);
});

test('password reveal preserves the value and reset validation requirements', () => {
  const reset = mount('apps/web/components/ResetForm.tsx', { name: 'ResetForm', token: 'valid' });
  nodes(reset.render(), 'input')[0].props.onChange({ target: { value: 'test-password' } });
  nodes(reset.render(), 'button')[0].props.onClick();
  const input = nodes(reset.render(), 'input')[0];
  assert.equal(input.props.type, 'text');
  assert.equal(input.props.value, 'test-password');
  assert.equal(input.props.minLength, 8);
  assert.equal(input.props.maxLength, 200);
});

test('forgot-password confirmation is announced and stays generic', async () => {
  const forgot = mount('apps/web/components/ForgotForm.tsx', { name: 'ForgotForm' });
  await nodes(forgot.render(), 'form')[0].props.onSubmit({ preventDefault() {} });
  assert.match(words(forgot.render()), /If that email has an account/);
  assert.ok(nodes(forgot.render(), 'div').some(node => node.props.role === 'status'));
});

test('only authenticated account views expose account deletion', () => {
  const guest = mount('apps/web/app/account/page.tsx', { state: [null] });
  assert.doesNotMatch(words(guest.render()), /Delete account/);
  const member = mount('apps/web/app/account/page.tsx', { state: [{ email: 'fixture@example.test', subscribed: true, email_verified: true }] });
  assert.match(words(member.render()), /Delete account/);
});

test('an empty model-gap response does not claim agreement without comparable prices', () => {
  const gaps = mount('apps/web/components/ModelGaps.tsx', { name: 'ModelGaps', props: { gaps: [], props: [] } });
  assert.match(words(gaps.render()), /No comparable model estimates and prices/);
  assert.doesNotMatch(words(gaps.render()), /within 5 points/);
});

test('failed diagnostics expose an unavailable state rather than activity totals', async () => {
  const shadow = mount('apps/web/components/ShadowLab.tsx', { name: 'ShadowLab', extra: {
    '@/lib/api': { apiGet: async () => { throw new Error('offline'); } },
    '@/components/AnytimeTdScorecard': { AnytimeTdScorecard: () => null },
    '@/components/StatusChips': { LeagueBadge: () => null, RecChip: () => null },
  } });
  const tree = await shadow.render();
  assert.match(words(tree), /Model diagnostics unavailable/);
  assert.doesNotMatch(words(tree), /Games monitored|No graded ATS picks/);
  assert.equal(nodes(tree, 'h1').length, 0);
});
