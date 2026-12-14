const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { runInNewContext } = require('node:vm');
const { test } = require('node:test');
const assert = require('node:assert/strict');

const source = readFileSync(join(__dirname, '../static/js/erp-lib.js'), 'utf8');

function createSaveRequest(fetch) {
  const window = { addEventListener() {} };
  const document = {
    readyState: 'loading',
    addEventListener() {},
    documentElement: { classList: { toggle() {} } },
  };
  runInNewContext(source, { window, document, fetch });
  return window.ERP.saveRequest;
}

test('a pending save blocks a second request for the same record', async () => {
  let send;
  let calls = 0;
  const save = createSaveRequest(() => {
    calls++;
    return new Promise(resolve => { send = resolve; });
  });
  const pending = save('/action', { method: 'POST' }, { key: 'fg:1' });
  await assert.rejects(save('/action', { method: 'POST' }, { key: 'fg:1' }), /already saving/);
  send({ ok: true, status: 200, json: async () => ({ success: true }) });
  assert.equal((await pending).success, true);
  assert.equal(calls, 1);
});

test('a lost response can be confirmed by readback without replaying the write', async () => {
  let calls = 0;
  const save = createSaveRequest(async () => {
    calls++;
    throw new TypeError('connection interrupted');
  });
  const result = await save('/action', { method: 'POST' }, {
    key: 'jc:1',
    reconcile: async () => ({ success: true, receipt: 27 }),
  });
  assert.equal(result.receipt, 27);
  assert.equal(calls, 1);
});

test('an unresolved outcome blocks retry; an explicit business rejection permits correction', async () => {
  let calls = 0;
  const save = createSaveRequest(async url => {
    calls++;
    if (url === '/unknown') throw new TypeError('connection interrupted');
    return { ok: false, status: 409, json: async () => ({ success: false, error: 'Invalid quantity' }) };
  });
  await assert.rejects(save('/unknown', {}, { key: 'fg:1', reconcile: async () => null }), /outcome unknown/i);
  await assert.rejects(save('/unknown', {}, { key: 'fg:1' }), /Reload and verify/);
  await assert.rejects(save('/rejected', {}, { key: 'fg:2' }), /Invalid quantity/);
  await assert.rejects(save('/rejected', {}, { key: 'fg:2' }), /Invalid quantity/);
  assert.equal(calls, 3);
});
