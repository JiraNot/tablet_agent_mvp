const $ = (id) => document.getElementById(id);

const state = {
  token: localStorage.getItem('omnidev_token') || '',
  theme: localStorage.getItem('omnidev_theme') || 'light',
  projects: [],
  tasks: [],
  agents: [],
  skills: [],
  selectedProject: localStorage.getItem('omnidev_project') || '',
  selectedTask: localStorage.getItem('omnidev_task') || '',
  activeTaskObj: null,
  events: [],
  afterSeq: 0,
  fileDir: '.',
  editingFile: '',
  pendingAttachments: [],
  termSeq: 0,
  pollTimer: null,
  termTimer: null,
  eventSource: null,
};

document.documentElement.dataset.theme = state.theme;

function showToast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => { el.hidden = true; }, 3200);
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
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (body !== null) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, {
    method,
    headers,
    body: body === null ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) {
    openTokenDialog();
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

function closeSidebarMobile() {
  $('appShell').classList.remove('sidebar-open-mobile');
  $('sidebarBackdrop').hidden = true;
}

$('btnToggleSidebar').addEventListener('click', () => {
  if (window.innerWidth <= 860) {
    const open = $('appShell').classList.toggle('sidebar-open-mobile');
    $('sidebarBackdrop').hidden = !open;
  } else {
    const collapsed = $('appShell').classList.toggle('sidebar-collapsed');
    $('btnToggleSidebar').setAttribute('aria-expanded', String(!collapsed));
  }
});
$('sidebarBackdrop').addEventListener('click', closeSidebarMobile);

$('btnTheme').addEventListener('click', () => {
  state.theme = state.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = state.theme;
  localStorage.setItem('omnidev_theme', state.theme);
});

document.querySelectorAll('[data-close]').forEach((btn) => {
  btn.addEventListener('click', () => $(btn.dataset.close)?.close());
});
$('btnCloseToken').addEventListener('click', () => $('dlgToken').close());
$('btnToken').addEventListener('click', openTokenDialog);

$('tokenForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  state.token = $('tokenInput').value.trim();
  localStorage.setItem('omnidev_token', state.token);
  $('dlgToken').close();
  await bootstrap();
});

document.querySelectorAll('.tab-btn').forEach((btn) => {
  btn.addEventListener('click', () => switchView(btn.dataset.view));
});

async function switchView(view) {
  document.querySelectorAll('.tab-btn').forEach((b) => {
    const active = b.dataset.view === view;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
  });
  document.querySelectorAll('.view-panel').forEach((p) => {
    p.classList.toggle('active', p.id === `view-${view}`);
  });
  if (view === 'files') await loadFiles(state.fileDir);
  if (view === 'git') await loadGit();
  if (view === 'preview') await loadPreview();
  if (view === 'docker') await loadDocker();
}

async function bootstrap() {
  try {
    const h = await fetch('/health').then((r) => r.json()).catch(() => null);
    if (h?.ok) $('runtimeBadge').textContent = `Bridge Online (${h.runtime || 'server'})`;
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
  } catch (err) {
    showToast(err.message);
  }
}

function renderAgents() {
  const sel = $('agentSelect');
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
  if (firstAvail) sel.value = firstAvail;
  updateModelsForAgent();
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
      renderProjects();
      await loadProjectData();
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

async function loadProjectData() {
  if (!state.selectedProject) {
    state.tasks = [];
    renderTasks();
    renderChat();
    return;
  }
  const [tasksRes, skillsRes] = await Promise.all([
    api('GET', `/v1/tasks?project=${encodeURIComponent(state.selectedProject)}`),
    api('GET', `/v1/skills?project=${encodeURIComponent(state.selectedProject)}`),
  ]);
  state.tasks = tasksRes.tasks || [];
  state.skills = skillsRes.skills || [];
  if (!state.selectedTask || !state.tasks.some((t) => t.id === state.selectedTask)) {
    state.selectedTask = state.tasks[0]?.id || '';
  }
  renderTasks();
  await loadSelectedTask(true);
}

function renderTasks() {
  $('taskCount').textContent = String(state.tasks.length);
  const ul = $('taskList');
  ul.textContent = '';
  for (const t of state.tasks) {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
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
    ul.appendChild(li);
  }
}

$('btnNewSession').addEventListener('click', () => {
  state.selectedTask = '';
  state.events = [];
  state.afterSeq = 0;
  renderTasks();
  renderChat();
  $('promptInput').focus();
});

async function loadSelectedTask(reset = false) {
  clearTimeout(state.pollTimer);
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (!state.selectedTask) {
    state.activeTaskObj = null;
    $('activeTaskTitle').textContent = 'New Session';
    $('activeTaskSub').textContent = state.selectedProject || 'No project selected';
    $('taskStatusBanner').hidden = true;
    $('planReadyBar').hidden = true;
    renderChat();
    return;
  }
  if (reset) {
    state.events = [];
    state.afterSeq = 0;
  }
  const task = await api('GET', `/v1/tasks/${encodeURIComponent(state.selectedTask)}`);
  state.activeTaskObj = task;
  $('activeTaskTitle').textContent = (task.prompt || task.id).slice(0, 64);
  $('activeTaskSub').textContent = `${task.project} · ${task.agent || 'codex'} · ${task.id.slice(0, 8)}`;

  const st = task.status || '';
  const active = ['QUEUED', 'PLANNING', 'EXECUTING', 'VERIFYING', 'REPAIRING', 'WAITING_APPROVAL'].includes(st);
  $('taskStatusBanner').hidden = false;
  $('taskStatusText').textContent = st === 'NEEDS_VERIFICATION'
    ? 'Done · Manual verification needed'
    : (task.verify_summary || (active ? `Running (${st.toLowerCase()})…` : `Status: ${st}`));
  const badge = $('taskStatusBadge');
  badge.textContent = st;
  badge.className = 'status-badge ' + (
    st === 'COMPLETED' || st === 'PLANNED' ? 'ok' :
    st === 'NEEDS_VERIFICATION' || st === 'WAITING_APPROVAL' ? 'warn' :
    st === 'FAILED' || st === 'CANCELLED' || st === 'INTERRUPTED' ? 'err' : 'run'
  );
  $('btnCancelTask').hidden = !active;

  const page = await api('GET', `/v1/tasks/${encodeURIComponent(state.selectedTask)}/events?after=${state.afterSeq}`);
  for (const ev of page.events || []) {
    state.events.push(ev);
    state.afterSeq = Math.max(state.afterSeq, Number(ev.seq || 0));
  }

  // Show Plan Ready bar when PLANNED or plan artifact exists
  const planEv = [...state.events].reverse().find((e) => (e.kind || '').toLowerCase() === 'plan' || (e.message || '').includes('.agents/plans/'));
  const planPathMatch = planEv ? /(\.agents\/plans\/[^\s)]+\.md)/.exec(planEv.message || '') : null;
  const planPath = planPathMatch ? planPathMatch[1] : '';
  const showPlanBar = !active && (st === 'PLANNED' || Boolean(planPath));
  $('planReadyBar').hidden = !showPlanBar;
  $('planArtifactPath').textContent = planPath || 'Review plan and proceed to Build';
  $('btnViewPlanArtifact').hidden = !planPath;
  $('btnViewPlanArtifact').dataset.path = planPath;

  const appr = await api('GET', `/v1/tasks/${encodeURIComponent(state.selectedTask)}/approvals`);
  renderApprovals(appr.approvals || []);
  renderChat();

  if (active) {
    startTaskStream(state.selectedTask);
  }
}

function startTaskStream(tid) {
  if (typeof EventSource === 'undefined') {
    state.pollTimer = setTimeout(() => loadSelectedTask(false).catch(() => {}), 1500);
    return;
  }
  const es = new EventSource(`/v1/tasks/${encodeURIComponent(tid)}/stream?after=${state.afterSeq}`);
  state.eventSource = es;
  es.addEventListener('task_event', (msg) => {
    try {
      const ev = JSON.parse(msg.data);
      const seq = Number(ev.seq || 0);
      if (seq > state.afterSeq) {
        state.events.push(ev);
        state.afterSeq = seq;
        if (ev.kind === 'approval') {
          api('GET', `/v1/tasks/${encodeURIComponent(tid)}/approvals`).then((r) => renderApprovals(r.approvals || [])).catch(() => {});
        }
        renderChat();
      }
    } catch { /* ignore */ }
  });
  es.addEventListener('task_status', (msg) => {
    es.close();
    if (state.eventSource === es) state.eventSource = null;
    loadSelectedTask(false).catch(() => {});
    syncWorkspaceLists().catch(() => {});
  });
  es.onerror = () => {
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
  for (const a of pending) {
    const row = document.createElement('div');
    row.className = 'approval-card';
    const txt = document.createElement('span');
    txt.textContent = `Approval required: ${a.tool_name || a.action || a.id} — ${a.reason || ''}`;
    const actions = document.createElement('div');
    actions.className = 'row-actions';
    const allow = document.createElement('button');
    allow.type = 'button';
    allow.className = 'primary-btn small';
    allow.textContent = 'Allow';
    allow.addEventListener('click', () => resolveApproval(a.id, 'allow'));
    const deny = document.createElement('button');
    deny.type = 'button';
    deny.className = 'danger-btn small';
    deny.textContent = 'Deny';
    deny.addEventListener('click', () => resolveApproval(a.id, 'deny'));
    actions.append(allow, deny);
    row.append(txt, actions);
    bar.appendChild(row);
  }
}

async function resolveApproval(aid, decision) {
  try {
    await api('POST', `/v1/tasks/${encodeURIComponent(state.selectedTask)}/approvals/${encodeURIComponent(aid)}`, { decision });
    await loadSelectedTask(false);
  } catch (err) {
    showToast(err.message);
  }
}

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
        for (const h of tableLines[0].split('|').map((x) => x.trim()).filter(Boolean)) {
          const th = document.createElement('th');
          appendInlineMarkdown(th, h);
          hr.appendChild(th);
        }
        thead.appendChild(hr);
        const tbody = document.createElement('tbody');
        for (let r = 2; r < tableLines.length; r++) {
          const tr = document.createElement('tr');
          for (const c of tableLines[r].split('|').map((x) => x.trim()).filter(Boolean)) {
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

function renderChat() {
  const feed = $('chatFeed');
  feed.textContent = '';
  if (!state.events.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    const h2 = document.createElement('h2');
    h2.textContent = state.selectedProject ? `Hi, what's your plan for ${state.selectedProject}?` : "Hi, what's your plan for today?";
    const p = document.createElement('p');
    p.textContent = 'Send a prompt in Plan or Build mode. Use / for Skills, or switch tabs for Files, Terminal, Git, Preview, and Docker.';
    empty.append(h2, p);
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
    const pre = document.createElement('pre');
    pre.textContent = traceGroup.map((e) => `[${e.kind}] ${e.message}`).join('\n');
    det.append(sum, pre);
    feed.appendChild(det);
    traceGroup = [];
  };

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
    } else if (kind === 'message' || kind === 'assistant_message' || kind === 'agent_message' || kind === 'result' || kind === 'error' || kind === 'verification') {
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
      lbl.textContent = kind === 'error' ? 'Error' : (kind === 'verification' ? 'Verification' : agentTitle);
      author.append(av, lbl);
      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'ghost-btn small';
      copyBtn.textContent = 'Copy';
      copyBtn.addEventListener('click', async () => {
        await navigator.clipboard?.writeText(text);
        showToast('Copied');
      });
      head.append(author, copyBtn);
      const body = document.createElement('div');
      body.className = `msg-assistant-body md-body${kind === 'error' ? ' msg-error' : ''}${kind === 'verification' ? ' msg-verify' : ''}`;
      renderMarkdownInto(body, text);
      card.append(head, body);
      feed.appendChild(card);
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
  feed.scrollTop = feed.scrollHeight;
}

$('composerForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!state.selectedProject) return showToast('Select or create a project first');
  let prompt = $('promptInput').value.trim();
  if (!prompt && !state.pendingAttachments.length) return;

  if (state.pendingAttachments.length) {
    const refs = state.pendingAttachments.map((p) => `[Attached: ${p}]`).join(' ');
    prompt = `${refs}\n${prompt}`.trim();
    state.pendingAttachments = [];
    renderAttachments();
  }

  $('btnSend').disabled = true;
  try {
    const res = await api('POST', '/v1/tasks', {
      project: state.selectedProject,
      prompt,
      mode: $('modeSelect').value,
      agent: $('agentSelect').value,
      model: $('modelSelect').value,
      task_id: state.selectedTask,
      use_worktree: $('worktreeCheck').checked,
    });
    $('promptInput').value = '';
    state.selectedTask = res.id;
    localStorage.setItem('omnidev_task', res.id);
    await loadProjectData();
  } catch (err) {
    showToast(err.message);
  } finally {
    $('btnSend').disabled = false;
  }
});

async function uploadAttachmentFile(file) {
  if (!state.selectedProject) return showToast('Select a project first');
  const b64 = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
  const ext = (file.type && file.type.split('/')[1]) ? file.type.split('/')[1].replace(/[^a-z0-9]/gi, '') : 'png';
  const fname = file.name && file.name !== 'image.png' ? file.name : `paste_${Date.now()}.${ext || 'png'}`;
  const res = await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/attachments`, {
    filename: fname,
    data_b64: b64,
  });
  state.pendingAttachments.push(res.path);
  renderAttachments();
}

$('fileAttachInput').addEventListener('change', async (e) => {
  for (const file of e.target.files || []) {
    await safeRun(() => uploadAttachmentFile(file));
  }
  e.target.value = '';
});

$('promptInput').addEventListener('paste', (e) => {
  const items = Array.from(e.clipboardData?.items || []);
  const files = items.filter((it) => it.kind === 'file').map((it) => it.getAsFile()).filter(Boolean);
  if (!files.length) return;
  e.preventDefault();
  safeRun(async () => {
    for (const f of files) {
      await uploadAttachmentFile(f);
    }
    showToast(`Attached ${files.length} pasted file(s)`);
  });
});

function renderAttachments() {
  const row = $('attachmentsRow');
  row.textContent = '';
  row.hidden = state.pendingAttachments.length === 0;
  for (const p of state.pendingAttachments) {
    const chip = document.createElement('span');
    chip.className = 'attach-thumb';
    if (isImagePath(p)) {
      const img = document.createElement('img');
      img.src = buildImageUrl(p);
      img.alt = p;
      chip.appendChild(img);
    }
    const lbl = document.createElement('span');
    lbl.textContent = p.split('/').pop();
    chip.appendChild(lbl);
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
  $('modeSelect').value = 'build';
  $('promptInput').value = 'Proceed with the approved plan and implement all steps.';
  $('composerForm').requestSubmit();
});
$('btnRevisePlan').addEventListener('click', () => {
  $('modeSelect').value = 'plan';
  $('promptInput').focus();
});
$('btnViewPlanArtifact').addEventListener('click', () => safeRun(async () => {
  const p = $('btnViewPlanArtifact').dataset.path;
  if (!p) return;
  await switchView('files');
  await openFile(p);
}));

$('promptInput').addEventListener('input', () => {
  const val = $('promptInput').value;
  const pop = $('slashPopover');
  if (!val.startsWith('/')) {
    pop.hidden = true;
    return;
  }
  const q = val.slice(1).toLowerCase();
  const matches = state.skills.filter((s) => s.enabled && (s.id.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)));
  if (!matches.length) {
    pop.hidden = true;
    return;
  }
  pop.textContent = '';
  for (const s of matches.slice(0, 8)) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'nav-item';
    btn.textContent = `/${s.id} — ${s.description}`;
    btn.addEventListener('click', () => {
      $('promptInput').value = `/${s.id} `;
      pop.hidden = true;
      $('promptInput').focus();
    });
    pop.appendChild(btn);
  }
  pop.hidden = false;
});

// New Project
$('btnNewProject').addEventListener('click', () => $('dlgProject').showModal());
$('newProjectForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const submitBtn = $('newProjectForm').querySelector('button[type="submit"]');
  const name = $('newProjName').value.trim();
  const gitUrl = $('newProjGit').value.trim();
  const tpl = $('newProjTemplate').value;
  if (!name) return;
  if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = 'Creating…'; }
  let created = false;
  try {
    await api('POST', '/v1/projects', { name, git_url: gitUrl });
    created = true;
    if (!gitUrl && tpl) {
      await api('POST', '/v1/templates/init', { project: name, template_id: tpl });
    }
    state.selectedProject = name;
    localStorage.setItem('omnidev_project', name);
    $('newProjectForm').reset();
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
async function loadFiles(dir = '.') {
  if (!state.selectedProject) return;
  state.fileDir = dir;
  $('filesPathLabel').textContent = dir;
  const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/files?path=${encodeURIComponent(dir)}`);
  const ul = $('fileList');
  ul.textContent = '';
  for (const f of res.files || []) {
    const isDir = Boolean(f.directory ?? f.is_dir);
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'nav-item';
    btn.textContent = isDir ? `📁 ${f.name}/` : `📄 ${f.name}`;
    btn.addEventListener('click', () => safeRun(async () => {
      const next = dir === '.' ? f.name : `${dir}/${f.name}`;
      if (isDir) await loadFiles(next);
      else await openFile(next);
    }));
    li.appendChild(btn);
    ul.appendChild(li);
  }
}

$('btnFilesUp').addEventListener('click', () => {
  if (state.fileDir === '.' || !state.fileDir.includes('/')) return loadFiles('.');
  loadFiles(state.fileDir.split('/').slice(0, -1).join('/') || '.');
});

async function openFile(rel) {
  const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/file?path=${encodeURIComponent(rel)}`);
  state.editingFile = rel;
  $('editingFileLabel').textContent = rel;
  $('fileEditor').value = res.content || '';
  $('btnSaveFile').disabled = false;
}

$('btnSaveFile').addEventListener('click', async () => {
  if (!state.editingFile) return;
  try {
    await api('PUT', `/v1/projects/${encodeURIComponent(state.selectedProject)}/file?path=${encodeURIComponent(state.editingFile)}`, {
      content: $('fileEditor').value,
    });
    showToast(`Saved ${state.editingFile}`);
  } catch (err) {
    showToast(err.message);
  }
});

// Terminal View
$('btnTermStart').addEventListener('click', async () => {
  if (!state.selectedProject) return;
  await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/terminal/start`, { cols: 100, rows: 28 });
  state.termSeq = 0;
  $('terminalOutput').textContent = '';
  pollTerminal();
});
$('btnTermStop').addEventListener('click', async () => {
  if (!state.selectedProject) return;
  clearTimeout(state.termTimer);
  await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/terminal/stop`, {});
});
$('btnTermCtrlC').addEventListener('click', async () => {
  if (!state.selectedProject) return;
  await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/terminal/input`, { data: '\x03' });
});
$('terminalForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!state.selectedProject) return;
  const cmd = $('terminalCmd').value;
  $('terminalCmd').value = '';
  await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/terminal/input`, { data: cmd + '\n' });
  pollTerminal();
});

async function pollTerminal() {
  clearTimeout(state.termTimer);
  if (!state.selectedProject) return;
  try {
    const res = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/terminal/poll?after=${state.termSeq}`);
    if (res.data) {
      $('terminalOutput').textContent += res.data;
      $('terminalOutput').scrollTop = $('terminalOutput').scrollHeight;
    }
    state.termSeq = Number(res.seq || state.termSeq);
    if (res.running) state.termTimer = setTimeout(pollTerminal, 800);
  } catch { /* terminal not started */ }
}

// Git View
async function loadGit() {
  if (!state.selectedProject) return;
  const [st, diff, br] = await Promise.all([
    api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/status`),
    api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/diff`),
    api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/branches`).catch(() => ({ branches: [], current: '' })),
  ]);
  const cur = br.current || st.branch || 'main';
  $('gitBranchLabel').textContent = `Branch: ${cur}`;
  const sel = $('gitBranchSelect');
  sel.textContent = '';
  for (const b of (br.branches && br.branches.length ? br.branches : [cur])) {
    const opt = document.createElement('option');
    opt.value = b;
    opt.textContent = b;
    opt.selected = b === cur;
    sel.appendChild(opt);
  }
  $('gitStatusBox').textContent = JSON.stringify(st, null, 2);
  $('gitDiffBox').textContent = diff.diff || '(clean working tree)';
}
$('gitBranchSelect').addEventListener('change', async () => {
  const b = $('gitBranchSelect').value;
  if (!b || !state.selectedProject) return;
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/checkout`, { branch: b, create: false });
    await loadGit();
    showToast(`Switched to ${b}`);
  } catch (err) { showToast(err.message); }
});
$('btnGitNewBranch').addEventListener('click', async () => {
  const b = prompt('New branch name:');
  if (!b || !b.trim() || !state.selectedProject) return;
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/checkout`, { branch: b.trim(), create: true });
    await loadGit();
    showToast(`Created & switched to ${b.trim()}`);
  } catch (err) { showToast(err.message); }
});
$('btnGitRefresh').addEventListener('click', loadGit);
$('btnGitCommit').addEventListener('click', async () => {
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/commit`, {
      message: $('gitCommitMsg').value.trim() || 'checkpoint commit',
    });
    $('gitCommitMsg').value = '';
    await loadGit();
    showToast('Committed');
  } catch (err) { showToast(err.message); }
});
$('btnGitAiCommit').addEventListener('click', async () => {
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/ai-commit`, {});
    await loadGit();
    showToast('AI Commit complete');
  } catch (err) { showToast(err.message); }
});
$('btnGitPull').addEventListener('click', async () => {
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/pull`, {});
    await loadGit();
    showToast('Pulled');
  } catch (err) { showToast(err.message); }
});
$('btnGitPush').addEventListener('click', async () => {
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/push`, {});
    showToast('Pushed');
  } catch (err) { showToast(err.message); }
});
$('btnGitRollback').addEventListener('click', async () => {
  if (!confirm('Discard uncommitted changes?')) return;
  try {
    await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/git/rollback`, { sha: 'HEAD' });
    await loadGit();
  } catch (err) { showToast(err.message); }
});

// Preview View
async function loadPreview() {
  if (!state.selectedProject) return;
  const p = await api('GET', `/v1/projects/${encodeURIComponent(state.selectedProject)}/preview`);
  const running = p.status === 'running' && p.url;
  const proxyUrl = `/preview/${encodeURIComponent(state.selectedProject)}/`;
  $('previewUrlLabel').textContent = running ? `${proxyUrl} → ${p.url} (${p.stack || 'dev'})` : 'Preview stopped';
  $('previewLogs').textContent = (p.logs || []).join('\n') || 'No preview logs yet.';
  $('btnPreviewOpen').hidden = !running;
  if (running) {
    $('btnPreviewOpen').href = proxyUrl;
    $('previewFrame').src = proxyUrl;
  } else {
    $('previewFrame').removeAttribute('src');
  }
}
$('btnPreviewStart').addEventListener('click', () => safeRun(async () => {
  await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/preview/start`, {});
  setTimeout(() => safeRun(loadPreview), 1500);
  setTimeout(() => safeRun(loadPreview), 3500);
}));
$('btnPreviewStop').addEventListener('click', () => safeRun(async () => {
  await api('POST', `/v1/projects/${encodeURIComponent(state.selectedProject)}/preview/stop`, {});
  await loadPreview();
}));

// Skills Dialog
$('btnSkills').addEventListener('click', () => safeRun(async () => {
  const res = await api('GET', `/v1/skills?project=${encodeURIComponent(state.selectedProject || '')}`);
  state.skills = res.skills || [];
  const box = $('skillsList');
  box.textContent = '';
  for (const s of state.skills) {
    const label = document.createElement('label');
    label.className = 'toggle-row';
    const info = document.createElement('span');
    info.textContent = `/${s.id} — ${s.description}`;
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
$('btnCoolify').addEventListener('click', () => $('dlgCoolify').showModal());
$('btnCoolifyTest').addEventListener('click', async () => {
  try {
    const res = await api('POST', '/v1/coolify/test', { url: $('coolifyUrl').value.trim(), token: $('coolifyToken').value.trim() });
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});
$('btnCoolifyOverview').addEventListener('click', async () => {
  try {
    const res = await api('POST', '/v1/coolify/overview', {
      url: $('coolifyUrl').value.trim(),
      token: $('coolifyToken').value.trim(),
      project: state.selectedProject,
    });
    $('coolifyOutput').textContent = JSON.stringify(res, null, 2);
  } catch (err) { $('coolifyOutput').textContent = err.message; }
});

// Settings Dialog
$('btnSettings').addEventListener('click', () => safeRun(async () => {
  const [st, ag, slm] = await Promise.all([api('GET', '/v1/settings'), api('GET', '/v1/agents'), api('GET', '/v1/slm/status')]);
  $('chkCodexBypass').checked = Boolean(st.codex_proot_sandbox_bypass);
  $('webhookStatusText').textContent = st.notify_webhook_configured
    ? `Configured (${st.notify_webhook_hint || 'active'})`
    : 'Not configured';
  $('settingsAgentsBox').textContent = JSON.stringify(ag.agents || [], null, 2);
  $('settingsSlmBox').textContent = JSON.stringify(slm, null, 2);
  $('dlgSettings').showModal();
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
async function loadServerOps() {
  clearTimeout(opsTimer);
  const res = await api('GET', '/v1/server/ops');
  $('opsRepoStatus').textContent = `Repo: ${res.repo_dir} (${res.branch || '?'} @ ${res.head || '?'}) · Service: ${res.service_state}`;
  const sdkTxt = res.android_sdk ? `${res.android_sdk}${res.android_platform_35 ? ' (API 35 ready)' : ' (missing API 35)'}` : 'Not installed';
  $('opsToolchainStatus').textContent = `Java: ${res.java_version || 'Not installed'} · Android SDK: ${sdkTxt}`;
  const clis = res.clis || {};
  $('opsClisStatus').textContent = Object.entries(clis).map(([k, v]) => `${k}: ${v ? '✓' : '✗'}`).join(' · ') || 'Unknown';
  const job = res.toolchain_job || {};
  const cjob = res.cli_job || {};
  const logs = (cjob.running || (cjob.logs && cjob.logs.length && !job.running)) ? cjob.logs : job.logs;
  if (logs && logs.length) {
    $('opsLogBox').textContent = logs.join('\n');
  }
  if ((job.running || cjob.running) && $('dlgServerOps').open) {
    opsTimer = setTimeout(() => safeRun(loadServerOps), 2000);
  }
}
$('btnServerOps').addEventListener('click', () => safeRun(async () => {
  await loadServerOps();
  $('dlgServerOps').showModal();
}));
$('btnOpsRefresh').addEventListener('click', () => safeRun(loadServerOps));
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
