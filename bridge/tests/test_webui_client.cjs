const assert = require('node:assert/strict');
const { webcrypto } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const vm = require('node:vm');

const source = readFileSync(__dirname + '/../webui/app.js', 'utf8');

function createClient(request) {
  const elements = new Map();
  const downloads = [];
  const windowHandlers = {};
  function createElement() {
    return {
      children: [],
      handlers: {},
      dataset: {},
      value: '',
      classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
      set textContent(value) { this.text = value; this.children = []; },
      get textContent() { return this.text; },
      addEventListener(name, handler) { this.handlers[name] = handler; },
      setAttribute(name, value) { this[name] = value; },
      getAttribute(name) { return this[name]; },
      removeAttribute(name) { delete this[name]; },
      appendChild(child) { this.children.push(child); },
      append(...children) { this.children.push(...children); },
      showModal() { this.open = true; },
      click() { downloads.push({ href: this.href, name: this.download }); },
      replaceWith(element) { this.replacement = element; },
      focus() {},
      remove() {},
    };
  }
  function element(id) {
    if (!elements.has(id)) elements.set(id, createElement());
    return elements.get(id);
  }
  const context = vm.createContext({
    document: { getElementById: element, createElement, createTextNode: (text) => ({ text }), querySelectorAll: () => [], documentElement: { dataset: {} }, body: createElement() },
    window: { location: { href: 'https://workspace.example/' }, addEventListener(name, handler) { windowHandlers[name] = handler; } },
    localStorage: { getItem: () => '', setItem() {} },
    setTimeout() {}, clearTimeout() {}, setInterval() {}, clearInterval() {},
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
  return { element, downloads, windowHandlers, run: (code) => vm.runInContext(code, context) };
}

test('queue deletes one message and sends edited text to the Steer endpoint', async () => {
  const queue = '/v1/tasks/task-1/queue';
  const items = [{ id: 8, prompt: 'Remove this' }, { id: 9, prompt: 'Original', can_steer: true }];
  const mutations = [];
  const { element, run } = createClient(async (method, path, body) => {
    if (method === 'GET') {
      assert.equal(path, queue);
      return { items, supports_edit_and_steer: true, supports_delete_item: true };
    }
    mutations.push([method, path, body?.prompt]);
    if (method === 'DELETE') items.shift();
    return {};
  });
  run("state.selectedTask = 'task-1'");
  await element('btnChatQueue').handlers.click();
  const list = element('chatQueueList');
  const action = (row, name) => row.children[1].children.find(button => button.textContent === name);
  await action(list.children[0], 'Delete').handlers.click();
  assert.equal(list.children.length, 1);
  await action(list.children[0], 'Edit').handlers.click();
  list.children[0].children[0].replacement.value = 'Edited message';
  await action(list.children[0], 'Save & Steer').handlers.click();
  assert.deepEqual(mutations, [['DELETE', `${queue}/8`, undefined], ['POST', `${queue}/9`, 'Edited message']]);
});

test('chat Preview opens the card repository in Run & Preview and guards frame controls', async () => {
  const { element, run, windowHandlers } = createClient(async (method, path) => {
    assert.equal(method, 'GET');
    if (path === '/v1/tasks/task-1/preview-link?seq=4') {
      return { url: 'https://preview.example/_omnidev/open/demo~frontend?path=%2Fcheckout' };
    }
    assert.equal(path, '/v1/projects/demo/repos/frontend/preview');
    return { status: 'running', url: 'http://127.0.0.1:5173' };
  });
  const commands = [];
  const frame = element('previewFrame');
  frame.contentWindow = { postMessage: (...args) => commands.push(args) };
  const card = run(`state.selectedTask = 'task-1'; state.view = 'chat'; state.selectedRepository = 'backend';
    previewLinkCard({seq: 4, message: '{"repository":"frontend","path":"/checkout"}'}, 'task-1')`);
  await card.children.find(child => child.textContent === 'Open in Run & Preview').handlers.click();
  assert.equal(run('state.view'), 'preview');
  assert.equal(element('repositorySelect').value, 'frontend');
  assert.equal(frame.src, 'https://preview.example/_omnidev/open/demo~frontend?path=%2Fcheckout');
  assert.equal(element('previewLinkStatus').hidden, false);
  const message = {
    data: { type: 'omnidev-preview-state', canGoBack: true },
    source: frame.contentWindow,
    origin: 'https://preview.example',
  };
  windowHandlers.message({ ...message, origin: 'https://other.example' });
  windowHandlers.message({ ...message, source: {} });
  assert.equal(element('btnPreviewLinkReport').disabled, true);
  windowHandlers.message(message);
  assert.equal(element('previewLinkStatus').hidden, true);
  assert.equal(element('btnPreviewLinkBack').disabled, false);
  element('btnPreviewLinkBack').handlers.click();
  element('btnPreviewReload').handlers.click();
  assert.deepEqual(commands, [
    ['omnidev-preview-back', 'https://preview.example'],
    ['omnidev-preview-reload', 'https://preview.example'],
  ]);
  element('btnPreviewBackToChat').handlers.click();
  windowHandlers.message(message);
  assert.equal(run('state.view'), 'chat');
  assert.equal(run('state.selectedTask'), 'task-1');
  assert.equal(element('btnPreviewLinkReport').disabled, true);
  assert.equal(frame.src, undefined);
});

test('slash suggestions include explicit-only skills without enabling them', () => {
  const { element, run } = createClient(async () => ({}));
  run(`
    state.skills = [
      {id:'design-workflow', name:'Design Workflow', description:'Combine design skills', manual_only:true, enabled:false},
      {id:'design-other', name:'Design Other', description:'Disabled skill', enabled:false}
    ];
  `);
  element('promptInput').value = '/design';
  element('promptInput').handlers.input();
  const popover = element('slashPopover');
  assert.equal(popover.hidden, false);
  assert.deepEqual(popover.children.map((button) => button.textContent), [
    '/design-workflow — Combine design skills',
  ]);
});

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

test('drafts follow their project and conversation even while a queued send is returning', async () => {
  let accept;
  const result = new Promise(resolve => { accept = resolve; });
  const { run, element } = createClient(async (_method, _path, body) => {
    assert.equal(body.task_id, 'first');
    assert.equal(body.queue_if_busy, true);
    assert.equal(body.prompt, 'first draft');
    return result;
  });
  const prompt = element('promptInput');
  run("state.selectedTask = 'first'; setChatDraft('first draft')");
  const pending = run('submitChat()');
  run("state.selectedTask = 'second'; syncChatDraft()");
  assert.equal(prompt.value, '');
  run("setChatDraft('second draft'); state.selectedProject = 'other'; syncChatDraft()");
  assert.equal(prompt.value, '');
  run("setChatDraft('other draft'); state.selectedProject = 'demo'; syncChatDraft()");
  assert.equal(prompt.value, 'second draft');
  accept({ id: 'first', queued: true });
  await pending;
  assert.equal(prompt.value, 'second draft');
  run("state.selectedTask = 'first'; syncChatDraft()");
  assert.equal(prompt.value, '');
  run("state.selectedTask = ''; syncChatDraft(); setChatDraft('new session draft')");
  run("state.selectedTask = 'second'; syncChatDraft(); state.selectedTask = ''; syncChatDraft()");
  assert.equal(prompt.value, 'new session draft');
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
  assert.equal(firstItem().children[1].textContent, 'src dir');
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
  assert.equal(download['aria-label'], 'Download test app.apk');
  assert.equal(element('fileList').children[0].children[2]['aria-label'], 'Actions for test app.apk');
});

test('chat APK links download through the current workspace and refresh the device session', async () => {
  const calls = [];
  const { element, downloads, run } = createClient(async (method, url) => {
    calls.push([method, url]);
    return {};
  });
  run(`
    state.authMode = 'device';
    state.token = 'synthetic-device-session';
    appendInlineMarkdown($('links'), '[Download APK](/home/tablet-agent/workspaces/demo/build/test app.apk)');
    appendInlineMarkdown($('links'), '[External APK](https://example.test/app.apk)');
    appendInlineMarkdown($('links'), '[Other workspace](/home/tablet-agent/workspaces/other/build/app.apk)');
  `);
  const [local, external, outside] = element('links').children;
  assert.equal(local.textContent, 'Download APK');
  assert.equal(local.href, '/v1/projects/demo/file/download?path=build%2Ftest%20app.apk');
  assert.equal(local.download, 'test app.apk');
  assert.equal(external.href, 'https://example.test/app.apk');
  assert.equal(outside.download, undefined);
  let prevented = false;
  await local.handlers.click({ preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.deepEqual(calls, [['POST', '/v1/auth/session']]);
  assert.deepEqual(downloads, [{ href: local.href, name: local.download }]);
});

test('Files opens a nested .env masked and saves the original draft only while revealed', async () => {
  const path = '/v1/projects/demo/file?path=config%2F.env';
  const original = 'SAMPLE="line one\nline two"';
  const saves = [];
  const { element, run } = createClient(async (method, url, body) => {
    if (method === 'POST') {
      assert.equal(url, '/v1/projects/demo/files');
      assert.equal(body.action, 'open_env');
      assert.equal(body.path, 'config/.env');
      return { path: 'config/.env' };
    }
    if (method === 'PUT') {
      assert.equal(url, path);
      saves.push(body.content);
      return {};
    }
    if (url === path) return { content: original };
    return { files: [{ name: '.env', path: 'config/.env', downloadable: false }] };
  });
  await run("loadFiles('config')");
  await element('btnOpenEnv').handlers.click();
  assert.equal(element('fileEditor').value, '');
  assert.equal(element('fileEditor').readOnly, true);
  assert.equal(element('fileList').children[0].children.some(child => child.download), false);
  await element('btnSaveFile').handlers.click();
  assert.deepEqual(saves, []);
  element('btnRevealEnv').handlers.click();
  assert.equal(element('fileEditor').value, original);
  element('fileEditor').value += '\nADDED=fixture';
  element('btnRevealEnv').handlers.click();
  assert.equal(element('fileEditor').value, '');
  element('btnRevealEnv').handlers.click();
  await element('btnSaveFile').handlers.click();
  assert.deepEqual(saves, [original + '\nADDED=fixture']);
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

test('Coolify chat check preserves the draft and links an app from the report', async () => {
  const { element, run } = createClient(async (method, path, body) => {
    assert.equal(method, 'POST');
    assert.equal(body.project, 'demo');
    if (path === '/v1/tasks') {
      assert.equal(body.prompt, '/coolify');
      assert.equal(body.mode, 'plan');
      assert.equal(body.use_worktree, false);
      return { id: 'coolify-turn' };
    }
    if (path === '/v1/coolify/overview') {
      assert.equal(body.url, undefined);
      assert.equal(body.token, undefined);
      return { apps: [{ uuid: 'fixture-app', name: 'Fixture', git_branch: 'staging' }] };
    }
    assert.equal(path, '/v1/coolify/link');
    assert.equal(body.app_uuid, 'fixture-app');
    return { linked: true };
  });
  element('promptInput').value = 'Keep this draft';
  await element('btnCheckCoolify').handlers.click();
  assert.equal(element('promptInput').value, 'Keep this draft');
  run("state.events = [{ kind: 'coolify_report', message: 'This project has no linked app.' }]; renderChat()");
  const report = element('chatFeed').children[0];
  assert.equal(report.children[0].children[0].children[1].textContent, 'Coolify');
  await report.children[2].handlers.click();
  assert.equal(element('dlgCoolify').open, true);
  assert.equal(element('coolifyLinkActions').hidden, false);
  element('coolifyAppChoice').value = 'fixture-app';
  element('coolifyAppChoice').handlers.change();
  assert.equal(element('btnLinkCoolify').disabled, false);
  await element('btnLinkCoolify').handlers.click();
  assert.equal(element('btnLinkCoolify').disabled, true);
});

test('reopening a finished conversation loads messages beyond the first event page', async () => {
  const pagesRequested = [];
  const { run } = createClient(async (_method, path) => {
    switch (path) {
      case '/v1/tasks/long-chat':
        return { id: 'long-chat', project: 'demo', status: 'FAILED' };
      case '/v1/tasks/long-chat/events?after=0':
        pagesRequested.push(0);
        return { events: [{ seq: 120, kind: 'user', message: 'Earlier message' }], has_more: true };
      case '/v1/tasks/long-chat/events?after=120':
        pagesRequested.push(120);
        return { events: [{ seq: 121, kind: 'user', message: 'Latest message' }], has_more: false };
      case '/v1/tasks/long-chat/approvals':
        return { approvals: [] };
      default:
        assert.fail(`Unexpected request ${path}`);
    }
  });
  await run("state.selectedTask = 'long-chat'; loadSelectedTask(true)");
  assert.deepEqual(pagesRequested, [0, 120]);
  assert.equal(run('state.events.at(-1).message'), 'Latest message');
  assert.equal(run('state.afterSeq'), 121);
});

test('a delayed Coolify report cannot populate another project’s chat', async () => {
  let finishEvents;
  const delayedEvents = new Promise(resolve => { finishEvents = resolve; });
  let requestEvents;
  const eventsRequested = new Promise(resolve => { requestEvents = resolve; });
  const { element, run } = createClient(async (_method, path) => {
    if (path.endsWith('/events?after=0')) {
      requestEvents();
      return delayedEvents;
    }
    assert.equal(path, '/v1/tasks/old-report');
    return { id: 'old-report', project: 'demo', status: 'COMPLETED' };
  });
  const pending = run("state.selectedTask = 'old-report'; loadSelectedTask(true)");
  await eventsRequested;
  await run("state.selectedProject = 'otro'; state.selectedTask = ''; loadSelectedTask(true)");
  finishEvents({ events: [{ seq: 1, kind: 'coolify_report', message: 'Wrong project' }] });
  await pending;
  assert.equal(run('state.events.length'), 0);
  assert.equal(element('chatFeed').children[0].children[0].textContent, "Hi, what's your plan for otro?");
});

test('the approval inbox resolves the request’s task instead of the selected chat', async () => {
  let pending = true;
  const { element } = createClient(async (method, path, body) => {
    if (method === 'POST') {
      assert.equal(path, '/v1/tasks/other-task/approvals/request-1');
      assert.equal(body.decision, 'deny');
      pending = false;
      return { status: 'DENIED' };
    }
    assert.equal(path, '/v1/approvals/pending');
    return { approvals: pending ? [{
      id: 'request-1', task_id: 'other-task', type: 'command_execution',
      project: 'other-project', target: 'fixture command', status: 'PENDING',
    }] : [] };
  });
  await element('btnApprovalsInbox').handlers.click();
  const [details, actions] = element('approvalInboxList').children[0].children;
  assert.equal(details.children[0].textContent, 'other-project · command execution');
  assert.equal(details.children.at(-1).textContent, 'fixture command');
  await actions.children[0].handlers.click();
  assert.equal(element('approvalInboxStatus').textContent, 'No pending approvals.');
});

test('Settings discards late instructions from a previously selected project', async () => {
  let completeFirst;
  const first = new Promise((resolve) => { completeFirst = resolve; });
  const { element, run } = createClient(async (method, path) => {
    assert.equal(method, 'GET');
    if (path === '/v1/projects/demo/instructions') return first;
    assert.equal(path, '/v1/projects/next/instructions');
    return { content: 'Current project instructions' };
  });

  const editor = element('settingsInstructionsEditor');
  const save = element('btnSettingsSaveInstructions');
  run("state.view = 'settings'");
  const waiting = run("loadSettingsSection('projects')");
  assert.equal(save.disabled, true);
  await run("state.selectedProject = 'next'; loadSettingsSection('projects')");
  completeFirst({ content: 'Old instructions' });
  await waiting;

  assert.equal(editor.value, 'Current project instructions');
  assert.equal(editor.dataset.project, 'next');
  assert.equal(save.disabled, false);
});

test('chat Markdown tables keep empty cells aligned and render inline emphasis', () => {
  const { run, element } = createClient(async () => ({}));
  run(String.raw`
    renderMarkdownInto($('table-fixture'), [
      '| Item | Comment | Status |',
      '| --- | --- | --- |',
      '| 1 | | **ผ่าน** |',
    ].join('\n'));
  `);
  const [wrapper] = element('table-fixture').children;
  const [, body] = wrapper.children[0].children;
  const cells = body.children[0].children;
  assert.equal(cells.length, 3);
  assert.equal(cells[0].children[0].text, '1');
  assert.equal(cells[1].children.length, 0);
  assert.equal(cells[2].children[0].textContent, 'ผ่าน');
});
