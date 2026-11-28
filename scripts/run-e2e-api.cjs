const {spawn} = require('node:child_process');
const path = require('node:path');
const python = process.env.E2E_PYTHON || (process.platform === 'win32' ? path.resolve('.venv/Scripts/python.exe') : 'python');
const child = spawn(python, ['-B', 'tests/e2e_server.py'], {stdio: 'inherit'});
child.on('exit', code => process.exit(code ?? 1));
child.on('error', error => { console.error(error.message); process.exit(1); });
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
