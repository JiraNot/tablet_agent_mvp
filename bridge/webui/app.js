const $ = (id) => document.getElementById(id);

const state = {
  token: localStorage.getItem('omnidev_token') || '',
  authMode: 'device',
  authAccount: '',
  theme: localStorage.getItem('omnidev_theme') || 'light',
  projects: [],
  tasks: [],
  archivedTasks: [],
  showArchived: false,
  agents: [],
  skills: [],
  selectedProject: localStorage.getItem('omnidev_project') || '',
  selectedRepository: '',
  repositoryProject: '',
  view: 'chat',
  selectedTask: localStorage.getItem('omnidev_task') || '',
  activeTaskObj: null,
  taskLoadRequest: 0,
  events: [],
  afterSeq: 0,
  fileDir: '.',
  editingFile: '',
  envDraft: '',
  fileListRequest: 0,
  fileReadRequest: 0,
  pendingAttachments: [],
  uploadsInProgress: 0,
  sendingPrompt: false,
  termSeq: 0,
  pollTimer: null,
  termTimer: null,
  eventSource: null,
};

document.documentElement.dataset.theme = state.theme;

const chatDrafts = new Map();
const chatDraftKey = (project = state.selectedProject, task = state.selectedTask) =>
  'omnidev_draft:' + JSON.stringify(state.authMode !== 'device' ? [state.authAccount, project, task] : [project, task]);

function readChatDraft(key) {
  if (chatDrafts.has(key)) return chatDrafts.get(key);
  try { return localStorage.getItem(key) || ''; } catch { return ''; }
}

function storeChatDraft(key, value) {
  chatDrafts.set(key, value);
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch { /* Storage can be unavailable in private browsing. */ }
}

let displayedDraftKey;
function syncChatDraft() {
  const key = chatDraftKey();
  if (key === displayedDraftKey) return;
  displayedDraftKey = key;
  $('promptInput').value = readChatDraft(key);
}

function setChatDraft(value) {
  const key = chatDraftKey();
  displayedDraftKey = key;
  $('promptInput').value = value;
  storeChatDraft(key, value);
}

function showToast(msg) {
  const el = $('toast');
  if (!el) return;
  el.textContent = `${msg}  ✕`;
  el.hidden = false;
  el.onclick = () => { el.hidden = true; clearTimeout(showToast._t); };
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => { el.hidden = true; }, 3500);
}

async function safeRun(fn) {
  try {
    await fn();
  } catch (err) {
    showToast(err?.message || String(err));
  }
}

async function api(method, path, body = null) {
  const headers = { Accept: 'application/json' };
  if (state.token && state.authMode === 'device') headers.Authorization = `Bearer ${state.token}`;
  if (body !== null) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, {
    method,
    headers,
    body: body === null ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) {
    if (state.authMode !== 'device') showAccount(false);
    else openTokenDialog();
    throw new Error(data.error || 'Unauthorized');
  }
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function openTokenDialog() {
  $('tokenInput').value = state.token;
  const dlg = $('dlgToken');
  if (!dlg.open) dlg.showModal();
}

async function showAccount(authenticated) {
  const dialog = $('dlgAccount');
  if (!dialog.open) dialog.showModal();
  const pairing = state.authMode === 'pairing';
  $('accountSignIn').hidden = authenticated || pairing;
  $('accountPairForm').hidden = authenticated || !pairing;
  $('accountPairAdd').hidden = !authenticated || !pairing;
  clearPairingCode();
  $('accountSignOut').hidden = !authenticated;
  $('accountGitHub').hidden = true;
  dialog.querySelector('[data-close="dlgAccount"]').hidden = !authenticated;
  const list = $('accountSessions');
  list.textContent = '';
  if (!authenticated) return;
  const [sessions, github] = await Promise.all([
    api('GET', '/v1/auth/sessions'),
    api('GET', '/v1/auth/github'),
  ]);
  $('accountGitHub').hidden = !github.connect_url;
  if (github.connect_url) {
    $('accountGitHub').href = github.connect_url;
    $('accountGitHub').hidden = false;
  }
  for (const session of sessions.sessions || []) {
    const row = document.createElement('div');
    const name = document.createElement('span');
    name.textContent = `${session.client === 'android' ? 'Android' : 'Browser'} · ${new Date(session.created * 1000).toLocaleString()}`;
    row.append(name);
    if (!session.current) {
      const revoke = document.createElement('button');
      revoke.type = 'button';
      revoke.className = 'ghost-btn';
      revoke.textContent = 'Sign out this device';
      revoke.addEventListener('click', () => safeRun(async () => {
        await api('DELETE', `/v1/auth/sessions/${encodeURIComponent(session.id)}`);
        await showAccount(true);
      }));
      row.append(revoke);
    }
    list.append(row);
  }
}

$('dlgAccount').addEventListener('cancel', (event) => {
  if (!$('accountSignIn').hidden || !$('accountPairForm').hidden) event.preventDefault();
});

let pairingTimer;
function clearPairingCode() {
  clearTimeout(pairingTimer);
  $('accountPairCode').textContent = '';
  $('accountPairCode').hidden = true;
}

$('dlgAccount').addEventListener('close', () => {
  $('accountPairInput').value = '';
  clearPairingCode();
});
$('accountPairForm').addEventListener('submit', (event) => {
  event.preventDefault();
  return safeRun(async () => {
    const input = $('accountPairInput');
    const code = input.value;
    input.value = '';
    await api('POST', '/v1/auth/pairing/redeem', { code, client: 'web' });
    window.location.assign('/');
  });
});
$('accountPairAdd').addEventListener('click', () => safeRun(async () => {
  clearPairingCode();
  const grant = await api('POST', '/v1/auth/pairing/code');
  if (!$('dlgAccount').open || $('accountPairAdd').hidden) return;
  $('accountPairCode').textContent = `${grant.code} · Expires in 5 minutes`;
  $('accountPairCode').hidden = false;
  pairingTimer = setTimeout(clearPairingCode, grant.expires_in * 1000);
}));

$('accountSignOut').addEventListener('click', () => safeRun(async () => {
  await api('POST', '/v1/auth/logout');
  window.location.assign('/');
}));

function closeSidebarMobile() {
  $('appShell').classList.remove('sidebar-open-mobile');
  $('sidebarBackdrop').hidden = true;
  $('btnToggleSidebar').setAttribute('aria-expanded', String(window.innerWidth > 860 && !$('appShell').classList.contains('sidebar-collapsed')));
}

$('btnToggleSidebar').addEventListener('click', () => {
  if (window.innerWidth <= 860) {
    const open = $('appShell').classList.toggle('sidebar-open-mobile');
    $('sidebarBackdrop').hidden = !open;
    $('btnToggleSidebar').setAttribute('aria-expanded', String(open));
  } else {
    const collapsed = $('appShell').classList.toggle('sidebar-collapsed');
    $('btnToggleSidebar').setAttribute('aria-expanded', String(!collapsed));
  }
});
$('sidebarBackdrop').addEventListener('click', closeSidebarMobile);
window.matchMedia?.('(max-width: 860px)').addEventListener('change', closeSidebarMobile);

$('btnTheme').addEventListener('click', () => {
  state.theme = state.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = state.theme;
  localStorage.setItem('omnidev_theme', state.theme);
});

document.querySelectorAll('[data-close]').forEach((btn) => {
  btn.addEventListener('click', () => $(btn.dataset.close)?.close());
});
$('btnCloseToken').addEventListener('click', () => $('dlgToken').close());
$('btnToken').addEventListener('click', () => safeRun(async () => {
  if (state.authMode === 'device') return openTokenDialog();
  const status = await api('GET', '/v1/auth/status');
  await showAccount(status.authenticated);
}));

$('tokenForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  state.token = $('tokenInput').value.trim();
  localStorage.setItem('omnidev_token', state.token);
  $('dlgToken').close();
  await bootstrap();
});

document.querySelectorAll('.topbar-nav [data-view]').forEach((btn) => {
  btn.addEventListener('click', () => switchView(btn.dataset.view));
});

function bindActionPopover(trigger, panel) {
  trigger.popoverTargetElement = panel;
  panel.addEventListener('beforetoggle', (event) => {
    const open = event.newState === 'open';
    trigger.setAttribute('aria-expanded', String(open));
    if (!open) return;
    const anchor = trigger.getBoundingClientRect();
    const above = anchor.top - 14;
    const below = window.innerHeight - anchor.bottom - 14;
    const openAbove = below < 160 && above > below;
    panel.style.right = `${Math.max(8, window.innerWidth - anchor.right)}px`;
    panel.style.maxWidth = `${Math.max(0, anchor.right - 8)}px`;
    panel.style.maxHeight = `${Math.max(0, openAbove ? above : below)}px`;
    panel.style.top = openAbove ? 'auto' : `${anchor.bottom + 6}px`;
    panel.style.bottom = openAbove ? `${window.innerHeight - anchor.top + 6}px` : 'auto';
  });
}

const workspaceTools = $('workspaceTools');
bindActionPopover($('btnWorkspaceTools'), workspaceTools);
workspaceTools.addEventListener('click', event => {
  if (event.target.closest('button')) workspaceTools.hidePopover();
});

async function switchView(view) {
  if (state.view === 'files' && view !== 'files' && isEnvFile(state.editingFile) && !$('fileEditor').readOnly) {
    setEnvironmentVisibility(false);
  }
  if (state.view === 'preview' && view !== 'preview') clearChatPreview();
  state.view = view;
  $('appShell').classList.toggle('settings-open', view === 'settings');
  const main = $('mainContent');
  if (main.classList.contains('split-mode') && view !== 'chat' && view !== 'preview' && view !== 'settings') {
    main.classList.remove('split-mode');
    const splitBtn = $('btnSplitView');
    if (splitBtn) { splitBtn.classList.remove('active'); splitBtn.setAttribute('aria-pressed', 'false'); }
  }
  document.querySelectorAll('.topbar-nav [data-view]').forEach((b) => {
    const active = b.dataset.view === view;
    b.classList.toggle('active', active);
    b.setAttribute(b.classList.contains('tab-btn') ? 'aria-selected' : 'aria-pressed', String(active));
  });
  document.querySelectorAll('.view-panel').forEach((p) => {
    p.classList.toggle('active', p.id === `view-${view}`);
  });
  if (view === 'files') await loadFiles(state.fileDir);
  if (view === 'git') await loadGit();
  if (view === 'preview') await loadPreview();
  if (view === 'terminal') await pollTerminal();
  if (view === 'docker') await loadDocker();
}

$('btnSplitView').addEventListener('click', () => safeRun(async () => {
  const main = $('mainContent');
  const next = !main.classList.contains('split-mode');
  main.classList.toggle('split-mode', next);
  $('btnSplitView').classList.toggle('active', next);
  $('btnSplitView').setAttribute('aria-pressed', String(next));
  if (next) {
    await switchView('chat');
    main.classList.add('split-mode');
    await loadPreview();
  }
}));

async function bootstrap() {
  try {
    const h = await fetch('/health').then((r) => r.json()).catch(() => null);
    if (h?.ok) $('runtimeBadge').textContent = `Bridge Online (${h.runtime || 'server'})`;
    const auth = await fetch('/v1/auth/status').then((r) => r.json()).catch(() => null);
    state.authMode = ['oidc', 'pairing'].includes(auth?.mode) ? auth.mode : 'device';
    state.authAccount = auth?.account_id || '';
    $('btnToken').textContent = state.authMode !== 'device' ? 'Account' : 'Token';
    if (state.authMode !== 'device' && !auth.authenticated) {
      await showAccount(false);
      return;
    }
    const [projRes, agentRes] = await Promise.all([api('GET', '/v1/projects'), api('GET', '/v1/agents')]);
    await api('POST', '/v1/auth/session', {}).catch(() => {});
    state.projects = projRes.projects || [];
    state.agents = agentRes.agents || [];
    renderAgents();
    if (!state.selectedProject || !state.projects.some((p) => p.name === state.selectedProject)) {
      state.selectedProject = state.projects[0]?.name || '';
    }
    renderProjects();
    await loadProjectData();
    await safeRun(() => switchView(state.view));
  } catch (err) {
    showToast(err.message);
  }
}

function renderAgents() {
  const sel = $('agentSelect');
  const selected = sel.value;
  const model = $('modelSelect').value;
  sel.textContent = '';
  let firstAvail = '';
  for (const a of state.agents) {
    const id = a.name || a.id || '';
    const label = a.display_name || a.label || id;
    const avail = Boolean(a.available ?? a.installed);
    if (!firstAvail && avail) firstAvail = id;
    const opt = document.createElement('option');
    opt.value = id;
    opt.textContent = avail ? label : `${label} (not installed)`;
    sel.appendChild(opt);
  }
  const keep = state.agents.some(agent => (agent.name || agent.id) === selected && (agent.available ?? agent.installed));
  if (keep || firstAvail) sel.value = keep ? selected : firstAvail;
  updateModelsForAgent();
  const modelSelect = $('modelSelect');
  if (keep && [...modelSelect.options].some(option => option.value === model)) modelSelect.value = model;
}

function updateModelsForAgent() {
  const agent = state.agents.find((a) => (a.name || a.id) === $('agentSelect').value);
  const sel = $('modelSelect');
  sel.textContent = '';
  const def = document.createElement('option');
  def.value = '';
  def.textContent = 'default';
  sel.appendChild(def);
  for (const m of agent?.models || []) {
    const opt = document.createElement('option');
    opt.value = m;
    opt.textContent = m;
    sel.appendChild(opt);
  }
}
$('agentSelect').addEventListener('change', updateModelsForAgent);

function renderProjects() {
  renderAttachments();
  renderRepositories();
  $('projectCount').textContent = String(state.projects.length);
  const ul = $('projectList');
  ul.textContent = '';
  for (const p of state.projects) {
    const li = document.createElement('li');
    const row = document.createElement('div');
    row.className = 'row-actions';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'nav-item' + (p.name === state.selectedProject ? ' active' : '');
    btn.style.flex = '1';
    const left = document.createElement('span');
    left.textContent = p.name;
    btn.appendChild(left);
    btn.addEventListener('click', async () => {
      state.selectedProject = p.name;
      localStorage.setItem('omnidev_project', p.name);
      state.selectedTask = '';
      syncChatDraft();
      renderProjects();
      await loadProjectData();
      await safeRun(() => switchView(state.view));
      closeSidebarMobile();
    });
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'ghost-btn small';
    delBtn.setAttribute('aria-label', `Delete ${p.name}`);
    delBtn.textContent = '✕';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Delete project "${p.name}"?`)) return;
      await api('DELETE', `/v1/projects/${encodeURIComponent(p.name)}`);
      if (state.selectedProject === p.name) state.selectedProject = '';
      await bootstrap();
    });
    row.append(btn, delBtn);
    li.appendChild(row);
    ul.appendChild(li);
  }
}

function renderRepositories() {
  const repos = state.projects.find((project) => project.name === state.selectedProject)?.repositories || [];
  const projectChanged = state.repositoryProject !== state.selectedProject;
  const repository = !projectChanged && repos.includes(state.selectedRepository)
    ? state.selectedRepository
    : repos[0] || '';
  if (projectChanged) {
    renderPlanActions(null);
    state.showArchived = false;
    state.archivedTasks = [];
    state.fileDir = '.';
    state.fileListRequest += 1;
    $('fileList').textContent = '';
    $('filesPathLabel').textContent = '.';
    clearFileEditor();
  }
  if (projectChanged || repository !== state.selectedRepository) {
    state.repositoryProject = state.selectedProject;
    state.selectedRepository = repository;
    resetRepositoryTools();
  }
  const select = $('repositorySelect');
  select.textContent = '';
  for (const repo of repos) {
    const option = document.createElement('option');
    option.value = option.textContent = repo;
    select.appendChild(option);
  }
  select.value = state.selectedRepository;
  $('repositoryPicker').hidden = !repos.length;
  $('worktreeCheck').disabled = repos.length > 0;
  if (repos.length) $('worktreeCheck').checked = false;
}

function repositoryToolRoot() {
  const root = `/v1/projects/${encodeURIComponent(state.selectedProject)}`;
  return state.selectedRepository ? `${root}/repos/${encodeURIComponent(state.selectedRepository)}` : root;
}

function resetRepositoryTools() {
  clearChatPreview();
  clearTimeout(state.termTimer);
  state.termSeq = 0;
  $('terminalOutput').textContent = '';
  $('terminalCmd').value = '';
  $('gitStatusBox').textContent = '';
  $('gitDiffBox').textContent = '';
  $('gitCommitMsg').value = '';
  $('gitBranchSelect').textContent = '';
  $('gitBranchLabel').textContent = '';
  applyPreviewControlState(false, '', 'Preview stopped', '');
}

$('repositorySelect').addEventListener('change', () => safeRun(async () => {
  state.selectedRepository = $('repositorySelect').value;
  resetRepositoryTools();
  await switchView(state.view);
}));

async function loadProjectData() {
  const project = state.selectedProject;
  if (!project) {
    state.tasks = [];
    renderTasks();
    renderChat();
    return;
  }
  const [tasksRes, skillsRes] = await Promise.all([
    api('GET', `/v1/tasks?project=${encodeURIComponent(project)}`),
    api('GET', `/v1/skills?project=${encodeURIComponent(project)}`),
  ]);
  if (project !== state.selectedProject) return;
  state.tasks = tasksRes.tasks || [];
  state.skills = skillsRes.skills || [];
  if (!state.selectedTask || !state.tasks.some((t) => t.id === state.selectedTask)) {
    state.selectedTask = state.tasks[0]?.id || '';
  }
  renderTasks();
  await loadSelectedTask(true);
}

let archivedRequest = 0;
async function loadArchivedConversations() {
  const project = state.selectedProject;
  const request = ++archivedRequest;
  state.archivedTasks = [];
  renderTasks();
  if (!project) return;
  const response = await api('GET', `/v1/tasks?project=${encodeURIComponent(project)}&archived=true`);
  if (project !== state.selectedProject || !state.showArchived || request !== archivedRequest) return;
  state.archivedTasks = response.tasks || [];
  renderTasks();
}

$('btnArchivedConversations').addEventListener('click', () => safeRun(async () => {
  state.showArchived = !state.showArchived;
  if (state.showArchived) await loadArchivedConversations();
  else renderTasks();
}));

async function updateConversation(project, taskId, action) {
  if (project !== state.selectedProject) return;
  const path = `/v1/tasks/${encodeURIComponent(taskId)}`;
  if (action === 'delete') {
    if (!confirm('Permanently delete this conversation and its history?')) return;
    await api('DELETE', path);
  } else {
    await api('POST', path + '/archive', { archived: action === 'archive' });
  }
  if (project !== state.selectedProject) return;
  if (state.showArchived) await loadArchivedConversations();
  await loadProjectData();
}

function renderTasks() {
  const project = state.selectedProject;
  const archived = state.showArchived;
  const tasks = archived ? state.archivedTasks : state.tasks;
  $('btnArchivedConversations').setAttribute('aria-pressed', String(archived));
  $('btnArchivedConversations').textContent = archived ? 'Back to conversations' : 'Archived conversations';
  $('taskCount').textContent = String(tasks.length);
  const ul = $('taskList');
  ul.textContent = '';
  for (const t of tasks) {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.disabled = archived;
    btn.className = 'nav-item' + (t.id === state.selectedTask ? ' active' : '');
    const wrap = document.createElement('div');
    const title = document.createElement('div');
    title.textContent = (t.prompt || t.id).slice(0, 38);
    const sub = document.createElement('span');
    sub.className = 'nav-item-sub';
    sub.textContent = `${t.agent || 'codex'} · ${t.status} · ${(t.mode || 'build').toUpperCase()}`;
    wrap.append(title, sub);
    btn.appendChild(wrap);
    btn.addEventListener('click', async () => {
      state.selectedTask = t.id;
      localStorage.setItem('omnidev_task', t.id);
      renderTasks();
      await loadSelectedTask(true);
      closeSidebarMobile();
    });
    li.appendChild(btn);
    if (['PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED', 'CANCELLED', 'BLOCKED_SETUP', 'INTERRUPTED'].includes(t.status)) {
      li.classList.add('conversation-row');
      const trigger = document.createElement('button');
      trigger.type = 'button';
      trigger.className = 'conversation-more';
      trigger.textContent = '⋯';
      trigger.setAttribute('aria-label', `Actions for ${title.textContent}`);
      trigger.setAttribute('aria-expanded', 'false');
      const actions = document.createElement('div');
      actions.className = 'action-popover conversation-actions';
      actions.setAttribute('popover', 'auto');
      bindActionPopover(trigger, actions);
      for (const [label, value] of [
        archived ? ['Restore', 'restore'] : ['Archive', 'archive'], ['Delete', 'delete'],
      ]) {
        const option = document.createElement('button');
        option.type = 'button';
        option.className = value === 'delete' ? 'nav-item danger-text' : 'nav-item';
        option.textContent = label;
        option.addEventListener('click', () => safeRun(async () => {
          actions.hidePopover();
          trigger.disabled = true;
          try { await updateConversation(project, t.id, value); }
          finally { trigger.disabled = false; trigger.focus(); }
        }));
        actions.appendChild(option);
      }
      li.append(trigger, actions);
    }
    ul.appendChild(li);
  }
}

$('btnNewSession').addEventListener('click', () => {
  state.showArchived = false;
  state.selectedTask = '';
  renderTasks();
  safeRun(() => loadSelectedTask(true));
  $('promptInput').focus();
});

function selectedPlan(task = state.activeTaskObj) {
  return Boolean(task && task.id === state.selectedTask && task.project === state.selectedProject
    && task.mode === 'plan' && task.status === 'PLANNED' && !state.sendingPrompt);
}

function renderPlanActions(task = state.activeTaskObj) {
  const show = selectedPlan(task);
  const artifact = show ? [...state.events].reverse().find((event) => event.kind === 'plan.artifact') : null;
  const path = artifact?.message || '';
  $('planReadyBar').hidden = !show;
  $('planArtifactPath').textContent = show ? path || 'Review plan and proceed to Build' : '';
  $('btnViewPlanArtifact').hidden = !path;
  $('btnViewPlanArtifact').dataset.path = path;
}

async function loadSelectedTask(reset = false) {
  syncChatDraft();
  const request = ++state.taskLoadRequest;
  const id = state.selectedTask;
  const project = state.selectedProject;
  const isCurrent = () => request === state.taskLoadRequest && id === state.selectedTask && project === state.selectedProject;
  if (reset) {
    state.events = [];
    state.afterSeq = 0;
    state.activeTaskObj = null;
    renderPlanActions(null);
  }
  clearTimeout(state.pollTimer);
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (reset || !id) renderApprovals([]);
  if (!id) {
    state.activeTaskObj = null;
    $('activeTaskTitle').textContent = 'New Session';
    $('activeTaskSub').textContent = state.selectedProject || 'No project selected';
    $('taskStatusBanner').hidden = true;
    renderPlanActions(null);
    renderChat();
    return;
  }
  const task = await api('GET', `/v1/tasks/${encodeURIComponent(id)}`);
  if (!isCurrent() || task.project !== project) return;
  state.activeTaskObj = task;
  renderPlanActions(task);
  $('activeTaskTitle').textContent = (task.prompt || task.id).slice(0, 64);
  $('activeTaskSub').textContent = `${task.project} · ${task.agent || 'codex'} · ${task.id.slice(0, 8)}`;

  const st = task.status || '';
  const active = ['QUEUED', 'PLANNING', 'EXECUTING', 'VERIFYING', 'REPAIRING', 'WAITING_APPROVAL'].includes(st);
  $('taskStatusBanner').hidden = false;
  const badge = $('taskStatusBadge');
  badge.textContent = st;
  badge.className = 'status-badge ' + (
    st === 'COMPLETED' || st === 'PLANNED' ? 'ok' :
    st === 'NEEDS_VERIFICATION' || st === 'WAITING_APPROVAL' ? 'warn' :
    st === 'FAILED' || st === 'CANCELLED' || st === 'INTERRUPTED' ? 'err' : 'run'
  );
  $('btnCancelTask').hidden = !active;

  let page;
  do {
    page = await api('GET', `/v1/tasks/${encodeURIComponent(id)}/events?after=${state.afterSeq}`);
    if (!isCurrent()) return;
    for (const ev of page.events || []) {
      state.events.push(ev);
      state.afterSeq = Math.max(state.afterSeq, Number(ev.seq || 0));
    }
  } while (page.has_more);

  const statusText = st === 'NEEDS_VERIFICATION'
    ? 'Done · Manual verification needed'
    : (task.verify_summary || (active ? `Running (${st.toLowerCase()})…` : `Status: ${st}`));
  $('taskStatusText').textContent = waitingForQuestion()
    ? 'Waiting for your answer'
    : (task.verification ? `${statusText} — ${task.verification}` : statusText);
  renderPlanActions(task);

  const appr = await api('GET', `/v1/tasks/${encodeURIComponent(id)}/approvals`);
  if (!isCurrent()) return;
  renderApprovals(appr.approvals || []);
  renderChat();

  if (active) {
    startTaskStream(id);
  } else if (task.queued_count && ['PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED'].includes(st)
      && !['user.question', 'browser.request', 'preview.handoff'].includes(latestChatInteraction()?.kind)) {
    state.pollTimer = setTimeout(() => loadSelectedTask(false).catch(() => {}), 1500);
  }
}

function isServerPreviewHint(text) {
  return /preview|localhost:\d+|127\.0\.0\.1:\d+|serving http|vite\s+v|uvicorn|dev server|http:\/\/0\.0\.0\.0:\d+/i.test(String(text || ''));
}

function startTaskStream(tid) {
  if (typeof EventSource === 'undefined') {
    state.pollTimer = setTimeout(() => loadSelectedTask(false).catch(() => {}), 1500);
    return;
  }
  const es = new EventSource(`/v1/tasks/${encodeURIComponent(tid)}/stream?after=${state.afterSeq}`);
  state.eventSource = es;
  const isCurrent = () => state.eventSource === es && state.selectedTask === tid;
  es.addEventListener('task_event', (msg) => {
    if (!isCurrent()) return;
    try {
      const ev = JSON.parse(msg.data);
      const seq = Number(ev.seq || 0);
      if (seq > state.afterSeq) {
        state.events.push(ev);
        state.afterSeq = seq;
        if (ev.kind === 'approval' || ev.kind === 'approval_resolved') {
          api('GET', `/v1/tasks/${encodeURIComponent(tid)}/approvals`).then((r) => {
            if (isCurrent()) renderApprovals(r.approvals || []);
          }).catch(() => {});
        }
        if (isServerPreviewHint(ev.message)) {
          setTimeout(() => maybeAutoOpenPreview(false).catch(() => {}), 700);
        }
        renderChat();
      }
    } catch { /* ignore */ }
  });
  es.addEventListener('task_status', (msg) => {
    if (!isCurrent()) return;
    es.close();
    if (state.eventSource === es) state.eventSource = null;
    loadSelectedTask(false).catch(() => {});
    syncWorkspaceLists().catch(() => {});
    setTimeout(() => maybeAutoOpenPreview(true).catch(() => {}), 600);
  });
  es.onerror = () => {
    if (!isCurrent()) return;
    es.close();
    if (state.eventSource === es) state.eventSource = null;
    state.pollTimer = setTimeout(() => loadSelectedTask(false).catch(() => {}), 1800);
  };
}

function renderApprovals(list) {
  const bar = $('approvalsBar');
  const pending = list.filter((a) => a.status === 'PENDING');
  bar.textContent = '';
  bar.hidden = pending.length === 0;
  for (const approval of pending) bar.appendChild(approvalCard(approval));
}

const decidingApprovals = new Set();
function approvalCard(approval) {
  const taskId = approval.task_id;
  const row = document.createElement('div');
  row.className = 'approval-card';
  const details = document.createElement('div');
  const heading = document.createElement('strong');
  const label = (approval.type || 'Approval required').replaceAll('_', ' ');
  heading.textContent = [approval.project, label].filter(Boolean).join(' · ');
  details.appendChild(heading);
  if (approval.project) {
    const meta = document.createElement('div');
    meta.className = 'muted';
    meta.textContent = [approval.agent, approval.mode].filter(Boolean).join(' · ');
    details.appendChild(meta);
  }
  const target = document.createElement('pre');
  target.className = 'approval-target';
  target.textContent = approval.target;
  target.tabIndex = 0;
  target.setAttribute('aria-label', 'Approval request details');
  details.appendChild(target);
  const actions = document.createElement('div');
  actions.className = 'row-actions';
  for (const decision of ['deny', 'allow']) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = decision === 'allow' ? 'primary-btn small' : 'danger-btn small';
    button.textContent = decision === 'allow' ? 'Allow' : 'Deny';
    button.disabled = !taskId || decidingApprovals.has(approval.id);
    button.addEventListener('click', () => resolveApproval(taskId, approval.id, decision, actions));
    actions.appendChild(button);
  }
  row.append(details, actions);
  return row;
}

async function resolveApproval(taskId, id, decision, actions) {
  if (decidingApprovals.has(id)) return;
  decidingApprovals.add(id);
  for (const button of actions.children) button.disabled = true;
  try {
    const result = await api('POST', `/v1/tasks/${encodeURIComponent(taskId)}/approvals/${encodeURIComponent(id)}`, { decision });
    showToast(result.status === 'ALLOWED' ? 'Request allowed.' : 'Request denied.');
  } catch (err) {
    showToast(err.message);
  } finally {
    decidingApprovals.delete(id);
    for (const button of actions.children) button.disabled = false;
    if ($('dlgApprovals').open) await loadApprovalInbox();
    if (state.selectedTask === taskId) await safeRun(() => loadSelectedTask(false));
  }
}

let approvalInboxRequest = 0;
async function loadApprovalInbox() {
  const request = ++approvalInboxRequest;
  const status = $('approvalInboxStatus');
  const list = $('approvalInboxList');
  status.textContent = 'Checking pending approvals…';
  try {
    const result = await api('GET', '/v1/approvals/pending');
    if (request !== approvalInboxRequest) return;
    list.textContent = '';
    for (const approval of result.approvals) list.appendChild(approvalCard(approval));
    status.textContent = result.approvals.length ? '' : 'No pending approvals.';
  } catch (err) {
    if (request !== approvalInboxRequest) return;
    list.textContent = '';
    status.textContent = err.message;
  }
}

$('btnApprovalsInbox').addEventListener('click', () => {
  $('dlgApprovals').showModal();
  return loadApprovalInbox();
});
$('btnRefreshApprovals').addEventListener('click', loadApprovalInbox);

$('btnCancelTask').addEventListener('click', async () => {
  if (!state.selectedTask) return;
  await api('POST', `/v1/tasks/${encodeURIComponent(state.selectedTask)}/cancel`, {});
  await loadSelectedTask(false);
});

function resolveWorkspaceRel(target) {
  let rel = String(target || '').trim();
  if (state.selectedProject) {
    const marker = `/workspaces/${state.selectedProject}/`;
    const idx = rel.indexOf(marker);
    if (idx !== -1) rel = rel.slice(idx + marker.length);
  }
  return rel.replace(/^\.\//, '');
}

function createWorkspaceDownload(project, path, label, className) {
  const link = document.createElement('a');
  const filename = path.split('/').pop();
  link.className = className;
  link.textContent = label;
  link.href = `/v1/projects/${encodeURIComponent(project)}/file/download?path=${encodeURIComponent(path)}`;
  link.download = filename;
  link.addEventListener('click', (event) => {
    if (state.authMode !== 'device' || !state.token) return;
    event.preventDefault();
    return safeRun(async () => {
      await api('POST', '/v1/auth/session', {});
      const download = document.createElement('a');
      download.href = link.href;
      download.download = filename;
      document.body.appendChild(download);
      download.click();
      download.remove();
    });
  });
  return link;
}

function workspaceApkPath(target) {
  if (!state.selectedProject || !/\.apk$/i.test(target)) return '';
  const path = resolveWorkspaceRel(target);
  return path.split('/').every(part => part && !['.', '..'].includes(part)) &&
    !/[\\:\u0000-\u001f]/.test(path) ? path : '';
}

function isImagePath(p) {
  return /\.(png|jpe?g|webp|gif|svg)(\?.*)?$/i.test(String(p || '').trim());
}

function buildImageUrl(target) {
  if (/^https?:\/\//i.test(target) || target.startsWith('data:image/')) return target;
  if (!state.selectedProject) return '';
  return `/v1/projects/${encodeURIComponent(state.selectedProject)}/raw?path=${encodeURIComponent(resolveWorkspaceRel(target))}`;
}

function createImageCard(alt, target) {
  const src = buildImageUrl(target);
  if (!src) return null;
  const card = document.createElement('div');
  card.className = 'chat-img-card';
  const img = document.createElement('img');
  img.src = src;
  img.alt = alt || 'Attachment';
  img.loading = 'lazy';
  img.addEventListener('click', () => {
    $('lightboxImg').src = src;
    $('dlgImageTitle').textContent = alt || resolveWorkspaceRel(target);
    $('dlgImage').showModal();
  });
  const cap = document.createElement('div');
  cap.className = 'chat-img-caption';
  cap.textContent = alt || resolveWorkspaceRel(target);
  card.append(img, cap);
  return card;
}

function appendInlineMarkdown(parent, line) {
  const re = /(\[Attached:\s*[^\]]+\]|!\[[^\]]*\]\([^)]+\)|\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|https?:\/\/[^\s)]+)/g;
  let last = 0;
  let m;
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) {
      parent.appendChild(document.createTextNode(line.slice(last, m.index)));
    }
    const tok = m[0];
    if (tok.startsWith('[Attached:')) {
      const path = tok.slice(10, -1).trim();
      if (isImagePath(path)) {
        const card = createImageCard(path.split('/').pop(), path);
        if (card) parent.appendChild(card);
      } else {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'file-link';
        btn.textContent = `📎 ${path.split('/').pop()}`;
        btn.addEventListener('click', () => safeRun(async () => { await switchView('files'); await openFile(resolveWorkspaceRel(path)); }));
        parent.appendChild(btn);
      }
    } else if (tok.startsWith('![')) {
      const im = /^!\[([^\]]*)\]\(([^)]+)\)$/.exec(tok);
      if (im) {
        const card = createImageCard(im[1], im[2]);
        if (card) parent.appendChild(card);
      }
    } else if (tok.startsWith('**') && tok.endsWith('**')) {
      const strong = document.createElement('strong');
      strong.textContent = tok.slice(2, -2);
      parent.appendChild(strong);
    } else if (tok.startsWith('`') && tok.endsWith('`')) {
      const code = document.createElement('code');
      code.className = 'inline-code';
      code.textContent = tok.slice(1, -1);
      parent.appendChild(code);
    } else if (/^https?:\/\//i.test(tok)) {
      const a = document.createElement('a');
      a.href = tok;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.className = 'md-link';
      a.textContent = tok;
      parent.appendChild(a);
    } else if (tok.startsWith('[')) {
      const lm = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(tok);
      if (lm) {
        const label = lm[1];
        const target = lm[2].trim();
        const apk = workspaceApkPath(target);
        if (/^https?:\/\//i.test(target)) {
          const a = document.createElement('a');
          a.href = target;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          a.className = 'md-link';
          a.textContent = label;
          parent.appendChild(a);
        } else if (isImagePath(target)) {
          const card = createImageCard(label, target);
          if (card) parent.appendChild(card);
        } else if (apk) {
          parent.appendChild(createWorkspaceDownload(state.selectedProject, apk, label, 'md-link'));
        } else {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'file-link';
          btn.title = target;
          btn.textContent = label;
          btn.addEventListener('click', () => safeRun(async () => {
            if (!state.selectedProject) return;
            await switchView('files');
            await openFile(resolveWorkspaceRel(target));
          }));
          parent.appendChild(btn);
        }
      } else {
        parent.appendChild(document.createTextNode(tok));
      }
    }
    last = re.lastIndex;
  }
  if (last < line.length) {
    parent.appendChild(document.createTextNode(line.slice(last)));
  }
}

function renderMarkdownInto(container, markdown) {
  const lines = String(markdown || '').split(/\r?\n/);
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const codeLines = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i++;
      }
      const wrap = document.createElement('div');
      wrap.className = 'code-block';
      const head = document.createElement('div');
      head.className = 'code-head';
      const lbl = document.createElement('span');
      lbl.textContent = lang || 'code';
      const cp = document.createElement('button');
      cp.type = 'button';
      cp.className = 'ghost-btn small';
      cp.textContent = 'Copy';
      const codeStr = codeLines.join('\n');
      cp.addEventListener('click', async () => {
        await navigator.clipboard?.writeText(codeStr);
        showToast('Copied code');
      });
      head.append(lbl, cp);
      const pre = document.createElement('pre');
      const codeEl = document.createElement('code');
      codeEl.textContent = codeStr;
      pre.appendChild(codeEl);
      wrap.append(head, pre);
      container.appendChild(wrap);
      i++;
      continue;
    }
    if (trimmed.startsWith('>')) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i++;
      }
      const alertBox = document.createElement('div');
      const first = quoteLines[0] || '';
      const isWarn = /\[!(WARNING|CAUTION)\]/i.test(first);
      alertBox.className = `md-alert${isWarn ? ' warn' : ''}`;
      for (const ql of quoteLines) {
        const p = document.createElement('p');
        p.className = 'md-p';
        appendInlineMarkdown(p, ql.replace(/^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*/i, '$1: '));
        alertBox.appendChild(p);
      }
      container.appendChild(alertBox);
      continue;
    }
    if (trimmed.startsWith('|') && trimmed.endsWith('|') && i + 1 < lines.length && lines[i + 1].trim().startsWith('|')) {
      const tableLines = [];
      while (i < lines.length && lines[i].trim().startsWith('|') && lines[i].trim().endsWith('|')) {
        tableLines.push(lines[i].trim());
        i++;
      }
      if (tableLines.length >= 2) {
        const wrap = document.createElement('div');
        wrap.className = 'md-table-wrap';
        const tbl = document.createElement('table');
        tbl.className = 'md-table';
        const thead = document.createElement('thead');
        const hr = document.createElement('tr');
        for (const h of tableLines[0].slice(1, -1).split('|').map((x) => x.trim())) {
          const th = document.createElement('th');
          appendInlineMarkdown(th, h);
          hr.appendChild(th);
        }
        thead.appendChild(hr);
        const tbody = document.createElement('tbody');
        for (let r = 2; r < tableLines.length; r++) {
          const tr = document.createElement('tr');
          for (const c of tableLines[r].slice(1, -1).split('|').map((x) => x.trim())) {
            const td = document.createElement('td');
            appendInlineMarkdown(td, c);
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        tbl.append(thead, tbody);
        wrap.appendChild(tbl);
        container.appendChild(wrap);
        continue;
      }
    }
    const hm = /^(#{1,3})\s+(.*)$/.exec(trimmed);
    if (hm) {
      const h = document.createElement(`h${hm[1].length + 1}`);
      h.className = 'md-heading';
      appendInlineMarkdown(h, hm[2]);
      container.appendChild(h);
      i++;
      continue;
    }
    if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
      const ul = document.createElement(/^\d+\./.test(trimmed) ? 'ol' : 'ul');
      ul.className = 'md-list';
      while (i < lines.length && (/^[-*]\s+/.test(lines[i].trim()) || /^\d+\.\s+/.test(lines[i].trim()))) {
        const li = document.createElement('li');
        appendInlineMarkdown(li, lines[i].trim().replace(/^([-*]|\d+\.)\s+/, ''));
        ul.appendChild(li);
        i++;
      }
      container.appendChild(ul);
      continue;
    }
    if (trimmed) {
      const p = document.createElement('p');
      p.className = 'md-p';
      appendInlineMarkdown(p, trimmed);
      container.appendChild(p);
    }
    i++;
  }
}

function latestChatInteraction() {
  return state.events.findLast(({kind}) =>
    ['browser.request', 'user.question', 'user', 'question.cancelled', 'preview.handoff', 'preview.dismissed'].includes(kind));
}

function waitingForQuestion() {
  return state.activeTaskObj?.status === 'NEEDS_VERIFICATION' && latestChatInteraction()?.kind === 'user.question';
}

function renderBrowserRequest(taskStatus) {
  const event = latestChatInteraction();
  const task = state.selectedTask;
  const project = state.selectedProject;
  if (!task || event?.kind !== 'browser.request') return null;
  let request;
  let url;
  try {
    request = JSON.parse(event.message);
    url = new URL(request.url);
    if (url.protocol !== 'https:' || url.host !== request.host || url.username || url.password || url.search || url.hash) return null;
  } catch {
    return null;
  }

  const card = document.createElement('section');
  card.className = 'msg-assistant-card browser-request';
  const title = document.createElement('strong');
  title.textContent = 'Action on website';
  const host = document.createElement('span');
  host.textContent = request.host;
  const detail = document.createElement('p');
  detail.textContent = 'Complete the website step, then return to continue. Your browser session stays on this device.';
  const buttons = document.createElement('div');
  buttons.className = 'browser-request-actions';
  const open = document.createElement('a');
  open.className = 'primary-btn';
  open.href = url.href;
  open.target = '_blank';
  open.rel = 'noopener noreferrer';
  open.textContent = 'Open website';
  const done = document.createElement('button');
  done.className = 'ghost-btn';
  done.type = 'button';
  done.textContent = 'Done · Continue';
  const ready = ['PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED', 'BLOCKED_SETUP'].includes(taskStatus);
  done.disabled = !ready;
  done.addEventListener('click', async () => {
    if (!ready || state.sendingPrompt || state.selectedTask !== task || state.selectedProject !== project) return;
    state.sendingPrompt = true;
    done.disabled = true;
    renderPlanActions();
    renderAttachments();
    try {
      const resumed = await api('POST', `/v1/tasks/${encodeURIComponent(task)}/browser/continue`, { request_seq: event.seq });
      if (state.selectedProject === project && state.selectedTask === task) {
        state.taskLoadRequest += 1;
        state.activeTaskObj = resumed;
        await loadProjectData();
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      state.sendingPrompt = false;
      done.disabled = !ready;
      renderPlanActions();
      renderAttachments();
    }
  });
  buttons.append(open, done);
  card.append(title, host, detail, buttons);
  return card;
}

let questionDraft;

function renderQuestion(taskStatus) {
  const event = latestChatInteraction();
  const task = state.selectedTask;
  const project = state.selectedProject;
  if (!task || event?.kind !== 'user.question' || taskStatus !== 'NEEDS_VERIFICATION') return null;
  let request;
  try {
    request = JSON.parse(event.message);
    if (!request?.question || !Array.isArray(request.options)) return null;
  } catch {
    return null;
  }

  const key = `${task}:${event.seq}`;
  if (questionDraft?.key !== key) questionDraft = { key, choice: null, answer: '' };
  const draft = questionDraft;
  const card = document.createElement('form');
  card.className = 'msg-assistant-card question-card';
  const options = document.createElement('fieldset');
  const legend = document.createElement('legend');
  legend.textContent = request.question;
  options.append(legend);
  const controls = document.createElement('div');
  controls.className = 'browser-request-actions';
  const send = document.createElement('button');
  send.className = 'primary-btn';
  send.type = 'submit';
  send.textContent = 'Send answer';
  const cancel = document.createElement('button');
  cancel.className = 'ghost-btn';
  cancel.type = 'button';
  cancel.textContent = 'Cancel question';
  const field = document.createElement('textarea');
  field.rows = 2;
  field.maxLength = 2000;
  field.value = draft.answer;
  const custom = document.createElement('label');
  custom.textContent = request.options.length ? 'Or write your own answer' : 'Your answer';
  custom.append(field);
  const update = () => {
    send.disabled = state.sendingPrompt || (draft.choice === null && !draft.answer.trim());
    cancel.disabled = state.sendingPrompt;
    options.disabled = state.sendingPrompt;
    field.disabled = state.sendingPrompt;
  };

  request.options.forEach((choice, index) => {
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'question-choice';
    radio.checked = draft.choice === index;
    const label = document.createElement('label');
    label.className = 'question-choice';
    const description = document.createElement('span');
    description.textContent = choice;
    if (request.recommended === index) {
      const reason = document.createElement('small');
      reason.textContent = request.reason ? `Recommended · ${request.reason}` : 'Recommended';
      description.append(reason);
    }
    radio.addEventListener('change', () => {
      draft.choice = index;
      draft.answer = field.value = '';
      update();
    });
    label.append(radio, description);
    options.append(label);
  });
  field.addEventListener('input', () => {
    draft.answer = field.value;
    draft.choice = null;
    options.querySelectorAll('input').forEach((radio) => { radio.checked = false; });
    update();
  });

  async function respond(decision) {
    if (state.sendingPrompt || state.selectedTask !== task || state.selectedProject !== project) return;
    state.sendingPrompt = true;
    update();
    try {
      const next = await api('POST', `/v1/tasks/${encodeURIComponent(task)}/question`,
        { request_seq: event.seq, ...decision });
      if (state.selectedTask === task && state.selectedProject === project) {
        state.taskLoadRequest += 1;
        state.activeTaskObj = next;
        await loadProjectData();
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      state.sendingPrompt = false;
      update();
      // A task refresh can replace the form while the response is in flight.
      const currentForm = $('chatFeed').querySelector('.question-card');
      if (currentForm && currentForm !== card) currentForm.dispatchEvent(new Event('question-ready'));
      renderAttachments();
    }
  }
  card.addEventListener('question-ready', update);
  card.addEventListener('submit', (e) => {
    e.preventDefault();
    if (!send.disabled) respond(draft.choice === null ? { answer: draft.answer.trim() } : { choice: draft.choice });
  });
  cancel.addEventListener('click', () => respond({ cancel: true }));
  controls.append(send, cancel);
  card.append(options, custom, controls);
  update();
  return card;
}

function renderChat() {
  const feed = $('chatFeed');
  updateSendButtons();
  feed.textContent = '';
  if (!state.events.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    const h2 = document.createElement('h2');
    h2.textContent = state.selectedProject ? `Hi, what's your plan for ${state.selectedProject}?` : "Hi, what's your plan for today?";
    const p = document.createElement('p');
    p.textContent = 'Send a prompt in Plan or Build mode, pick a quick preset below, or switch tabs for Files, Terminal, Git, Preview, and Docker.';
    empty.append(h2, p);

    const presets = [
      { title: '🧭 Architecture Plan', desc: 'Inspect codebase & propose step-by-step plan', mode: 'plan', prompt: 'Inspect this repository and outline a concise architecture and improvement plan.' },
      { title: '✨ Build Feature / UI', desc: 'Implement a new page, component, or endpoint', mode: 'build', prompt: 'Build a clean, responsive UI feature with verification tests: ' },
      { title: '🐛 Debug & Fix', desc: 'Find root cause and verify with tests', mode: 'build', prompt: 'Investigate the failing behavior or bug, fix the root cause, and run tests to verify.' },
      { title: '🧪 Write & Run Tests', desc: 'Add unit/integration tests and check coverage', mode: 'build', prompt: 'Add thorough unit and integration tests for the core modules and run the test suite.' },
      { title: '🔒 Security & Hygiene', desc: 'Audit secrets, inputs, auth & dependencies', mode: 'plan', prompt: 'Perform a security and code hygiene review of this project (secrets, input validation, auth) and list prioritized fixes.' },
      { title: '🚀 Docker & Deploy', desc: 'Check Dockerfile, build & Coolify readiness', mode: 'build', prompt: 'Review Dockerfile / compose configuration, verify production build readiness, and fix any issues.' },
    ];
    const grid = document.createElement('div');
    grid.className = 'presets-grid';
    for (const pr of presets) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'preset-card';
      const stEl = document.createElement('strong');
      stEl.textContent = pr.title;
      const spEl = document.createElement('span');
      spEl.textContent = pr.desc;
      btn.append(stEl, spEl);
      btn.addEventListener('click', () => {
        $('modeSelect').value = pr.mode;
        setChatDraft(pr.prompt);
        $('promptInput').focus();
      });
      grid.appendChild(btn);
    }
    empty.appendChild(grid);
    feed.appendChild(empty);
    return;
  }

  let traceGroup = [];
  const flushTrace = () => {
    if (!traceGroup.length) return;
    const toolCount = traceGroup.filter((e) => (e.kind || '').toLowerCase() === 'tool').length;
    const det = document.createElement('details');
    det.className = 'trace-details';
    const sum = document.createElement('summary');
    sum.textContent = toolCount > 0
      ? `Used ${toolCount} tool${toolCount > 1 ? 's' : ''} (${traceGroup.length} steps)`
      : `Session trace (${traceGroup.length} steps)`;
    const list = document.createElement('div');
    list.className = 'tool-steps-list';
    for (const e of traceGroup) {
      const row = document.createElement('div');
      row.className = 'tool-step-row';
      const badge = document.createElement('span');
      badge.className = 'tool-step-badge';
      badge.textContent = e.kind || 'step';
      const txt = document.createElement('span');
      txt.textContent = String(e.message || '').trim();
      row.append(badge, txt);
      list.appendChild(row);
    }
    det.append(sum, list);
    feed.appendChild(det);
    traceGroup = [];
  };

  // Update live progress strip for active tasks
  const strip = $('chatProgressStrip');
  const stName = (state.activeTaskObj?.status || '').toUpperCase();
  const isActive = ['QUEUED', 'PLANNING', 'EXECUTING', 'VERIFYING', 'REPAIRING'].includes(stName);
  if (strip) {
    if (isActive) {
      const toolSteps = state.events.filter((e) => (e.kind || '').toLowerCase() === 'tool').length;
      const lastEv = state.events[state.events.length - 1];
      const lastMsg = lastEv ? String(lastEv.message || '').replace(/\s+/g, ' ').slice(0, 90) : 'Working…';
      strip.textContent = '';
      const left = document.createElement('span');
      const strong = document.createElement('strong');
      strong.textContent = `${stName}`;
      left.append(strong, document.createTextNode(` · ${toolSteps} tool call${toolSteps === 1 ? '' : 's'} · ${lastMsg}`));
      strip.appendChild(left);
      strip.hidden = false;
    } else {
      strip.hidden = true;
    }
  }

  const agentName = state.activeTaskObj?.agent || $('agentSelect').value || 'codex';
  const agentTitle = agentName.charAt(0).toUpperCase() + agentName.slice(1);
  const agentInitial = agentTitle.charAt(0);
  const modeLabel = (state.activeTaskObj?.mode || $('modeSelect').value || 'build').toUpperCase();

  for (const ev of state.events) {
    const kind = (ev.kind || '').toLowerCase();
    const text = (ev.message || '').trim();
    if (!text) continue;
    if (kind === 'user' || kind === 'user_prompt') {
      flushTrace();
      const row = document.createElement('div');
      row.className = 'msg-row-user';
      const bubble = document.createElement('div');
      bubble.className = 'msg-user-bubble';
      const body = document.createElement('div');
      body.className = 'md-body';
      renderMarkdownInto(body, text);
      const meta = document.createElement('div');
      meta.className = 'msg-user-meta';
      meta.textContent = `${modeLabel} · ${agentName}`;
      bubble.append(body, meta);
      const av = document.createElement('div');
      av.className = 'avatar-badge avatar-user';
      av.textContent = 'U';
      row.append(bubble, av);
      feed.appendChild(row);
    } else if (['message', 'assistant_message', 'agent_message', 'result', 'error', 'verification', 'coolify_report'].includes(kind)) {
      flushTrace();
      const card = document.createElement('div');
      card.className = 'msg-assistant-card';
      const head = document.createElement('div');
      head.className = 'msg-assistant-head';
      const author = document.createElement('div');
      author.className = 'msg-author';
      const av = document.createElement('div');
      av.className = 'avatar-badge avatar-agent';
      av.textContent = kind === 'error' ? '!' : (kind === 'verification' ? '✓' : agentInitial);
      const lbl = document.createElement('span');
      lbl.textContent = kind === 'coolify_report' ? 'Coolify' : kind === 'error' ? 'Error' : (kind === 'verification' ? 'Verification' : agentTitle);
      author.append(av, lbl);
      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'ghost-btn small';
      copyBtn.textContent = 'Copy';
      copyBtn.title = 'Copy selected text or the full message';
      head.append(author, copyBtn);
      const body = document.createElement('div');
      body.className = `msg-assistant-body md-body${kind === 'error' ? ' msg-error' : ''}${kind === 'verification' ? ' msg-verify' : ''}`;
      const selectedText = () => {
        const selection = window.getSelection();
        return selection && body.contains(selection.anchorNode) && body.contains(selection.focusNode)
          ? selection.toString() : '';
      };
      copyBtn.addEventListener('pointerdown', (event) => {
        if (selectedText()) event.preventDefault();
      });
      copyBtn.addEventListener('click', () => safeRun(async () => {
        const portion = selectedText();
        if (!navigator.clipboard) return showToast('Use your browser’s Copy command');
        await navigator.clipboard.writeText(portion || text);
        showToast(portion ? 'Selection copied' : 'Message copied');
      }));
      if (kind === 'coolify_report') body.textContent = text;
      else renderMarkdownInto(body, text);
      card.append(head, body);
      if (kind === 'coolify_report') {
        const open = document.createElement('button');
        open.type = 'button';
        open.className = 'chip-btn';
        open.textContent = 'Open Coolify';
        open.addEventListener('click', openCoolifyDialog);
        card.appendChild(open);
      }
      feed.appendChild(card);
    } else if (kind === 'preview.link') {
      flushTrace();
      const link = previewLinkCard(ev, state.selectedTask);
      if (link) feed.appendChild(link);
    } else if (kind === 'browser.request' || kind === 'preview.handoff' || kind === 'preview.dismissed') {
      flushTrace();
    } else if (kind === 'user.question' || kind === 'question.cancelled') {
      flushTrace();
      if (kind === 'question.cancelled') {
        const status = document.createElement('p');
        status.className = 'muted';
        status.textContent = text;
        feed.append(status);
      }
    } else if (kind === 'thought' || kind === 'reasoning') {
      flushTrace();
      const det = document.createElement('details');
      det.className = 'trace-details';
      const sum = document.createElement('summary');
      sum.textContent = 'Reasoning / Thought';
      const pre = document.createElement('pre');
      pre.textContent = text;
      det.append(sum, pre);
      feed.appendChild(det);
    } else {
      traceGroup.push(ev);
    }
  }
  flushTrace();
  const browserRequest = renderBrowserRequest(stName);
  if (browserRequest) feed.appendChild(browserRequest);
  const sharedPreview = sharedPreviewCard();
  if (sharedPreview) feed.appendChild(sharedPreview);
  const question = renderQuestion(stName);
  if (question) feed.appendChild(question);
  if (!isActive && state.selectedProject && ['COMPLETED', 'NEEDS_VERIFICATION', 'FAILED'].includes(stName)) {
    appendInlineModifiedFilesCard(feed).catch(() => {});
  }
  feed.scrollTop = feed.scrollHeight;
}

let inlineDiffCacheKey = '';
let inlineDiffCacheFiles = [];
async function appendInlineModifiedFilesCard(feed) {
  const proj = state.selectedProject;
  if (!proj) return;
  const root = repositoryToolRoot();
  const folder = state.selectedRepository;
  const key = `${root}:${state.selectedTask}:${state.afterSeq}`;
  let files = inlineDiffCacheFiles;
  if (inlineDiffCacheKey !== key) {
    const st = await api('GET', `${root}/git/status`).catch(() => null);
    files = (st?.files || st?.changed || []).map((f) => (typeof f === 'string' ? { path: f, status: 'M' } : f)).filter((f) => f.path);
    if (root !== repositoryToolRoot()) return;
    inlineDiffCacheKey = key;
    inlineDiffCacheFiles = files;
  }
  if (!files.length) return;
  const old = feed.querySelector('.inline-diff-card');
  if (old) old.remove();
  const card = document.createElement('div');
  card.className = 'inline-diff-card';
  const head = document.createElement('div');
  head.className = 'inline-diff-head';
  const title = document.createElement('span');
  title.textContent = `Modified Files (${files.length})`;
  const openGit = document.createElement('button');
  openGit.type = 'button';
  openGit.className = 'chip-btn';
  openGit.textContent = 'Open Git Tab';
  openGit.addEventListener('click', () => switchView('git'));
  head.append(title, openGit);

  const list = document.createElement('div');
  list.className = 'inline-diff-files';
  const pre = document.createElement('pre');
  pre.className = 'mono-box inline-diff-preview';
  pre.hidden = true;

  for (const f of files.slice(0, 10)) {
    const row = document.createElement('div');
    row.className = 'git-changed-item';
    const fileBtn = document.createElement('button');
    fileBtn.type = 'button';
    fileBtn.className = 'link-btn';
    fileBtn.textContent = `[${f.status || 'M'}] ${f.path}`;
    fileBtn.addEventListener('click', () => safeRun(async () => {
      await switchView('files');
      if (state.selectedProject === proj) await openFile(folder ? `${folder}/${f.path}` : f.path);
    }));
    const diffBtn = document.createElement('button');
    diffBtn.type = 'button';
    diffBtn.className = 'chip-btn';
    diffBtn.textContent = 'Diff';
    diffBtn.addEventListener('click', () => safeRun(async () => {
      const fd = await api('GET', `${root}/git/file-diff?path=${encodeURIComponent(f.path)}`);
      pre.textContent = fd.diff || '(no diff)';
      pre.hidden = false;
    }));
    const revBtn = document.createElement('button');
    revBtn.type = 'button';
    revBtn.className = 'danger-btn small';
    revBtn.textContent = 'Revert';
    revBtn.addEventListener('click', () => safeRun(async () => {
      if (!confirm(`Revert changes in ${f.path}?`)) return;
      await api('POST', `${root}/git/discard`, { path: f.path, all: false });
      inlineDiffCacheKey = '';
      renderChat();
      showToast(`Reverted ${f.path}`);
    }));
    row.append(fileBtn, diffBtn, revBtn);
    list.appendChild(row);
  }
  card.append(head, list, pre);
  feed.appendChild(card);
}

async function submitChat(checkCoolify = false) {
  const project = state.selectedProject;
  if (!project) return showToast('Select or create a project first');
  if (state.uploadsInProgress || state.sendingPrompt) return;
  if (waitingForQuestion()) return showToast('Answer or cancel the question first');
  const draft = $('promptInput').value;
  const task = state.selectedTask;
  const key = chatDraftKey(project, task);
  storeChatDraft(key, draft);
  let prompt = checkCoolify ? '/coolify' : draft.trim();
  const attachments = checkCoolify ? [] : state.pendingAttachments.filter((item) => item.draftKey === key);
  if (!prompt && !attachments.length) return;

  if (attachments.length) {
    const refs = attachments.map(({path}) => `[Attached: ${path}]`).join(' ');
    prompt = `${refs}\n${prompt}`.trim();
  }

  state.sendingPrompt = true;
  renderPlanActions();
  renderAttachments();
  try {
    const res = await api('POST', '/v1/tasks', {
      project,
      prompt,
      mode: checkCoolify ? 'plan' : $('modeSelect').value,
      agent: $('agentSelect').value,
      model: $('modelSelect').value,
      task_id: task,
      queue_if_busy: Boolean(task && !checkCoolify),
      ...(state.selectedRepository ? { preview_repository: state.selectedRepository } : {}),
      use_worktree: !checkCoolify && $('worktreeCheck').checked,
    });
    state.pendingAttachments = state.pendingAttachments.filter((item) => !attachments.includes(item));
    if (!checkCoolify && readChatDraft(key) === draft) {
      storeChatDraft(key, '');
      if (chatDraftKey() === key && $('promptInput').value === draft) $('promptInput').value = '';
    }
    if (res.queued) showToast('Message queued');
    if (state.selectedProject !== project) return;
    if (state.selectedTask === task) {
      state.taskLoadRequest += 1;
      state.activeTaskObj = res;
      state.selectedTask = res.id;
      if (checkCoolify && !task && readChatDraft(key) && !readChatDraft(chatDraftKey())) {
        storeChatDraft(chatDraftKey(), readChatDraft(key));
        storeChatDraft(key, '');
      }
      syncChatDraft();
      localStorage.setItem('omnidev_task', res.id);
    }
    await loadProjectData();
  } catch (err) {
    showToast(err.message);
  } finally {
    state.sendingPrompt = false;
    renderPlanActions();
    renderAttachments();
  }
}

$('composerForm').addEventListener('submit', (event) => {
  event.preventDefault();
  return submitChat();
});
$('btnCheckCoolify').addEventListener('click', () => submitChat(true));

$('fileAttachInput').addEventListener('change', (e) => {
  const files = Array.from(e.target.files || []);
  e.target.value = '';
  return uploadAttachments(files);
});

$('promptInput').addEventListener('paste', (e) => {
  const clipboard = e.clipboardData;
  const files = Array.from(clipboard?.files || []);
  const attachments = files.length ? files : Array.from(clipboard?.items || [])
    .filter((item) => item.kind === 'file').map((item) => item.getAsFile()).filter(Boolean);
  if (!attachments.length) return;
  e.preventDefault();
  return uploadAttachments(attachments, true);
});

async function uploadAttachments(files, fromClipboard = false) {
  if (!files.length) return;
  const project = state.selectedProject;
  const draftKey = chatDraftKey();
  if (!project) return showToast('Select a project first');
  state.uploadsInProgress += 1;
  renderAttachments();
  try {
    for (const file of files) {
      await safeRun(async () => {
        if (file.size > 25 * 1024 * 1024) throw new Error('Attachment exceeds 25 MB limit');
        const b64 = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
          reader.onerror = () => reject(new Error(`Could not read ${file.name || 'clipboard image'}`));
          reader.readAsDataURL(file);
        });
        const name = file.name || (fromClipboard ? 'image.png' : 'attachment');
        const id = Array.from(crypto.getRandomValues(new Uint32Array(4)), (part) => part.toString(16).padStart(8, '0')).join('');
        const filename = `${fromClipboard ? 'clipboard' : 'attachment'}-${id}-${name.slice(-160)}`;
        const res = await api('POST', `/v1/projects/${encodeURIComponent(project)}/attachments`, {
          filename,
          data_b64: b64,
        });
        state.pendingAttachments.push({ draftKey, path: res.path, name });
        renderAttachments();
      });
    }
  } finally {
    state.uploadsInProgress -= 1;
    renderAttachments();
  }
}

function updateSendButtons() {
  const task = state.activeTaskObj;
  const send = $('btnSend');
  const active = task?.id === state.selectedTask &&
    ['QUEUED', 'PLANNING', 'EXECUTING', 'VERIFYING', 'REPAIRING', 'WAITING_APPROVAL'].includes(task.status);
  send.disabled = state.sendingPrompt || state.uploadsInProgress > 0 || waitingForQuestion();
  send.title = active ? 'Queue message' : 'Send';
  send.setAttribute('aria-label', send.title);
  $('btnCheckCoolify').disabled = $('btnSend').disabled;
  const queue = $('btnChatQueue');
  queue.hidden = !task?.queued_count;
  queue.textContent = task?.queued_count ? `${task.queued_count} queued · Manage` : '';
}

const queueDialog = $('dlgChatQueue');
let queueDialogTask = '';
let queuePoll;
let queueLoadRequest = 0;

async function loadChatQueue(task) {
  const request = ++queueLoadRequest;
  const path = `/v1/tasks/${encodeURIComponent(task)}/queue`;
  const queue = await api('GET', path);
  if (request !== queueLoadRequest || task !== queueDialogTask || task !== state.selectedTask) return;
  const list = $('chatQueueList');
  list.textContent = '';
  const items = queue.items || [];
  for (const item of items) {
    const row = document.createElement('div');
    row.className = 'stack-form chat-queue-item';
    const text = document.createElement('div');
    text.textContent = item.prompt;
    const controls = document.createElement('div');
    controls.className = 'row-actions';
    const button = (label, action) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'chip-btn';
      btn.textContent = label;
      btn.addEventListener('click', () => safeRun(action));
      controls.appendChild(btn);
      return btn;
    };
    const edit = button('Edit', async () => {
      clearTimeout(queuePoll);
      queueLoadRequest++;
      const input = document.createElement('textarea');
      input.rows = 4;
      input.maxLength = 24000;
      input.setAttribute('aria-label', 'Edit queued message');
      input.value = item.prompt;
      text.replaceWith(input);
      controls.textContent = '';
      let saving = false;
      const saveMessage = async (method) => {
        if (saving || !input.value.trim()) return;
        saving = true;
        try {
          await api(method, `${path}/${item.id}`, { prompt: input.value });
          await loadChatQueue(task);
        } finally {
          saving = false;
        }
      };
      button('Save', () => saveMessage('PUT'));
      if (item.can_steer && queue.supports_edit_and_steer) button('Save & Steer', () => saveMessage('POST'));
      button('Cancel', () => saving ? undefined : loadChatQueue(task));
      input.focus();
    });
    edit.disabled = item.steering;
    const steer = button(item.steering ? 'Sending…' : 'Steer', async () => {
      steer.disabled = true;
      try {
        await api('POST', `${path}/${item.id}`, {});
        await loadChatQueue(task);
      } finally {
        steer.disabled = !item.can_steer;
      }
    });
    steer.disabled = !item.can_steer;
    if (queue.supports_delete_item) {
      const remove = button('Delete', async () => {
        if (remove.disabled) return;
        remove.disabled = true;
        try {
          await api('DELETE', `${path}/${item.id}`);
          await loadChatQueue(task);
        } finally {
          remove.disabled = false;
        }
      });
      remove.disabled = item.steering;
    }
    row.append(text, controls);
    list.appendChild(row);
  }
  if (!items.length) list.textContent = 'No queued messages.';
  $('btnRunChatQueue').hidden = !queue.can_run;
  $('btnQueueEnableAppServer').hidden = !queue.can_enable_app_server;
  $('btnClearChatQueue').disabled = !items.length || items.some(item => item.steering);
  if (state.activeTaskObj?.id === task) state.activeTaskObj.queued_count = items.length;
  updateSendButtons();
  clearTimeout(queuePoll);
  if (items.some(item => item.steering)) {
    queuePoll = setTimeout(() => safeRun(() => loadChatQueue(task)), 500);
  }
}

$('btnChatQueue').addEventListener('click', () => safeRun(async () => {
  const task = state.selectedTask;
  if (!task) return;
  queueDialogTask = task;
  await loadChatQueue(task);
  if (task === state.selectedTask && !queueDialog.open) queueDialog.showModal();
}));

queueDialog.addEventListener('close', () => {
  clearTimeout(queuePoll);
  queueDialogTask = '';
});

$('btnQueueEnableAppServer').addEventListener('click', () => safeRun(async () => {
  const task = queueDialogTask;
  if (!task) return;
  await api('PUT', '/v1/settings', { codex_use_app_server: true });
  await loadChatQueue(task);
}));

for (const [id, method] of [['btnRunChatQueue', 'POST'], ['btnClearChatQueue', 'DELETE']]) {
  $(id).addEventListener('click', () => safeRun(async () => {
    const task = queueDialogTask;
    if (!task || (method === 'DELETE' && !confirm('Clear all queued messages in this conversation?'))) return;
    await api(method, `/v1/tasks/${encodeURIComponent(task)}/queue`);
    queueDialog.close();
    if (task === state.selectedTask) await loadSelectedTask(false);
  }));
}

function renderAttachments() {
  updateSendButtons();
  const attachments = state.pendingAttachments.filter((item) => item.draftKey === chatDraftKey());
  const row = $('attachmentsRow');
  row.textContent = '';
  row.hidden = attachments.length === 0;
  for (const item of attachments) {
    const chip = document.createElement('span');
    chip.className = 'attach-thumb';
    if (isImagePath(item.path)) {
      const preview = document.createElement('img');
      preview.src = buildImageUrl(item.path);
      preview.alt = '';
      chip.appendChild(preview);
    }
    const label = document.createElement('span');
    label.textContent = item.name;
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'ghost-btn small';
    remove.textContent = '×';
    remove.setAttribute('aria-label', `Remove ${item.name}`);
    remove.addEventListener('click', () => {
      state.pendingAttachments = state.pendingAttachments.filter((attachment) => attachment !== item);
      renderAttachments();
    });
    chip.appendChild(label);
    chip.appendChild(remove);
    row.appendChild(chip);
  }
}

$('promptInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    $('composerForm').requestSubmit();
  }
});

$('btnProceedBuild').addEventListener('click', () => {
  if (!selectedPlan() || state.uploadsInProgress) return;
  $('modeSelect').value = 'build';
  setChatDraft('Proceed with the approved plan and implement all steps.');
  $('composerForm').requestSubmit();
});
$('btnRevisePlan').addEventListener('click', () => {
  if (!selectedPlan()) return;
  $('modeSelect').value = 'plan';
  $('promptInput').focus();
});
$('btnViewPlanArtifact').addEventListener('click', () => safeRun(async () => {
  const p = $('btnViewPlanArtifact').dataset.path;
  if (!p) return;
  await switchView('files');
  await openFile(p);
}));

let atMentionTimer = null;
$('promptInput').addEventListener('input', () => {
  const val = $('promptInput').value;
  storeChatDraft(chatDraftKey(), val);
  const pop = $('slashPopover');
  if (val.startsWith('/')) {
    const q = val.slice(1).toLowerCase();
    const matches = state.skills.filter((s) => (s.enabled || s.manual_only) && (s.id.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)));
    if (!matches.length) { pop.hidden = true; return; }
    pop.textContent = '';
    for (const s of matches.slice(0, 8)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'nav-item';
      btn.textContent = `/${s.id} — ${s.description}`;
      btn.addEventListener('click', () => {
        setChatDraft(`/${s.id} `);
        pop.hidden = true;
        $('promptInput').focus();
      });
      pop.appendChild(btn);
    }
    pop.hidden = false;
    return;
  }

  const atMatch = /(?:^|\s)@([a-zA-Z0-9_.\-/]*)$/.exec(val);
  if (atMatch && state.selectedProject) {
    const q = atMatch[1];
    clearTimeout(atMentionTimer);
    atMentionTimer = setTimeout(async () => {
      try {
        let paths = [];
        if (q.length >= 2) {
          const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/search?q=${encodeURIComponent(q)}`);
          const seen = new Set();
          for (const h of (res.results || res.matches || [])) {
            const p = typeof h === 'string' ? h : (h.path || h.file || '');
            if (p && !seen.has(p)) { seen.add(p); paths.push(p); }
          }
        } else {
          const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/files?path=.`);
          paths = (res.files || []).map((f) => (f.directory ?? f.is_dir) ? `${f.name}/` : f.name);
        }
        if (!paths.length) { pop.hidden = true; return; }
        pop.textContent = '';
        for (const p of paths.slice(0, 8)) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'nav-item';
          btn.textContent = `📄 @${p}`;
          btn.addEventListener('click', () => {
            const cur = $('promptInput').value;
            setChatDraft(cur.replace(/@([a-zA-Z0-9_.\-/]*)$/, `@${p} `));
            pop.hidden = true;
            $('promptInput').focus();
          });
          pop.appendChild(btn);
        }
        pop.hidden = false;
      } catch {
        pop.hidden = true;
      }
    }, 150);
    return;
  }

  pop.hidden = true;
});

// New Project
function renderProjectSource() {
  const local = $('newProjSource').value === 'local';
  $('newProjLocalFields').hidden = !local;
  $('newProjCloneFields').hidden = local;
  $('newProjGit').disabled = local;
}

$('btnNewProject').addEventListener('click', () => {
  const list = $('newProjLocalList');
  list.textContent = '';
  for (const project of state.projects.filter((p) => p.git && !p.repositories?.length)) {
    const label = document.createElement('label');
    label.className = 'local-project-choice';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.value = project.name;
    const name = document.createElement('span');
    name.textContent = project.name;
    label.appendChild(checkbox);
    label.appendChild(name);
    list.appendChild(label);
  }
  if (!list.children.length) list.textContent = 'No standalone Git projects available.';
  renderProjectSource();
  switchProjTab('custom');
  $('dlgProject').showModal();
});
$('newProjSource').addEventListener('change', renderProjectSource);

function switchProjTab(tab) {
  document.querySelectorAll('[data-proj-tab]').forEach((b) => {
    const active = b.dataset.projTab === tab;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
  });
  $('newProjectForm').hidden = tab !== 'custom';
  $('projTabGithub').hidden = tab !== 'github';
}
document.querySelectorAll('[data-proj-tab]').forEach((b) => {
  b.addEventListener('click', () => switchProjTab(b.dataset.projTab));
});

let cachedGithubRepos = [];
function renderGithubRepos(filter = '') {
  const list = $('githubReposList');
  list.textContent = '';
  const q = filter.trim().toLowerCase();
  const rows = cachedGithubRepos.filter((r) => !q || `${r.full_name} ${r.description || ''}`.toLowerCase().includes(q));
  if (!rows.length) {
    const p = document.createElement('p');
    p.className = 'muted';
    p.textContent = cachedGithubRepos.length ? 'No matching repositories.' : 'Click "Load Repos" to fetch your GitHub repositories.';
    list.appendChild(p);
    return;
  }
  for (const r of rows) {
    const item = document.createElement('div');
    item.className = 'repo-item';
    const meta = document.createElement('div');
    meta.className = 'repo-item-meta';
    const title = document.createElement('strong');
    title.textContent = `${r.full_name}${r.private ? ' 🔒' : ''}`;
    const sub = document.createElement('small');
    sub.textContent = r.description || r.clone_url;
    meta.append(title, sub);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'primary-btn small';
    btn.textContent = 'Use Repo';
    btn.addEventListener('click', () => {
      $('newProjName').value = r.name || '';
      $('newProjGit').value = r.clone_url || '';
      switchProjTab('custom');
      $('newProjName').focus();
    });
    item.append(meta, btn);
    list.appendChild(item);
  }
}

$('githubRepoFilter').addEventListener('input', () => renderGithubRepos($('githubRepoFilter').value));
$('btnLoadGithubRepos').addEventListener('click', () => safeRun(async () => {
  $('githubReposStatus').textContent = 'Fetching repositories from GitHub…';
  try {
    const res = await api('GET', '/v1/github/repos');
    cachedGithubRepos = res.repos || [];
    $('githubReposStatus').textContent = `Loaded ${cachedGithubRepos.length} repositories.`;
    renderGithubRepos($('githubRepoFilter').value);
  } catch (err) {
    $('githubReposStatus').textContent = err.message;
    showToast(err.message);
  }
}));
$('newProjectForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const submitBtn = $('newProjectForm').querySelector('button[type="submit"]');
  if (submitBtn?.disabled) return;
  const name = $('newProjName').value.trim();
  if (!name) return;
  const local = $('newProjSource').value === 'local';
  const projects = local ? Array.from($('newProjLocalList').querySelectorAll('input:checked'), (input) => input.value) : [];
  if (local) {
    if (projects.length < 2 || projects.length > 10) return showToast('Select 2–10 Git projects.');
    const paths = projects.map((project) => `${project} → ${name}/${project}`).join('\n');
    if (!window.confirm(`Move these Git checkouts?\n\n${paths}\n\nExisting conversations stay under their original project names.`)) return;
  }
  const gitUrl = $('newProjGit').value.trim();
  const tpl = $('newProjTemplate').value;
  const lines = $('newProjRepositories').value.trim().split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const repositories = lines.map((line) => {
    const [folder, git_url, extra] = line.split(/\s+/);
    return !git_url || extra ? null : { folder, git_url };
  });
  if (!local && repositories.length && (repositories.length < 2 || repositories.length > 10 || repositories.includes(null) || gitUrl || tpl)) {
    return showToast('Enter 2–10 lines of folder and Git URL. Leave the single URL and template empty.');
  }
  if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = local ? 'Moving…' : 'Creating…'; }
  let created = false;
  try {
    if (local) await api('POST', '/v1/projects/group', { name, projects });
    else await api('POST', '/v1/projects', repositories.length ? { name, repositories } : { name, git_url: gitUrl });
    created = true;
    if (!local && !gitUrl && tpl) {
      await api('POST', '/v1/templates/init', { project: name, template_id: tpl });
    }
    state.selectedProject = name;
    localStorage.setItem('omnidev_project', name);
    $('newProjectForm').reset();
    renderProjectSource();
    $('dlgProject').close();
    await bootstrap();
    showToast(`Created ${name}`);
  } catch (err) {
    if (created) {
      state.selectedProject = name;
      localStorage.setItem('omnidev_project', name);
      $('dlgProject').close();
      await bootstrap().catch(() => {});
    }
    showToast(err.message);
  } finally {
    if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = 'Create'; }
  }
});

// Files View
const fileView = $('view-files');
$('btnFilesEditor').addEventListener('click', () => {
  fileView.classList.add('file-editor-open');
  $('btnFilesBack').focus();
});
$('btnFilesBack').addEventListener('click', () => {
  fileView.classList.remove('file-editor-open');
  $('fileSearchInput').focus();
});

function clearFileEditor() {
  fileView.classList.remove('file-editor-open');
  $('btnFilesEditor').hidden = true;
  state.fileReadRequest += 1;
  state.editingFile = '';
  state.envDraft = '';
  $('editingFileLabel').textContent = 'Select a file to inspect or edit';
  $('editingFileLabel').title = '';
  $('fileEditor').value = '';
  $('fileEditor').placeholder = '';
  $('fileEditor').readOnly = true;
  $('btnRevealEnv').hidden = true;
  $('btnSaveFile').disabled = true;
}

function isEnvFile(path) {
  return path.split('/').some(part => /^\.env(?:\.|$)/i.test(part));
}

async function manageFile(action, path, name) {
  const project = state.selectedProject;
  const dir = state.fileDir;
  if (!project) return;
  const result = await api('POST', `/v1/projects/${encodeURIComponent(project)}/files`, { action, path, name });
  if (project !== state.selectedProject || dir !== state.fileDir) return;
  if (action === 'rename' || action === 'delete') {
    state.fileReadRequest += 1;
    if (state.editingFile === path || state.editingFile.startsWith(path + '/')) clearFileEditor();
  }
  await loadFiles(dir);
  if (project !== state.selectedProject || dir !== state.fileDir) return;
  if (action === 'create_file' || action === 'open_env') await openFile(result.path);
}

function createFileEntry(action) {
  if (!state.selectedProject) return;
  const name = action === 'open_env' ? '.env' :
    prompt(action === 'create_folder' ? 'Folder name' : 'File name')?.trim();
  if (!name) return;
  if (name.includes('/') || name === '.' || name === '..') throw new Error('Enter a single name');
  return manageFile(action, state.fileDir === '.' ? name : `${state.fileDir}/${name}`);
}

$('btnOpenEnv').addEventListener('click', () => safeRun(() => createFileEntry('open_env')));
$('btnNewFile').addEventListener('click', () => safeRun(() => createFileEntry('create_file')));
$('btnNewFolder').addEventListener('click', () => safeRun(() => createFileEntry('create_folder')));

async function loadFiles(dir = '.') {
  const project = state.selectedProject;
  if (!project) return;
  const request = ++state.fileListRequest;
  const res = await api('GET', `/v1/projects/${encodeURIComponent(project)}/files?path=${encodeURIComponent(dir)}`);
  if (project !== state.selectedProject || request !== state.fileListRequest) return;
  state.fileDir = dir;
  $('filesPathLabel').textContent = dir;
  $('filesPathLabel').title = dir;
  const ul = $('fileList');
  ul.textContent = '';
  for (const f of res.files || []) {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'nav-item';
    const isDirectory = Boolean(f.directory ?? f.is_dir);
    const path = f.path || (dir === '.' ? f.name : `${dir}/${f.name}`);
    const icon = document.createElement('span');
    icon.className = 'file-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = isDirectory ? '📁' : '📄';
    const name = document.createElement('span');
    name.className = 'file-name';
    name.textContent = f.name;
    btn.title = f.name;
    btn.append(icon, name);
    btn.addEventListener('click', () => safeRun(() => {
      if (project !== state.selectedProject) return;
      return isDirectory ? loadFiles(path) : openFile(path);
    }));
    li.appendChild(btn);
    li.classList.add('file-row');
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'file-icon-button';
    more.textContent = '⋯';
    more.title = `Actions for ${f.name}`;
    more.setAttribute('aria-label', more.title);
    more.setAttribute('aria-expanded', 'false');
    const actions = document.createElement('div');
    actions.className = 'action-popover file-entry-actions';
    actions.setAttribute('popover', 'auto');
    bindActionPopover(more, actions);
    const options = [];
    if (!isEnvFile(path)) options.push(['Rename', 'rename']);
    options.push(['Delete', 'delete']);
    for (const [label, action] of options) {
      const option = document.createElement('button');
      option.type = 'button';
      option.className = action === 'delete' ? 'nav-item danger-text' : 'nav-item';
      option.textContent = label;
      option.addEventListener('click', () => safeRun(() => {
        actions.hidePopover();
        if (project !== state.selectedProject || dir !== state.fileDir) return;
        if (action === 'rename') {
          const name = prompt('New name', f.name)?.trim();
          if (name && name !== f.name) return manageFile(action, path, name);
        }
        if (action === 'delete' && confirm(`Delete ${path}?`)) return manageFile(action, path);
      }));
      actions.appendChild(option);
    }
    if (f.downloadable) {
      const download = createWorkspaceDownload(project, path, '↓', 'file-icon-button');
      download.title = `Download ${f.name}`;
      download.setAttribute('aria-label', download.title);
      li.appendChild(download);
    }
    li.append(more, actions);
    ul.appendChild(li);
  }
}

$('btnFilesUp').addEventListener('click', () => safeRun(() => {
  $('fileSearchInput').value = '';
  return loadFiles(state.fileDir.split('/').slice(0, -1).join('/') || '.');
}));

let fileSearchTimer = null;
$('fileSearchInput').addEventListener('input', () => {
  clearTimeout(fileSearchTimer);
  const q = $('fileSearchInput').value.trim();
  if (!q) return safeRun(() => loadFiles(state.fileDir));
  fileSearchTimer = setTimeout(() => safeRun(async () => {
    if (!state.selectedProject) return;
    const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/search?q=${encodeURIComponent(q)}`);
    const ul = $('fileList');
    ul.textContent = '';
    const hits = res.results || res.matches || [];
    if (!hits.length) {
      const li = document.createElement('li');
      li.className = 'muted';
      li.style.padding = '8px 12px';
      li.textContent = 'No matches.';
      ul.appendChild(li);
      return;
    }
    const seen = new Set();
    for (const h of hits) {
      const path = typeof h === 'string' ? h : (h.path || h.file || '');
      if (!path || seen.has(path)) continue;
      seen.add(path);
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'nav-item';
      const label = document.createElement('span');
      label.className = 'file-name';
      label.textContent = h.line ? `${path}:${h.line}` : path;
      btn.title = label.textContent;
      btn.appendChild(label);
      btn.addEventListener('click', () => safeRun(() => openFile(path)));
      li.appendChild(btn);
      ul.appendChild(li);
    }
  }), 260);
});

function updateEditorGutter() {
  const ed = $('fileEditor');
  const gutter = $('fileEditorGutter');
  const meta = $('fileEditorMeta');
  if (!ed || !gutter) return;
  const lines = Math.max(1, ed.value.split('\n').length);
  let out = '';
  for (let i = 1; i <= lines; i++) out += (i === lines ? i : `${i}\n`);
  gutter.textContent = out;
  gutter.scrollTop = ed.scrollTop;
  if (meta) {
    if (state.editingFile) {
      const ext = state.editingFile.includes('.') ? state.editingFile.split('.').pop().toUpperCase() : 'TXT';
      meta.textContent = `${ext} · ${lines} lines`;
      meta.hidden = false;
    } else {
      meta.hidden = true;
    }
  }
}

$('fileEditor').addEventListener('input', updateEditorGutter);
$('fileEditor').addEventListener('scroll', () => { $('fileEditorGutter').scrollTop = $('fileEditor').scrollTop; });
$('fileEditor').addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault();
    if (!$('btnSaveFile').disabled) $('btnSaveFile').click();
    return;
  }
  if (e.key === 'Tab') {
    e.preventDefault();
    const ed = $('fileEditor');
    const start = ed.selectionStart;
    const end = ed.selectionEnd;
    ed.value = `${ed.value.slice(0, start)}  ${ed.value.slice(end)}`;
    ed.selectionStart = ed.selectionEnd = start + 2;
    updateEditorGutter();
  }
});

async function openFile(rel) {
  const project = state.selectedProject;
  if (!project) return;
  clearFileEditor();
  const request = state.fileReadRequest;
  const hidden = isEnvFile(rel);
  const res = await api('GET', `/v1/projects/${encodeURIComponent(project)}/file?path=${encodeURIComponent(rel)}`);
  if (project !== state.selectedProject || request !== state.fileReadRequest) return;
  state.editingFile = rel;
  fileView.classList.add('file-editor-open');
  $('btnFilesEditor').hidden = false;
  $('editingFileLabel').textContent = rel;
  $('editingFileLabel').title = rel;
  if (hidden) state.envDraft = res.content || '';
  $('fileEditor').value = hidden ? '' : res.content || '';
  $('fileEditor').readOnly = hidden;
  $('fileEditor').placeholder = hidden ? 'Values hidden. Select Edit values to reveal and edit.' : '';
  $('btnRevealEnv').hidden = !hidden;
  $('btnRevealEnv').textContent = 'Edit values';
  $('btnSaveFile').disabled = hidden;
}

function setEnvironmentVisibility(reveal) {
  const editor = $('fileEditor');
  if (!reveal) state.envDraft = editor.value;
  editor.value = reveal ? state.envDraft : '';
  editor.readOnly = !reveal;
  $('btnRevealEnv').textContent = reveal ? 'Hide values' : 'Edit values';
  $('btnSaveFile').disabled = !reveal;
  updateEditorGutter();
}

$('btnRevealEnv').addEventListener('click', () => setEnvironmentVisibility($('fileEditor').readOnly));

$('btnSaveFile').addEventListener('click', async () => {
  const project = state.selectedProject;
  const path = state.editingFile;
  if (!project || !path || $('fileEditor').readOnly) return;
  try {
    await api('PUT', `/v1/projects/${encodeURIComponent(project)}/file?path=${encodeURIComponent(path)}`, {
      content: $('fileEditor').value,
    });
    if (project === state.selectedProject) showToast(`Saved ${path}`);
  } catch (err) {
    showToast(err.message);
  }
});

// Terminal View
$('btnTermStart').addEventListener('click', async () => {
  if (!state.selectedProject) return;
  const root = repositoryToolRoot();
  await api('POST', `${root}/terminal/start`, { cols: 100, rows: 28 });
  if (root !== repositoryToolRoot()) return;
  state.termSeq = 0;
  $('terminalOutput').textContent = '';
  pollTerminal();
});
$('btnTermStop').addEventListener('click', async () => {
  if (!state.selectedProject) return;
  clearTimeout(state.termTimer);
  await api('POST', `${repositoryToolRoot()}/terminal/stop`, {});
});
$('btnTermCtrlC').addEventListener('click', async () => {
  if (!state.selectedProject) return;
  await api('POST', `${repositoryToolRoot()}/terminal/input`, { data: '\x03' });
});
const termHistory = [];
let termHistoryIdx = -1;

function stripAnsi(s) {
  return String(s || '').replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '').replace(/\x1b\][^\x07]*\x07/g, '');
}

$('btnTermClear').addEventListener('click', () => {
  $('terminalOutput').textContent = '';
});
document.querySelectorAll('[data-term-cmd]').forEach((b) => {
  b.addEventListener('click', () => safeRun(async () => {
    if (!state.selectedProject) return showToast('Select a project first');
    const cmd = b.dataset.termCmd;
    await api('POST', `${repositoryToolRoot()}/terminal/input`, { data: cmd + '\n' });
    pollTerminal();
  }));
});
$('terminalCmd').addEventListener('keydown', (e) => {
  if (e.key === 'ArrowUp' && termHistory.length) {
    e.preventDefault();
    termHistoryIdx = termHistoryIdx < 0 ? termHistory.length - 1 : Math.max(0, termHistoryIdx - 1);
    $('terminalCmd').value = termHistory[termHistoryIdx] || '';
  } else if (e.key === 'ArrowDown' && termHistory.length) {
    e.preventDefault();
    if (termHistoryIdx < 0) return;
    termHistoryIdx += 1;
    if (termHistoryIdx >= termHistory.length) { termHistoryIdx = -1; $('terminalCmd').value = ''; }
    else $('terminalCmd').value = termHistory[termHistoryIdx] || '';
  }
});
$('terminalForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!state.selectedProject) return;
  const cmd = $('terminalCmd').value;
  if (cmd.trim()) { termHistory.push(cmd); termHistoryIdx = -1; }
  $('terminalCmd').value = '';
  await api('POST', `${repositoryToolRoot()}/terminal/input`, { data: cmd + '\n' });
  pollTerminal();
});

async function pollTerminal() {
  clearTimeout(state.termTimer);
  if (!state.selectedProject) return;
  try {
    const root = repositoryToolRoot();
    const res = await api('GET', `${root}/terminal/poll?after=${state.termSeq}`);
    if (root !== repositoryToolRoot()) return;
    if (res.data) {
      $('terminalOutput').textContent += stripAnsi(res.data);
      $('terminalOutput').scrollTop = $('terminalOutput').scrollHeight;
    }
    state.termSeq = Number(res.seq || state.termSeq);
    if (res.running) state.termTimer = setTimeout(pollTerminal, 800);
  } catch { /* terminal not started */ }
}

// Git View
async function loadGit() {
  if (!state.selectedProject) return;
  const root = repositoryToolRoot();
  const [st, diff, br, logRes] = await Promise.all([
    api('GET', `${root}/git/status`),
    api('GET', `${root}/git/diff`),
    api('GET', `${root}/git/branches`).catch(() => ({ branches: [], current: '' })),
    api('GET', `${root}/git/log?limit=20`).catch(() => ({ commits: [] })),
  ]);
  if (root !== repositoryToolRoot()) return;
  const cur = br.current || st.branch || 'main';
  const connection = st.github_auth_provider === 'bridge_pat'
    ? (st.github_auth_configured ? ' · Bridge PAT' : ' · Bridge PAT required') : '';
  $('gitBranchLabel').textContent = `Branch: ${cur}${connection}`;
  const sel = $('gitBranchSelect');
  sel.textContent = '';
  for (const b of (br.branches && br.branches.length ? br.branches : [cur])) {
    const opt = document.createElement('option');
    opt.value = b;
    opt.textContent = b;
    opt.selected = b === cur;
    sel.appendChild(opt);
  }
  const changed = $('gitChangedFiles');
  changed.textContent = '';
  const files = st.files || st.changed || [];
  for (const f of files) {
    const fpath = typeof f === 'string' ? f : (f.path || '');
    const fstatus = typeof f === 'string' ? '' : (f.status || '');
    if (!fpath) continue;
    const row = document.createElement('div');
    row.className = 'git-changed-item';
    const openBtn = document.createElement('button');
    openBtn.type = 'button';
    openBtn.className = 'link-btn';
    openBtn.textContent = fstatus ? `[${fstatus}] ${fpath}` : fpath;
    openBtn.addEventListener('click', () => safeRun(async () => {
      const fd = await api('GET', `${root}/git/file-diff?path=${encodeURIComponent(fpath)}`);
      if (root !== repositoryToolRoot()) return;
      $('gitDiffTitle').textContent = `Diff: ${fpath}`;
      $('btnGitFullDiff').hidden = false;
      $('gitDiffBox').textContent = fd.diff || '(no diff)';
    }));
    const discBtn = document.createElement('button');
    discBtn.type = 'button';
    discBtn.className = 'danger-btn small';
    discBtn.textContent = 'Discard';
    discBtn.addEventListener('click', () => safeRun(async () => {
      if (!confirm(`Discard changes in ${fpath}?`)) return;
      await api('POST', `${root}/git/discard`, { path: fpath, all: false });
      await loadGit();
      showToast(`Discarded ${fpath}`);
    }));
    row.append(openBtn, discBtn);
    changed.appendChild(row);
  }
  $('gitStatusBox').textContent = JSON.stringify(st, null, 2);
  $('gitDiffTitle').textContent = 'Diff';
  $('btnGitFullDiff').hidden = true;
  $('gitDiffBox').textContent = diff.diff || '(clean working tree)';
  const commits = logRes.commits || [];
  $('gitLogBox').textContent = commits.length
    ? commits.map((c) => `${(c.sha || '').slice(0, 7)}  ${c.date || ''}  ${c.author || ''}  ${c.message || ''}`).join('\n')
    : 'No commits yet.';
}
$('btnGitFullDiff').addEventListener('click', () => safeRun(loadGit));
$('btnGitDiscardAll').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return;
  if (!confirm('Discard ALL uncommitted changes?')) return;
  await api('POST', `${repositoryToolRoot()}/git/discard`, { all: true });
  await loadGit();
  showToast('Discarded all changes');
}));
$('btnGitCreatePr').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return;
  const title = prompt('Pull Request Title:');
  if (!title || !title.trim()) return;
  const base = prompt('Base branch:', 'main') || 'main';
  const res = await api('POST', `${repositoryToolRoot()}/git/create-pr`, {
    title: title.trim(),
    body: '',
    base: base.trim(),
  });
  showToast(res.url ? `PR created: ${res.url}` : 'Pull request created');
  if (res.url) $('gitDiffBox').textContent = `PR URL: ${res.url}\n${JSON.stringify(res, null, 2)}`;
}));
$('btnGitResolveConflicts').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return;
  const res = await api('POST', `${repositoryToolRoot()}/git/resolve-conflicts`, {});
  $('gitDiffBox').textContent = JSON.stringify(res, null, 2);
  showToast('Conflict analysis complete');
}));
$('gitBranchSelect').addEventListener('change', async () => {
  const b = $('gitBranchSelect').value;
  if (!b || !state.selectedProject) return;
  try {
    await api('POST', `${repositoryToolRoot()}/git/checkout`, { branch: b, create: false });
    await loadGit();
    showToast(`Switched to ${b}`);
  } catch (err) { showToast(err.message); }
});
$('btnGitNewBranch').addEventListener('click', async () => {
  const b = prompt('New branch name:');
  if (!b || !b.trim() || !state.selectedProject) return;
  try {
    await api('POST', `${repositoryToolRoot()}/git/checkout`, { branch: b.trim(), create: true });
    await loadGit();
    showToast(`Created & switched to ${b.trim()}`);
  } catch (err) { showToast(err.message); }
});
$('btnGitRefresh').addEventListener('click', loadGit);
$('btnGitCommit').addEventListener('click', async () => {
  try {
    await api('POST', `${repositoryToolRoot()}/git/commit`, {
      message: $('gitCommitMsg').value.trim() || 'checkpoint commit',
    });
    $('gitCommitMsg').value = '';
    await loadGit();
    showToast('Committed');
  } catch (err) { showToast(err.message); }
});
$('btnGitAiCommit').addEventListener('click', async () => {
  try {
    await api('POST', `${repositoryToolRoot()}/git/ai-commit`, {});
    await loadGit();
    showToast('AI Commit complete');
  } catch (err) { showToast(err.message); }
});
$('btnGitPull').addEventListener('click', async () => {
  try {
    await api('POST', `${repositoryToolRoot()}/git/pull`, {});
    await loadGit();
    showToast('Pulled');
  } catch (err) { showToast(err.message); }
});
$('btnGitPush').addEventListener('click', async () => {
  try {
    await api('POST', `${repositoryToolRoot()}/git/push`, {});
    showToast('Pushed');
  } catch (err) { showToast(err.message); }
});
$('btnGitRollback').addEventListener('click', async () => {
  const target = state.selectedRepository || state.selectedProject;
  if (!confirm(`Discard uncommitted changes in ${target}?`)) return;
  try {
    await api('POST', `${repositoryToolRoot()}/git/rollback`, { sha: 'HEAD' });
    await loadGit();
  } catch (err) { showToast(err.message); }
});

// Preview View
let lastPreviewProxyUrl = '';
let lastPreviewRoot = '';
const autoOpenedPreviewProjects = new Set();

function applyPreviewControlState(running, proxyUrl, labelText, logsText) {
  $('previewUrlLabel').textContent = labelText;
  $('previewLogs').textContent = logsText || 'No preview logs yet.';
  $('btnPreviewStart').hidden = running;
  $('btnPreviewStop').hidden = !running;
  $('btnPreviewReload').hidden = !running;
  $('btnPreviewOpen').hidden = !running || !proxyUrl;
  if (running && proxyUrl) {
    $('btnPreviewOpen').href = proxyUrl;
    if ($('previewFrame').getAttribute('src') !== proxyUrl) {
      $('previewFrame').src = proxyUrl;
    }
    lastPreviewProxyUrl = proxyUrl;
  } else {
    $('previewFrame').removeAttribute('src');
    lastPreviewProxyUrl = '';
    lastPreviewRoot = '';
  }
}

async function loadPreview(forceReload = false) {
  if (!state.selectedProject) return false;
  const root = repositoryToolRoot();
  const worktree = activePreviewLink?.root === root && activePreviewLink.worktree ? activePreviewLink : null;
  if (worktree) {
    applyPreviewControlState(true, worktree.url, 'Task worktree Preview', '');
    $('btnPreviewStop').hidden = true;
    $('btnPreviewLogsToggle').hidden = true;
    $('previewLogs').hidden = true;
    if (forceReload) {
      const entry = await api('GET', worktree.requestPath);
      if (activePreviewLink !== worktree) return false;
      const refreshed = new URL(entry.url, window.location.href);
      if (refreshed.origin !== previewLinkOrigin) throw new Error('Invalid Preview origin');
      worktree.url = refreshed.href;
      $('previewFrame').src = worktree.url;
    }
    return true;
  }
  const key = state.selectedRepository ? `${state.selectedProject}~${state.selectedRepository}` : state.selectedProject;
  const p = await api('GET', `${root}/preview`);
  if (root !== repositoryToolRoot()) return false;
  const running = Boolean(p.status === 'running' && p.url);
  const fromChat = activePreviewLink?.root === root ? activePreviewLink : undefined;
  if (fromChat && running) {
    applyPreviewControlState(true, fromChat.url, `Preview running · ${p.stack || 'dev'}`, (p.logs || []).join('\n'));
    lastPreviewRoot = root;
    if (forceReload) $('previewFrame').src = fromChat.url;
    return true;
  }
  if (fromChat) clearChatPreview();
  let proxyUrl = `/preview/${encodeURIComponent(key)}/`;
  if (running && state.authMode !== 'device') {
    try {
      proxyUrl = (!forceReload && lastPreviewRoot === root && lastPreviewProxyUrl)
        || (await api('GET', `${root}/preview/access`)).url;
    } catch (error) {
      if (root === repositoryToolRoot()) applyPreviewControlState(true, '', error.message, (p.logs || []).join('\n'));
      return false;
    }
    if (root !== repositoryToolRoot()) return false;
  }
  const label = running ? `Preview running · ${p.stack || 'dev'}`
    : p.status === 'starting' ? 'Preview starting…' : 'Preview stopped';
  const logs = (p.logs || []).join('\n');
  applyPreviewControlState(running, proxyUrl, label, logs);
  if (p.status === 'starting') {
    $('btnPreviewStart').hidden = true;
    $('btnPreviewStop').hidden = false;
    $('btnPreviewReload').hidden = false;
  }
  if (running) lastPreviewRoot = root;
  if (running && forceReload && state.authMode === 'device') {
    $('previewFrame').src = `${proxyUrl}?_t=${Date.now()}`;
  }
  return running;
}

async function maybeAutoOpenPreview(reloadIfOpen = false) {
  if (!state.selectedProject || state.view === 'settings') return;
  const root = repositoryToolRoot();
  const p = await api('GET', `${root}/preview`).catch(() => null);
  if (root !== repositoryToolRoot() || state.view === 'settings') return;
  const running = Boolean(p?.status === 'running' && p?.url);
  if (!running) return;
  const main = $('mainContent');
  const inSplit = main.classList.contains('split-mode');
  const inPreviewTab = $('view-preview').classList.contains('active');
  if (!inSplit && !inPreviewTab && !autoOpenedPreviewProjects.has(state.selectedProject)) {
    autoOpenedPreviewProjects.add(state.selectedProject);
    await switchView('chat');
    main.classList.add('split-mode');
    $('btnSplitView').classList.add('active');
    $('btnSplitView').setAttribute('aria-pressed', 'true');
    await loadPreview(true);
    showToast('Dev server running — opened Split Preview');
    return;
  }
  if (inSplit || inPreviewTab) {
    await loadPreview(reloadIfOpen);
  } else {
    await loadPreview(false);
  }
}

$('btnPreviewStart').addEventListener('click', () => safeRun(async () => {
  const btn = $('btnPreviewStart');
  btn.disabled = true;
  btn.textContent = 'Starting…';
  try {
    const root = repositoryToolRoot();
    await api('POST', `${root}/preview/start`, {});
    for (let attempt = 0; attempt < 6; attempt++) {
      await new Promise((r) => setTimeout(r, 1200));
      if (root !== repositoryToolRoot()) return;
      const ok = await loadPreview(true);
      if (ok) break;
    }
  } finally {
    btn.disabled = false;
    btn.textContent = '▶ Start Dev Server';
  }
}));

$('btnPreviewReload').addEventListener('click', () => safeRun(() => activePreviewLink?.ready ? sendPreviewLinkCommand('omnidev-preview-reload') : loadPreview(true)));
$('btnPreviewOpen').addEventListener('click', (event) => {
  if (state.authMode === 'device') return;
  event.preventDefault();
  if (!state.selectedProject) return;
  const popup = window.open('about:blank', '_blank');
  if (!popup) return showToast('Allow a new tab to open the preview');
  popup.opener = null;
  const target = activePreviewLink?.requestPath || `${repositoryToolRoot()}/preview/access`;
  return api('GET', target).then(({url}) => {
    popup.location.replace(url);
  }).catch((error) => {
    popup.close();
    showToast(error.message);
  });
});

$('btnPreviewLogsToggle').addEventListener('click', () => {
  const logsEl = $('previewLogs');
  const nextHidden = !logsEl.hidden;
  logsEl.hidden = nextHidden;
  $('btnPreviewLogsToggle').setAttribute('aria-expanded', String(!nextHidden));
  $('btnPreviewLogsToggle').classList.toggle('active', !nextHidden);
});

document.querySelectorAll('[data-viewport]').forEach((b) => {
  b.addEventListener('click', () => {
    const vp = b.dataset.viewport || 'full';
    document.querySelectorAll('[data-viewport]').forEach((x) => x.classList.toggle('active', x === b));
    $('previewFrameWrap').setAttribute('data-viewport', vp);
  });
});

// Voice Prompt (Web Speech API)
(() => {
  const voiceBtn = $('btnVoicePrompt');
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!voiceBtn || !SpeechRec) {
    if (voiceBtn) {
      voiceBtn.title = 'Voice prompt not supported in this browser';
      voiceBtn.addEventListener('click', () => showToast('Speech-to-Text is not supported in this browser'));
    }
    return;
  }
  let rec = null;
  let recording = false;
  voiceBtn.addEventListener('click', () => {
    if (recording && rec) {
      rec.stop();
      return;
    }
    rec = new SpeechRec();
    rec.lang = navigator.language || 'en-US';
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onstart = () => { recording = true; voiceBtn.classList.add('voice-recording'); };
    rec.onend = () => { recording = false; voiceBtn.classList.remove('voice-recording'); };
    rec.onerror = (e) => { recording = false; voiceBtn.classList.remove('voice-recording'); showToast(`Voice error: ${e.error || 'failed'}`); };
    rec.onresult = (e) => {
      const text = e.results?.[0]?.[0]?.transcript || '';
      if (text) {
        const inp = $('promptInput');
        setChatDraft(inp.value ? `${inp.value.trimEnd()} ${text}` : text);
        inp.focus();
      }
    };
    rec.start();
  });
})();
$('btnPreviewStop').addEventListener('click', () => safeRun(async () => {
  await api('POST', `${repositoryToolRoot()}/preview/stop`, {});
  await loadPreview();
}));

// Skills Dialog
$('btnSkills').addEventListener('click', () => safeRun(async () => {
  const res = await api('GET', `/v1/skills?project=${encodeURIComponent(state.selectedProject || '')}`);
  state.skills = res.skills || [];
  const box = $('skillsList');
  box.textContent = '';
  for (const s of state.skills) {
    const label = document.createElement(s.manual_only ? 'div' : 'label');
    label.className = 'toggle-row';
    const info = document.createElement('span');
    info.textContent = `/${s.id} — ${s.description}`;
    if (s.manual_only) {
      const use = document.createElement('button');
      use.type = 'button';
      use.className = 'chip-btn';
      use.textContent = 'Use';
      use.addEventListener('click', () => {
        setChatDraft(`${s.slash} ${$('promptInput').value}`);
        $('dlgSkills').close();
        $('promptInput').focus();
      });
      label.append(info, use);
      box.appendChild(label);
      continue;
    }
    const chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.checked = Boolean(s.enabled);
    chk.addEventListener('change', () => safeRun(async () => {
      await api('POST', '/v1/skills/toggle', { project: state.selectedProject, skill_id: s.id, enabled: chk.checked });
    }));
    label.append(info, chk);
    box.appendChild(label);
  }
  $('dlgSkills').showModal();
}));

$('customSkillForm').addEventListener('submit', (e) => {
  e.preventDefault();
  safeRun(async () => {
    await api('POST', '/v1/skills/custom', {
      project: state.selectedProject,
      name: $('skillName').value,
      description: $('skillDesc').value,
      instruction: $('skillInstr').value,
    });
    $('customSkillForm').reset();
    $('dlgSkills').close();
    showToast('Skill added');
  });
});

// MCP Dialog
async function loadMcp() {
  const res = await api('GET', '/v1/mcp');
  const presets = $('mcpPresets');
  presets.textContent = '';
  for (const p of res.presets || []) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip-btn';
    b.textContent = `+ ${p.name}`;
    b.addEventListener('click', async () => {
      await api('POST', '/v1/mcp/upsert', { ...p, enabled: true });
      await loadMcp();
    });
    presets.appendChild(b);
  }
  const list = $('mcpList');
  list.textContent = '';
  for (const s of res.servers || []) {
    const row = document.createElement('div');
    row.className = 'toggle-row';
    const txt = document.createElement('span');
    txt.textContent = `${s.name} (${s.command} ${(s.args || []).join(' ')})`;
    const actions = document.createElement('div');
    actions.className = 'row-actions';
    const chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.checked = Boolean(s.enabled);
    chk.addEventListener('change', async () => {
      await api('POST', '/v1/mcp/toggle', { id: s.id, enabled: chk.checked });
    });
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'danger-btn small';
    del.textContent = 'Delete';
    del.addEventListener('click', async () => {
      await api('POST', '/v1/mcp/delete', { id: s.id });
      await loadMcp();
    });
    actions.append(chk, del);
    row.append(txt, actions);
    list.appendChild(row);
  }
}
$('btnMcp').addEventListener('click', () => safeRun(async () => { await loadMcp(); $('dlgMcp').showModal(); }));
$('mcpAddForm').addEventListener('submit', (e) => {
  e.preventDefault();
  safeRun(async () => {
    await api('POST', '/v1/mcp/upsert', {
      name: $('mcpName').value.trim(),
      command: $('mcpCmd').value.trim(),
      args: $('mcpArgs').value.trim().split(/\s+/).filter(Boolean),
      enabled: true,
    });
    $('mcpAddForm').reset();
    await loadMcp();
  });
});

// Coolify Dialog
function coolifyBody(extra = {}) {
  return {
    url: $('coolifyUrl').value.trim(),
    token: $('coolifyToken').value.trim(),
    project: state.selectedProject,
    ...extra,
  };
}
function selectedCoolifyAppUuid() {
  return $('coolifyAppUuid').value.trim() || $('coolifyAppSelect').value.trim();
}
$('coolifyAppSelect').addEventListener('change', () => {
  if ($('coolifyAppSelect').value) $('coolifyAppUuid').value = $('coolifyAppSelect').value;
});
let coolifyOverviewRequest = 0;
let coolifyAppsProject = '';
let coolifyApps = [];
async function loadCoolifyApps(useConnectionFields = false) {
  const project = state.selectedProject;
  const request = ++coolifyOverviewRequest;
  coolifyApps = [];
  $('coolifyLinkActions').hidden = true;
  $('btnLinkCoolify').disabled = true;
  $('coolifyOutput').textContent = 'Checking Coolify…';
  try {
    const res = await api('POST', '/v1/coolify/overview', {
      project,
      ...(useConnectionFields && { url: $('coolifyUrl').value.trim(), token: $('coolifyToken').value.trim() }),
    });
    if (request !== coolifyOverviewRequest || project !== state.selectedProject) return;
    coolifyAppsProject = project;
    coolifyApps = (res.apps || []).filter(app => app.uuid);
    for (const choices of [$('coolifyAppChoice'), $('coolifyAppSelect')]) {
      choices.textContent = '';
      const empty = document.createElement('option');
      empty.value = '';
      empty.textContent = 'Choose an application';
      choices.appendChild(empty);
      for (const app of coolifyApps) {
        const option = document.createElement('option');
        option.value = app.uuid;
        option.textContent = [app.name || app.uuid, app.git_branch, app.linked && 'Linked'].filter(Boolean).join(' · ');
        choices.appendChild(option);
      }
      choices.value = res.linked_uuid || '';
    }
    $('coolifyAppUuid').value = res.linked_uuid || '';
    $('coolifyLinkActions').hidden = !project || !coolifyApps.length;
    $('btnLinkCoolify').disabled = !$('coolifyAppChoice').value;
    $('coolifyOutput').textContent = res.linked_uuid
      ? 'This project has a linked app. Use Check Coolify in chat for its latest deployment.'
      : (coolifyApps.length ? 'Coolify is connected. Choose the app for this project.' : 'Coolify has no applications available.');
    $('coolifyDetails').hidden = !useConnectionFields;
    $('coolifyDetailsText').textContent = useConnectionFields ? JSON.stringify(res, null, 2) : '';
  } catch (err) {
    if (request === coolifyOverviewRequest) $('coolifyOutput').textContent = err.message;
  }
}

function openCoolifyDialog() {
  $('coolifyDetails').hidden = true;
  $('coolifyDetailsText').textContent = '';
  $('dlgCoolify').showModal();
  return loadCoolifyApps();
}
$('btnCoolify').addEventListener('click', openCoolifyDialog);
$('btnCoolifyTest').addEventListener('click', async () => {
  try {
    const res = await api('POST', '/v1/coolify/test', coolifyBody());
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyOverview').addEventListener('click', () => loadCoolifyApps(true));
$('coolifyAppChoice').addEventListener('change', () => {
  $('btnLinkCoolify').disabled = !$('coolifyAppChoice').value;
});
$('btnLinkCoolify').addEventListener('click', async () => {
  const project = state.selectedProject;
  const app = coolifyApps.find(candidate => candidate.uuid === $('coolifyAppChoice').value);
  if (!project || project !== coolifyAppsProject || !app || $('btnLinkCoolify').disabled) return;
  $('btnLinkCoolify').disabled = true;
  try {
    await api('POST', '/v1/coolify/link', {
      project, app_uuid: app.uuid, app_name: app.name, fqdn: app.fqdn,
      git_branch: app.git_branch, build_pack: app.build_pack, status: app.status,
    });
    if (project === state.selectedProject) await loadCoolifyApps();
  } catch (err) {
    if (project === state.selectedProject) {
      $('coolifyOutput').textContent = err.message;
      $('btnLinkCoolify').disabled = !$('coolifyAppChoice').value;
    }
  }
});
$('btnCoolifyDeployments').addEventListener('click', async () => {
  try {
    const res = await api('POST', '/v1/coolify/deployments', coolifyBody({ app_uuid: selectedCoolifyAppUuid() }));
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyDeploy').addEventListener('click', async () => {
  const app_uuid = selectedCoolifyAppUuid();
  if (!app_uuid) return showToast('Select or enter an App UUID first');
  try {
    const res = await api('POST', '/v1/coolify/deploy', coolifyBody({ app_uuid }));
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
    showToast('Deployment triggered');
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyLogs').addEventListener('click', async () => {
  const deployment_uuid = prompt('Deployment UUID (leave blank to auto-check latest via Deployments):', '');
  if (deployment_uuid === null) return;
  try {
    let targetUuid = deployment_uuid.trim();
    if (!targetUuid) {
      const deps = await api('POST', '/v1/coolify/deployments', coolifyBody({ app_uuid: selectedCoolifyAppUuid() }));
      const list = deps.deployments || deps.data || [];
      targetUuid = list[0]?.deployment_uuid || list[0]?.uuid || '';
    }
    if (!targetUuid) return ($('coolifyOutput').textContent = 'No deployment UUID found.');
    const res = await api('POST', '/v1/coolify/deployment-logs', coolifyBody({ deployment_uuid: targetUuid }));
    $('coolifyOutput').textContent = typeof res.logs === 'string' ? res.logs : JSON.stringify(res, null, 2);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyLink').addEventListener('click', async () => {
  if (!state.selectedProject) return showToast('Select a project first');
  const app_uuid = selectedCoolifyAppUuid();
  if (!app_uuid) return showToast('Select or enter an App UUID first');
  try {
    const res = await api('POST', '/v1/coolify/link', coolifyBody({ app_uuid }));
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
    showToast(`Linked ${state.selectedProject} to ${app_uuid}`);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyUnlink').addEventListener('click', async () => {
  if (!state.selectedProject) return showToast('Select a project first');
  try {
    const res = await api('POST', '/v1/coolify/unlink', { project: state.selectedProject });
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
    showToast(`Unlinked ${state.selectedProject}`);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyStaging').addEventListener('click', async () => {
  if (!state.selectedProject) return showToast('Select a project first');
  try {
    const res = await api('POST', '/v1/coolify/create-staging', coolifyBody());
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
    showToast('Staging app created');
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifySync').addEventListener('click', async () => {
  try {
    const res = await api('POST', '/v1/coolify/sync', coolifyBody());
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
    showToast('Coolify runtime synced');
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});

let settingsSection = 'connection';
let settingsReturnView = 'chat';
let settingsTrigger = null;
let settingsRequest = 0;

function switchSettingsTab(section, focus = false) {
  settingsSection = section;
  for (const button of document.querySelectorAll('[data-settings-tab]')) {
    if (button.dataset.settingsTab === section) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  for (const pane of document.querySelectorAll('[data-settings-pane]')) {
    pane.hidden = pane.dataset.settingsPane !== section;
  }
  if (focus) {
    $('settingsLayout').classList.remove('settings-categories');
    $(`settings-${section}-title`).focus();
    $('settingsDetail').scrollTop = 0;
  }
  return loadSettingsSection(section);
}

async function testSettingsBridge() {
  const status = $('settingsBridgeStatus');
  status.textContent = 'Checking…';
  status.dataset.status = '';
  $('settingsBridgeUrl').textContent = window.location.origin;
  try {
    const response = await fetch('/health', { cache: 'no-store' });
    if (!response.ok || !(await response.json()).ok) throw new Error();
    status.textContent = 'Connected';
    status.dataset.status = 'online';
  } catch {
    status.textContent = 'Bridge unavailable';
    status.dataset.status = 'offline';
  }
}

async function loadSettingsSection(section) {
  const request = ++settingsRequest;
  const current = () => request === settingsRequest && state.view === 'settings';
  if (section === 'connection') return testSettingsBridge();
  if (section === 'projects') {
    const project = state.selectedProject;
    const editor = $('settingsInstructionsEditor');
    const save = $('btnSettingsSaveInstructions');
    save.disabled = true;
    editor.disabled = true;
    $('settingsProjectName').textContent = project || 'No project selected';
    if (!project) { editor.value = ''; return; }
    const instructions = await api('GET', `/v1/projects/${encodeURIComponent(project)}/instructions`);
    if (!current() || project !== state.selectedProject) return;
    editor.value = instructions.content || '';
    editor.dataset.project = project;
    editor.disabled = false;
    save.disabled = false;
    return;
  }
  const optional = (path) => api('GET', path).catch(() => null);
  if (section === 'agents') {
    const [agents, slm, auth, secrets] = await Promise.all(
      ['/v1/agents', '/v1/slm/status', '/v1/server/auth-status', '/v1/settings/secrets'].map(optional));
    if (!current()) return;
    renderSettingsDiagnostics(agents?.agents || [], slm, auth);
    if (secrets) applySecretsSummary(secrets, 'providers');
    return;
  }
  const [settings, secrets] = await Promise.all(
    ['/v1/settings', '/v1/settings/secrets'].map(optional));
  if (!current()) return;
  if (secrets) applySecretsSummary(secrets, section === 'account' ? 'github' : 'coolify');
  if (section === 'account') {
    if (settings) $('chkCodexBypass').checked = Boolean(settings.codex_proot_sandbox_bypass);
    return;
  }
  $('webhookStatusText').textContent = settings?.notify_webhook_configured ? 'Configured' : 'Not configured';
  return loadServerOps();
}

async function openSettings(section = 'connection', trigger = null) {
  if (state.view !== 'settings') {
    settingsReturnView = state.view;
    settingsTrigger = trigger;
  }
  closeSidebarMobile();
  await switchView('settings');
  $('settingsLayout').classList.toggle('settings-categories', section === 'connection');
  $('settingsTitle').focus();
  await switchSettingsTab(section, section !== 'connection');
}
for (const button of document.querySelectorAll('[data-settings-tab]')) {
  button.addEventListener('click', () => safeRun(() => switchSettingsTab(button.dataset.settingsTab, true)));
}
$('btnSettingsCategories').addEventListener('click', () => {
  $('settingsLayout').classList.add('settings-categories');
  document.querySelector('[data-settings-tab][aria-current="page"]')?.focus();
});
$('btnExitSettings').addEventListener('click', () => safeRun(async () => {
  settingsRequest++;
  for (const field of document.querySelectorAll('[data-settings-credentials] input[type="password"]')) field.value = '';
  await switchView(settingsReturnView);
  settingsTrigger?.focus();
}));
$('btnSettingsTestBridge').addEventListener('click', testSettingsBridge);
$('btnSettingsPairDevice').addEventListener('click', () => $('btnToken').click());
$('btnSettingsAccount').addEventListener('click', () => $('btnToken').click());

function applySecretsSummary(sec, group) {
  const s = sec?.keys || {};
  const setBadge = (id, info) => {
    const el = $(id);
    if (!el) return;
    const isSet = Boolean(info?.configured);
    el.textContent = isSet ? (info.hint || 'Set') : 'Not set';
    el.classList.toggle('is-set', isSet);
  };
  setBadge('badgeOpenaiKey', s.OPENAI_API_KEY);
  setBadge('badgeAnthropicKey', s.ANTHROPIC_API_KEY);
  setBadge('badgeGeminiKey', s.GEMINI_API_KEY);
  setBadge('badgeGithubToken', s.GITHUB_TOKEN);
  setBadge('badgeCoolifyToken', s.COOLIFY_TOKEN);
  if (group === 'github') {
    $('secretGithubUser').value = sec?.github_user || '';
    $('secretGithubEmail').value = sec?.github_email || '';
  }
  if (group === 'coolify') $('secretCoolifyUrl').value = sec?.coolify_url || '';
}

function makeDiagCard(title, badgeText, isOk, subtitle) {
  const card = document.createElement('div');
  card.className = 'diag-card';
  const head = document.createElement('div');
  head.className = 'diag-card-head';
  const t = document.createElement('span');
  t.textContent = title;
  const b = document.createElement('span');
  b.className = `badge-pill${isOk ? ' is-set' : ''}`;
  b.textContent = badgeText;
  head.append(t, b);
  const sub = document.createElement('div');
  sub.className = 'diag-card-sub';
  sub.textContent = subtitle || '—';
  card.append(head, sub);
  return card;
}

function renderSettingsDiagnostics(agentsList, slm, auth) {
  const agBox = $('settingsAgentsCards');
  if (agBox) {
    if (agentsList) agBox.textContent = '';
    if (agentsList && !agentsList.length) {
      agBox.innerHTML = '<p class="muted">No agents reported.</p>';
    } else {
      for (const a of agentsList || []) {
        const name = a.display_name || a.label || a.name || a.id || 'agent';
        const ok = Boolean(a.available);
        const sub = ok ? [a.version || 'Version unavailable', a.path || a.binary].filter(Boolean).join(' · ') : 'Install from Server & diagnostics';
        agBox.appendChild(makeDiagCard(name, ok ? 'Installed' : 'Missing', ok, sub));
      }
    }
  }
  const slmBox = $('settingsSlmCard');
  if (slmBox && slm) {
    slmBox.textContent = '';
    const installed = Boolean(slm.installed || slm.running || slm.available);
    const models = Array.isArray(slm.models) ? slm.models : [];
    const modelSub = models.length ? `Models: ${models.join(', ')}` : 'No GGUF models downloaded yet';
    slmBox.appendChild(makeDiagCard('llama.cpp Binary', installed ? 'Installed' : 'Not Installed', installed, slm.binary || 'llama-cli'));
    slmBox.appendChild(makeDiagCard('Local Models', models.length ? `${models.length} Ready` : 'None', models.length > 0, modelSub));
    updateSlmProgressUi(slm.download_progress);
  }
  const authBox = $('settingsAuthCards');
  if (authBox && auth) {
    authBox.textContent = '';
    for (const key of ['codex', 'claude', 'agy', 'github']) {
      const info = auth[key] || {};
      const ok = Boolean(info.signed_in);
      const label = info.label || key.toUpperCase();
      authBox.appendChild(makeDiagCard(label, ok ? 'Configured' : 'Unverified', ok, info.detail || ''));
    }
  }
}

let slmPollTimer = null;
function updateSlmProgressUi(prog) {
  const bar = $('slmProgressBar');
  const txt = $('slmDownloadStatus');
  if (!bar || !txt) return;
  if (!prog || !prog.status) {
    bar.hidden = true;
    txt.textContent = '';
    return;
  }
  const pct = Number(prog.percent || 0);
  if (prog.status === 'downloading') {
    bar.hidden = false;
    bar.value = pct;
    txt.textContent = `Downloading ${prog.model}: ${pct}% (${prog.downloaded_mb || 0} / ${prog.total_mb || '?'} MB)`;
    clearTimeout(slmPollTimer);
    slmPollTimer = setTimeout(() => {
      if (state.view === 'settings' && settingsSection === 'agents') {
        api('GET', '/v1/slm/status').then((s) => renderSettingsDiagnostics(null, s, null)).catch(() => {});
      }
    }, 1500);
  } else if (prog.status === 'completed') {
    bar.hidden = true;
    txt.textContent = `✓ Downloaded ${prog.model} (100%)`;
  } else {
    bar.hidden = true;
    txt.textContent = `Download status: ${prog.status}`;
  }
}

$('btnSlmDownload').addEventListener('click', () => safeRun(async () => {
  const model = $('slmModelSelect').value;
  $('btnSlmDownload').disabled = true;
  try {
    const res = await api('POST', '/v1/slm/download', { model });
    if (res.status === 'completed') {
      showToast(`Model already downloaded: ${model}`);
    } else {
      showToast(`Started downloading ${model}…`);
    }
    const slm = await api('GET', '/v1/slm/status');
    renderSettingsDiagnostics(null, slm, null);
  } finally {
    $('btnSlmDownload').disabled = false;
  }
}));

async function refreshAuthStatus() {
  const res = await api('GET', '/v1/server/auth-status');
  renderSettingsDiagnostics(null, null, res);
}

$('btnSettings').addEventListener('click', (event) => safeRun(() => openSettings('connection', event.currentTarget)));
$('btnRefreshAuthStatus').addEventListener('click', () => safeRun(refreshAuthStatus));

const settingsCredentialFields = {
  github: { GITHUB_TOKEN: 'secretGithubToken', GITHUB_USER: 'secretGithubUser', GITHUB_EMAIL: 'secretGithubEmail' },
  providers: { OPENAI_API_KEY: 'secretOpenaiKey', ANTHROPIC_API_KEY: 'secretAnthropicKey', GEMINI_API_KEY: 'secretGeminiKey' },
  coolify: { COOLIFY_URL: 'secretCoolifyUrl', COOLIFY_TOKEN: 'secretCoolifyToken' },
};
for (const form of document.querySelectorAll('[data-settings-credentials]')) {
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    return safeRun(async () => {
      const fields = Object.entries(settingsCredentialFields[form.dataset.settingsCredentials]);
      const payload = {};
      for (const [key, id] of fields) {
        const field = $(id);
        if (field.type !== 'password' || field.value.trim()) payload[key] = field.value.trim();
      }
      if (!Object.keys(payload).length) return;
      const summary = await api('PUT', '/v1/settings/secrets', payload);
      for (const [, id] of fields) if ($(id).type === 'password') $(id).value = '';
      applySecretsSummary(summary, form.dataset.settingsCredentials);
      showToast('Settings saved');
    });
  });
}

$('btnSettingsSaveInstructions').addEventListener('click', () => safeRun(async () => {
  const editor = $('settingsInstructionsEditor');
  if (editor.disabled || !state.selectedProject || editor.dataset.project !== state.selectedProject) return;
  await api('PUT', `/v1/projects/${encodeURIComponent(state.selectedProject)}/instructions`, {
    content: editor.value,
  });
  showToast('AGENTS.md saved');
}));

$('btnRunGitAudit').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return showToast('Select a project first');
  $('gitAuditStatus').textContent = 'Running Git security & hygiene audit…';
  const res = await api('POST', `${repositoryToolRoot()}/git/audit`, {});
  $('gitAuditStatus').textContent = res.clean ? 'Clean — no issues detected.' : 'Findings detected — review below.';
  $('gitAuditFindings').textContent = JSON.stringify(res, null, 2);
}));
$('chkCodexBypass').addEventListener('change', () => safeRun(async () => {
  await api('PUT', '/v1/settings', { codex_proot_sandbox_bypass: $('chkCodexBypass').checked });
  showToast('Settings saved');
}));
$('btnSaveWebhook').addEventListener('click', () => safeRun(async () => {
  const res = await api('PUT', '/v1/settings', { notify_webhook_url: $('webhookUrlInput').value.trim() });
  $('webhookStatusText').textContent = res.notify_webhook_configured
    ? `Configured (${res.notify_webhook_hint || 'active'})`
    : 'Not configured';
  $('webhookUrlInput').value = '';
  showToast('Webhook saved');
}));
$('btnTestWebhook').addEventListener('click', () => safeRun(async () => {
  await api('POST', '/v1/settings/test-webhook', {});
  showToast('Test notification sent');
}));

// Docker View
async function loadDocker() {
  if (!state.selectedProject) return;
  const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/docker`);
  $('dockerStatusLabel').textContent = res.available
    ? (res.has_compose ? `Compose (${(res.compose_files || []).join(', ')})` : 'Docker ready (no compose file)')
    : 'Docker CLI not installed on server';
  $('dockerContainersBox').textContent = res.error || JSON.stringify(res.containers || [], null, 2);
}
async function runDockerAction(action) {
  if (!state.selectedProject) return showToast('Select a project first');
  const res = await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/docker/action`, { action });
  $('dockerLogsBox').textContent = res.output || `docker compose ${action} completed`;
  await loadDocker();
  showToast(`Docker ${action} done`);
}
$('btnDockerRefresh').addEventListener('click', () => safeRun(loadDocker));
$('btnDockerUp').addEventListener('click', () => safeRun(() => runDockerAction('up')));
$('btnDockerRestart').addEventListener('click', () => safeRun(() => runDockerAction('restart')));
$('btnDockerDown').addEventListener('click', () => safeRun(() => runDockerAction('down')));
$('btnDockerLogs').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return;
  const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/docker/logs`);
  $('dockerLogsBox').textContent = res.logs || '(no logs)';
}));

// Instructions (AGENTS.md), Memory & Export .zip
$('btnInstructions').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return showToast('Select a project first');
  const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/instructions`);
  $('instructionsEditor').value = res.content || '';
  $('dlgInstructions').showModal();
}));
$('btnSaveInstructions').addEventListener('click', () => safeRun(async () => {
  await api('PUT', `/v1/projects/${encodeURIComponent(state.selectedProject)}/instructions`, {
    content: $('instructionsEditor').value,
  });
  $('dlgInstructions').close();
  showToast('Saved AGENTS.md');
}));
$('btnMemory').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) return showToast('Select a project first');
  const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/memory`);
  $('memoryBox').textContent = res.content || '(no Hermes memory recorded yet)';
  $('dlgMemory').showModal();
}));
$('btnExportZip').addEventListener('click', () => {
  if (!state.selectedProject) return showToast('Select a project first');
  window.open(`/v1/projects/${encodeURIComponent(state.selectedProject)}/export/download`, '_blank', 'noopener');
});

// Server Ops (Git Pull, Restart Service, JDK 17 + Android SDK)
let opsTimer = null;
let previousCliStatus = null;
async function loadServerOps() {
  clearTimeout(opsTimer);
  const res = await api('GET', '/v1/server/ops');
  $('opsRepoStatus').textContent = `Repo: ${res.repo_dir} (${res.branch || '?'} @ ${res.head || '?'}) · Service: ${res.service_state}`;
  const sdkTxt = res.android_sdk ? `${res.android_sdk}${res.android_platform_35 ? ' (API 35 ready)' : ' (missing API 35)'}` : 'Not installed';
  $('opsToolchainStatus').textContent = [
    res.java_version ? `JDK ${res.java_version} · ${res.java_path || 'Java found'}` : 'JDK 17 unavailable',
    `Android SDK: ${sdkTxt}`, res.android_toolchain_ready ? 'Build tools ready' : '',
  ].filter(Boolean).join(' · ');
  $('btnOpsInstallToolchain').textContent = res.android_toolchain_ready
    ? 'Verify existing Android toolchain' : 'Set up Android toolchain';
  const clis = res.clis || {};
  $('opsClisStatus').textContent = Object.entries(clis).map(([name, available]) => {
    const detail = res.cli_details?.[name] || {};
    return available ? `${name}: ${detail.version || 'Installed'} ${detail.path || ''}` : `${name}: Missing`;
  }).join(' · ') || 'Unknown';
  const cliStatus = JSON.stringify(res.cli_details || clis);
  if (cliStatus !== previousCliStatus && Object.keys(clis).length) {
    const inventory = await api('GET', '/v1/agents').catch(() => null);
    if (inventory?.agents) {
      previousCliStatus = cliStatus;
      state.agents = inventory.agents;
      renderAgents();
    }
  }
  renderAdbDevices(res);
  const job = res.toolchain_job || {};
  const cjob = res.cli_job || {};
  const logs = (cjob.running || (cjob.logs && cjob.logs.length && !job.running)) ? cjob.logs : job.logs;
  if (logs && logs.length) {
    $('opsLogBox').textContent = logs.join('\n');
  }
  if ((job.running || cjob.running) && state.view === 'settings' && settingsSection === 'server') {
    opsTimer = setTimeout(() => safeRun(loadServerOps), 2000);
  }
}
$('btnServerOps').addEventListener('click', (event) => safeRun(() => openSettings('server', event.currentTarget)));
$('btnOpsRefresh').addEventListener('click', () => safeRun(loadServerOps));

function renderAdbDevices(res) {
  const box = $('opsAdbCards');
  if (!box) return;
  box.textContent = '';
  if (!res.adb_available) {
    box.appendChild(makeDiagCard('ADB Binary', 'Not Found', false, 'Check Android SDK platform-tools on the Bridge.'));
    return;
  }
  box.appendChild(makeDiagCard('ADB Binary', res.adb_version || 'Available', true, res.adb_path || ''));
  if (res.error || res.adb_error) {
    box.appendChild(makeDiagCard('ADB scan failed', 'Check Bridge', false, res.error || res.adb_error));
  }
  if (Array.isArray(res.discovered)) {
    const list = $('adbDiscovered');
    list.textContent = '';
    for (const address of res.discovered) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'chip-btn';
      button.textContent = 'Use ' + address;
      button.addEventListener('click', () => { $('adbConnectInput').value = address; });
      list.appendChild(button);
    }
    if (!res.discovered.length) list.textContent = 'No wireless endpoints found. Enter the connection address manually.';
  }
  const devs = res.adb_devices || res.devices || [];
  if (!devs.length) {
    box.appendChild(makeDiagCard('No Devices Connected', '0 Devices', false, 'Pair the device first, then enter its connection IP and port.'));
  } else {
    for (const d of devs) {
      const ok = d.state === 'device';
      const title = d.model ? `${d.model.replace(/_/g, ' ')}` : d.serial;
      const sub = `${d.serial}${d.device ? ` · ${d.device}` : ''}`;
      box.appendChild(makeDiagCard(title, d.state || 'unknown', ok, sub));
    }
  }
  loadProjectApksForAdb(devs).catch(() => {});
}

async function loadProjectApksForAdb(devs) {
  const box = $('opsApkList');
  if (!box) return;
  box.textContent = '';
  if (!state.selectedProject) return;
  const onlineDevs = (devs || []).filter((d) => d.state === 'device');
  const apkRes = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/apks`).catch(() => null);
  const apks = apkRes?.apks || [];
  if (!apks.length) return;
  for (const a of apks.slice(0, 4)) {
    const apkPath = a.path || a.name || '';
    if (!apkPath) continue;
    const row = document.createElement('div');
    row.className = 'repo-item';
    const meta = document.createElement('div');
    meta.className = 'repo-item-meta';
    const t = document.createElement('strong');
    t.textContent = `📦 ${apkPath}`;
    const s = document.createElement('small');
    s.textContent = a.size_mb ? `${a.size_mb} MB` : 'Built APK';
    meta.append(t, s);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'primary-btn small';
    btn.textContent = onlineDevs.length ? `📲 Install (${onlineDevs[0].model || onlineDevs[0].serial})` : '📲 Install (no device)';
    btn.disabled = !onlineDevs.length;
    btn.addEventListener('click', () => safeRun(async () => {
      btn.disabled = true;
      btn.textContent = 'Installing…';
      try {
        const ir = await api('POST', '/v1/server/ops/adb/install', {
          project: state.selectedProject,
          apk_path: apkPath,
          serial: onlineDevs[0]?.serial || '',
        });
        $('opsLogBox').textContent = ir.output || 'Installed APK';
        showToast('APK installed to device!');
      } finally {
        btn.disabled = false;
        btn.textContent = `📲 Install (${onlineDevs[0].model || onlineDevs[0].serial})`;
      }
    }));
    row.append(meta, btn);
    box.appendChild(row);
  }
}

$('btnAdbRefresh').addEventListener('click', () => safeRun(async () => {
  const res = await api('GET', '/v1/server/ops/adb');
  renderAdbDevices(res);
}));
$('btnAdbPair').addEventListener('click', async () => {
  const target = $('adbPairInput').value.trim();
  const code = $('adbPairCode').value.trim();
  if (!target || !/^\d{6}$/.test(code)) {
    $('adbActionStatus').textContent = 'Enter the pairing IP, port and six-digit code.';
    return;
  }
  $('adbPairCode').value = '';
  const button = $('btnAdbPair');
  button.disabled = true;
  $('adbActionStatus').textContent = 'Pairing…';
  try {
    const result = await api('POST', '/v1/server/ops/adb/pair', { target, code });
    $('adbActionStatus').textContent = result.message;
  } catch (error) {
    $('adbActionStatus').textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
$('btnAdbConnect').addEventListener('click', () => safeRun(async () => {
  const target = $('adbConnectInput').value.trim();
  if (!target) return showToast('Enter the connection IP and port from Wireless debugging');
  const res = await api('POST', '/v1/server/ops/adb/connect', { target });
  $('adbActionStatus').textContent = res.output || 'ADB connect attempted';
  renderAdbDevices(res);
  showToast(res.ok ? `Connected ${target}` : 'ADB connect finished (check log)');
}));
document.querySelectorAll('[data-install-cli]').forEach((btn) => {
  btn.addEventListener('click', () => safeRun(async () => {
    const target = btn.dataset.installCli;
    await api('POST', '/v1/server/ops/install-cli', { target });
    showToast(`Installing ${target}…`);
    await loadServerOps();
  }));
});
$('btnGenImage').addEventListener('click', () => {
  if (!state.selectedProject) return showToast('Select a project first');
  $('genImgPreviewBox').textContent = '';
  $('dlgGenImage').showModal();
});
$('genImageForm').addEventListener('submit', (e) => {
  e.preventDefault();
  safeRun(async () => {
    const btn = $('btnGenImgSubmit');
    btn.disabled = true;
    btn.textContent = 'Generating…';
    try {
      const res = await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/images/generate`, {
        prompt: $('genImgPrompt').value.trim(),
        out_path: $('genImgOut').value.trim(),
        provider: $('genImgProvider').value,
        style_mode: $('genImgStyle').value,
      });
      const box = $('genImgPreviewBox');
      box.textContent = '';
      const card = createImageCard(res.path, res.path);
      if (card) box.appendChild(card);
      showToast(`Saved ${res.path}`);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Generate';
    }
  });
});
$('btnOpsPull').addEventListener('click', () => safeRun(async () => {
  $('opsLogBox').textContent = 'Running git pull --ff-only...';
  const res = await api('POST', '/v1/server/ops/pull', {});
  $('opsLogBox').textContent = res.output || 'Already up to date.';
  await loadServerOps();
  showToast('Server pulled');
}));
$('btnOpsRestart').addEventListener('click', () => safeRun(async () => {
  if (!confirm('Restart omnidev-bridge.service now?')) return;
  const res = await api('POST', '/v1/server/ops/restart', {});
  $('opsLogBox').textContent = res.message || 'Restarting...';
  showToast('Restarting service…');
  setTimeout(() => location.reload(), 3500);
}));
$('btnOpsInstallToolchain').addEventListener('click', () => safeRun(async () => {
  await api('POST', '/v1/server/ops/install-android-toolchain', {});
  showToast('Installing JDK 17 + Android SDK…');
  await loadServerOps();
}));
$('btnOpsCleanTemp').addEventListener('click', () => safeRun(async () => {
  const button = $('btnOpsCleanTemp');
  button.disabled = true;
  try {
    const result = await api('POST', '/v1/server/ops/clean-temp', {});
    const status = $('opsCleanupStatus');
    status.textContent = result.supported
      ? `Removed ${result.removed} expired temp folder(s). Could not clean: ${result.failed}.`
      : 'Automatic temp cleanup is unavailable on this server.';
    status.hidden = false;
  } finally {
    button.disabled = false;
  }
}));

bootstrap();

// Background sync so projects & tasks created from mobile/APK appear automatically in Web UI
async function syncWorkspaceLists() {
  if (!state.token || document.hidden) return;
  try {
    const projRes = await api('GET', '/v1/projects');
    const nextProjects = projRes.projects || [];
    if (JSON.stringify(nextProjects) !== JSON.stringify(state.projects)) {
      state.projects = nextProjects;
      if (!state.selectedProject && state.projects.length) {
        state.selectedProject = state.projects[0].name;
      }
      renderProjects();
    }
    if (state.selectedProject) {
      const tasksRes = await api('GET', `/v1/tasks?project=${encodeURIComponent(state.selectedProject)}`);
      const nextTasks = tasksRes.tasks || [];
      if (JSON.stringify(nextTasks) !== JSON.stringify(state.tasks)) {
        state.tasks = nextTasks;
        renderTasks();
      }
    }
  } catch { /* ignore transient offline ticks */ }
}
setInterval(syncWorkspaceLists, 8000);
window.addEventListener('focus', syncWorkspaceLists);

// Project run profiles and per-repository tools.
const runProfilesDialog = $('dlgRunProfiles');
let runProfilesProject = '';
let runProfilesData;
let runProfilesPoll;
const runProfilesPath = () => `/v1/projects/${encodeURIComponent(runProfilesProject)}/run-preview`;

function renderRunServices() {
  const profile = runProfilesData.profiles[Number($('runProfileSelect').value) - 1];
  $('runProfileName').value = profile?.name || '';
  $('runServices').textContent = '';
  for (const repo of Object.keys(runProfilesData.repositories)) {
    const service = profile?.services.find(item => item.repository === repo);
    const row = document.createElement('section');
    row.className = 'card run-service';
    row.dataset.repository = repo;
    const title = document.createElement('h3');
    title.textContent = repo || runProfilesProject;
    const status = document.createElement('span');
    status.className = 'muted run-service-status';
    const controls = document.createElement('div');
    controls.className = 'row-actions';
    for (const action of ['Run', 'Stop', 'Logs', 'Preview']) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'chip-btn';
      button.textContent = action;
      button.addEventListener('click', () => safeRun(async () => {
        const project = runProfilesProject;
        const root = `/v1/projects/${encodeURIComponent(project)}` + (repo ? `/repos/${encodeURIComponent(repo)}` : '');
        if (action === 'Preview') {
          if (state.selectedProject !== project) return;
          if (repo !== state.selectedRepository) {
            state.selectedRepository = repo;
            $('repositorySelect').value = repo;
            resetRepositoryTools();
          }
          runProfilesDialog.close();
          await switchView('preview');
        } else if (action === 'Logs') {
          const data = await api('GET', root + '/preview');
          row.querySelector('pre').textContent = (data.logs || []).join('\n') || 'No output yet.';
          row.querySelector('pre').hidden = false;
        } else {
          await api('POST', root + '/preview/' + (action === 'Run' ? 'start' : 'stop'), {});
          await refreshRunProfiles();
        }
      }));
      controls.appendChild(button);
    }
    const include = document.createElement('label');
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'run-include';
    checkbox.checked = Boolean(service);
    include.append(checkbox, document.createTextNode(' Include in profile'));
    const health = document.createElement('input');
    health.className = 'run-health';
    health.setAttribute('aria-label', 'Health check path');
    health.value = service?.health_path || '/';
    const after = document.createElement('fieldset');
    const legend = document.createElement('legend');
    legend.textContent = 'Wait for';
    after.appendChild(legend);
    for (const dependency of Object.keys(runProfilesData.repositories).filter(name => name !== repo)) {
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.className = 'run-after';
      input.value = dependency;
      input.checked = service?.after.includes(dependency) || false;
      label.append(input, document.createTextNode(' ' + dependency));
      after.appendChild(label);
    }
    const logs = document.createElement('pre');
    logs.className = 'mono-box';
    logs.hidden = true;
    row.append(title, status, controls, include, health);
    if (after.children.length > 1) row.appendChild(after);
    row.appendChild(logs);
    $('runServices').appendChild(row);
  }
}

async function refreshRunProfiles(render = false) {
  const project = runProfilesProject;
  const result = await api('GET', runProfilesPath());
  if (project !== runProfilesProject) return;
  runProfilesData = result;
  if (render) {
    $('runProfileSelect').replaceChildren(new Option('New profile', '0'));
    result.profiles.forEach((profile, index) => $('runProfileSelect').add(new Option(profile.name, String(index + 1))));
    renderRunServices();
  }
  $('runProfileStatus').textContent = result.run ? result.run.profile + ' · ' + result.run.status : '';
  for (const row of $('runServices').children) {
    const repo = row.dataset.repository;
    const service = result.repositories[repo];
    const runStatus = result.run?.services[repo];
    row.querySelector('.run-service-status').textContent =
      runStatus ? `${service.status} · ${runStatus}` : service.status;
  }
}
$('btnRunProfiles').addEventListener('click', () => safeRun(async () => {
  if (!state.selectedProject) throw new Error('Select a project first');
  runProfilesProject = state.selectedProject;
  await refreshRunProfiles(true);
  runProfilesDialog.showModal();
  runProfilesPoll = setInterval(() => refreshRunProfiles().catch(() => {}), 1800);
}));
runProfilesDialog.addEventListener('close', () => clearInterval(runProfilesPoll));
$('runProfileSelect').addEventListener('change', () => safeRun(async () => {
  renderRunServices();
  await refreshRunProfiles();
}));
$('btnSaveRunProfile').addEventListener('click', () => safeRun(async () => {
  const name = $('runProfileName').value.trim();
  const services = [...$('runServices').children].filter(row => row.querySelector('.run-include').checked).map(row => ({
    repository: row.dataset.repository,
    health_path: row.querySelector('.run-health').value.trim(),
    after: [...row.querySelectorAll('.run-after:checked')].map(field => field.value),
  }));
  const selected = Number($('runProfileSelect').value) - 1;
  const profiles = runProfilesData.profiles.slice();
  if (selected < 0) profiles.push({ name, services });
  else profiles[selected] = { name, services };
  await api('PUT', runProfilesPath(), { profiles });
  await refreshRunProfiles(true);
  $('runProfileSelect').value = String(selected < 0 ? profiles.length : selected + 1);
  renderRunServices();
  await refreshRunProfiles();
}));
$('btnStartRunProfile').addEventListener('click', () => safeRun(async () => {
  const profile = runProfilesData.profiles[Number($('runProfileSelect').value) - 1];
  if (!profile) throw new Error('Save and select a profile before running');
  await api('POST', runProfilesPath(), { profile: profile.name });
  await refreshRunProfiles();
}));

let previewLinkOrigin = '';
let activePreviewLink;
let previewLinkBookmark;
let previewLinkPoll;

function previewLinkPath(value) {
  return typeof value === 'string' && /^\/(?!\/)[a-z0-9_./~-]{0,180}$/i.test(value) &&
    !value.includes('//') && !value.split('/').some(part => part.startsWith('.')) ? value : '';
}

function updatePreviewLinkStatus(message = '') {
  $('previewLinkStatus').textContent = message;
  $('previewLinkStatus').hidden = !message;
}

function setPreviewLinkControls(ready, canGoBack = false) {
  $('btnPreviewLinkBack').disabled = !ready || !canGoBack;
  $('btnPreviewLinkReport').disabled = !ready;
}

function sendPreviewLinkCommand(command) {
  if (previewLinkOrigin && state.view === 'preview') {
    $('previewFrame').contentWindow?.postMessage(command, previewLinkOrigin);
  }
}

window.addEventListener('message', event => {
  if (event.origin !== previewLinkOrigin || event.source !== $('previewFrame').contentWindow ||
      !activePreviewLink || state.view !== 'preview') return;
  const data = event.data;
  const current = activePreviewLink;
  if (data?.type === 'omnidev-preview-state') {
    clearTimeout(current.readyTimeout);
    if (!current.ready) {
      current.ready = true;
      updatePreviewLinkStatus();
    }
    const path = previewLinkPath(data.path);
    if (path) {
      if (current.restore?.path === path) {
        sendPreviewLinkCommand({ type: 'omnidev-preview-scroll', y: current.restore.y });
        current.restore = null;
      }
      const y = Number.isSafeInteger(data.y) ? Math.max(0, Math.min(data.y, 1_000_000)) : 0;
      previewLinkBookmark = { key: current.key, path, y };
    }
    setPreviewLinkControls(true, data.canGoBack === true);
  } else if (data?.type === 'omnidev-preview-reload-pending') {
    updatePreviewLinkStatus('Build finished. Use Reload when you are done editing the page.');
  } else if (data?.type === 'omnidev-preview-issue' && current.picking && current.draftKey === chatDraftKey()) {
    const path = previewLinkPath(data.path) || current.path;
    const selector = typeof data.element === 'string' && /^[a-z0-9(): >-]{1,250}$/.test(data.element) ? data.element : 'page';
    const errors = Number.isSafeInteger(data.errors) ? Math.max(0, Math.min(data.errors, 999)) : 0;
    const details = `Preview issue on ${current.repository || current.project} ${path}\nElement: ${selector}\nBrowser errors observed: ${errors}`;
    setChatDraft([$('promptInput').value, details].filter(Boolean).join('\n\n'));
    void switchView('chat');
    $('promptInput').focus();
    showToast('Issue added to the draft. Describe the problem or attach a screenshot before sending.');
  }
});
$('previewFrame').addEventListener('load', () => {
  if (activePreviewLink?.picking) {
    activePreviewLink.picking = false;
    $('btnPreviewLinkReport').textContent = 'Report issue';
    updatePreviewLinkStatus();
  }
  sendPreviewLinkCommand('omnidev-preview-status');
});
$('btnPreviewLinkBack').addEventListener('click', () => sendPreviewLinkCommand('omnidev-preview-back'));
$('btnPreviewBackToChat').addEventListener('click', () => void switchView('chat'));
$('btnPreviewLinkReport').addEventListener('click', () => {
  if (!activePreviewLink) return;
  const picking = activePreviewLink.picking = !activePreviewLink.picking;
  $('btnPreviewLinkReport').textContent = picking ? 'Cancel selection' : 'Report issue';
  updatePreviewLinkStatus(picking ? 'Select the part of the page you want to report.' : '');
  sendPreviewLinkCommand(picking ? 'omnidev-preview-pick' : 'omnidev-preview-cancel-pick');
});
async function pollPreviewBuild(current) {
  if (current.polling || !$('previewLinkAutoReload').checked) return;
  current.polling = true;
  try {
    const task = await api('GET', `/v1/tasks/${encodeURIComponent(current.task)}`);
    if (activePreviewLink !== current || !$('previewLinkAutoReload').checked) return;
    const previous = current.buildTimestamp;
    current.buildTimestamp = task.updated_at;
    if (previous != null && previous !== task.updated_at && task.mode === 'build' && task.status === 'COMPLETED') {
      current.restore = previewLinkBookmark?.key === current.key ? previewLinkBookmark : null;
      sendPreviewLinkCommand('omnidev-preview-auto-reload');
    }
  } catch { /* Recheck on the next poll. */ }
  finally { current.polling = false; }
}

function previewLinkCard(event, task) {
  let reference;
  try { reference = JSON.parse(event.message); } catch { return null; }
  if (!task || !Number.isSafeInteger(event.seq) || !reference?.path) return null;
  const card = document.createElement('div');
  card.className = 'msg-assistant-card chat-preview-card';
  const title = document.createElement('strong');
  title.textContent = 'Live website';
  const details = document.createElement('p');
  details.textContent = (reference.repository || state.selectedProject) + ' · ' + reference.path;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'primary-btn small';
  button.textContent = 'Open in Run & Preview';
  button.addEventListener('click', () => safeRun(async () => {
    button.disabled = true;
    try {
      const project = state.selectedProject;
      const draftKey = chatDraftKey();
      const key = `${draftKey}:${event.seq}`;
      const restore = previewLinkBookmark?.key === key ? previewLinkBookmark : null;
      const path = `/v1/tasks/${encodeURIComponent(task)}/preview-link?seq=${event.seq}`;
      const requestPath = path + (restore ? `&path=${encodeURIComponent(restore.path)}` : '');
      const result = await api('GET', requestPath);
      if (project !== state.selectedProject || task !== state.selectedTask || state.view !== 'chat') return;
      const url = new URL(result.url, window.location.href);
      if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Invalid Preview URL');
      const repository = reference.repository || '';
      if (repository !== state.selectedRepository) {
        state.selectedRepository = repository;
        $('repositorySelect').value = repository;
        resetRepositoryTools();
      } else {
        clearChatPreview();
      }
      previewLinkOrigin = url.origin;
      const current = { task, project, repository, path: reference.path, draftKey, key, restore,
        root: repositoryToolRoot(), url: url.href, requestPath, worktree: result.worktree === true };
      activePreviewLink = current;
      $('previewChatActions').hidden = false;
      $('previewFrame').setAttribute('sandbox', 'allow-scripts allow-same-origin allow-forms');
      updatePreviewLinkStatus('Loading the live website…');
      current.readyTimeout = setTimeout(() => {
        if (activePreviewLink === current && !current.ready) {
          updatePreviewLinkStatus('Preview did not finish loading. Use Reload or check the dev server logs.');
        }
      }, 12000);
      setPreviewLinkControls(false);
      await switchView('preview');
      if (activePreviewLink !== current) return;
      clearInterval(previewLinkPoll);
      previewLinkPoll = setInterval(() => pollPreviewBuild(current), 3000);
      void pollPreviewBuild(current);
    } finally {
      button.disabled = false;
    }
  }));
  card.append(title, details, button);
  return card;
}
function clearChatPreview() {
  if (!activePreviewLink) return;
  previewLinkOrigin = '';
  clearTimeout(activePreviewLink?.readyTimeout);
  activePreviewLink = undefined;
  clearInterval(previewLinkPoll);
  $('btnPreviewLinkReport').textContent = 'Report issue';
  setPreviewLinkControls(false);
  $('previewChatActions').hidden = true;
  $('btnPreviewLogsToggle').hidden = false;
  updatePreviewLinkStatus();
  applyPreviewControlState(false, '', 'Preview stopped', '');
  $('previewFrame').removeAttribute('sandbox');
}

// The browser lives on the Bridge. Closing this viewer does not release it.
const sharedPreviewDialog = $('dlgSharedPreview');
let sharedPreviewRequest;
let sharedPreviewPoll;
let sharedPreviewBusy = false;
const previewHandoffPath = (request, action) => `/v1/tasks/${encodeURIComponent(request.task)}/preview-handoff/${action}`;
function sharedPreviewCard() {
  const event = latestChatInteraction();
  if (event?.kind !== 'preview.handoff' || !state.selectedTask) return null;
  const request = { task: state.selectedTask, request_seq: event.seq };
  const card = document.createElement('div');
  card.className = 'msg-assistant-card';
  const title = document.createElement('strong');
  title.textContent = 'Shared project Preview';
  const controls = document.createElement('div');
  controls.className = 'row-actions';
  for (const action of ['take', 'dismiss']) {
    const button = document.createElement('button');
    button.className = 'chip-btn';
    button.textContent = action === 'take' ? 'Take control' : 'Dismiss';
    button.addEventListener('click', () => safeRun(async () => {
      await api('POST', previewHandoffPath(request, action), { request_seq: request.request_seq });
      if (action === 'dismiss') return loadSelectedTask(true);
      sharedPreviewRequest = request;
      $('sharedPreviewFrame').hidden = true;
      $('sharedPreviewStatus').textContent = 'You control this tab. AI is waiting.';
      sharedPreviewDialog.showModal();
      await sharedPreviewInput({ kind: 'frame' });
      sharedPreviewPoll = setInterval(() => sharedPreviewInput({ kind: 'frame' }), 1600);
    }));
    controls.appendChild(button);
  }
  card.append(title, controls);
  return card;
}

async function sharedPreviewInput(event) {
  const request = sharedPreviewRequest;
  if (!request || sharedPreviewBusy) return false;
  sharedPreviewBusy = true;
  try {
    const frame = await api('POST', previewHandoffPath(request, 'input'), { request_seq: request.request_seq, event });
    if (request !== sharedPreviewRequest) return false;
    $('sharedPreviewFrame').src = 'data:image/jpeg;base64,' + frame.image;
    $('sharedPreviewFrame').hidden = false;
    $('sharedPreviewStatus').textContent = 'You control this tab. AI is waiting.';
    return true;
  } catch (error) {
    $('sharedPreviewStatus').textContent = error.message + ' AI is still waiting.';
    return false;
  } finally {
    sharedPreviewBusy = false;
  }
}
$('sharedPreviewFrame').addEventListener('click', event => {
  const rect = event.currentTarget.getBoundingClientRect();
  const width = Math.min(rect.width, rect.height * 1.5);
  const height = width / 1.5;
  const x = (event.clientX - rect.left - (rect.width - width) / 2) / width;
  const y = (event.clientY - rect.top - (rect.height - height) / 2) / height;
  if (x >= 0 && x <= 1 && y >= 0 && y <= 1) sharedPreviewInput({ kind: 'tap', x, y });
});
$('sharedPreviewText').addEventListener('submit', async event => {
  event.preventDefault();
  const field = $('sharedPreviewTextInput');
  if (await sharedPreviewInput({ kind: 'text', text: field.value })) field.value = '';
});
document.querySelectorAll('[data-shared-key]').forEach(button => button.addEventListener('click', () =>
  sharedPreviewInput({ kind: 'key', key: button.dataset.sharedKey })));
document.querySelectorAll('[data-shared-scroll]').forEach(button => button.addEventListener('click', () =>
  sharedPreviewInput({ kind: 'scroll', x: 0.5, y: 0.5, dy: Number(button.dataset.sharedScroll) })));
$('btnReturnSharedPreview').addEventListener('click', () => safeRun(async () => {
  const request = sharedPreviewRequest;
  if (!request) return;
  await api('POST', previewHandoffPath(request, 'return'), { request_seq: request.request_seq });
  sharedPreviewDialog.close();
  await loadSelectedTask(true);
}));
sharedPreviewDialog.addEventListener('close', () => {
  clearInterval(sharedPreviewPoll);
  sharedPreviewRequest = null;
  $('sharedPreviewTextInput').value = '';
  $('sharedPreviewFrame').removeAttribute('src');
});
