const assert = require('node:assert/strict');
const { webcrypto } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const vm = require('node:vm');

const source = readFileSync(__dirname + '/../webui/app.js', 'utf8');

function createClient(request) {
  const elements = new Map();
  function createElement() {
    return {
      children: [],
      handlers: {},
      dataset: {},
      value: '',
      classList: { add() {} },
      set textContent(value) { this.text = value; this.children = []; },
      get textContent() { return this.text; },
      addEventListener(name, handler) { this.handlers[name] = handler; },
      setAttribute(name, value) { this[name] = value; },
      appendChild(child) { this.children.push(child); },
      append(...children) { this.children.push(...children); },
    };
  }
  function element(id) {
    if (!elements.has(id)) elements.set(id, createElement());
    return elements.get(id);
  }
  const context = vm.createContext({
    document: { getElementById: element, createElement, querySelectorAll: () => [], documentElement: { dataset: {} } },
    window: { addEventListener() {} },
    localStorage: { getItem: () => '', setItem() {} },
    setTimeout() {}, clearTimeout() {}, setInterval() {},
    fetch: () => new Promise(() => {}),
    crypto: webcrypto,
    URL,
    FileReader: class {
      readAsDataURL(file) {
        this.result = `data:${file.type};base64,${file.data}`;
        this.onload();
      }
    },
    request,
  });
  vm.runInContext(source, context);
  vm.runInContext(`
    state.selectedProject = 'demo';
    api = request;
    loadProjectData = async () => {};
    updateEditorGutter = () => {};
  `, context);
  return { element, run: (code) => vm.runInContext(code, context) };
}

test('clipboard images upload with distinct paths and are sent with the prompt', async () => {
  const uploads = [];
  let task;
  let finishUpload;
  const blockedUpload = new Promise((resolve) => { finishUpload = resolve; });
  const { element } = createClient(async (method, path, body) => {
    if (path === '/v1/tasks') {
      task = body;
      return { id: 'task-1' };
    }
    assert.equal(method, 'POST');
    assert.equal(path, '/v1/projects/demo/attachments');
    assert.equal(body.data_b64, 'aW1hZ2U=');
    uploads.push(body.filename);
    await blockedUpload;
    return { path: '.agents/attachments/' + body.filename };
  });
  const paste = element('promptInput').handlers.paste;
  let handled = false;
  paste({ clipboardData: { files: [] }, preventDefault() { handled = true; } });
  assert.equal(handled, false);

  const image = { name: 'image.png', type: 'image/png', data: 'aW1hZ2U=' };
  const upload = paste({ clipboardData: { files: [image, image] }, preventDefault() { handled = true; } });
  assert.equal(handled, true);
  assert.equal(element('btnSend').disabled, true);
  element('promptInput').value = 'Describe these';
  const submit = () => element('composerForm').handlers.submit({ preventDefault() {} });
  await submit();
  assert.equal(task, undefined);

  finishUpload();
  await upload;
  assert.equal(new Set(uploads).size, 2);
  assert.equal(element('attachmentsRow').children.length, 2);
  assert.equal(element('btnSend').disabled, false);
  await submit();
  for (const filename of uploads) assert.ok(task.prompt.includes(`[Attached: .agents/attachments/${filename}]`));
  assert.ok(task.prompt.endsWith('Describe these'));
  assert.equal(element('attachmentsRow').hidden, true);
});

test('Files opens nested folders and text files, and goes up to the parent', async () => {
  const responses = {
    '/files?path=.': { files: [{ name: 'src dir', path: 'src dir', directory: true }] },
    '/files?path=src%20dir': { files: [{ name: 'nested', path: 'src dir/nested', directory: true }] },
    '/files?path=src%20dir%2Fnested': { files: [{ name: 'note.txt', path: 'src dir/nested/note.txt', directory: false }] },
    '/file?path=src%20dir%2Fnested%2Fnote.txt': { content: 'hello' },
  };
  const { element, run } = createClient(async (method, path) => {
    assert.equal(method, 'GET');
    const result = responses[path.replace('/v1/projects/demo', '')];
    assert.ok(result, path);
    return result;
  });
  const firstItem = () => element('fileList').children[0].children[0];
  await run('loadFiles()');
  assert.equal(firstItem().textContent, '📁 src dir/');
  await firstItem().handlers.click();
  await firstItem().handlers.click();
  assert.equal(element('filesPathLabel').textContent, 'src dir/nested');
  await firstItem().handlers.click();
  assert.equal(element('fileEditor').value, 'hello');
  await element('btnFilesUp').handlers.click();
  assert.equal(element('filesPathLabel').textContent, 'src dir');
  await element('btnFilesUp').handlers.click();
  assert.equal(element('filesPathLabel').textContent, '.');
});

test('Files keeps the latest folder request and offers a direct download for binaries', async () => {
  let finishSlowRequest;
  const slowResponse = new Promise((resolve) => { finishSlowRequest = resolve; });
  const { element, run } = createClient(async (method, path) => {
    assert.equal(method, 'GET');
    if (path.endsWith('path=slow')) return slowResponse;
    assert.equal(path, '/v1/projects/demo/files?path=build');
    return { files: [{ name: 'test app.apk', path: 'build/test app.apk', directory: false, downloadable: true }] };
  });
  const slow = run("loadFiles('slow')");
  await run("loadFiles('build')");
  finishSlowRequest({ files: [] });
  await slow;
  assert.equal(element('filesPathLabel').textContent, 'build');
  const download = element('fileList').children[0].children[1];
  assert.equal(download.download, 'test app.apk');
  assert.equal(download.href, '/v1/projects/demo/file/download?path=build%2Ftest%20app.apk');
});

test('a failed send keeps the file attached until it is removed', async () => {
  const { element } = createClient(async (method, path) => {
    assert.equal(method, 'POST');
    if (path === '/v1/tasks') throw new Error('Request failed');
    assert.equal(path, '/v1/projects/demo/attachments');
    return { path: '.agents/attachments/upload.txt' };
  });
  const file = { name: 'note.txt', type: 'text/plain', data: 'aGk=' };
  await element('fileAttachInput').handlers.change({ target: { files: [file] } });
  await element('composerForm').handlers.submit({ preventDefault() {} });
  const chip = element('attachmentsRow').children[0];
  assert.equal(chip.children[0].textContent, 'note.txt');
  assert.equal(element('btnSend').disabled, false);
  chip.children[1].handlers.click();
  assert.equal(element('attachmentsRow').hidden, true);
});

test('Proceed to Build follows the current turn even when an older plan artifact exists', async () => {
  const planPath = '.agents/plans/plan-1.md';
  let current = { id: 'task-1', project: 'demo', status: 'PLANNED', mode: 'plan' };
  const { element, run } = createClient(async (method, path) => {
    assert.equal(method, 'GET');
    if (path.includes('/events?')) return { events: [{ seq: 1, kind: 'plan.artifact', message: planPath }] };
    if (path.endsWith('/approvals')) return { approvals: [] };
    assert.equal(path, '/v1/tasks/task-1');
    return current;
  });
  run("state.selectedTask = 'task-1'; renderChat = () => {}; renderApprovals = () => {};");
  await run('loadSelectedTask(true)');
  assert.equal(element('planReadyBar').hidden, false);
  assert.equal(element('btnViewPlanArtifact').dataset.path, planPath);
  for (const status of ['EXECUTING', 'NEEDS_VERIFICATION', 'COMPLETED', 'FAILED']) {
    current = { ...current, mode: 'build', status };
    await run('loadSelectedTask(true)');
    assert.equal(element('planReadyBar').hidden, true, status);
    assert.equal(element('btnViewPlanArtifact').dataset.path, '');
    element('btnProceedBuild').handlers.click();
    assert.equal(element('promptInput').value, '');
  }
});

test('a late plan response is ignored after starting a new session', async () => {
  let resolvePlan;
  const pending = new Promise((resolve) => { resolvePlan = resolve; });
  const { element, run } = createClient(async (method, path) => {
    assert.equal(path, '/v1/tasks/old');
    return pending;
  });
  run("state.selectedTask = 'old'; renderChat = () => {}; renderApprovals = () => {};");
  const oldLoad = run('loadSelectedTask(true)');
  run("state.selectedTask = '';");
  await run('loadSelectedTask(true)');
  resolvePlan({ id: 'old', project: 'demo', mode: 'plan', status: 'PLANNED' });
  await oldLoad;
  assert.equal(element('planReadyBar').hidden, true);
  assert.equal(element('activeTaskTitle').textContent, 'New Session');
});

test('browser handoff confirms the exact request and keeps the prompt draft', async () => {
  let received;
  const { element, run } = createClient(async (method, path, body) => {
    assert.equal(method, 'POST');
    assert.equal(path, '/v1/tasks/task-1/browser/continue');
    received = body.request_seq;
    return { id: 'task-1', status: 'QUEUED' };
  });
  run(`
    state.selectedTask = 'task-1';
    state.sendingPrompt = true;
    state.events = [{ seq: 9, kind: 'browser.request', message: JSON.stringify({
      host: 'example.com', url: 'https://example.com/login'
    }) }];
  `);
  const card = run("renderBrowserRequest('NEEDS_VERIFICATION')");
  const [link, button] = card.children.at(-1).children;
  assert.equal(link.rel, 'noopener noreferrer');
  assert.equal(button.disabled, false);
  await button.handlers.click();
  assert.equal(received, undefined);
  element('promptInput').value = 'Keep this draft';
  run('state.sendingPrompt = false');
  await button.handlers.click();
  assert.equal(received, 9);
  assert.equal(element('promptInput').value, 'Keep this draft');
  run("state.events.push({ kind: 'user' });");
  assert.equal(run("renderBrowserRequest('NEEDS_VERIFICATION')"), null);
});
