const {spawnSync} = require('node:child_process');
const result = spawnSync(process.execPath, [require.resolve('next/dist/bin/next'), 'build'], {
  cwd: 'apps/web', stdio: 'inherit', env: {...process.env, CALIBER_TEST_BUILD: '1', API_URL: 'http://127.0.0.1:8119', NEXT_PUBLIC_API_URL: 'http://127.0.0.1:8119'},
});
process.exit(result.status ?? 1);
