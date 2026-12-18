const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const PROFILE = require('./profile.fixture.js');

const SCRIPT = path.join(__dirname, '..', '..', 'scripts', 'digest.js');
const DATA = path.join(__dirname, '..', '..', 'site', 'data');

function run(args, env) {
  return execFileSync(process.execPath, [SCRIPT].concat(args), { env: Object.assign({}, process.env, { GITHUB_ACTIONS: '' }, env || {}), encoding: 'utf8' });
}

test('digest sends each item once', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'digest-'));
  const state = path.join(dir, 'state.json');
  const profileFile = path.join(dir, 'profile.json');
  fs.writeFileSync(profileFile, JSON.stringify({ schema: 'phd-radar-private-seed/1', profile: PROFILE, contacts: [], tracker: [] }));
  const meta = JSON.parse(fs.readFileSync(path.join(DATA, 'meta.json'), 'utf8'));
  const firstRun = new Date(new Date(meta.generated_at).getTime() + 3600000).toISOString();
  const out1 = run(['--profile', profileFile, '--state', state, '--out', path.join(dir, 'a.txt'), '--now', firstRun, '--period', 'daily', '--data', DATA]);
  assert.match(out1, /digest: \d+ section/);
  const out2 = run(['--profile', profileFile, '--state', state, '--out', path.join(dir, 'b.txt'), '--now', firstRun, '--period', 'daily', '--data', DATA]);
  assert.match(out2, /0 item\(s\)/);
  // the log line never contains opportunity titles
  assert.ok(!/studentship|PhD/i.test(out1 + out2));
});

test('dry run is refused inside GitHub Actions', () => {
  assert.throws(() => execFileSync(process.execPath, [SCRIPT, '--dry-run'], { env: Object.assign({}, process.env, { GITHUB_ACTIONS: 'true' }), encoding: 'utf8', stdio: 'pipe' }));
});
