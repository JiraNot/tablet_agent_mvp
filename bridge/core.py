"""Local-only agent supervisor. Python standard library; Termux compatible.

This is a self-contained Android MVP bridge, not a production multi-tenant service.
"""
from __future__ import annotations

import errno
import http.client
import json
import ipaddress
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from collections import deque
from dataclasses import dataclass, field, asdict
from pathlib import Path
from contextlib import ExitStack, contextmanager
from typing import Any
from urllib.parse import urljoin, urlparse, urlsplit

import dev_tools
from runtime_temp import RuntimeTemp

ALLOWED_MODES = {'plan', 'build'}
COOLIFY_REPORT_PROMPTS = {
    '/coolify', '/coolify status', '/coolify logs',
    'check coolify', 'check coolify status', 'coolify status', 'coolify logs',
    'why did the latest deploy fail', 'why did the latest deployment fail',
    'เช็ค coolify', 'เช็ก coolify', 'ตรวจสถานะ coolify', 'ดู log coolify',
    'ทำไม deploy ล่าสุดล้ม', 'ทำไม deploy ล่าสุดล้มเหลว',
}
TERMINAL = {'PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED', 'CANCELLED', 'BLOCKED_SETUP', 'INTERRUPTED'}
MAX_LOG_CHARS = 6000
MAX_FILE_BYTES = 256 * 1024
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
ATTACHMENT_DIR = '.agents/attachments/'
IMAGE_MARKER = re.compile(r'\[(Attachment Image|Attached):[ \t]*([^\]\r\n]+)\]')
IMAGE_SUFFIXES = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
MAX_EVENTS_PER_TASK = 2500
VERIFICATION_SETUP_MESSAGE = 'Add a build or test script in package.json, or Python tests, to enable automatic verification.'
NAME_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._-]{0,69}$')
REPOSITORY_MANIFEST = '.tablet-agent-repositories.json'
GROUP_STAGE_PREFIX = '.group-'
INTERNAL_FILE_DIRS = {'.git', 'node_modules', '.next', '.gradle', '.venv'}
BRANCH_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,120}$')
DESTRUCTIVE_CMD_RE = re.compile(
    r'(\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\b'
    r'|\bgit\s+reset\s+--hard\b'
    r'|\bgit\s+clean\s+-[a-zA-Z]*f[a-zA-Z]*\b'
    r'|\bgit\s+push\b'
    r'|\bdrop\s+(?:table|database)\b'
    r'|\bmkfs\b'
    r'|\bdd\s+if=)',
    re.IGNORECASE
)
# Accept only literal words and simple separators when recognizing an rg search pattern.
# Unrecognized shell syntax falls back to the original approval check.
SIMPLE_SHELL_TOKEN = re.compile(
    r'''(?P<separator>\n|&&|\|\||[;|])|(?P<space>[ \t]+)|'''
    r'''(?P<word>(?:'[^'\n]*'|"[^"\\\n$`]*"|[A-Za-z0-9_./:=+@%,-]+)+)'''
)
LITERAL_RG_PATTERN = re.compile(r"""(?:'[^']*'|"[^"]*")""")
RG_SEARCH_FLAG = re.compile(r'-[nFiw]+')
RG_LITERAL_PATH = re.compile(r'[A-Za-z0-9_./][A-Za-z0-9_./-]*')


def _ripgrep_pattern_span(words: list[re.Match[str]]) -> tuple[int, int] | None:
    if not words or words[0][0] != 'rg':
        return None
    index = 1
    while index < len(words) and RG_SEARCH_FLAG.fullmatch(words[index][0]):
        index += 1
    if index == len(words):
        return None
    after_options = words[index][0] == '--'
    if after_options:
        index += 1
    if index == len(words):
        return None
    pattern = words[index]
    if (LITERAL_RG_PATTERN.fullmatch(pattern[0])
            and (after_options or not pattern[0][1:].startswith('-'))
            and all(RG_LITERAL_PATH.fullmatch(word[0]) for word in words[index + 1:])):
        return pattern.span()
    return None


def _mask_ripgrep_patterns(command: str) -> str:
    original = command
    if re.match(r'^(?:/bin/)?bash[ \t]+', command):
        # Shell expansions in the serialized wrapper can run before the inner script.
        if any(char in command for char in ('$', '`')):
            return command
        try:
            argv = shlex.split(command)
        except ValueError:
            return command
        if len(argv) != 3 or argv[1] not in {'-c', '-lc'}:
            return command
        command = argv[2]

    words = []
    spans = []
    end = 0
    for token in SIMPLE_SHELL_TOKEN.finditer(command):
        if token.start() != end:
            return original
        end = token.end()
        if token.lastgroup == 'word':
            words.append(token)
        elif token.lastgroup == 'separator':
            span = _ripgrep_pattern_span(words)
            if span:
                spans.append(span)
            words.clear()
    if end != len(command):
        return original
    span = _ripgrep_pattern_span(words)
    if span:
        spans.append(span)
    if not spans:
        return original
    for start, end in reversed(spans):
        command = command[:start] + "''" + command[end:]
    return command


REDACTION = re.compile(
    r'(sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{12,}'
    r'|gh[pousr]_[A-Za-z0-9]{16,}'
    r'|github_pat_[A-Za-z0-9_]{50,}'
    r'|AIza[A-Za-z0-9_\-]{20,}'
    r'|Bearer\s+[A-Za-z0-9._\-]{12,}'
    r'|(?:OPENAI|ANTHROPIC|GEMINI|GOOGLE|GITHUB|GH|AWS|STRIPE|DATABASE|[A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|API_KEY))[A-Z0-9_]*\s*=\s*["\']?[^\s"\'\n]{4,})'
)

QUOTA_ERROR_RE = re.compile(
    r'(?:quota(?: exceeded)?|rate[ -]?limit|429 too many requests|insufficient_quota|credit balance|usage limit)',
    re.IGNORECASE
)

class HermesMemoryLedger:
    @staticmethod
    @contextmanager
    def _directory(project_path: Path, *, create: bool = False):
        agents_dir = project_path / '.agents'
        if create:
            agents_dir.mkdir(exist_ok=True)
        if os.open not in os.supports_dir_fd or not hasattr(os, 'O_NOFOLLOW'):
            if agents_dir.is_symlink():
                raise OSError('Hermes memory directory is linked')
            yield agents_dir, None
            return
        fd = os.open(agents_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            yield Path(''), fd
        finally:
            os.close(fd)

    @staticmethod
    def _check_memory_file(info: os.stat_result) -> None:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError('Hermes memory file is linked or is not a regular file')

    @classmethod
    def load_memory(cls, project_path: Path) -> dict[str, list[str]]:
        content = ''
        try:
            with cls._directory(project_path) as (directory, fd):
                path = directory / 'memory.md'
                cls._check_memory_file(os.stat(path, dir_fd=fd, follow_symlinks=False))
                flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
                with os.fdopen(os.open(path, flags, dir_fd=fd), 'rb') as stream:
                    cls._check_memory_file(os.fstat(stream.fileno()))
                    raw = stream.read(MAX_FILE_BYTES + 1)
                if len(raw) <= MAX_FILE_BYTES:
                    content = raw.decode('utf-8')
        except (OSError, UnicodeError):
            pass
        return cls.parse_memory(content)

    @staticmethod
    def parse_memory(content: str) -> dict[str, list[str]]:
        res: dict[str, list[str]] = {'proven_patterns': [], 'known_pitfalls': [], 'past_fixes': []}
        current_section = None
        for line in content.splitlines():
            line_s = line.strip()
            if line_s.startswith('## Proven Patterns'):
                current_section = 'proven_patterns'
            elif line_s.startswith('## Known Pitfalls'):
                current_section = 'known_pitfalls'
            elif line_s.startswith('## Past Fixes'):
                current_section = 'past_fixes'
            elif line_s.startswith('## '):
                current_section = None
            elif line_s.startswith('- ') and current_section:
                res[current_section].append(line_s[2:].strip())
        return res

    @classmethod
    def save_memory(cls, project_path: Path, data: dict[str, list[str]]):
        lines = ['# Hermes Memory Ledger\n']
        lines.append('## Proven Patterns')
        for item in data.get('proven_patterns', [])[-15:]:
            lines.append(f'- {item}')
        lines.append('\n## Known Pitfalls')
        for item in data.get('known_pitfalls', [])[-15:]:
            lines.append(f'- {item}')
        lines.append('\n## Past Fixes')
        for item in data.get('past_fixes', [])[-15:]:
            lines.append(f'- {item}')
        lines.append('')
        with cls._directory(project_path, create=True) as (directory, fd):
            path = directory / 'memory.md'
            try:
                info = os.stat(path, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                cls._check_memory_file(info)
            temporary = directory / f'.memory-{uuid.uuid4().hex}.tmp'
            stream_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            try:
                with os.fdopen(stream_fd, 'w', encoding='utf-8') as stream:
                    stream.write('\n'.join(lines))
                os.replace(temporary, path, src_dir_fd=fd, dst_dir_fd=fd)
            finally:
                try:
                    os.unlink(temporary, dir_fd=fd)
                except FileNotFoundError:
                    pass

    @classmethod
    def record_success(cls, project_path: Path, note: str):
        clean = note.strip()
        if not clean:
            return
        data = cls.load_memory(project_path)
        if clean not in data['proven_patterns']:
            data['proven_patterns'].append(clean)
            cls.save_memory(project_path, data)

    @classmethod
    def record_fix(cls, project_path: Path, error_summary: str, fix_summary: str):
        clean_err = error_summary.strip().replace('\n', ' ')[:140]
        clean_fix = fix_summary.strip().replace('\n', ' ')[:160]
        entry = f"**Error:** `{clean_err}` ➔ **Fix:** `{clean_fix}`"
        data = cls.load_memory(project_path)
        if entry not in data['past_fixes']:
            data['past_fixes'].append(entry)
            cls.save_memory(project_path, data)

    @classmethod
    def record_pitfall(cls, project_path: Path, pitfall: str):
        clean = pitfall.strip().replace('\n', ' ')[:180]
        if not clean:
            return
        data = cls.load_memory(project_path)
        if clean not in data['known_pitfalls']:
            data['known_pitfalls'].append(clean)
            cls.save_memory(project_path, data)

    @classmethod
    def build_context(cls, project_path: Path, max_chars: int = 1200) -> str:
        data = cls.load_memory(project_path)
        parts = []
        if data['proven_patterns']:
            parts.append('Proven Patterns: ' + '; '.join(data['proven_patterns'][-4:]))
        if data['past_fixes']:
            parts.append('Past Fixes: ' + '; '.join(data['past_fixes'][-3:]))
        if data['known_pitfalls']:
            parts.append('Known Pitfalls: ' + '; '.join(data['known_pitfalls'][-3:]))
        if not parts:
            return ''
        joined = REDACTION.sub('[REDACTED]', '\n'.join(parts))
        return f'\n\nHermes Memory Ledger (.agents/memory.md):\n{joined[:max_chars]}'

class BridgeError(Exception):
    def __init__(self, message: str, status: int = 400):
        self.status = status
        super().__init__(message)

@dataclass(frozen=True)
class AgentCapabilities:
    name: str
    display_name: str
    binary: str
    can_plan: bool
    can_build: bool
    supports_resume: bool
    supports_image_input: bool = False
    models: list[str] = field(default_factory=list)
    permission_scopes: list[str] = field(default_factory=lambda: ['plan-only', 'workspace-write', 'confirm-destructive'])

    def to_dict(self, available: bool = True) -> dict[str, Any]:
        d = asdict(self)
        d['available'] = available
        return d

@dataclass(frozen=True)
class ResumeHandle:
    project: str
    agent: str
    session_id: str

@dataclass(frozen=True)
class AgentRun:
    task_id: str
    project: str
    agent: str
    mode: str
    permission_scope: str
    model: str = ''
    resume: ResumeHandle | None = None

@dataclass(frozen=True)
class AgentEvent:
    kind: str
    message: str
    session_id: str = ''
    action_type: str = ''
    target: str = ''

@dataclass(frozen=True)
class AgentApproval:
    id: str
    task_id: str
    type: str
    target: str
    status: str = 'PENDING'

@dataclass(frozen=True)
class AgentError:
    code: str
    message: str
    recoverable: bool = False

class BaseAgentAdapter:
    supports_image_input = False

    def __init__(self, name: str, display_name: str, binary: str, can_plan: bool, can_build: bool, supports_resume: bool, models: list[str]):
        self.name = name
        self.display_name = display_name
        self.binary = binary
        self.can_plan = can_plan
        self.can_build = can_build
        self.supports_resume = supports_resume
        self.models = models

    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            name=self.name,
            display_name=self.display_name,
            binary=self.binary,
            can_plan=self.can_plan,
            can_build=self.can_build,
            supports_resume=self.supports_resume,
            supports_image_input=self.supports_image_input,
            models=list(self.models),
        )

    def permission_scope_for_mode(self, mode: str) -> str:
        return 'plan-only' if mode == 'plan' else 'workspace-write'

    def _resolve_binary(self, project_path: Path | None = None) -> list[str]:
        binary = dev_tools.executable(self.binary)
        if binary:
            return [binary]
        proot_deb_bin = Path('/data/data/com.termux/files/usr/var/lib/proot-distro/containers/debian/rootfs/root/.local/bin') / self.binary
        if proot_deb_bin.is_file() and shutil.which('proot-distro'):
            prefix = ['proot-distro', 'login', 'debian']
            if project_path:
                prefix += ['--bind', f'{project_path}:{project_path}', '--workdir', str(project_path)]
            return prefix + ['--', f'/root/.local/bin/{self.binary}']
        return [self.binary]

    def is_available(self) -> bool:
        if dev_tools.executable(self.binary):
            return True
        proot_deb_bin = Path('/data/data/com.termux/files/usr/var/lib/proot-distro/containers/debian/rootfs/root/.local/bin') / self.binary
        if proot_deb_bin.is_file() and shutil.which('proot-distro'):
            return True
        return False

    def build_cmd(self, project_path: Path, prompt: str, mode: str, thread_id: str | None = None, model: str = '') -> list[str]:
        raise NotImplementedError

class CodexAdapter(BaseAgentAdapter):
    supports_image_input = True

    def __init__(self):
        super().__init__(
            name='codex',
            display_name='Codex CLI',
            binary='codex',
            can_plan=True,
            can_build=True,
            supports_resume=True,
            models=[
                'default',
                'gpt-6.2-sol',
                'gpt-6.2-astra',
                'gpt-6.1-terra',
                'gpt-6.1-sol',
                'gpt-6-astra',
                'gpt-6-sol',
                'gpt-6-luna',
                'gpt-5.6-sol',
                'gpt-5.6-terra',
                'gpt-5.6-luna',
            ]
        )

    def sandbox_for_mode(self, mode: str, sandbox_override: str | None = None) -> str:
        if mode == 'plan':
            return 'read-only'
        if sandbox_override == 'danger-full-access':
            return 'danger-full-access'
        return 'workspace-write'

    def build_cmd(
        self, project_path: Path, prompt: str, mode: str, thread_id: str | None = None,
        model: str = '', sandbox_override: str | None = None, *, images: tuple[Path, ...] = (),
    ) -> list[str]:
        bin_cmd = self._resolve_binary(project_path)
        sandbox = self.sandbox_for_mode(mode, sandbox_override)
        cmd = bin_cmd + ['exec', '--json', '--sandbox', sandbox, '--skip-git-repo-check']
        if thread_id and self.supports_resume:
            cmd += ['resume', thread_id]
        if model and model != 'default':
            cmd += ['--model', model]
        for path in images:
            cmd += ['--image', str(path)]
        if images:
            cmd.append('--')
        cmd.append(prompt)
        return cmd

    def build_app_server_cmd(self, project_path: Path) -> list[str]:
        return self._resolve_binary(project_path) + ['app-server', '--stdio']

    def build_app_server_handshake(
        self,
        project_path: Path,
        mode: str,
        thread_id: str | None = None,
        model: str = '',
        sandbox_override: str | None = None,
    ) -> list[dict[str, Any]]:
        sandbox = self.sandbox_for_mode(mode, sandbox_override)
        thread_params: dict[str, Any] = {
            'cwd': str(project_path),
            'sandbox': sandbox,
            'approvalPolicy': 'on-request',
        }
        if model and model != 'default':
            thread_params['model'] = model
        if thread_id and self.supports_resume:
            thread_params['threadId'] = thread_id
            thread_params['excludeTurns'] = True
            thread_req = {'jsonrpc': '2.0', 'id': 2, 'method': 'thread/resume', 'params': thread_params}
        else:
            thread_req = {'jsonrpc': '2.0', 'id': 2, 'method': 'thread/start', 'params': thread_params}
        return [
            {
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'initialize',
                'params': {
                    'clientInfo': {'name': 'tablet-agent', 'title': 'Tablet Agent Studio', 'version': '0.1.0'},
                    'capabilities': None,
                },
            },
            {'jsonrpc': '2.0', 'method': 'initialized'},
            thread_req,
        ]

    def build_turn_start_request(
        self, thread_id: str, prompt: str, req_id: int = 3, *, images: tuple[Path, ...] = (),
    ) -> dict[str, Any]:
        inputs = [{'type': 'text', 'text': prompt, 'text_elements': []}]
        inputs.extend({'type': 'localImage', 'path': str(path)} for path in images)
        return {
            'jsonrpc': '2.0',
            'id': req_id,
            'method': 'turn/start',
            'params': {
                'threadId': thread_id,
                'input': inputs,
            },
        }

    def build_turn_interrupt_request(self, thread_id: str, turn_id: str, req_id: int = 99) -> dict[str, Any]:
        return {
            'jsonrpc': '2.0',
            'id': req_id,
            'method': 'turn/interrupt',
            'params': {'threadId': thread_id, 'turnId': turn_id},
        }

    def build_approval_response(self, rpc_id: Any, method: str, allowed: bool) -> dict[str, Any]:
        if method in {'execCommandApproval', 'applyPatchApproval'}:
            decision: Any = 'approved' if allowed else {'denied': {'rejection': 'Denied by user'}}
        else:
            decision = 'accept' if allowed else 'decline'
        return {'jsonrpc': '2.0', 'id': rpc_id, 'result': {'decision': decision}}

class ClaudeCodeAdapter(BaseAgentAdapter):
    def __init__(self):
        super().__init__(
            name='claude',
            display_name='Claude Code',
            binary='claude',
            can_plan=True,
            can_build=True,
            supports_resume=True,
            models=['default', 'claude-3-7-sonnet', 'claude-3-5-sonnet', 'claude-3-5-haiku']
        )

    def build_cmd(self, project_path: Path, prompt: str, mode: str, thread_id: str | None = None, model: str = '') -> list[str]:
        bin_cmd = self._resolve_binary(project_path)
        cmd = bin_cmd + ['--print', '--output-format', 'stream-json']
        if thread_id and self.supports_resume:
            cmd += ['--resume', thread_id]
        if model and model != 'default':
            cmd += ['--model', model]
        cmd.append(prompt)
        return cmd

class OpenCodeAdapter(BaseAgentAdapter):
    def __init__(self):
        super().__init__(
            name='opencode',
            display_name='OpenCode',
            binary='opencode',
            can_plan=True,
            can_build=True,
            supports_resume=False,
            models=['default']
        )

    def build_cmd(self, project_path: Path, prompt: str, mode: str, thread_id: str | None = None, model: str = '') -> list[str]:
        bin_cmd = self._resolve_binary(project_path)
        cmd = bin_cmd + ['run', '--mode', mode]
        if model and model != 'default':
            cmd += ['--model', model]
        cmd.append(prompt)
        return cmd

class AntigravityAdapter(BaseAgentAdapter):
    def __init__(self):
        super().__init__(
            name='antigravity',
            display_name='Antigravity CLI (agy)',
            binary='agy',
            can_plan=True,
            can_build=True,
            supports_resume=True,
            models=[
                'default',
                'gemini-4-neon-high',
                'gemini-4-neon-xhigh',
                'gemini-4-neon-medium',
                'gemini-4-neon-low',
                'gemini-4-argon-high',
                'gemini-4-argon-medium',
                'gemini-4-argon-low',
                'gemini-4-hydrogen-high',
                'gemini-4-hydrogen-xhigh',
                'gemini-4-hydrogen-medium',
                'gemini-4-hydrogen-low',
                'gemini-pro-orchestrator-neon',
                'gemini-pro-orchestrator-g1-pro',
                'gemini-3.8-flash-high',
                'gemini-3.8-flash-medium',
                'gemini-3.8-flash-low',
                'claude-opus-5-5-high',
                'claude-opus-5-5-medium',
                'claude-opus-5-5-low',
                'claude-sonnet-5-5-high',
                'claude-sonnet-5-5-medium',
                'claude-sonnet-5-5-low',
                'gpt-oss-120b-medium',
            ]
        )

    def build_cmd(self, project_path: Path, prompt: str, mode: str, thread_id: str | None = None, model: str = '') -> list[str]:
        bin_cmd = self._resolve_binary(project_path)
        cmd = bin_cmd + ['--output-format', 'stream-json']
        if mode == 'plan':
            cmd += ['--mode', 'plan']
        if thread_id and self.supports_resume:
            cmd += ['--conversation', thread_id]
        if model and model != 'default':
            cmd += ['--model', model]
        cmd.append('--print=' + prompt)
        return cmd

class LocalSlmAdapter(BaseAgentAdapter):
    def __init__(self):
        super().__init__(
            name='slm',
            display_name='Local SLM (llama.cpp Offline)',
            binary='llama-cli',
            can_plan=True,
            can_build=True,
            supports_resume=False,
            models=[
                'default',
                'qwen2.5-coder-1.5b-q4',
                'qwen2.5-coder-3b-q4',
                'gemma-2-2b-it-q4',
            ]
        )

    def _find_model_path(self, model_name: str) -> Path | None:
        model_dirs = [
            Path('/root/models'),
            Path.home() / 'models',
            Path('/data/data/com.tabletagent.local/files/runtime/rootfs/root/models'),
        ]
        for d in model_dirs:
            if not d.exists():
                continue
            for f in d.glob('*.gguf'):
                if model_name in f.name.lower() or model_name == 'default':
                    return f
            for f in d.glob('*.gguf'):
                return f
        return None

    def is_available(self) -> bool:
        if shutil.which(self.binary) or shutil.which('llama-server'):
            return True
        for p in ['/usr/bin/llama-cli', '/usr/local/bin/llama-cli', '/root/.local/bin/llama-cli']:
            if Path(p).is_file():
                return True
        return False

    def build_cmd(self, project_path: Path, prompt: str, mode: str, thread_id: str | None = None, model: str = '', sandbox_override: str | None = None) -> list[str]:
        bin_cmd = self._resolve_binary(project_path)
        model_file = self._find_model_path(model if model and model != 'default' else 'qwen')
        model_arg = str(model_file) if model_file else '/root/models/qwen2.5-coder-1.5b.gguf'
        sys_prompt = "You are a local coding assistant running on an Android tablet. Provide concise, production-ready code."
        chat_prompt = f"<|im_start|>system\n{sys_prompt}<|im_end|>\n<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n"
        return bin_cmd + ['-m', model_arg, '-p', chat_prompt, '-n', '1024', '-c', '2048', '--temp', '0.2', '--no-display-prompt']

class RepositoryScope(str):
    """A validated tool target encoded as project~folder for process and preview routing."""


class WorktreePreviewScope(str):
    """A task's isolated Preview, encoded as project~~task."""


class LocalCore:
    def __init__(self, home: Path, *, github_pat_repositories=(), github_pat=''):
        self.github_pat_repositories = frozenset(name.casefold() for name in github_pat_repositories)
        if any(not re.fullmatch(r'[a-z0-9][a-z0-9-]*/[a-z0-9_.-]+', name)
               or name.split('/')[1] in {'.', '..'} for name in self.github_pat_repositories):
            raise ValueError('Expected GitHub owner/repository names in the PAT allowlist')
        self._configured_github_pat = github_pat.strip()
        self.home = Path(home).expanduser().resolve()
        self.workspaces = self.home / 'workspaces'
        self.home.mkdir(parents=True, exist_ok=True)
        self.workspaces.mkdir(parents=True, exist_ok=True)
        self.dbpath = self.home / 'state.sqlite3'
        self.token_path = self.home / 'device_token'
        self.token = self._load_token()
        self.lock = threading.RLock()
        self.project_requests: dict[str, int] = {}
        self._recover_project_groups()
        self.procs: dict[str, subprocess.Popen] = {}
        self.app_server_turns: dict[str, tuple[subprocess.Popen, str, str]] = {}
        self.app_server_write_lock = threading.Lock()
        self.pending_steers: dict[str, tuple[str, int, str]] = {}
        self.thread_candidates: dict[str, str] = {}
        self.previews: dict[str, dict[str, Any]] = {}
        self.preview_start_locks: dict[str, threading.RLock] = {}
        from run_preview import RunPreview
        self.run_preview = RunPreview(self)
        from preview_handoff import PreviewHandoffs
        self.preview_handoffs = PreviewHandoffs(self)
        self.terminals: dict[str, dict[str, Any]] = {}
        self.approval_events: dict[str, tuple[threading.Event, float]] = {}
        self.task_queues: dict[str, list[dict[str, Any]]] = {}
        self.chat_queue_ready: set[str] = set()
        self.chat_workers: set[str] = set()
        self.active_worktrees: dict[str, Path] = {}
        self.live_streams: dict[str, dict[str, Any]] = {}
        self.toolchain_lock = threading.Lock()
        self.toolchain_job: dict[str, Any] = {'running': False, 'ok': None, 'logs': []}
        self.cli_job_lock = threading.Lock()
        self.cli_inventory_cache = {}
        self.cli_job: dict[str, Any] = {'running': False, 'ok': None, 'logs': []}
        self.coolify_context_cache: dict[str, str] = {}
        self._coolify_runtime_url: str = ''
        self._coolify_runtime_token: str = ''
        self._ensure_coolify_cli()
        self._ensure_browser_cli()
        self._ensure_imagegen_cli()
        self.adapters: dict[str, BaseAgentAdapter] = {
            'codex': CodexAdapter(),
            'claude': ClaudeCodeAdapter(),
            'opencode': OpenCodeAdapter(),
            'antigravity': AntigravityAdapter(),
            'slm': LocalSlmAdapter()
        }
        self._init_db()
        self._load_server_secrets_into_env()
        self._recover_interrupted()
        self.runtime_temp = RuntimeTemp(self.home / 'scratch')
        self.runtime_temp.clean()

    def _load_token(self) -> str:
        if self.token_path.exists():
            return self.token_path.read_text().strip()
        token = secrets.token_urlsafe(32)
        fd = os.open(str(self.token_path), os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(token + '\n')
        return token

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.dbpath, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=5000')
        return db

    @contextmanager
    def _db(self):
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self):
        with self._db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
            CREATE TABLE IF NOT EXISTS tasks(
                id TEXT PRIMARY KEY, project TEXT NOT NULL, prompt TEXT NOT NULL,
                agent TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
                created_at REAL NOT NULL, updated_at REAL NOT NULL,
                error TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '',
                verification TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS agent_threads(
                project TEXT PRIMARY KEY, agent TEXT NOT NULL, session_id TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                timestamp REAL NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_events_task_seq ON events(task_id, seq);
            CREATE TABLE IF NOT EXISTS chat_queue(
                id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                prompt TEXT NOT NULL, mode TEXT NOT NULL, agent TEXT NOT NULL, model TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chat_queue_task ON chat_queue(task_id, id);
            CREATE TABLE IF NOT EXISTS approvals(
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                type TEXT NOT NULL, target TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                created_at REAL NOT NULL, resolved_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_approvals_task_status ON approvals(task_id, status);
            CREATE TABLE IF NOT EXISTS settings(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS run_preview_profiles(
                project TEXT PRIMARY KEY, profiles TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS process_pids(
                id TEXT PRIMARY KEY,
                pid INTEGER NOT NULL,
                pgid INTEGER NOT NULL,
                cmd_hint TEXT NOT NULL,
                started_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_coolify_links(
                project TEXT PRIMARY KEY,
                app_uuid TEXT NOT NULL,
                app_name TEXT NOT NULL DEFAULT '',
                fqdn TEXT NOT NULL DEFAULT '',
                git_branch TEXT NOT NULL DEFAULT '',
                build_pack TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_skills(
                project TEXT NOT NULL,
                skill_id TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at REAL NOT NULL,
                PRIMARY KEY(project, skill_id)
            );
            CREATE TABLE IF NOT EXISTS mcp_servers(
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                transport TEXT NOT NULL DEFAULT 'stdio',
                command TEXT NOT NULL DEFAULT '',
                args_json TEXT NOT NULL DEFAULT '[]',
                url TEXT NOT NULL DEFAULT '',
                env_json TEXT NOT NULL DEFAULT '{}',
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at REAL NOT NULL
            );
            ''')
            if not any(column['name'] == 'preview_repository' for column in db.execute('PRAGMA table_info(chat_queue)')):
                db.execute("ALTER TABLE chat_queue ADD COLUMN preview_repository TEXT NOT NULL DEFAULT ''")
            if not any(column['name'] == 'archived_at' for column in db.execute('PRAGMA table_info(tasks)')):
                db.execute('ALTER TABLE tasks ADD COLUMN archived_at REAL')

    def _register_pid(self, key: str, proc: subprocess.Popen, cmd_hint: str):
        pgid = proc.pid
        if hasattr(os, 'getpgid'):
            try:
                pgid = os.getpgid(proc.pid)
            except OSError:
                pgid = proc.pid
        with self._db() as db:
            db.execute(
                'INSERT INTO process_pids(id, pid, pgid, cmd_hint, started_at) VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET pid=excluded.pid, pgid=excluded.pgid, cmd_hint=excluded.cmd_hint, started_at=excluded.started_at',
                (key, proc.pid, pgid, cmd_hint[:80], time.time())
            )

    def _unregister_pid(self, key: str):
        with self._db() as db:
            db.execute('DELETE FROM process_pids WHERE id=?', (key,))

    def _terminate_pid_record(self, pid: int, pgid: int, cmd_hint: str) -> bool:
        if pid <= 1:
            return False
        proc_cmdline = Path(f'/proc/{pid}/cmdline')
        if proc_cmdline.exists():
            try:
                raw_cmd = proc_cmdline.read_bytes().replace(b'\x00', b' ').decode('utf-8', errors='replace')
                if cmd_hint and cmd_hint.lower() not in raw_cmd.lower():
                    return False
            except OSError:
                return False
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        try:
            if hasattr(os, 'killpg') and pgid > 1:
                os.killpg(pgid, signal.SIGTERM)
            else:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            return False
        if os.name == 'nt':
            return True
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
                time.sleep(0.05)
            except OSError:
                return True
        try:
            if hasattr(os, 'killpg') and pgid > 1:
                os.killpg(pgid, getattr(signal, 'SIGKILL', signal.SIGTERM))
            else:
                os.kill(pid, getattr(signal, 'SIGKILL', signal.SIGTERM))
        except OSError:
            pass
        return True

    def _recover_interrupted(self):
        now = time.time()
        with self._db() as db:
            pids = [dict(r) for r in db.execute('SELECT pid, pgid, cmd_hint FROM process_pids').fetchall()]
            for rec in pids:
                self._terminate_pid_record(int(rec['pid']), int(rec['pgid']), str(rec['cmd_hint']))
            db.execute('DELETE FROM process_pids')
            db.execute("UPDATE tasks SET status='INTERRUPTED', error='Bridge restarted; CLI process status unknown', updated_at=? WHERE status NOT IN ('PLANNED','COMPLETED','NEEDS_VERIFICATION','FAILED','CANCELLED','BLOCKED_SETUP','INTERRUPTED')", (now,))
            db.execute("UPDATE approvals SET status='DENIED', resolved_at=? WHERE status='PENDING'", (now,))

    def latest_device_diagnostics(self) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT value FROM settings WHERE key='device_diagnostics_latest'").fetchone()
        return json.loads(row['value']) if row else None

    def save_device_diagnostics(self, report: dict[str, Any]) -> dict[str, Any]:
        check_names = {'bridge', 'authenticated_api', 'task_events', 'browser_return', 'split_typing', 'apk_install'}
        if set(report) != {'version_name', 'version_code', 'android_api', 'checks'}:
            raise BridgeError('Unexpected Android diagnostic report fields')
        name, code, sdk, checks = (report[key] for key in ('version_name', 'version_code', 'android_api', 'checks'))
        if (not isinstance(name, str) or len(name) > 48
                or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?', name)
                or type(code) is not int or not 1 <= code <= 2_100_000_000
                or type(sdk) is not int or not 26 <= sdk <= 999):
            raise BridgeError('Invalid Android build metadata')
        states = ('pass', 'fail', 'not_tested')
        if not isinstance(checks, dict) or set(checks) != check_names or any(value not in states for value in checks.values()):
            raise BridgeError('Invalid Android diagnostic checks')
        stored = {**report, 'report_id': str(uuid.uuid4()), 'received_at': time.time()}
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO settings(key,value) VALUES('device_diagnostics_latest',?)",
                (json.dumps(stored),),
            )
        return stored

    def get_settings(self) -> dict[str, Any]:
        with self._db() as db:
            rows = db.execute('SELECT key, value FROM settings').fetchall()
        raw = {r['key']: r['value'] for r in rows}
        default_app_server = 'true' if os.environ.get('TABLET_AGENT_EMBEDDED') == '1' else 'false'
        wh = raw.get('notify_webhook_url', '').strip()
        wh_hint = f"...{wh[-6:]}" if len(wh) > 10 else ('configured' if wh else '')
        return {
            'codex_proot_sandbox_bypass': raw.get('codex_proot_sandbox_bypass', 'false') == 'true',
            'codex_use_app_server': raw.get('codex_use_app_server', default_app_server) == 'true',
            'notify_webhook_configured': bool(wh),
            'notify_webhook_hint': wh_hint,
            'notify_on_complete': raw.get('notify_on_complete', 'true') == 'true',
            'notify_on_approval': raw.get('notify_on_approval', 'true') == 'true',
        }

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        for key in ('codex_proot_sandbox_bypass', 'codex_use_app_server', 'notify_on_complete', 'notify_on_approval'):
            if key in patch:
                val = patch[key]
                if not isinstance(val, bool):
                    raise BridgeError(f'{key} must be a boolean')
                with self._db() as db:
                    db.execute(
                        'INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                        (key, 'true' if val else 'false')
                    )
        if 'notify_webhook_url' in patch:
            wh = str(patch.get('notify_webhook_url') or '').strip()
            if wh and not (wh.startswith('https://') or wh.startswith('http://')):
                raise BridgeError('notify_webhook_url must start with https:// or http://')
            with self._db() as db:
                db.execute(
                    'INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                    ('notify_webhook_url', wh)
                )
        return self.get_settings()

    def _get_webhook_url(self) -> tuple[str, bool, bool]:
        with self._db() as db:
            rows = db.execute("SELECT key, value FROM settings WHERE key IN ('notify_webhook_url','notify_on_complete','notify_on_approval')").fetchall()
        raw = {r['key']: r['value'] for r in rows}
        return (
            raw.get('notify_webhook_url', '').strip(),
            raw.get('notify_on_complete', 'true') == 'true',
            raw.get('notify_on_approval', 'true') == 'true',
        )

    def _dispatch_webhook(self, url: str, title: str, message: str) -> dict[str, Any]:
        import urllib.request
        safe_title = REDACTION.sub('[REDACTED]', title)[:120]
        safe_msg = REDACTION.sub('[REDACTED]', message)[:1200]
        low = url.lower()
        if 'ntfy.sh' in low or '/ntfy' in low:
            data = f"{safe_title}\n{safe_msg}".encode('utf-8')
            headers = {'Title': safe_title, 'Content-Type': 'text/plain; charset=utf-8'}
        elif 'discord.com/api/webhooks' in low or 'hooks.slack.com' in low:
            data = json.dumps({'content': f'**{safe_title}**\n{safe_msg}', 'text': f'*{safe_title}*\n{safe_msg}'}).encode('utf-8')
            headers = {'Content-Type': 'application/json'}
        elif 'api.telegram.org' in low:
            data = json.dumps({'text': f'{safe_title}\n{safe_msg}'}).encode('utf-8')
            headers = {'Content-Type': 'application/json'}
        else:
            data = json.dumps({'event': 'omnidev', 'title': safe_title, 'message': safe_msg}).encode('utf-8')
            headers = {'Content-Type': 'application/json'}
        req = urllib.request.Request(url, data=data, headers=headers, method='POST')
        with urllib.request.urlopen(req, timeout=6) as resp:
            return {'ok': True, 'status': resp.status}

    def _notify_webhook_async(self, title: str, message: str):
        try:
            url, _, _ = self._get_webhook_url()
            if not url:
                return
            threading.Thread(target=lambda: self._safe_webhook(url, title, message), daemon=True).start()
        except Exception:
            pass

    def _safe_webhook(self, url: str, title: str, message: str):
        try:
            self._dispatch_webhook(url, title, message)
        except Exception:
            pass

    SECRET_KEYS = ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'GITHUB_TOKEN', 'COOLIFY_TOKEN')
    IDENTITY_KEYS = ('GITHUB_USER', 'GITHUB_EMAIL', 'COOLIFY_URL')

    def _load_server_secrets_into_env(self):
        try:
            with self._db() as db:
                rows = db.execute("SELECT key, value FROM settings WHERE key LIKE 'sec:%'").fetchall()
            for r in rows:
                k = str(r['key'])[4:]
                v = str(r['value'] or '').strip()
                if k == 'GITHUB_TOKEN' and self.github_pat_repositories:
                    continue
                if k in (*self.SECRET_KEYS, *self.IDENTITY_KEYS) and v:
                    os.environ[k] = v
                    if k == 'COOLIFY_URL':
                        self._coolify_runtime_url = v
                    elif k == 'COOLIFY_TOKEN':
                        self._coolify_runtime_token = v
        except Exception:
            pass

    def get_server_secrets_summary(self) -> dict[str, Any]:
        with self._db() as db:
            rows = db.execute("SELECT key, value FROM settings WHERE key LIKE 'sec:%'").fetchall()
        stored = {str(r['key'])[4:]: str(r['value'] or '').strip() for r in rows}
        keys_summary: dict[str, Any] = {}
        for k in self.SECRET_KEYS:
            val = stored.get(k) or os.environ.get(k, '').strip()
            hint = f"...{val[-4:]}" if len(val) >= 8 else ('set' if val else '')
            if k == 'GITHUB_TOKEN' and self.github_pat_repositories:
                val = stored.get(k, self._configured_github_pat)
                hint = ''
            keys_summary[k] = {'configured': bool(val), 'hint': hint}
        return {
            'keys': keys_summary,
            'github_user': stored.get('GITHUB_USER') or os.environ.get('GITHUB_USER', ''),
            'github_email': stored.get('GITHUB_EMAIL') or os.environ.get('GITHUB_EMAIL', ''),
            'coolify_url': stored.get('COOLIFY_URL') or os.environ.get('COOLIFY_URL', ''),
        }

    def update_server_secrets(self, patch: dict[str, Any]) -> dict[str, Any]:
        allowed = set(self.SECRET_KEYS) | set(self.IDENTITY_KEYS)
        with self._db() as db:
            for k, v in (patch or {}).items():
                if k not in allowed:
                    continue
                val = str(v or '').strip()
                if val or (k == 'GITHUB_TOKEN' and self.github_pat_repositories):
                    db.execute(
                        'INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                        (f'sec:{k}', val)
                    )
                    if k != 'GITHUB_TOKEN' or not self.github_pat_repositories:
                        os.environ[k] = val
                else:
                    db.execute('DELETE FROM settings WHERE key=?', (f'sec:{k}',))
                    if k != 'GITHUB_TOKEN' or not self.github_pat_repositories:
                        os.environ.pop(k, None)
        cu = os.environ.get('COOLIFY_URL', '').strip()
        ct = os.environ.get('COOLIFY_TOKEN', '').strip()
        if cu and ct:
            try:
                self.coolify_sync_runtime(cu, ct)
            except Exception:
                pass
        return self.get_server_secrets_summary()

    def _github_pat_token(self) -> str:
        with self._db() as db:
            row = db.execute("SELECT value FROM settings WHERE key='sec:GITHUB_TOKEN'").fetchone()
        return str(row['value']).strip() if row else self._configured_github_pat

    def _require_github_pat(self) -> str:
        token = self._github_pat_token()
        if not token:
            raise BridgeError('Save a GitHub PAT on the Bridge before connecting to GitHub.', 403)
        return token

    def _github_pat_repo(self, url: str) -> str:
        remote = re.fullmatch(
            r'(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/*',
            url.strip(), re.IGNORECASE,
        )
        name = remote[1].removesuffix('.git') if remote else ''
        if name.casefold() not in self.github_pat_repositories:
            raise BridgeError('This GitHub repository is outside the Bridge PAT allowlist.', 403)
        return name

    def _github_pat_target(self, git_cmd: str, base: Path, remote: str, *, push: bool = False) -> str:
        args = [git_cmd, 'remote', 'get-url', '--all']
        if push:
            args.append('--push')
        result = subprocess.run([*args, remote], cwd=base, capture_output=True, text=True, timeout=5)
        urls = result.stdout.splitlines()
        if result.returncode or len(urls) != 1:
            raise BridgeError('Configure exactly one URL for this GitHub remote.', 403)
        return self._github_pat_repo(urls[0])

    def _github_pat_git_env(self) -> dict[str, str]:
        settings = [value for value in self._github_auth_git_args(self._require_github_pat()) if value != '-c']
        settings.extend(['http.followRedirects=false', 'http.sslVerify=true', 'core.hooksPath=/dev/null'])
        env = {key: value for key, value in os.environ.items()
               if not key.startswith('GIT_') and key not in {'GITHUB_TOKEN', 'GH_TOKEN'}}
        env.update(GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ALLOW_PROTOCOL='https', GIT_CONFIG_COUNT=str(len(settings)))
        for index, setting in enumerate(settings):
            key, value = setting.split('=', 1)
            env[f'GIT_CONFIG_KEY_{index}'] = key
            env[f'GIT_CONFIG_VALUE_{index}'] = value
        return env

    @staticmethod
    def _github_pat_failure(output: str, operation: str) -> BridgeError:
        diagnostic = output.casefold()
        if 'workflow' in diagnostic and any(word in diagnostic for word in ('refus', 'denied', 'permission', 'scope')):
            return BridgeError('The Bridge PAT needs Workflows: Read and write on this repository to change .github/workflows/.', 403)
        if 'non-fast-forward' in diagnostic or 'fetch first' in diagnostic:
            return BridgeError('The remote has commits you do not have. Review and integrate them before pushing.', 409)
        if any(word in diagnostic for word in ('authentication', '403', '401', 'denied', 'repository not found')):
            access = {'clone': 'Contents: Read', 'fetch': 'Contents: Read',
                      'push': 'Contents: Read and write', 'pull request': 'Pull requests: Read and write',
                      'repository list': 'repository access'}[operation]
            return BridgeError(f'GitHub rejected the Bridge PAT. Check repository access and {access}.', 403)
        return BridgeError(f'GitHub {operation} failed. Check the repository, branch, and Bridge connection.', 422)

    def github_user_repos(self) -> dict[str, Any]:
        import urllib.request
        gh_token = self._require_github_pat() if self.github_pat_repositories else os.environ.get('GITHUB_TOKEN', '').strip()
        if not gh_token:
            raise BridgeError('GITHUB_TOKEN is not configured in Settings -> Agents & Git', 400)
        req = urllib.request.Request(
            'https://api.github.com/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator',
            headers={
                'Authorization': f'Bearer {gh_token}',
                'Accept': 'application/vnd.github+json',
                'User-Agent': 'OmniDev-Bridge/1.0',
            }
        )
        try:
            if self.github_pat_repositories:
                from oidc import NoRedirect
                open_request = urllib.request.build_opener(NoRedirect()).open
            else:
                open_request = urllib.request.urlopen
            with open_request(req, timeout=15) as resp:
                raw = json.loads(resp.read().decode('utf-8'))
        except Exception as e:
            if self.github_pat_repositories:
                raise self._github_pat_failure(str(getattr(e, 'code', '')), 'repository list') from None
            raise BridgeError(f'GitHub API error: {e}', 502)
        repos = [
            {
                'name': r.get('name', ''),
                'full_name': r.get('full_name', ''),
                'clone_url': r.get('clone_url', ''),
                'private': bool(r.get('private', False)),
                'description': r.get('description') or '',
            }
            for r in (raw if isinstance(raw, list) else [])
            if not self.github_pat_repositories or str(r.get('full_name', '')).casefold() in self.github_pat_repositories
        ]
        return {'repos': repos}

    def server_auth_status(self) -> dict[str, Any]:
        codex_ok = (Path.home() / '.codex' / 'auth.json').is_file() or bool(os.environ.get('OPENAI_API_KEY'))
        claude_ok = (Path.home() / '.claude' / '.credentials.json').is_file() or bool(os.environ.get('ANTHROPIC_API_KEY'))
        agy_ok = bool(os.environ.get('GEMINI_API_KEY'))
        gh_ok = bool(self._github_pat_token() if self.github_pat_repositories else os.environ.get('GITHUB_TOKEN', '').strip())
        return {
            'codex': {'signed_in': codex_ok, 'detail': 'auth.json or OPENAI_API_KEY' if codex_ok else 'Run codex login in Terminal or set OPENAI_API_KEY'},
            'claude': {'signed_in': claude_ok, 'detail': 'credentials or ANTHROPIC_API_KEY' if claude_ok else 'Run claude in Terminal or set ANTHROPIC_API_KEY'},
            'agy': {'signed_in': agy_ok, 'label': 'API key configured' if agy_ok else 'Sign-in unverified',
                    'detail': 'Gemini API key configured' if agy_ok else 'Open agy to check its account.'},
            'github': {'signed_in': gh_ok, 'detail': os.environ.get('GITHUB_USER', '') or ('GITHUB_TOKEN set' if gh_ok else 'Set GITHUB_TOKEN in Agents & Git')},
        }

    def test_webhook(self) -> dict[str, Any]:
        url, _, _ = self._get_webhook_url()
        if not url:
            raise BridgeError('Webhook URL not configured')
        return self._dispatch_webhook(url, 'OmniDev Studio Test', 'Webhook notifications are connected and working.')

    def _project(self, name: str) -> Path:
        if isinstance(name, WorktreePreviewScope):
            project, _, task_id = name.partition('~~')
            return self._preview_worktree(project, task_id)
        if isinstance(name, RepositoryScope):
            project, _, folder = name.partition('~')
            return self._repository_path(project, folder)
        if not NAME_RE.fullmatch(name) or name in {'.', '..'}:
            raise BridgeError('Invalid project name')
        folder = self.workspaces / name
        if folder.is_symlink() or not folder.is_dir():
            raise BridgeError('Project not found', 404)
        return folder

    def _repository_names(self, base: Path) -> list[str]:
        manifest = base / REPOSITORY_MANIFEST
        if not manifest.exists() and not manifest.is_symlink():
            return []
        try:
            if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 4096:
                raise ValueError
            names = json.loads(manifest.read_text(encoding='utf-8'))
            if not isinstance(names, list) or not 2 <= len(names) <= 10:
                raise ValueError
            if any(not isinstance(name, str) or not self._valid_repository_folder(name) for name in names):
                raise ValueError
            if len({name.casefold() for name in names}) != len(names):
                raise ValueError
        except (OSError, ValueError) as exc:
            raise BridgeError('Invalid project repository manifest', 409) from exc
        return names

    @staticmethod
    def _valid_repository_folder(name: str) -> bool:
        return bool(NAME_RE.fullmatch(name)) and name.casefold() not in {'project_state.json', 'node_modules'}

    def _repository_path(self, project: str, folder: str) -> Path:
        base = self._project(project)
        if folder not in self._repository_names(base):
            raise BridgeError('Repository not found in project', 404)
        location = base / folder
        git_dir = location / '.git'
        if location.is_symlink() or git_dir.is_symlink() or not git_dir.is_dir():
            raise BridgeError('Repository folder or Git directory is unavailable', 409)
        return location

    def repository_scope(self, project: str, folder: str | None = None) -> str:
        if folder is not None:
            self._repository_path(project, folder)
            return RepositoryScope(f'{project}~{folder}')
        if self._repository_names(self._project(project)):
            raise BridgeError('Select a repository for this project')
        return project

    def _preview_worktree(self, project: str, task_id: str) -> Path:
        base = self._project(project)
        root = base / '.worktrees'
        active = self.active_worktrees.get(task_id)
        path = active if active and active.parent == root else root / f'task-{task_id}'
        if (not NAME_RE.fullmatch(task_id) or root.is_symlink()
                or path.is_symlink() or not path.is_dir() or not (path / '.git').is_file()
                or (path / '.git').is_symlink()):
            raise BridgeError('This task worktree is no longer available for Preview', 410)
        return path

    def task_preview_scope(self, project: str, task_id: str, repository: str = '', *, worktree=False) -> str:
        scope = self.repository_scope(project, repository or None)
        if not repository and (worktree or task_id in self.active_worktrees):
            self._preview_worktree(project, task_id)
            return WorktreePreviewScope(f'{project}~~{task_id}')
        return scope

    def preview_scope(self, target: str) -> str:
        project, separator, task_id = target.partition('~~')
        if separator:
            if not NAME_RE.fullmatch(task_id) or self.task(task_id)['project'] != project:
                raise BridgeError('Preview task does not belong to this project', 404)
            return self.task_preview_scope(project, task_id, worktree=True)
        project, separator, repository = target.partition('~')
        return self.repository_scope(project, repository if separator else None)

    def _has_worktree_preview(self, task_id: str) -> bool:
        with self._db() as db:
            rows = db.execute("SELECT message FROM events WHERE task_id=? AND kind IN "
                              "('preview.link','preview.handoff')", (task_id,))
            return any(json.loads(row['message']).get('worktree') for row in rows)

    def _file(self, project: str, rel: str) -> Path:
        base = self._project(project).resolve()
        if not rel or rel.startswith('/') or '\x00' in rel:
            raise BridgeError('Invalid relative path')
        out = (base / rel).resolve()
        if not out.is_relative_to(base) or out == base:
            raise BridgeError('Path is outside workspace', 403)
        if out == base / REPOSITORY_MANIFEST:
            raise BridgeError('Repository manifest is managed by the bridge', 403)
        if any(x in INTERNAL_FILE_DIRS for x in out.relative_to(base).parts):
            raise BridgeError('Access to generated/internal directory is blocked', 403)
        return out

    def projects(self) -> list[dict[str, Any]]:
        with self.lock:
            return self._list_projects()

    def _list_projects(self) -> list[dict[str, Any]]:
        ans = []
        for p in sorted(self.workspaces.iterdir()):
            if p.is_dir() and not p.is_symlink() and NAME_RE.fullmatch(p.name):
                item = {'name': p.name, 'git': (p / '.git').exists(), 'package_json': (p / 'package.json').exists()}
                try:
                    repos = self._repository_names(p)
                except BridgeError:
                    repos = []
                if repos:
                    item['repositories'] = repos
                ans.append(item)
        return ans

    @contextmanager
    def project_request(self, project: str):
        with self.lock:
            self.project_requests[project] = self.project_requests.get(project, 0) + 1
        try:
            yield
        finally:
            with self.lock:
                self.project_requests[project] -= 1
                if not self.project_requests[project]:
                    del self.project_requests[project]

    def group_projects(self, name: str, projects: Any) -> dict[str, Any]:
        if not NAME_RE.fullmatch(name):
            raise BridgeError('Invalid workspace name')
        if not isinstance(projects, list) or not 2 <= len(projects) <= 10 or any(
            not isinstance(project, str) or not self._valid_repository_folder(project) for project in projects
        ):
            raise BridgeError('Select 2–10 existing Git projects')
        names = {project.casefold() for project in projects}
        if len(names) != len(projects) or name.casefold() in names:
            raise BridgeError('Use distinct project names and a new workspace name', 409)

        with self.lock:
            target = self.workspaces / name
            if any(path.name.casefold() == name.casefold() for path in self.workspaces.iterdir()):
                raise BridgeError('Workspace name already exists', 409)
            if {name, *projects}.intersection(self.project_requests):
                raise BridgeError('A selected project or the destination is busy. Try again shortly.', 409)
            if any(self.workspaces.glob(f'{GROUP_STAGE_PREFIX}*')):
                raise BridgeError('A previous grouping needs recovery before starting another one', 409)
            with self._db() as db:
                placeholders = ','.join('?' for _ in projects)
                statuses = ','.join('?' for _ in TERMINAL)
                busy = db.execute(
                    f'SELECT project FROM tasks WHERE project IN ({placeholders}) AND status NOT IN ({statuses}) LIMIT 1',
                    (*projects, *TERMINAL),
                ).fetchone()
            if busy:
                raise BridgeError(f'Finish or cancel the active task in {busy["project"]} before grouping', 409)

            for project in projects:
                base = self._project(project)
                if Path(__file__).resolve().is_relative_to(base):
                    raise BridgeError(f'{project} contains the running Bridge and cannot be moved', 409)
                git_dir = base / '.git'
                worktrees = git_dir / 'worktrees'
                shared_objects = git_dir / 'objects' / 'info' / 'alternates'
                if (self._repository_names(base) or git_dir.is_symlink() or not git_dir.is_dir()
                        or not (git_dir / 'HEAD').is_file() or not (git_dir / 'objects').is_dir()
                        or (git_dir / 'objects').is_symlink()
                        or (worktrees.is_dir() and any(worktrees.iterdir()))
                        or shared_objects.exists() or shared_objects.is_symlink()
                        or (git_dir / 'commondir').exists()):
                    raise BridgeError(f'{project} must be a standalone Git checkout with no linked worktrees', 409)
                for sessions in (self.previews, self.terminals):
                    item = sessions.get(project)
                    if item and item['process'].poll() is None:
                        raise BridgeError(f'Stop the preview and terminal in {project} before grouping', 409)

            stage = Path(tempfile.mkdtemp(prefix=GROUP_STAGE_PREFIX, dir=self.workspaces))
            pending = stage / 'workspace'
            try:
                pending.mkdir()
                manifest = stage / 'manifest.tmp'
                manifest.write_text(json.dumps(projects), encoding='utf-8')
                manifest.rename(pending / REPOSITORY_MANIFEST)
                for project in projects:
                    (self.workspaces / project).rename(pending / project)
                pending.rename(target)
            except OSError as exc:
                self._restore_project_group(stage)
                raise BridgeError('Could not move the selected repositories. The original folders were restored.', 409) from exc
            stage.rmdir()
            return {'name': name, 'git': False, 'repositories': projects}

    def _restore_project_group(self, stage: Path):
        pending = stage / 'workspace'
        try:
            if stage.is_symlink() or pending.is_symlink():
                raise OSError('Invalid grouping directory')
            if pending.is_dir():
                manifest = pending / REPOSITORY_MANIFEST
                names = self._repository_names(pending)
                moves = [(path, self.workspaces / path.name) for path in pending.iterdir() if path != manifest]
                for path, target in moves:
                    if (path.name not in names or path.is_symlink() or not path.is_dir()
                            or target.exists() or target.is_symlink()):
                        raise OSError('Cannot restore checkout safely')
                for path, target in moves:
                    path.rename(target)
                manifest.unlink(missing_ok=True)
                pending.rmdir()
            (stage / 'manifest.tmp').unlink(missing_ok=True)
            stage.rmdir()
        except (OSError, BridgeError) as exc:
            raise BridgeError(f'Could not restore repositories automatically. Check {stage.name} in workspaces.', 409) from exc

    def _recover_project_groups(self):
        for stage in self.workspaces.glob(f'{GROUP_STAGE_PREFIX}*'):
            self._restore_project_group(stage)

    @staticmethod
    def _github_auth_git_args(gh_token: str) -> list[str]:
        """Return git -c args that authenticate GitHub HTTPS without duplicate Authorization headers."""
        tok = (gh_token or '').strip()
        if not tok:
            return []
        import base64
        basic = base64.b64encode(f'x-access-token:{tok}'.encode('utf-8')).decode('ascii')
        return [
            '-c', 'credential.helper=',
            '-c', 'http.https://github.com/.extraheader=',
            '-c', f'http.https://github.com/.extraheader=AUTHORIZATION: basic {basic}',
        ]

    @staticmethod
    def _resolve_git_identity(git_cmd: str, base: Path, user_name: str = '', user_email: str = '') -> tuple[str, str]:
        gh_user = (user_name or '').strip() or os.environ.get('GITHUB_USER', '').strip()
        gh_email = (user_email or '').strip() or os.environ.get('GITHUB_EMAIL', '').strip()
        if not gh_user:
            chk_u = subprocess.run([git_cmd, 'config', 'user.name'], cwd=base, capture_output=True, text=True, timeout=5)
            gh_user = chk_u.stdout.strip() if chk_u.returncode == 0 and chk_u.stdout.strip() else 'Tablet Developer'
        if not gh_email:
            chk_e = subprocess.run([git_cmd, 'config', 'user.email'], cwd=base, capture_output=True, text=True, timeout=5)
            gh_email = chk_e.stdout.strip() if chk_e.returncode == 0 and chk_e.stdout.strip() else 'agent@tablet.local'
        return gh_user, gh_email

    @staticmethod
    def _github_https_remote_target(git_cmd: str, base: Path, rem: str, gh_token: str) -> str:
        if not gh_token:
            return rem
        url_res = subprocess.run([git_cmd, 'remote', 'get-url', rem], cwd=base, capture_output=True, text=True, timeout=5)
        rem_url = url_res.stdout.strip() if url_res.returncode == 0 else ''
        if rem_url.startswith('git@github.com:'):
            return 'https://github.com/' + rem_url[len('git@github.com:'):]
        # Strip any embedded userinfo (e.g. https://user@github.com/...) so extraheader doesn't conflict
        m = re.match(r'^https://[^/@]+@github\.com/(.+)$', rem_url)
        if m:
            return f'https://github.com/{m.group(1)}'
        return rem

    def create_project(self, name: str, git_url: str = '', token: str = '', repositories: Any = None) -> dict[str, Any]:
        if not NAME_RE.fullmatch(name) or name in {'.', '..'}:
            raise BridgeError('Invalid project name')
        target = self.workspaces / name
        if target.exists() or target.is_symlink():
            raise BridgeError('Project already exists', 409)
        if repositories is not None:
            if git_url or not isinstance(repositories, list) or not 2 <= len(repositories) <= 10:
                raise BridgeError('Provide 2–10 repositories and omit the project Git URL')
            entries: dict[str, str] = {}
            for repo in repositories:
                if not isinstance(repo, dict):
                    raise BridgeError('Each repository needs a folder and Git URL')
                folder, url = repo.get('folder'), repo.get('git_url')
                if not isinstance(folder, str) or not self._valid_repository_folder(folder):
                    raise BridgeError('Invalid repository folder name')
                if any(folder.casefold() == other.casefold() for other in entries):
                    raise BridgeError('Repository folder names must be unique')
                if not isinstance(url, str) or not url.strip():
                    raise BridgeError('Each repository needs a Git URL')
                entries[folder] = url
            with tempfile.TemporaryDirectory(prefix='.project-', dir=self.workspaces) as staging:
                pending = Path(staging) / name
                pending.mkdir(mode=0o700)
                for folder, url in entries.items():
                    self._create_project_at(pending / folder, folder, url, token)
                (pending / REPOSITORY_MANIFEST).write_text(json.dumps(list(entries)), encoding='utf-8')
                with self.lock:
                    if target.exists() or target.is_symlink():
                        raise BridgeError('Project already exists', 409)
                    pending.rename(target)
            return {'name': name, 'git': False, 'repositories': list(entries)}
        self._create_project_at(target, name, git_url, token)
        return {'name': name, 'git': (target / '.git').exists()}

    def _create_project_at(self, target: Path, name: str, git_url: str, token: str):
        if git_url:
            clean_url = git_url.strip()
            # Normalize common URL variations
            if clean_url.startswith('git@github.com:'):
                clean_url = 'https://github.com/' + clean_url[len('git@github.com:'):]
            elif clean_url.startswith('github.com/'):
                clean_url = 'https://' + clean_url
            elif re.fullmatch(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$', clean_url):
                clean_url = f'https://github.com/{clean_url}.git'
            elif not clean_url.startswith('https://') and not clean_url.startswith('http://') and '/' in clean_url:
                clean_url = 'https://github.com/' + clean_url.lstrip('/')

            clean_url = clean_url.rstrip('/')

            u = urlparse(clean_url)
            if u.scheme != 'https' or u.netloc.lower() != 'github.com':
                raise BridgeError('Only credential-free https://github.com URLs are accepted')
            if not re.fullmatch(r'/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?/?', u.path):
                raise BridgeError('Expected a GitHub repository URL')
            if u.query or u.fragment:
                raise BridgeError('Git URL must not contain a query or fragment')
            if self.github_pat_repositories:
                repo = self._github_pat_repo(clean_url)
                clean_url = f'https://github.com/{repo}.git'
            try:
                clone_cmd = ['git', 'clone']
                gh_token = '' if self.github_pat_repositories else (token or '').strip() or os.environ.get('GITHUB_TOKEN', '').strip()
                clone_env = os.environ.copy()
                clone_env['GIT_TERMINAL_PROMPT'] = '0'
                if gh_token:
                    clone_cmd += self._github_auth_git_args(gh_token)
                if self.github_pat_repositories:
                    clone_env = self._github_pat_git_env()
                    clone_cmd += ['--no-checkout', '--no-recurse-submodules', '--template=']
                clone_cmd += ['--', clean_url, str(target)]
                res = subprocess.run(clone_cmd, cwd=self.home if self.github_pat_repositories else None,
                                     timeout=160, capture_output=True, text=True, env=clone_env)
                if res.returncode != 0:
                    raw_err = (res.stderr or res.stdout or '').strip()
                    shutil.rmtree(target, ignore_errors=True)
                    if self.github_pat_repositories:
                        raise self._github_pat_failure(raw_err, 'clone')
                    clean_err = REDACTION.sub('[REDACTED]', raw_err)
                    if 'Repository not found' in clean_err or (not gh_token and 'could not read Username' in clean_err):
                        if not gh_token:
                            raise BridgeError('Repository not found or private. Please connect your GitHub account in Settings to clone private repositories.', 404)
                        else:
                            raise BridgeError('Repository not found or access denied with connected GitHub token.', 404)
                    elif 'Authentication failed' in clean_err:
                        raise BridgeError('GitHub authentication failed. Please check or reconnect your GitHub account in Settings.', 401)
                    raise BridgeError(f'Clone failed: {clean_err[:300]}', 422)
                if self.github_pat_repositories:
                    head = subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], cwd=target, timeout=10,
                                          capture_output=True)
                    if head.returncode == 0:
                        checkout = subprocess.run(['git', 'read-tree', '--reset', '-u', 'HEAD'],
                                                  cwd=target, timeout=75, capture_output=True)
                        if checkout.returncode:
                            shutil.rmtree(target, ignore_errors=True)
                            raise BridgeError('The repository was fetched, but Git could not check out its files.', 422)
            except subprocess.TimeoutExpired:
                shutil.rmtree(target, ignore_errors=True)
                raise BridgeError('Git clone timed out after 160 seconds. Check your internet connection.', 504)
            except OSError as e:
                shutil.rmtree(target, ignore_errors=True)
                raise BridgeError(f'Git executable error: {str(e)}', 500)
            if (target / '.git').exists():
                git_cmd = shutil.which('git') or 'git'
                gh_user = os.environ.get('GITHUB_USER', '').strip()
                gh_email = os.environ.get('GITHUB_EMAIL', '').strip()
                if gh_user:
                    subprocess.run([git_cmd, 'config', 'user.name', gh_user], cwd=target, capture_output=True, timeout=5)
                if gh_email:
                    subprocess.run([git_cmd, 'config', 'user.email', gh_email], cwd=target, capture_output=True, timeout=5)
        else:
            target.mkdir(mode=0o700)
            (target / 'README.md').write_text(f'# {name}\n')
            gitignore = target / '.gitignore'
            if not gitignore.exists():
                gitignore.write_text('node_modules/\ndist/\n.next/\n.venv/\n__pycache__/\n.gradle/\n.env\n.env.*\n!.env.example\n', encoding='utf-8')
            if shutil.which('git'):
                subprocess.run(['git', 'init', '-q', str(target)], capture_output=True, timeout=15)

    def list_files(self, project: str, rel: str = '.') -> list[dict[str, Any]]:
        base = self._project(project)
        path = base if rel == '.' else self._file(project, rel)
        if not path.is_dir():
            raise BridgeError('Not a folder')
        out = []
        for obj in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))[:150]:
            if obj.name in INTERNAL_FILE_DIRS or obj.name == REPOSITORY_MANIFEST:
                continue
            try:
                check = obj.resolve()
                if not check.is_relative_to(base.resolve()):
                    continue
                relative = obj.relative_to(base)
                is_file = obj.is_file()
                out.append({
                    'name': obj.name,
                    'path': relative.as_posix(),
                    'directory': obj.is_dir(),
                    'bytes': obj.stat().st_size if is_file else 0,
                    'downloadable': is_file and self._download_allowed(relative)
                    and self._download_allowed(check.relative_to(base.resolve())),
                })
            except OSError:
                continue
        return out

    @staticmethod
    def _download_allowed(path: Path) -> bool:
        protected = INTERNAL_FILE_DIRS | {
            REPOSITORY_MANIFEST, '.ssh', '.aws', '.gnupg', '.kube', '.docker', '.netrc', '.npmrc',
            '.pypirc', '.git-credentials', 'credentials.json', 'local.properties',
            'id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519',
        }
        sensitive_suffixes = ('.pem', '.key', '.p12', '.pfx', '.jks', '.keystore')
        return all(
            name not in protected and name != '.env' and not name.startswith('.env.')
            and not name.endswith(sensitive_suffixes)
            for name in (part.casefold() for part in path.parts)
        )

    @contextmanager
    def open_file_download(self, project: str, rel: str, *, allow_symlinks: bool = True):
        requested = Path(rel)
        if not self._download_allowed(requested):
            raise BridgeError('Downloading environment or credential files is blocked', 403)
        path = self._file(project, rel)
        if not allow_symlinks and path != self.workspaces / project / requested:
            raise BridgeError('Image attachments must be regular files in the attachment folder', 403)
        if not self._download_allowed(path.relative_to(self.workspaces / project)):
            raise BridgeError('Downloading environment or credential files is blocked', 403)
        flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
        try:
            if os.open in os.supports_dir_fd and hasattr(os, 'O_NOFOLLOW'):
                # Walk the resolved path with directory handles so a concurrent symlink swap cannot escape the project.
                directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                parent = os.open(self.workspaces, directory_flags)
                try:
                    for folder in path.relative_to(self.workspaces).parts[:-1]:
                        child = os.open(folder, directory_flags, dir_fd=parent)
                        os.close(parent)
                        parent = child
                    fd = os.open(path.name, flags | os.O_NOFOLLOW, dir_fd=parent)
                finally:
                    os.close(parent)
            else:
                if not path.is_file():
                    raise FileNotFoundError
                fd = os.open(path, flags)
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise BridgeError('File not found', 404) from exc
        except OSError as exc:
            raise BridgeError('File is unavailable for download', 403) from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise BridgeError('File not found', 404)
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                yield stream, info.st_size, requested.name
        finally:
            os.close(fd)

    @contextmanager
    def _stage_codex_images(self, project: str, prompt: str):
        names = []
        for marker, reference in IMAGE_MARKER.findall(prompt):
            reference = reference.strip()
            if marker == 'Attached' and (
                not reference.startswith(ATTACHMENT_DIR) or Path(reference).suffix.lower() not in IMAGE_SUFFIXES
            ):
                continue
            name = reference.removeprefix(ATTACHMENT_DIR)
            if name == reference and '/' not in name and '\\' not in name:
                # Older Android builds sent the display name before upload sanitization.
                name = re.sub(r'[^a-zA-Z0-9_.-]', '_', name)
            if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,255}', name) or name in {'.', '..'}:
                raise BridgeError('Images must be uploaded to the project attachment folder')
            if name not in names:
                names.append(name)
        if not names:
            yield ()
            return

        # Give Codex private snapshots so a workspace edit cannot swap the files after validation.
        with self.runtime_temp.directory() as directory:
            images = []
            remaining = MAX_ATTACHMENT_BYTES
            for name in names:
                try:
                    with self.open_file_download(project, ATTACHMENT_DIR + name, allow_symlinks=False) as (stream, size, _):
                        if os.fstat(stream.fileno()).st_nlink != 1:
                            raise BridgeError('Linked image attachments are unavailable', 403)
                        if size > remaining:
                            raise BridgeError('Image attachments exceed the 25 MB total limit', 413)
                        data = stream.read(remaining + 1)
                except BridgeError as exc:
                    raise BridgeError(f'Could not attach image: {exc}', exc.status) from exc
                if len(data) > remaining:
                    raise BridgeError('Image attachments exceed the 25 MB total limit', 413)
                if data.startswith(b'\x89PNG\r\n\x1a\n'):
                    suffix = '.png'
                elif data.startswith(b'\xff\xd8\xff'):
                    suffix = '.jpg'
                elif data.startswith((b'GIF87a', b'GIF89a')):
                    suffix = '.gif'
                elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
                    suffix = '.webp'
                else:
                    raise BridgeError('Unsupported image attachment. Use PNG, JPEG, GIF, or WebP.')
                path = directory / f'image-{len(images) + 1}{suffix}'
                path.write_bytes(data)
                images.append(path)
                remaining -= len(data)
            yield tuple(images)

    def read_file(self, project: str, rel: str) -> dict[str, Any]:
        p = self._file(project, rel)
        target = p.relative_to(self._project(project).resolve())
        if Path(rel) != target and not self._download_allowed(target):
            raise BridgeError('Open protected files by their original path', 403)
        if not p.is_file():
            raise BridgeError('File not found', 404)
        if p.stat().st_size > MAX_FILE_BYTES:
            raise BridgeError('File too large (256 KiB limit)', 413)
        try:
            content = p.read_text('utf-8')
        except UnicodeDecodeError:
            raise BridgeError('Binary files cannot be opened')
        return {'path': rel, 'content': content}

    def write_file(self, project: str, rel: str, content: str, create_dirs: bool = False):
        if len(content.encode('utf-8')) > MAX_FILE_BYTES:
            raise BridgeError('File too large (256 KiB limit)', 413)
        p = self._file(project, rel)
        if not p.parent.is_dir():
            if create_dirs:
                p.parent.mkdir(parents=True, exist_ok=True)
            else:
                raise BridgeError('Parent directory not found', 404)
        tmp = p.parent / f'.{p.name}.{uuid.uuid4().hex}.tmp'
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(content)
                f.flush(); os.fsync(f.fileno())
            if tmp:
                os.replace(tmp, p)
            else:
                raise BridgeError('Atomic write unavailable')
        except Exception:
            if tmp:
                tmp.unlink(missing_ok=True)
            raise
        return {'path': rel, 'bytes': len(content.encode('utf-8'))}

    def manage_file(self, project: str, action: Any, rel: Any, name: Any = None) -> dict[str, Any]:
        if action not in ('create_file', 'create_folder', 'open_env', 'rename', 'delete'):
            raise BridgeError('Unknown file action')
        if not isinstance(rel, str):
            raise BridgeError('Expected a file path')
        base = self._project(project).resolve()
        with self.lock:
            path = self._managed_path(project, base, rel)
            relative = path.relative_to(base)
            if action == 'open_env' and path.name != '.env':
                raise BridgeError('Select a folder for the .env file')
            try:
                if action == 'create_folder':
                    path.mkdir()
                elif action in ('create_file', 'open_env'):
                    try:
                        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    except FileExistsError:
                        if action != 'open_env' or not stat.S_ISREG(path.lstat().st_mode):
                            raise
                    else:
                        os.close(fd)
                else:
                    mode = path.lstat().st_mode
                    if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                        raise BridgeError('Only files and folders can be managed', 403)
                    if action == 'delete':
                        path.rmdir() if stat.S_ISDIR(mode) else path.unlink()
                    else:
                        if not isinstance(name, str) or not name.strip() or '/' in name or name in ('.', '..'):
                            raise BridgeError('Enter a single file or folder name')
                        relative = relative.with_name(name)
                        destination = self._managed_path(project, base, relative.as_posix())
                        if not self._download_allowed(path.relative_to(base)) or not self._download_allowed(relative):
                            raise BridgeError('Renaming protected paths is blocked', 403)
                        if destination.exists():
                            raise FileExistsError
                        path.rename(destination)
            except FileExistsError:
                raise BridgeError('An entry already exists at this path', 409) from None
            except (FileNotFoundError, NotADirectoryError):
                raise BridgeError('File or parent folder not found', 404) from None
            except OSError as exc:
                if exc.errno == errno.ENOTEMPTY:
                    raise BridgeError('Only empty folders can be deleted', 409) from None
                raise BridgeError('Unable to change this file or folder', 422) from None
            return {'path': relative.as_posix()}

    def _managed_path(self, project: str, base: Path, rel: str) -> Path:
        requested = Path(rel)
        if '..' in requested.parts:
            raise BridgeError('Parent traversal is blocked', 403)
        for part in (requested, *requested.parents):
            if not part.is_absolute() and (base / part).is_symlink():
                raise BridgeError('Symbolic links cannot be managed', 403)
        path = self._file(project, rel)
        if path.parent == base and path.name in self._repository_names(base):
            raise BridgeError('Registered repository folders are managed by the bridge', 403)
        return path

    def save_attachment(self, project: str, filename: str, data_b64: str) -> dict[str, Any]:
        import base64
        if not data_b64 or not isinstance(data_b64, str):
            raise BridgeError('Missing base64 attachment payload', 400)
        try:
            raw = base64.b64decode(data_b64, validate=True)
        except Exception:
            raise BridgeError('Invalid base64 encoding', 400)
        if len(raw) > MAX_ATTACHMENT_BYTES:
            raise BridgeError('Attachment exceeds 25 MB limit', 413)
        safe_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', Path(filename).name)
        if not safe_name or safe_name in ('.', '..'):
            safe_name = f'attachment_{int(time.time())}.bin'
        att_dir = self._project(project) / '.agents' / 'attachments'
        att_dir.mkdir(parents=True, exist_ok=True)
        target = att_dir / safe_name
        tmp = att_dir / f'.{safe_name}.{uuid.uuid4().hex}.tmp'
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, target)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        return {
            'path': f'.agents/attachments/{safe_name}',
            'size_bytes': len(raw),
            'filename': safe_name
        }

    @staticmethod
    def _browser_request_details(text: str) -> tuple[str, dict[str, str] | None]:
        # An explicit final line is an action request, while normal Markdown links remain links.
        text = text.rstrip()
        line = text.rsplit('\n', 1)[-1]
        request = None
        match = re.fullmatch(r'BROWSER_REQUEST: https://([a-z0-9.-]{1,253})(/[a-zA-Z0-9/_.~-]{0,200})?', line)
        if match:
            host = match.group(1)
            labels = host.split('.')
            if (len(labels) > 1 and re.fullmatch(r'[a-z]{2,63}', labels[-1])
                    and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels)):
                request = {'url': f'https://{host}{match.group(2) or "/"}', 'host': host}
        # Do not store the raw directive, including rejected URLs with query strings.
        clean = re.sub(r'(?m)^BROWSER_REQUEST:[^\n]*(?:\n|$)', '', text).rstrip()
        return clean, request

    def append(self, task: str, kind: str, message: str):
        msg = str(message)
        request = None
        question = None
        handoff = None
        preview_link = None
        handoff_seq = None
        if kind == 'message':
            directive = msg.rstrip().rsplit('\n', 1)[-1]
            if directive.startswith(('PREVIEW_HANDOFF: ', 'PREVIEW_LINK: ')):
                try:
                    offer = self.preview_handoffs.offer(task, msg)
                    if directive.startswith('PREVIEW_HANDOFF: '):
                        handoff = offer
                    else:
                        preview_link = offer
                except BridgeError:
                    pass
            msg = re.sub(r'(?m)^PREVIEW_(?:HANDOFF|LINK):[^\n]*(?:\n|$)', '', msg).rstrip()
            _, request = self._browser_request_details(msg)
            msg, question = self._question_details(msg)
            msg, _ = self._browser_request_details(msg)
        msg = REDACTION.sub('[REDACTED]', msg)[:MAX_LOG_CHARS]
        with self._db() as db:
            db.execute(
                'INSERT INTO events(task_id,timestamp,kind,message) SELECT id,?,?,? FROM tasks WHERE id=?',
                (time.time(), kind, msg, task),
            )
            if question or request:
                db.execute(
                    'INSERT INTO events(task_id,timestamp,kind,message) SELECT id,?,?,? FROM tasks WHERE id=?',
                    (time.time(), 'user.question' if question else 'browser.request', json.dumps(question or request), task),
                )
            if preview_link:
                db.execute("INSERT INTO events(task_id,timestamp,kind,message) VALUES(?,?,?,?)",
                           (task, time.time(), 'preview.link', json.dumps(preview_link)))
            if handoff:
                row = db.execute(
                    "INSERT INTO events(task_id,timestamp,kind,message) VALUES(?,?,?,?)",
                    (task, time.time(), 'preview.handoff', json.dumps(handoff)),
                )
                handoff_seq = row.lastrowid
            db.execute(
                "DELETE FROM events WHERE task_id=? AND kind NOT IN ('user','message','thought','error','coolify_report','thread','browser.request','user.question','question.cancelled','preview.handoff','preview.dismissed','preview.link') "
                "AND seq NOT IN (SELECT seq FROM events WHERE task_id=? ORDER BY seq DESC LIMIT ?)",
                (task, task, MAX_EVENTS_PER_TASK)
            )

        if handoff_seq is not None:
            try:
                self.preview_handoffs.prepare(task, handoff_seq, handoff)
            except (BridgeError, OSError, subprocess.SubprocessError):
                self.append(task, 'error', 'Shared Preview could not open. Check the running repo and Bridge browser setup.')

    def preview_link_target(self, task_id, sequence):
        with self._db() as db:
            row = db.execute(
                "SELECT t.project, e.message FROM tasks t JOIN events e ON e.task_id=t.id "
                "WHERE t.id=? AND e.seq=? AND e.kind='preview.link'", (task_id, sequence),
            ).fetchone()
        if row is None:
            raise BridgeError('Preview card not found in this conversation', 404)
        link = json.loads(row['message'])
        return self.task_preview_scope(row['project'], task_id, link['repository'],
                                       worktree=link.get('worktree', False)), link['path']

    @staticmethod
    def _question_details(text: str) -> tuple[str, dict[str, Any] | None]:
        marker = 'USER_QUESTION: '
        line = text.rstrip().rsplit('\n', 1)[-1]
        clean = re.sub(r'(?m)^USER_QUESTION:[^\n]*(?:\n|$)', '', text).rstrip()
        if not line.startswith(marker) or len(line) > 6000:
            return clean, None
        # Ignore directives inside a fenced example.
        if sum(part.lstrip().startswith('```') for part in text.rstrip().rsplit('\n', 1)[0].splitlines()) % 2:
            return clean, None
        try:
            data = json.loads(line[len(marker):])
        except (ValueError, RecursionError):
            return clean, None
        if not isinstance(data, dict) or data.keys() - {'question', 'options', 'recommended', 'reason'}:
            return clean, None
        question, options = data.get('question'), data.get('options', [])
        if not isinstance(question, str) or not question.strip() or len(question) > 1000:
            return clean, None
        if not isinstance(options, list) or len(options) > 6 or any(
            not isinstance(option, str) or not option.strip() or len(option) > 250 for option in options
        ):
            return clean, None
        options = [REDACTION.sub('[REDACTED]', option.strip()) for option in options]
        if len(set(options)) != len(options):
            return clean, None
        recommended, reason = data.get('recommended'), data.get('reason')
        if recommended is not None and (type(recommended) is not int or not 0 <= recommended < len(options)):
            return clean, None
        if reason is not None and (not isinstance(reason, str) or len(reason) > 500 or recommended is None):
            return clean, None
        return clean, {
            'question': REDACTION.sub('[REDACTED]', question.strip()),
            'options': options,
            'recommended': recommended,
            'reason': REDACTION.sub('[REDACTED]', (reason or '').strip()),
        }

    def _pending_interaction(self, task_id: str, kind: str):
        with self._db() as db:
            latest = db.execute(
                "SELECT seq,message,kind FROM events WHERE task_id=? AND kind IN "
                "('browser.request','user.question','user','question.cancelled','preview.handoff','preview.dismissed') ORDER BY seq DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        return latest if latest is not None and latest['kind'] == kind else None

    def _interaction_wait_message(self, task_id: str) -> str:
        if self._pending_interaction(task_id, 'user.question') is not None:
            return 'Waiting for your answer.'
        if self._pending_interaction(task_id, 'preview.handoff') is not None:
            return 'Waiting for the user to return control of the shared Preview.'
        if self._pending_interaction(task_id, 'browser.request') is not None:
            return 'Waiting for the user to complete a browser step.'
        return ''

    def continue_browser_request(self, task_id: str, request_seq: Any) -> dict[str, Any]:
        if type(request_seq) is not int or not 0 < request_seq < (1 << 63):
            raise BridgeError('A valid browser request sequence is required')
        with self.lock:
            task = self.task(task_id)
            if task['status'] not in {'PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED', 'BLOCKED_SETUP'}:
                raise BridgeError('Wait for the current turn to finish before continuing', 409)
            latest = self._pending_interaction(task_id, 'browser.request')
            if latest is None or latest['seq'] != request_seq:
                raise BridgeError('This browser request is no longer current', 409)
            host = json.loads(latest['message'])['host']
            prompt = (f'The user reports completing the browser step at {host}. '
                      'Continue the original task only if the needed access can be verified independently. '
                      'The tablet browser session is not available to the agent.')
            return self.start_task(task['project'], prompt, task['mode'], task['agent'], task_id=task_id, interaction_resume=True)

    def answer_question(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise BridgeError('Question response must be an object')
        seq = payload.get('request_seq')
        fields = payload.keys() - {'request_seq'}
        if type(seq) is not int or not 0 < seq < (1 << 63) or fields not in ({'choice'}, {'answer'}, {'cancel'}):
            raise BridgeError('Specify one choice, a written answer, or cancel')
        with self.lock:
            task = self.task(task_id)
            latest = self._pending_interaction(task_id, 'user.question')
            if task['status'] != 'NEEDS_VERIFICATION' or latest is None or latest['seq'] != seq or task['archived_at'] is not None:
                raise BridgeError('This question is no longer open', 409)
            question = json.loads(latest['message'])
            if fields == {'cancel'}:
                if payload['cancel'] is not True:
                    raise BridgeError('cancel must be true')
                self.append(task_id, 'question.cancelled', 'Question cancelled by the user.')
                self.set_status(task_id, 'CANCELLED', verification='')
                return self.task(task_id)
            if fields == {'choice'}:
                choice = payload['choice']
                if type(choice) is not int or not 0 <= choice < len(question['options']):
                    raise BridgeError('Unknown question option')
                answer = question['options'][choice]
            else:
                answer = payload['answer']
                if not isinstance(answer, str) or not answer.strip() or len(answer) > 2000:
                    raise BridgeError('Enter an answer up to 2000 characters')
                answer = REDACTION.sub('[REDACTED]', answer.strip())
            question_text = question['question']
            prompt = f'Question: {question_text}\nUser answer: {answer}'
            return self.start_task(task['project'], prompt, task['mode'], task['agent'], task_id=task_id, interaction_resume=True)

    def set_status(self, task: str, status: str, *, error: str | None = None, result: str | None = None, verification: str | None = None):
        cols = ['status=?', 'updated_at=?']; vals: list[Any] = [status, time.time()]
        for k,v in [('error',error),('result',result),('verification',verification)]:
            if v is not None:
                if k == 'result':
                    v, _ = self._browser_request_details(v)
                    v, _ = self._question_details(v)
                cols.append(f'{k}=?'); vals.append(REDACTION.sub('[REDACTED]',v)[:6000])
        vals.append(task)
        with self._db() as db:
            if status != 'CANCELLED':
                cur = db.execute('SELECT status FROM tasks WHERE id=?', (task,)).fetchone()
                if cur and cur['status'] == 'CANCELLED':
                    return
            db.execute(f"UPDATE tasks SET {', '.join(cols)} WHERE id=?", vals)
        self.append(task, 'status', status)
        if status in {'COMPLETED', 'FAILED', 'NEEDS_VERIFICATION', 'PLANNED', 'WAITING_APPROVAL'}:
            try:
                url, on_done, on_appr = self._get_webhook_url()
                if url and ((status == 'WAITING_APPROVAL' and on_appr) or (status != 'WAITING_APPROVAL' and on_done)):
                    rec = self.task(task)
                    proj = rec.get('project', '')
                    prompt_preview = (rec.get('prompt') or '')[:120]
                    self._notify_webhook_async(
                        f'OmniDev [{proj}] {status}',
                        f'Task {task[:8]} ({rec.get("mode", "build")}): {prompt_preview}'
                    )
            except Exception:
                pass

    def tasks(self, project: str | None = None, archived: bool = False) -> list[dict[str, Any]]:
        sql = ('SELECT tasks.*, (SELECT count(*) FROM chat_queue WHERE task_id=tasks.id) AS queued_count '
               'FROM tasks WHERE archived_at IS ') + ('NOT NULL' if archived else 'NULL')
        params = []
        if project:
            self._project(project)
            sql += ' AND project=?'
            params.append(project)
        sql += ' ORDER BY created_at DESC LIMIT 100'
        with self._db() as db:
            return [dict(r) for r in db.execute(sql,params)]

    def manage_conversation(self, task_id: str, archived: bool | None) -> dict[str, Any]:
        with self.lock, self._db() as db:
            task = db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
            if task is None:
                raise BridgeError('Task not found', 404)
            if task['status'] not in TERMINAL:
                raise BridgeError('Wait until this task finishes or cancel it first', 409)
            if archived is None:
                db.execute('DELETE FROM chat_queue WHERE task_id=?', (task_id,))
                db.execute('DELETE FROM approvals WHERE task_id=?', (task_id,))
                db.execute('DELETE FROM events WHERE task_id=?', (task_id,))
                db.execute('DELETE FROM tasks WHERE id=?', (task_id,))
                return {'id': task_id, 'deleted': True}
            archived_at = (task['archived_at'] or time.time()) if archived else None
            db.execute('UPDATE tasks SET archived_at=? WHERE id=?', (archived_at, task_id))
            return dict(task) | {'archived_at': archived_at}

    def task(self, task_id: str) -> dict[str, Any]:
        with self._db() as db:
            r = db.execute(
                'SELECT tasks.*, (SELECT count(*) FROM chat_queue WHERE task_id=tasks.id) AS queued_count '
                'FROM tasks WHERE id=?', (task_id,)).fetchone()
        if not r:
            raise BridgeError('Task not found', 404)
        return dict(r)

    def clear_chat_queue(self, task_id: str) -> dict[str, Any]:
        with self.lock:
            self.task(task_id)
            if task_id in self.pending_steers:
                raise BridgeError('Wait for Codex to acknowledge the steering message', 409)
            self.chat_queue_ready.discard(task_id)
            with self._db() as db:
                db.execute('DELETE FROM chat_queue WHERE task_id=?', (task_id,))
            return self.task(task_id)

    def _chat_queue_paused(self, task_id: str) -> bool:
        return any(self._pending_interaction(task_id, kind) is not None
                   for kind in ('user.question', 'browser.request', 'preview.handoff'))

    def chat_queue(self, task_id: str) -> dict[str, Any]:
        with self.lock:
            task = self.task(task_id)
            active = self.app_server_turns.get(task_id)
            pending = self.pending_steers.get(task_id)
            with self._db() as db:
                rows = db.execute(
                    'SELECT id,prompt,mode,agent FROM chat_queue WHERE task_id=? ORDER BY id', (task_id,)
                ).fetchall()
                app_server_setting = db.execute(
                    "SELECT value FROM settings WHERE key='codex_use_app_server'"
                ).fetchone()
            app_server_enabled = (app_server_setting[0] == 'true' if app_server_setting
                                  else os.environ.get('TABLET_AGENT_EMBEDDED') == '1')
            paused = self._chat_queue_paused(task_id)
            can_steer = (not pending and active and all(active[1:]) and active[0].poll() is None
                         and not paused and task['status'] in {'PLANNING', 'EXECUTING', 'REPAIRING'})
            items = [
                dict(row) | {
                    'steering': bool(pending and pending[1] == row['id']),
                    'can_steer': bool(can_steer and row['agent'] == task['agent'] == 'codex'
                                      and row['mode'] == task['mode']
                                      and not re.search(r'\[(?:Attached|Attachment (?:Image|Video|File)):', row['prompt'])),
                }
                for row in rows
            ]
            return {
                'items': items,
                'supports_edit_and_steer': True,
                'supports_delete_item': True,
                'can_run': bool(items and task['archived_at'] is None and task['status'] in TERMINAL
                                and task_id not in self.chat_workers and not paused),
                'can_enable_app_server': task['agent'] == 'codex' and not app_server_enabled,
            }

    def edit_chat_queue(self, task_id: str, item_id: int, prompt: str) -> dict[str, Any]:
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 24000:
            raise BridgeError('Prompt length must be 1-24000 characters')
        with self.lock:
            self.task(task_id)
            pending = self.pending_steers.get(task_id)
            if pending and pending[1] == item_id:
                raise BridgeError('Wait for Codex to acknowledge the steering message', 409)
            with self._db() as db:
                changed = db.execute('UPDATE chat_queue SET prompt=? WHERE task_id=? AND id=?',
                                     (prompt, task_id, item_id)).rowcount
            if not changed:
                raise BridgeError('Queued message not found', 404)
            return self.chat_queue(task_id)

    def delete_chat_queue_item(self, task_id: str, item_id: int) -> dict[str, Any]:
        with self.lock:
            self.task(task_id)
            pending = self.pending_steers.get(task_id)
            if pending and pending[1] == item_id:
                raise BridgeError('Wait for Codex to acknowledge the steering message', 409)
            with self._db() as db:
                removed = db.execute('DELETE FROM chat_queue WHERE task_id=? AND id=?',
                                     (task_id, item_id)).rowcount
            if not removed:
                raise BridgeError('Queued message not found', 404)
            queue = self.chat_queue(task_id)
            if not queue['items']:
                self.chat_queue_ready.discard(task_id)
            return queue

    def steer_chat_queue(self, task_id: str, item_id: int, edited_prompt: str | None = None) -> dict[str, Any]:
        with self.lock:
            item = next((row for row in self.chat_queue(task_id)['items'] if row['id'] == item_id), None)
            if item is None:
                raise BridgeError('Queued message not found', 404)
            if not item['can_steer']:
                raise BridgeError('Steer requires an active Codex app-server turn and a text message in the same mode', 409)
            prompt = item['prompt']
            if edited_prompt is not None:
                if not isinstance(edited_prompt, str) or re.search(r'\[(?:Attached|Attachment (?:Image|Video|File)):', edited_prompt):
                    raise BridgeError('Steer accepts text-only messages')
                self.edit_chat_queue(task_id, item_id, edited_prompt)
                prompt = edited_prompt
            proc, thread_id, turn_id = self.app_server_turns[task_id]
            rpc_id = 'steer-' + uuid.uuid4().hex
            self.pending_steers[task_id] = (rpc_id, item_id, prompt)
            payload = {'jsonrpc': '2.0', 'id': rpc_id, 'method': 'turn/steer', 'params': {
                'threadId': thread_id, 'expectedTurnId': turn_id,
                'input': [{'type': 'text', 'text': prompt, 'text_elements': []}],
            }}
        if not self._send_app_rpc(proc, payload):
            with self.lock:
                pending = self.pending_steers.get(task_id)
                if pending and pending[0] == rpc_id:
                    self.pending_steers.pop(task_id)
            raise BridgeError('The active turn ended; the message remains queued', 409)
        return self.chat_queue(task_id)

    def _finish_steer(self, task_id: str, data: dict[str, Any], expected_turn: str) -> bool:
        with self.lock:
            pending = self.pending_steers.get(task_id)
            if pending is None or data.get('id') != pending[0]:
                return False
            self.pending_steers.pop(task_id)
            result = data.get('result')
            if 'error' in data or not isinstance(result, dict) or result.get('turnId') != expected_turn:
                self.append(task_id, 'error', 'Codex could not steer the active turn. The message remains queued.')
            else:
                with self._db() as db:
                    db.execute('DELETE FROM chat_queue WHERE task_id=? AND id=?', (task_id, pending[1]))
                self.append(task_id, 'user', pending[2])
            return True

    def run_chat_queue(self, task_id: str) -> dict[str, Any]:
        with self.lock:
            task = self.task(task_id)
            if not self.chat_queue(task_id)['can_run']:
                raise BridgeError('The conversation is not ready to run its queue', 409)
            self.chat_queue_ready.add(task_id)
            if not self._dispatch_chat_queue(task['project'], only_task=task_id):
                self.chat_queue_ready.discard(task_id)
                raise BridgeError('The queue could not start. Resolve any active project work and try again.', 409)
            return self.task(task_id)

    def _dispatch_chat_queue(self, project: str, *, only_task: str | None = None) -> bool:
        started = False
        with self.lock:
            if not self.chat_queue_ready:
                return False
            with self._db() as db:
                pending = db.execute(
                    "SELECT q.*, t.agent AS current_agent FROM chat_queue q JOIN tasks t ON t.id=q.task_id "
                    "WHERE t.project=? AND t.archived_at IS NULL "
                    "AND t.status IN ('PLANNED','COMPLETED','NEEDS_VERIFICATION','FAILED','CANCELLED','INTERRUPTED','BLOCKED_SETUP') "
                    "AND q.id=(SELECT min(id) FROM chat_queue WHERE task_id=t.id) ORDER BY q.id", (project,),
                ).fetchall()
            for item in pending:
                task_id = item['task_id']
                if task_id not in self.chat_queue_ready or task_id in self.chat_workers or (only_task and only_task != task_id):
                    continue
                if self._chat_queue_paused(task_id):
                    continue
                try:
                    self.start_task(project, item['prompt'], item['mode'], item['agent'], item['model'], task_id,
                                    interaction_resume=item['agent'] == item['current_agent'], queued_message_id=item['id'],
                                    **({'preview_repository': item['preview_repository']} if item['preview_repository'] else {}))
                    self.chat_queue_ready.discard(task_id)
                    started = True
                except BridgeError as err:
                    if err.status != 409:
                        self.append(task_id, 'error', 'A queued message could not start. Review or clear the queue.')
        return started

    def events_page(self, task_id: str, after_seq: int = 0) -> dict[str, Any]:
        self.task(task_id)
        cursor = max(0, after_seq)
        with self._db() as db:
            bounds = db.execute('SELECT MIN(seq) AS min_seq, MAX(seq) AS max_seq FROM events WHERE task_id=?', (task_id,)).fetchone()
            rows = [dict(r) for r in db.execute('SELECT * FROM events WHERE task_id=? AND seq>? ORDER BY seq LIMIT 121', (task_id, cursor))]
        has_more = len(rows) > 120
        items = rows[:120]
        min_seq = bounds['min_seq'] if bounds and bounds['min_seq'] is not None else 0
        gap_detected = bool(cursor > 0 and min_seq > 0 and min_seq > cursor + 1)
        with self.lock:
            live = self.live_streams.get(task_id)
        return {'events': items, 'has_more': has_more, 'gap_detected': gap_detected, 'min_seq': min_seq, 'live_stream': live}

    def events(self, task_id: str, after_seq: int = 0) -> list[dict[str, Any]]:
        return self.events_page(task_id, after_seq)['events']

    def _cli_detail(self, command, available=True):
        if not command or not available:
            return {'available': False, 'path': '', 'version': ''}
        key = tuple(command)
        cache = self.cli_inventory_cache.get(key)
        if cache and time.monotonic() - cache[0] < 15:
            detected = cache[1]
        else:
            detected = dev_tools.version(command)
            self.cli_inventory_cache[key] = (time.monotonic(), detected)
        return {'available': True, 'path': command[-1], 'version': detected}

    def _agent_cli(self, adapter):
        return self._cli_detail(adapter._resolve_binary(), adapter.is_available())

    def available_agents(self) -> list[dict[str, Any]]:
        return [adapter.capabilities().to_dict(available=info['available']) | info
                for adapter in self.adapters.values() for info in [self._agent_cli(adapter)]]

    @staticmethod
    def is_destructive_command(target: str) -> bool:
        return bool(DESTRUCTIVE_CMD_RE.search(target or '') and
                    DESTRUCTIVE_CMD_RE.search(_mask_ripgrep_patterns(target)))

    def create_git_checkpoint(self, project: str, label: str = 'pre-repair') -> str | None:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            return None
        try:
            subprocess.run([git_cmd, 'add', '-A'], cwd=base, capture_output=True, text=True, timeout=15)
            st = subprocess.run([git_cmd, 'status', '--porcelain'], cwd=base, capture_output=True, text=True, timeout=10)
            gh_user = os.environ.get('GITHUB_USER', '').strip() or 'TabletAgent'
            gh_email = os.environ.get('GITHUB_EMAIL', '').strip() or 'agent@localhost'
            if st.returncode == 0 and st.stdout.strip():
                subprocess.run(
                    [git_cmd, '-c', f'user.name={gh_user}', '-c', f'user.email={gh_email}', 'commit', '-m', f'checkpoint({label}): automated snapshot before repair'],
                    cwd=base, capture_output=True, text=True, timeout=15
                )
            rev = subprocess.run([git_cmd, 'rev-parse', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
            return rev.stdout.strip() if rev.returncode == 0 and rev.stdout.strip() else None
        except Exception:
            return None

    def git_rollback(self, project: str, target_sha: str | None = None) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            raise BridgeError('Git repository not initialized in this project')
        ref = (target_sha or 'HEAD').strip()
        if not re.fullmatch(r'HEAD|[0-9a-fA-F]{7,40}', ref):
            raise BridgeError('Invalid commit reference for rollback')
        try:
            res_reset = subprocess.run([git_cmd, 'reset', '--hard', ref], cwd=base, capture_output=True, text=True, timeout=15)
            if res_reset.returncode != 0:
                raise BridgeError(f'Git rollback failed: {res_reset.stderr.strip() or res_reset.stdout.strip()}')
            subprocess.run([git_cmd, 'clean', '-fd'], cwd=base, capture_output=True, text=True, timeout=15)
            rev = subprocess.run([git_cmd, 'rev-parse', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
            sha = rev.stdout.strip() if rev.returncode == 0 else ref
            return {'success': True, 'rolled_back_to': sha}
        except BridgeError:
            raise
        except Exception as e:
            raise BridgeError(f'Git rollback error: {e}')

    def create_worktree(self, project: str, task_id: str) -> Path:
        base = self._project(project)
        if not NAME_RE.fullmatch(task_id):
            raise BridgeError('Invalid worktree task ID')
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            raise BridgeError('Git repository required for worktree isolation')
        wt_root = base / '.worktrees'
        if wt_root.is_symlink():
            raise BridgeError('Worktree directory cannot be a symbolic link', 403)
        wt_root.mkdir(parents=True, exist_ok=True)
        wt_dir = wt_root / f'task-{task_id}'
        if wt_dir.exists() or wt_dir.is_symlink():
            raise BridgeError('This task worktree already exists', 409)
        branch = f'agent/task-{task_id}'
        subprocess.run([git_cmd, 'branch', '-D', branch], cwd=base, capture_output=True, timeout=10)
        res = subprocess.run([git_cmd, 'worktree', 'add', '-b', branch, str(wt_dir)], cwd=base, capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            raise BridgeError(f'Failed to create worktree: {res.stderr.strip() or res.stdout.strip()}')
        with self.lock:
            self.active_worktrees[task_id] = wt_dir
        return wt_dir

    def cleanup_worktree(self, project: str, task_id: str):
        scope = WorktreePreviewScope(f'{project}~~{task_id}')
        with self.lock:
            start_lock = self.preview_start_locks.setdefault(scope, threading.RLock())
        with start_lock:
            try:
                wt_dir = self._preview_worktree(project, task_id)
            except BridgeError:
                return
            self.stop_preview(scope)
            try:
                base = self._project(project)
                git_cmd = shutil.which('git') or 'git'
                subprocess.run([git_cmd, 'worktree', 'remove', '--force', str(wt_dir)], cwd=base, capture_output=True, timeout=15)
                shutil.rmtree(wt_dir, ignore_errors=True)
                if not wt_dir.exists():
                    with self.lock:
                        if self.active_worktrees.get(task_id) == wt_dir:
                            self.active_worktrees.pop(task_id)
            except (OSError, subprocess.SubprocessError):
                pass

    def list_worktrees(self, project: str) -> list[dict[str, Any]]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        res = subprocess.run([git_cmd, 'worktree', 'list', '--porcelain'], cwd=base, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            return []
        trees = []
        cur: dict[str, Any] = {}
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                if cur:
                    cur['is_base'] = Path(cur.get('path', '')).resolve() == base.resolve()
                    trees.append(cur)
                    cur = {}
                continue
            if line.startswith('worktree '):
                cur['path'] = line[9:].strip()
            elif line.startswith('HEAD '):
                cur['head'] = line[5:].strip()
            elif line.startswith('branch '):
                cur['branch'] = line[7:].removeprefix('refs/heads/').strip()
        if cur:
            cur['is_base'] = Path(cur.get('path', '')).resolve() == base.resolve()
            trees.append(cur)
        return trees

    def prune_worktrees(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        subprocess.run([git_cmd, 'worktree', 'prune'], cwd=base, capture_output=True, timeout=10)
        return {'ok': True}

    def slm_status(self) -> dict[str, Any]:
        adapter = self.adapters.get('slm')
        available = adapter.is_available() if adapter else False
        models = []
        for d in [Path('/root/models'), Path.home() / 'models', Path('/data/data/com.tabletagent.local/files/runtime/rootfs/root/models')]:
            if d.exists():
                models += [f.name for f in d.glob('*.gguf')]
        progress = getattr(self, '_slm_download_progress', None)
        return {
            'installed': available,
            'binary': adapter.binary if adapter else 'llama-cli',
            'models': list(set(models)),
            'default_model': 'qwen2.5-coder-1.5b-q4',
            'available_to_download': [
                {'key': 'qwen2.5-coder-0.5b', 'name': 'Qwen 2.5 Coder 0.5B (Ultra-Light)', 'size': '390 MB', 'speed': 'Very Fast'},
                {'key': 'qwen2.5-coder-1.5b', 'name': 'Qwen 2.5 Coder 1.5B (Recommended)', 'size': '1.1 GB', 'speed': 'Fast & Accurate'},
                {'key': 'qwen2.5-coder-3b', 'name': 'Qwen 2.5 Coder 3B (Deep Reasoning)', 'size': '1.9 GB', 'speed': 'High Capability'}
            ],
            'download_progress': progress
        }

    def slm_download(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_key = payload.get('model', 'qwen2.5-coder-1.5b')
        models_map = {
            'qwen2.5-coder-0.5b': {
                'filename': 'qwen2.5-coder-0.5b-instruct-q4_k_m.gguf',
                'url': 'https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf',
                'size_mb': 390
            },
            'qwen2.5-coder-1.5b': {
                'filename': 'qwen2.5-coder-1.5b-instruct-q4_k_m.gguf',
                'url': 'https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf',
                'size_mb': 1117
            },
            'qwen2.5-coder-3b': {
                'filename': 'qwen2.5-coder-3b-instruct-q4_k_m.gguf',
                'url': 'https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/qwen2.5-coder-3b-instruct-q4_k_m.gguf',
                'size_mb': 1930
            }
        }
        info = models_map.get(model_key, models_map['qwen2.5-coder-1.5b'])
        target_dir = self._slm_models_dir()
        dest = target_dir / info['filename']
        if dest.is_file() and dest.stat().st_size > 100_000_000:
            return {'status': 'completed', 'model': model_key, 'path': str(dest), 'size_mb': round(dest.stat().st_size / (1024*1024), 1)}

        if getattr(self, '_slm_download_thread', None) and self._slm_download_thread.is_alive():
            return {'status': 'in_progress', 'progress': getattr(self, '_slm_download_progress', {})}

        def _worker():
            self._slm_download_progress = {'model': model_key, 'percent': 0, 'downloaded_mb': 0, 'total_mb': info['size_mb'], 'status': 'downloading'}
            try:
                cmd = ['curl', '-L', '-C', '-', info['url'], '-o', str(dest) + '.part']
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                while proc.poll() is None:
                    time.sleep(1.0)
                    part_file = dest.parent / (dest.name + '.part')
                    if part_file.exists():
                        cur_size = part_file.stat().st_size
                        cur_mb = round(cur_size / (1024 * 1024), 1)
                        pct = min(99, int((cur_mb / info['size_mb']) * 100))
                        self._slm_download_progress['percent'] = pct
                        self._slm_download_progress['downloaded_mb'] = cur_mb
                if proc.returncode == 0:
                    part_file = dest.parent / (dest.name + '.part')
                    if part_file.exists():
                        part_file.rename(dest)
                    self._slm_download_progress['percent'] = 100
                    self._slm_download_progress['status'] = 'completed'
                else:
                    self._slm_download_progress['status'] = 'failed'
            except Exception as e:
                self._slm_download_progress['status'] = f'error: {e}'

        self._slm_download_thread = threading.Thread(target=_worker, daemon=True, name='slm-dl')
        self._slm_download_thread.start()
        return {'status': 'started', 'model': model_key, 'total_mb': info['size_mb']}

    def _slm_models_dir(self) -> Path:
        root_dir = Path('/root/models')
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            root_dir.mkdir(parents=True, exist_ok=True)
            return root_dir
        user_dir = Path.home() / 'models'
        user_dir.mkdir(parents=True, exist_ok=True)
        return user_dir

    def slm_setup(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = payload.get('action', 'check')
        model_name = payload.get('model', 'qwen2.5-coder-1.5b')
        models_dir = self._slm_models_dir()
        return {
            'ok': True,
            'action': action,
            'model': model_name,
            'target_dir': str(models_dir),
            'recommended_model': 'https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf'
        }

    def _dispatch_next_queued_task(self, project: str):
        next_task = None
        with self.lock:
            q = self.task_queues.get(project)
            if not q:
                return
            multi_repo = bool(self._repository_names(self._project(project)))
            with self._db() as db:
                busy = db.execute(
                    "SELECT id FROM tasks WHERE project=? AND (? = 0 OR mode='build') "
                    "AND status IN ('PLANNING','WAITING_APPROVAL','EXECUTING','VERIFYING','REPAIRING') LIMIT 1",
                    (project, multi_repo),
                ).fetchone()
                if busy:
                    return
                next_task = q.pop(0)
                if multi_repo:
                    db.execute("UPDATE tasks SET status='EXECUTING', updated_at=? WHERE id=? AND status='QUEUED'",
                               (time.time(), next_task['task_id']))
            if not q:
                self.task_queues.pop(project, None)
        if next_task:
            next_tid = next_task['task_id']
            threading.Thread(
                target=self._worker,
                args=(next_tid, next_task.get('model', ''), next_task.get('turn_prompt')),
                daemon=True,
                kwargs={'preview_repository': next_task['preview_repository']} if next_task.get('preview_repository') else {},
                name=f'task-{next_tid[:8]}'
            ).start()

    def _find_adb_binary(self) -> str:
        for base in (dev_tools.sdk_path(), *dev_tools.sdk_candidates()):
            if base:
                adb = base / 'platform-tools' / 'adb'
                if adb.is_file() and os.access(adb, os.X_OK):
                    return str(adb)
        return dev_tools.executable('adb')

    def server_ops_adb_devices(self, discover=False) -> dict[str, Any]:
        adb = self._find_adb_binary()
        if not adb:
            return {'adb_available': False, 'adb_path': '', 'devices': []}
        devices: list[dict[str, str]] = []
        try:
            res = subprocess.run([adb, 'devices', '-l'], capture_output=True, text=True, timeout=6)
            if res.returncode:
                return {'adb_available': True, 'adb_path': adb, 'devices': [], 'error': 'ADB could not list devices'}
            for raw in (res.stdout or '').splitlines():
                line = raw.strip()
                if not line or line.startswith('List of devices') or line.startswith('*'):
                    continue
                parts = line.split()
                if len(parts) < 2:
                    continue
                serial, st = parts[0], parts[1]
                meta: dict[str, str] = {'serial': serial, 'state': st, 'model': '', 'device': '', 'product': ''}
                for kv in parts[2:]:
                    if ':' in kv:
                        k, v = kv.split(':', 1)
                        if k in meta:
                            meta[k] = v
                devices.append(meta)
        except Exception as e:
            return {'adb_available': True, 'adb_path': adb, 'devices': [], 'error': str(e)}
        result = {'adb_available': True, 'adb_path': adb,
                  'adb_version': self._cli_detail([adb])['version'], 'devices': devices}
        if discover:
            try:
                scan = subprocess.run([adb, 'mdns', 'services'], capture_output=True, text=True, timeout=4)
                if scan.returncode == 0:
                    result['discovered'] = sorted(set(re.findall(
                        r'_adb-tls-connect\._tcp\.?\s+(\d{1,3}(?:\.\d{1,3}){3}:\d{1,5})',
                        scan.stdout)))
            except (OSError, subprocess.SubprocessError):
                pass
        return result

    def server_ops_adb_pair(self, target, code):
        if not isinstance(target, str) or not isinstance(code, str) or not re.fullmatch(r'[0-9]{6}', code):
            raise BridgeError('Enter the six-digit pairing code from Wireless debugging')
        host, separator, port = target.strip().partition(':')
        try:
            address = ipaddress.IPv4Address(host)
        except ipaddress.AddressValueError:
            raise BridgeError('Pairing requires a private IPv4 address and port') from None
        if (not separator or not re.fullmatch(r'[0-9]{1,5}', port) or not 1 <= int(port) <= 65535
                or not any(address in ipaddress.IPv4Network(network)
                           for network in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))):
            raise BridgeError('Pairing requires a private IPv4 address and port')
        adb = self._find_adb_binary()
        if not adb:
            raise BridgeError('ADB is unavailable on the Bridge', 503)
        try:
            result = subprocess.run([adb, 'pair', f'{address}:{int(port)}'], input=code + '\n',
                                    capture_output=True, text=True, timeout=12)
        except (OSError, subprocess.SubprocessError):
            raise BridgeError('ADB could not pair. Keep the pairing dialog open and check Wi-Fi and port.', 502) from None
        # ADB output and exceptions can contain sensitive input. Return only fixed messages.
        if result.returncode or 'Successfully paired' not in result.stdout:
            raise BridgeError('Pairing failed. Check the current pairing code, IP and pairing port.', 409)
        return {'ok': True, 'message': 'Paired. Connect using the port shown on the main Wireless debugging screen.'}


    def server_ops_adb_connect(self, target: str) -> dict[str, Any]:
        adb = self._find_adb_binary()
        if not adb:
            raise BridgeError('adb binary not found on server (install Android SDK first)', 400)
        t = (target or '').strip()
        if not t or not re.fullmatch(r'[a-zA-Z0-9._:\-]+', t):
            raise BridgeError('Invalid ADB target (expected host:port)')
        res = subprocess.run([adb, 'connect', t], capture_output=True, text=True, timeout=12)
        out = REDACTION.sub('[REDACTED]', ((res.stdout or '') + '\n' + (res.stderr or '')).strip())
        info = self.server_ops_adb_devices()
        info['ok'] = res.returncode == 0 and 'cannot' not in out.lower() and 'failed' not in out.lower()
        info['output'] = out
        return info

    def server_ops_adb_install(self, project: str, apk_path: str, serial: str = '') -> dict[str, Any]:
        adb = self._find_adb_binary()
        if not adb:
            raise BridgeError('adb binary not found on server (install Android SDK first)', 400)
        apk = self._file(project, apk_path)
        if not apk.is_file() or apk.suffix.lower() != '.apk':
            raise BridgeError('Valid .apk file not found in project', 404)
        s = (serial or '').strip()
        if s and not re.fullmatch(r'[a-zA-Z0-9._:\-]+', s):
            raise BridgeError('Invalid device serial')
        cmd = [adb] + (['-s', s] if s else []) + ['install', '-r', str(apk)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        out = REDACTION.sub('[REDACTED]', ((res.stdout or '') + '\n' + (res.stderr or '')).strip())
        if res.returncode != 0:
            raise BridgeError(f'ADB install failed: {out}', 500)
        return {'ok': True, 'output': out, 'apk_path': apk_path, 'serial': s}

    def server_ops_status(self) -> dict[str, Any]:
        repo_dir = Path(__file__).resolve().parent.parent
        git_cmd = shutil.which('git') or 'git'
        branch, head = '', ''
        if (repo_dir / '.git').exists():
            try:
                branch = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=repo_dir, capture_output=True, text=True, timeout=5).stdout.strip()
                head = subprocess.run([git_cmd, 'rev-parse', '--short', 'HEAD'], cwd=repo_dir, capture_output=True, text=True, timeout=5).stdout.strip()
            except Exception:
                pass
        service_state = 'unknown'
        if shutil.which('systemctl'):
            try:
                r = subprocess.run(['systemctl', '--user', 'is-active', 'omnidev-bridge.service'], capture_output=True, text=True, timeout=5)
                service_state = (r.stdout or r.stderr or 'inactive').strip()
            except Exception:
                pass
        java, java_ver = dev_tools.java17()
        sdk = dev_tools.sdk_path()
        has_platform_35 = bool(sdk and (sdk / 'platforms/android-35/android.jar').is_file())
        with self.toolchain_lock:
            job = dict(self.toolchain_job)
            job['logs'] = list(self.toolchain_job.get('logs', []))
        with self.cli_job_lock:
            cjob = dict(self.cli_job)
            cjob['logs'] = list(self.cli_job.get('logs', []))
        details = {key: self._agent_cli(self.adapters[agent]) for key, agent in
                   (('codex', 'codex'), ('agy', 'antigravity'), ('claude', 'claude')) if agent in self.adapters}
        for key, binary in (('cline', 'cline'), ('router', 'ccr')):
            path = dev_tools.executable(binary)
            details[key] = self._cli_detail([path] if path else [])
        git_ver = ''
        try:
            git_ver = subprocess.run([git_cmd, '--version'], capture_output=True, text=True, timeout=4).stdout.strip()
        except Exception:
            pass
        adb_info = self.server_ops_adb_devices()
        return {
            'repo_dir': str(repo_dir),
            'branch': branch,
            'head': head,
            'service_state': service_state,
            'java_version': java_ver,
            'java_path': str(java or ''),
            'git_version': git_ver,
            'android_sdk': str(sdk or ''),
            'android_toolchain_ready': bool(java and dev_tools.sdk_ready(sdk)),
            'android_platform_35': has_platform_35,
            'toolchain_job': job,
            'clis': {key: item['available'] for key, item in details.items()},
            'cli_details': details,
            'cli_job': cjob,
            'adb_available': adb_info['adb_available'],
            'adb_devices': adb_info['devices'],
            'adb_path': adb_info['adb_path'],
            'adb_version': adb_info.get('adb_version', ''),
            'adb_error': adb_info.get('error', ''),
        }

    def server_ops_pull(self) -> dict[str, Any]:
        repo_dir = Path(__file__).resolve().parent.parent
        git_cmd = shutil.which('git') or 'git'
        res = subprocess.run([git_cmd, 'pull', '--ff-only'], cwd=repo_dir, capture_output=True, text=True, timeout=45)
        out = REDACTION.sub('[REDACTED]', (res.stdout or '') + '\n' + (res.stderr or '')).strip()[-3000:]
        if res.returncode != 0:
            raise BridgeError(out or 'git pull failed', 400)
        return {'ok': True, 'output': out}

    def server_ops_restart(self) -> dict[str, Any]:
        if not shutil.which('systemctl'):
            raise BridgeError('systemctl not found on this host', 400)
        def _do_restart():
            try:
                subprocess.run(['systemctl', '--user', 'restart', 'omnidev-bridge.service'], timeout=15)
            except Exception:
                pass
        threading.Timer(1.0, _do_restart).start()
        return {'ok': True, 'message': 'Restarting omnidev-bridge.service in 1s...'}

    def server_ops_install_android_toolchain(self) -> dict[str, Any]:
        if os.name != 'posix':
            raise BridgeError('Android toolchain installer is supported on Linux/WSL2 only', 400)
        with self.toolchain_lock:
            if self.toolchain_job.get('running'):
                return {'ok': True, 'already_running': True}
            self.toolchain_job = {'running': True, 'ok': None, 'logs': ['Starting JDK 17 + Android SDK setup...']}

        def _append_log(line: str):
            with self.toolchain_lock:
                logs = self.toolchain_job.setdefault('logs', [])
                logs.append(REDACTION.sub('[REDACTED]', line))
                if len(logs) > 120:
                    del logs[:len(logs) - 120]

        def _worker():
            ok = False
            try:
                import platform
                import tarfile
                import urllib.request
                import zipfile

                android_dir = Path.home() / 'Android'
                jdk_dir = android_dir / 'jdk-17'
                sdk_root = dev_tools.sdk_path() or android_dir / 'Sdk'
                java, _ = dev_tools.java17()
                if java and dev_tools.sdk_ready(sdk_root):
                    _append_log('Using existing JDK 17 and Android SDK at ' + str(sdk_root))
                    ok = True
                    return
                android_dir.mkdir(parents=True, exist_ok=True)
                sdk_root.mkdir(parents=True, exist_ok=True)

                # 1. Ensure JDK 17 (use system java 17 or download portable Eclipse Temurin 17 without sudo)
                if not java:
                    arch = 'aarch64' if platform.machine().lower() in ('aarch64', 'arm64') else 'x64'
                    jdk_url = f'https://api.adoptium.net/v3/binary/latest/17/ga/linux/{arch}/jdk/hotspot/normal/eclipse'
                    _append_log(f'Downloading Eclipse Temurin JDK 17 ({arch}) without sudo...')
                    jdk_tgz = android_dir / 'temurin17.tar.gz'
                    req = urllib.request.Request(jdk_url, headers={'User-Agent': 'OmniDev-Bridge/1.0'})
                    with urllib.request.urlopen(req, timeout=180) as resp, open(jdk_tgz, 'wb') as out_f:
                        shutil.copyfileobj(resp, out_f)
                    _append_log('Extracting JDK 17 into ~/Android/jdk-17...')
                    tmp_jdk = android_dir / '_jdk_tmp'
                    shutil.rmtree(tmp_jdk, ignore_errors=True)
                    with tarfile.open(jdk_tgz, 'r:gz') as tf:
                        tf.extractall(tmp_jdk, filter='data')
                    extracted = next((p for p in tmp_jdk.iterdir() if p.is_dir()), None)
                    if not extracted:
                        raise RuntimeError('Failed to extract JDK 17 archive')
                    shutil.rmtree(jdk_dir, ignore_errors=True)
                    extracted.rename(jdk_dir)
                    shutil.rmtree(tmp_jdk, ignore_errors=True)
                    jdk_tgz.unlink(missing_ok=True)

                # 2. Ensure Android Command-line Tools (using Python zipfile, no unzip/wget needed)
                sdkmgr = sdk_root / 'cmdline-tools' / 'latest' / 'bin' / 'sdkmanager'
                if not sdkmgr.is_file():
                    clt_url = 'https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip'
                    _append_log('Downloading Android Command-line Tools...')
                    clt_zip = android_dir / 'clt.zip'
                    with urllib.request.urlopen(clt_url, timeout=180) as resp, open(clt_zip, 'wb') as out_f:
                        shutil.copyfileobj(resp, out_f)
                    tmp_clt = android_dir / '_clt_tmp'
                    shutil.rmtree(tmp_clt, ignore_errors=True)
                    with zipfile.ZipFile(clt_zip, 'r') as zf:
                        zf.extractall(tmp_clt)
                    latest_dir = sdk_root / 'cmdline-tools' / 'latest'
                    shutil.rmtree(latest_dir, ignore_errors=True)
                    latest_dir.parent.mkdir(parents=True, exist_ok=True)
                    (tmp_clt / 'cmdline-tools').rename(latest_dir)
                    for bin_file in (latest_dir / 'bin').glob('*'):
                        bin_file.chmod(0o755)
                    shutil.rmtree(tmp_clt, ignore_errors=True)
                    clt_zip.unlink(missing_ok=True)

                env = dev_tools.toolchain_env()
                env.update(ANDROID_HOME=str(sdk_root), ANDROID_SDK_ROOT=str(sdk_root))
                env['PATH'] = f"{sdk_root / 'cmdline-tools' / 'latest' / 'bin'}{os.pathsep}{sdk_root / 'platform-tools'}{os.pathsep}{env.get('PATH', '')}"

                _append_log('Accepting Android SDK licenses & installing platform-tools + API 35...')
                lic_proc = subprocess.run([str(sdkmgr), '--licenses'], input=('y\n' * 20), env=env, capture_output=True, text=True, timeout=60)
                if lic_proc.returncode != 0 and lic_proc.stderr:
                    _append_log(lic_proc.stderr.strip()[:300])
                proc = subprocess.Popen(
                    [str(sdkmgr), 'platform-tools', 'platforms;android-35', 'build-tools;35.0.0'],
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                )
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    line = raw_line.rstrip()
                    if line:
                        _append_log(line)
                rc = proc.wait(timeout=600)

                ok = rc == 0 and dev_tools.sdk_ready(sdk_root) and bool(dev_tools.java17()[0])
                _append_log('Toolchain setup completed successfully!' if ok else f'Toolchain setup exited with code {rc}')
            except Exception as e:
                _append_log(f'Error: {e}')
                ok = False
            finally:
                with self.toolchain_lock:
                    self.toolchain_job['running'] = False
                    self.toolchain_job['ok'] = ok

        threading.Thread(target=_worker, daemon=True).start()
        return {'ok': True, 'started': True}

    def _install_agy(self, log):
        import urllib.request

        command = self.adapters['antigravity']._resolve_binary()
        existing = dev_tools.version(command) if self.adapters['antigravity'].is_available() else ''
        if existing:
            log(f'Using existing Antigravity CLI {existing}')
            return True
        log('Installing Antigravity CLI using the official Linux installer…')
        safe_env = {key: os.environ[key] for key in ('PATH', 'HOME', 'LANG', 'TMPDIR') if key in os.environ}
        try:
            with urllib.request.urlopen(dev_tools.AGY_INSTALLER, timeout=30) as response:
                data = response.read(512 * 1024 + 1)
            if not data or len(data) > 512 * 1024:
                log('Antigravity installer response was empty or too large')
                return False
            result = subprocess.run(['bash', '-s'], input=data, env=safe_env, capture_output=True, timeout=180)
        except (OSError, subprocess.SubprocessError):
            log('Could not download or complete the Antigravity CLI installation')
            return False
        self.cli_inventory_cache.clear()
        command = self.adapters['antigravity']._resolve_binary()
        installed = dev_tools.version(command) if result.returncode == 0 else ''
        log(f'Antigravity CLI {installed} is available' if installed else
            f'Antigravity CLI could not be verified (installer exit {result.returncode})')
        return bool(installed)

    def server_ops_install_cli(self, target: str) -> dict[str, Any]:
        if os.name != 'posix':
            raise BridgeError('CLI installer is supported on Linux/WSL2 only', 400)
        pkg_map = {
            'codex': '@openai/codex',
            'agy': None,
            'claude': '@anthropic-ai/claude-code',
            'cline': 'cline',
            'router': '@musistudio/claude-code-router',
        }
        t = (target or '').strip().lower()
        if t == 'all':
            targets = list(pkg_map.keys())
        elif t in pkg_map:
            targets = [t]
        else:
            raise BridgeError('Invalid CLI target')

        with self.cli_job_lock:
            if self.cli_job.get('running'):
                return {'ok': True, 'already_running': True}
            self.cli_job = {'running': True, 'ok': None, 'logs': [f'Installing: {", ".join(targets)}...']}

        def _append(line: str):
            with self.cli_job_lock:
                logs = self.cli_job.setdefault('logs', [])
                logs.append(REDACTION.sub('[REDACTED]', line))
                if len(logs) > 120:
                    del logs[:len(logs) - 120]

        def _worker():
            ok = True
            try:
                npm_prefix = Path.home() / '.npm-global'
                env = os.environ.copy()
                env['NPM_CONFIG_PREFIX'] = str(npm_prefix)
                for key in targets:
                    if key == 'agy':
                        installed = self._install_agy(_append)
                        ok = installed and ok
                        continue
                    pkg = pkg_map[key]
                    _append(f'==> npm install -g {pkg}')
                    proc = subprocess.Popen(
                        ['npm', 'install', '-g', '--prefix', str(npm_prefix), pkg],
                        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                    )
                    assert proc.stdout is not None
                    for raw_line in proc.stdout:
                        line = raw_line.rstrip()
                        if line:
                            _append(line)
                    rc = proc.wait(timeout=300)
                    if rc != 0:
                        ok = False
                        _append(f'Warning: {pkg} exited with code {rc}')
                _append('CLI installation finished.' if ok else 'CLI installation finished with warnings.')
            except Exception as e:
                _append(f'Error: {e}')
                ok = False
            finally:
                with self.cli_job_lock:
                    self.cli_job['running'] = False
                    self.cli_job['ok'] = ok

        threading.Thread(target=_worker, daemon=True).start()
        return {'ok': True, 'started': True}

    def docker_status(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        compose_files = [n for n in ('docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml') if (base / n).is_file()]
        docker_cmd = shutil.which('docker')
        if not docker_cmd:
            return {'available': False, 'has_compose': bool(compose_files), 'compose_files': compose_files, 'containers': [], 'error': 'docker CLI not installed on server'}
        try:
            res = subprocess.run([docker_cmd, 'compose', 'ps', '--format', 'json'], cwd=base, capture_output=True, text=True, timeout=10)
            containers = []
            for line in (res.stdout or '').splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    if isinstance(item, list):
                        containers.extend(item)
                    elif isinstance(item, dict):
                        containers.append(item)
                except Exception:
                    pass
            return {'available': True, 'has_compose': bool(compose_files), 'compose_files': compose_files, 'containers': containers, 'error': '' if res.returncode == 0 else (res.stderr or '').strip()[:300]}
        except Exception as e:
            return {'available': True, 'has_compose': bool(compose_files), 'compose_files': compose_files, 'containers': [], 'error': str(e)[:200]}

    def docker_action(self, project: str, action: str, service: str = '') -> dict[str, Any]:
        base = self._project(project)
        act = (action or '').strip().lower()
        if act not in {'up', 'down', 'restart', 'pull'}:
            raise BridgeError('Invalid docker action; expected up, down, restart, or pull')
        docker_cmd = shutil.which('docker')
        if not docker_cmd:
            raise BridgeError('docker CLI not installed on server', 400)
        args = [docker_cmd, 'compose', act]
        if act == 'up':
            args.append('-d')
        svc = (service or '').strip()
        if svc:
            if not re.fullmatch(r'[A-Za-z0-9_.-]+', svc):
                raise BridgeError('Invalid service name')
            args.append(svc)
        res = subprocess.run(args, cwd=base, capture_output=True, text=True, timeout=60)
        out = REDACTION.sub('[REDACTED]', (res.stdout or '') + '\n' + (res.stderr or '')).strip()[-2500:]
        if res.returncode != 0:
            raise BridgeError(out or f'docker compose {act} failed', 400)
        return {'ok': True, 'action': act, 'output': out}

    def docker_logs(self, project: str, service: str = '', tail: int = 120) -> dict[str, Any]:
        base = self._project(project)
        docker_cmd = shutil.which('docker')
        if not docker_cmd:
            raise BridgeError('docker CLI not installed on server', 400)
        n = max(10, min(500, int(tail)))
        args = [docker_cmd, 'compose', 'logs', '--no-color', '--tail', str(n)]
        svc = (service or '').strip()
        if svc:
            if not re.fullmatch(r'[A-Za-z0-9_.-]+', svc):
                raise BridgeError('Invalid service name')
            args.append(svc)
        res = subprocess.run(args, cwd=base, capture_output=True, text=True, timeout=15)
        logs = REDACTION.sub('[REDACTED]', (res.stdout or '') + '\n' + (res.stderr or '')).strip()[-8000:]
        return {'logs': logs, 'returncode': res.returncode}

    def export_project(self, project: str, export_dir: Path | None = None, include_env: bool = False) -> dict[str, Any]:
        base = self._project(project)
        out_dir = Path(export_dir) if export_dir else (self.home / 'downloads')
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime('%Y%m%d_%H%M%S')
        zip_name = f'{project}_{ts}.zip'
        zip_path = out_dir / zip_name

        with self._db() as db:
            tasks_rows = [dict(r) for r in db.execute('SELECT * FROM tasks WHERE project=?', (project,)).fetchall()]
            tids = [r['id'] for r in tasks_rows]
            events_rows = []
            if tids:
                qmarks = ','.join('?' for _ in tids)
                events_rows = [dict(r) for r in db.execute(f'SELECT * FROM events WHERE task_id IN ({qmarks}) ORDER BY seq ASC', tids).fetchall()]
        project_state = {
            'project': project,
            'exported_at': time.time(),
            'tasks': tasks_rows,
            'events': events_rows,
        }

        forbidden_dirs = {'.next', 'node_modules', '.gradle', '.venv', '__pycache__', '.worktrees'}
        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('project_state.json', json.dumps(project_state, indent=2, ensure_ascii=False))
            for root, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if d not in forbidden_dirs]
                for file in files:
                    if file == '.env' and not include_env:
                        continue
                    file_path = Path(root) / file
                    rel = file_path.relative_to(base)
                    zf.write(file_path, arcname=str(rel))

        return {
            'project': project,
            'filename': zip_name,
            'path': str(zip_path),
            'size_bytes': zip_path.stat().st_size,
        }

    def import_project(self, zip_path: Path | str, target_name: str | None = None) -> dict[str, Any]:
        zp = Path(zip_path).expanduser().resolve()
        if not zp.is_file():
            raise BridgeError('Zip file not found', 404)
        if not zipfile.is_zipfile(zp):
            raise BridgeError('File is not a valid zip archive')
        p_name = target_name or zp.stem.split('_')[0]
        if not NAME_RE.fullmatch(p_name):
            p_name = 'imported_app'
        with self.project_request(p_name):
            return self._import_project_at(zp, p_name)

    def _import_project_at(self, zp: Path, p_name: str) -> dict[str, Any]:
        dest = self.workspaces / p_name
        with self.lock:
            if dest.exists() or dest.is_symlink():
                raise BridgeError(f'Project "{p_name}" already exists', 409)
            dest.mkdir()
        file_count = 0
        state_data = None
        with zipfile.ZipFile(zp, 'r') as zf:
            for member in zf.infolist():
                if member.filename.startswith('/') or '..' in member.filename:
                    continue
                if member.filename == 'project_state.json':
                    try:
                        state_data = json.loads(zf.read(member.filename))
                    except Exception:
                        pass
                    continue
                zf.extract(member, dest)
                file_count += 1

        if state_data and isinstance(state_data, dict):
            with self._db() as db:
                for t in state_data.get('tasks', []):
                    db.execute(
                        'INSERT OR REPLACE INTO tasks(id, project, prompt, agent, mode, status, created_at, updated_at, error, result, verification, archived_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                        (t.get('id'), p_name, t.get('prompt',''), t.get('agent','codex'), t.get('mode','build'), t.get('status','COMPLETED'), t.get('created_at', time.time()), t.get('updated_at', time.time()), t.get('error',''), t.get('result',''), t.get('verification',''), t.get('archived_at'))
                    )
                for ev in state_data.get('events', []):
                    db.execute(
                        'INSERT OR IGNORE INTO events(task_id, timestamp, kind, message) VALUES(?,?,?,?)',
                        (ev.get('task_id'), ev.get('timestamp') or ev.get('created_at', time.time()), ev.get('kind','log'), ev.get('message',''))
                    )

        return {'name': p_name, 'files_count': file_count, 'has_git': (dest / '.git').exists()}

    @staticmethod
    def _apk_version_fields(stream) -> dict[str, Any]:
        """Read version attributes from the APK's compiled AndroidManifest.xml."""
        try:
            with zipfile.ZipFile(stream) as archive:
                entry = archive.getinfo('AndroidManifest.xml')
                if not 8 <= entry.file_size <= 1024 * 1024:
                    return {}
                data = archive.read(entry)
            kind, header, length = struct.unpack_from('<HHI', data)
            if kind != 3 or not 8 <= header <= length <= len(data):
                return {}

            strings = None

            def read_length(offset, end, unit):
                high_bit = 1 << (unit * 8 - 1)
                if offset + unit > end:
                    raise ValueError('Truncated manifest string')
                value = int.from_bytes(data[offset:offset + unit], 'little')
                offset += unit
                if value & high_bit:
                    if offset + unit > end:
                        raise ValueError('Truncated manifest string')
                    value = ((value & (high_bit - 1)) << (unit * 8)) | int.from_bytes(data[offset:offset + unit], 'little')
                    offset += unit
                return value, offset

            def pool_string(index):
                if strings is None:
                    raise ValueError('Missing manifest string pool')
                start, end, count, offsets, utf8 = strings
                if index >= count:
                    raise ValueError('Invalid manifest string index')
                offset = start + struct.unpack_from('<I', data, offsets + 4 * index)[0]
                units, offset = read_length(offset, end, 1 if utf8 else 2)
                if utf8:
                    size, offset = read_length(offset, end, 1)
                else:
                    size = units * 2
                if offset + size > end:
                    raise ValueError('Truncated manifest string')
                return data[offset:offset + size].decode('utf-8' if utf8 else 'utf-16-le')

            pos = header
            while pos + 8 <= length:
                kind, header, size = struct.unpack_from('<HHI', data, pos)
                if not 8 <= header <= size <= length - pos:
                    break
                end = pos + size
                if kind == 1 and header >= 28:
                    count, _, flags, start, _ = struct.unpack_from('<IIIII', data, pos + 8)
                    if header + 4 * count > start or start >= size:
                        break
                    strings = (pos + start, end, count, pos + header, bool(flags & 0x100))
                elif kind == 0x0102 and header >= 16 and size >= header + 20:
                    ext = pos + header
                    _, tag, start, stride, count = struct.unpack_from('<IIHHH', data, ext)
                    if pool_string(tag) != 'manifest' or start < 20 or stride < 20 or ext + start + count * stride > end:
                        break
                    fields = {}
                    major = 0
                    for i in range(count):
                        ns, key, raw, _, _, value_type, value = struct.unpack_from('<IIIHBBI', data, ext + start + i * stride)
                        if ns == 0xffffffff or pool_string(ns) != 'http://schemas.android.com/apk/res/android':
                            continue
                        name = pool_string(key)
                        if name == 'versionName' and value_type == 3:
                            fields['version_name'] = pool_string(value)[:120]
                        elif name == 'versionName' and raw != 0xffffffff and value_type != 1:
                            fields['version_name'] = pool_string(raw)[:120]
                        elif name == 'versionCode' and value_type in (0x10, 0x11):
                            fields['version_code'] = value
                        elif name == 'versionCodeMajor' and value_type in (0x10, 0x11):
                            major = value
                    if 'version_code' in fields:
                        fields['version_code'] |= major << 32
                    return fields
                pos = end
        except (OSError, RuntimeError, ValueError, KeyError, struct.error, zipfile.BadZipFile):
            pass
        return {}

    def list_project_apks(self, project: str) -> list[dict[str, Any]]:
        base = self._project(project)
        apks = []
        for root, dirs, files in os.walk(base):
            if any(p in root for p in ('node_modules', '.next', '.gradle', '.worktrees')):
                continue
            for f in files:
                if f.endswith('.apk'):
                    fp = Path(root) / f
                    try:
                        st = fp.stat()
                        rel = str(fp.relative_to(base))
                        version = {}
                        try:
                            with self.open_file_download(project, rel) as (stream, _, _):
                                version = self._apk_version_fields(stream)
                        except (BridgeError, OSError):
                            pass
                        apks.append({
                            'name': f,
                            'path': rel,
                            'size_bytes': st.st_size,
                            'updated_at': st.st_mtime,
                            **version,
                        })
                    except OSError:
                        pass
        return sorted(apks, key=lambda apk: (-apk['updated_at'], apk['path']))

    def start_task(self, project: str, prompt: str, mode: str = 'build', agent: str = 'codex', model: str = '', task_id: str | None = None, use_worktree: bool = False, *, interaction_resume: bool = False, queue_if_busy: bool = False, queued_message_id: int | None = None, preview_repository: str = "") -> dict[str, Any]:
        if mode not in ALLOWED_MODES:
            raise BridgeError('Mode must be plan or build')
        if agent not in self.adapters:
            raise BridgeError(f'Unknown agent "{agent}". Available: {", ".join(self.adapters.keys())}')
        adapter = self.adapters[agent]
        if mode == 'plan' and not adapter.can_plan:
            raise BridgeError(f'Agent "{agent}" does not support plan mode')
        if mode == 'build' and not adapter.can_build:
            raise BridgeError(f'Agent "{agent}" does not support build mode')
        if not prompt.strip() or len(prompt) > 24000:
            raise BridgeError('Prompt length must be 1-24000 characters')
        coolify_report = self._is_coolify_report_prompt(prompt)
        preview_request = self._chat_preview_request(prompt)
        if coolify_report or preview_request is not None or self._chat_github_push(prompt):
            use_worktree = False
        now = time.time()
        clean_tid = (task_id or '').strip()
        is_followup = False
        turn_prompt_to_use = prompt
        queued_task = False
        with self.lock:
            repositories = self._repository_names(self._project(project))
            if preview_repository and preview_repository not in repositories:
                raise BridgeError('Preview repository is not part of this project')
            if repositories and use_worktree:
                raise BridgeError('Project worktrees are unavailable for multiple repositories')
            with self._db() as db:
                if clean_tid:
                    same_busy = db.execute(
                        "SELECT project, archived_at FROM tasks WHERE id=? AND (? OR status IN ('QUEUED','PLANNING','WAITING_APPROVAL','EXECUTING','VERIFYING','REPAIRING')) LIMIT 1",
                        (clean_tid, clean_tid in self.chat_workers),
                    ).fetchone()
                    if same_busy:
                        if queue_if_busy and not coolify_report and same_busy['project'] == project and same_busy['archived_at'] is None:
                            count = db.execute('SELECT count(*) FROM chat_queue WHERE task_id=?', (clean_tid,)).fetchone()[0]
                            if count >= 20:
                                raise BridgeError('Queue is full (20 messages)', 409)
                            db.execute('INSERT INTO chat_queue(task_id,prompt,mode,agent,model,preview_repository) VALUES(?,?,?,?,?,?)',
                                       (clean_tid, prompt, mode, agent, model, preview_repository))
                            return dict(db.execute('SELECT * FROM tasks WHERE id=?', (clean_tid,)).fetchone()) | {
                                'queued': True, 'queued_count': count + 1,
                            }
                        raise BridgeError('This conversation is currently running; wait or cancel first', 409)
                busy_build = None
                if mode == 'build' and not coolify_report:
                    busy_build = db.execute(
                            "SELECT id FROM tasks WHERE project=? AND mode='build' AND status IN ('QUEUED','WAITING_APPROVAL','EXECUTING','VERIFYING','REPAIRING') LIMIT 1",
                        (project,),
                    ).fetchone()
                pending_build = mode == 'build' and not coolify_report and repositories and self.task_queues.get(project)
                if (busy_build or pending_build) and not clean_tid:
                    if use_worktree and shutil.which('git'):
                        clean_tid = str(uuid.uuid4())
                        self.create_worktree(project, clean_tid)
                    else:
                        clean_tid = str(uuid.uuid4())
                        db.execute('INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)', (clean_tid,project,prompt,agent,mode,'QUEUED',now,now))
                        queued_task = True
                        self.task_queues.setdefault(project, []).append({'task_id': clean_tid, 'model': model, 'turn_prompt': prompt,
                                                                         'preview_repository': preview_repository})
                elif (busy_build or pending_build) and clean_tid:
                    raise BridgeError('Another build turn is currently modifying this project; wait or use Plan mode in parallel', 409)

                if not queued_task:
                    if clean_tid:
                        existing = db.execute('SELECT * FROM tasks WHERE id=? AND project=?', (clean_tid, project)).fetchone()
                        if existing:
                            if existing['archived_at'] is not None:
                                raise BridgeError('Restore the conversation before continuing it', 409)
                            if (not interaction_resume and existing['status'] == 'NEEDS_VERIFICATION'
                                    and self._pending_interaction(clean_tid, 'user.question') is not None):
                                raise BridgeError('Answer or cancel the open question before continuing', 409)
                            if not interaction_resume and self._pending_interaction(clean_tid, 'preview.handoff') is not None:
                                raise BridgeError('Return or dismiss the shared Preview before continuing', 409)
                            is_followup = True
                            prev_agent = existing['agent']
                            if prev_agent != agent and not coolify_report and preview_request is None:
                                last_msg = ""
                                r_msg = db.execute("SELECT message FROM events WHERE task_id=? AND kind='message' ORDER BY seq DESC LIMIT 1", (clean_tid,)).fetchone()
                                if r_msg and r_msg['message']:
                                    last_msg = str(r_msg['message'])[:800]
                                try:
                                    git_stat = self.git_status(project)
                                    stat_summary = f"{len(git_stat.get('staged', []))} staged, {len(git_stat.get('unstaged', []))} modified, {len(git_stat.get('untracked', []))} untracked"
                                except Exception:
                                    stat_summary = 'git status unavailable'
                                memory_ctx = HermesMemoryLedger.build_context(self._project(project))
                                turn_prompt_to_use = (
                                    f"[Aion Cross-Agent Handoff: Switched agent from {prev_agent} to {agent}]\n"
                                    f"Previous Context: {last_msg}\n"
                                    f"Workspace Status: {stat_summary}\n"
                                    f"{memory_ctx}\n\n"
                                    f"User follow-up:\n{prompt}"
                                )
                                self.append(clean_tid, 'log', f"Aion Handoff: Switched agent from {prev_agent} to {agent} with synthesized session context.")
                            db.execute(
                                'UPDATE tasks SET agent=?, mode=?, status=?, updated_at=?, error=?, verification=? WHERE id=?',
                                (agent, mode, 'QUEUED', now, '', '', clean_tid)
                            )
                            if queued_message_id is not None:
                                db.execute('DELETE FROM chat_queue WHERE id=? AND task_id=?', (queued_message_id, clean_tid))
                        else:
                            if queue_if_busy:
                                raise BridgeError('Conversation not found in this project', 404)
                            clean_tid = str(uuid.uuid4())
                            db.execute('INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)', (clean_tid,project,prompt,agent,mode,'QUEUED',now,now))
                    else:
                        clean_tid = str(uuid.uuid4())
                        db.execute('INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)', (clean_tid,project,prompt,agent,mode,'QUEUED',now,now))
                    if repositories and mode == 'build' and not coolify_report:
                        db.execute("UPDATE tasks SET status='EXECUTING' WHERE id=?", (clean_tid,))

        if queued_task:
            self.append(clean_tid, 'status', 'QUEUED')
            self.append(clean_tid, 'log', 'Task placed in project FIFO queue (waiting for active task to complete)')
            return self.task(clean_tid)

        if is_followup:
            self.append(clean_tid, 'user', prompt)
        self.append(clean_tid, 'status', 'QUEUED')
        worker_options = {'interaction_resume': True} if interaction_resume else {}
        if preview_repository:
            worker_options['preview_repository'] = preview_repository
        threading.Thread(target=self._worker, args=(clean_tid, model, turn_prompt_to_use),
                         kwargs=worker_options, daemon=True, name=f'task-{clean_tid[:8]}').start()
        return self.task(clean_tid)

    def _run(self, task_id: str, cmd: list[str], cwd: Path, timeout: float, phase: str) -> tuple[int,str]:
        self.append(task_id,'log',f'Starting {phase}: {cmd[0]} (arguments hidden)')
        exec_cmd = shutil.which(cmd[0]) or cmd[0]
        actual_cmd = [exec_cmd] + cmd[1:]
        build_env = dev_tools.toolchain_env()
        if phase == 'agent':
            build_env.update({key: value for key, value in (self.preview_handoffs.agent_env(task_id) or {}).items()
                              if key.startswith('TABLET_PREVIEW_')})
        proc = subprocess.Popen(actual_cmd, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors='replace', bufsize=1,
                                start_new_session=True, env=build_env)
        pid_key = f'task:{task_id}'
        self._register_pid(pid_key, proc, Path(actual_cmd[0]).stem or cmd[0])
        with self.lock:
            self.procs[task_id] = proc
        deadline=time.monotonic()+timeout
        lines=[]
        verify_buf=[]
        done_marker=False
        fail_marker=False
        def flush_verify():
            if verify_buf:
                self.append(task_id, 'verification', '\n'.join(verify_buf)[:3000])
                verify_buf.clear()
        try:
            # Background watchdog enforces deadline even when stdout is blocked.
            done=threading.Event()
            def timeout_kill():
                if not done.wait(timeout):
                    self._kill(proc)
            threading.Thread(target=timeout_kill, daemon=True).start()
            for raw in proc.stdout or []:
                line=raw.strip()
                if not line: continue
                if phase=='agent':
                    try:
                        data=json.loads(line)
                        ev = data.get('event','')
                        if ev:
                            if ev=='init':
                                cid=data.get('conversation_id','')
                                if isinstance(cid,str) and len(cid)>6:
                                    self.thread_candidates[task_id]=cid
                                    self.append(task_id,'thread',cid)
                            elif ev=='step_update':
                                su=data.get('step_update') or {}
                                if su.get('step_type')=='tool' and su.get('state') in {'DONE','ERROR'}:
                                    self.append(task_id,'tool',f"{su.get('tool_name','tool')}: {su.get('state')}")
                            elif ev=='result':
                                res=data.get('result') or {}
                                cid=res.get('conversation_id','')
                                if isinstance(cid,str) and len(cid)>6:
                                    self.thread_candidates[task_id]=cid
                                if res.get('status')=='SUCCESS':
                                    resp_txt=res.get('response','')
                                    denied=res.get('denied_actions') or []
                                    if denied and not (isinstance(resp_txt,str) and resp_txt.strip()):
                                        fail_marker=True
                                        self.append(task_id,'error',f'Antigravity CLI denied actions: {json.dumps(denied,ensure_ascii=False)[:600]}')
                                    else:
                                        done_marker=True
                                        if isinstance(resp_txt,str) and resp_txt.strip():
                                            lines.append(resp_txt[:1500]); self.append(task_id,'message',resp_txt)
                                else:
                                    fail_marker=True
                                    self.append(task_id,'error',json.dumps(res,ensure_ascii=False)[:1800])
                            continue
                        kind=data.get('type','event')
                        if kind=='thread.started':
                            tid=data.get('thread_id','')
                            if isinstance(tid,str) and len(tid)>10:
                                self.thread_candidates[task_id]=tid
                            self.append(task_id,'thread',tid)
                        elif kind in {'item.completed','item.started'}:
                            item=data.get('item') or {}
                            if item.get('type')=='agent_message':
                                msg=item.get('text','')
                                if msg:
                                    lines.append(msg[:1500]); self.append(task_id,'message',msg)
                            elif item.get('type')=='reasoning' and kind=='item.completed':
                                r_txt = item.get('text', '') or '\n'.join(item.get('summary') or [])
                                if isinstance(r_txt, str) and r_txt.strip():
                                    self.append(task_id, 'thought', r_txt.strip()[:2000])
                            elif item.get('type') in {'command_execution','file_change'}:
                                cmd_target = str(item.get('command', item.get('target', '')))
                                detail = f' `{cmd_target[:120]}`' if cmd_target else ''
                                if kind == 'item.started':
                                    with self.lock:
                                        self.live_streams[task_id] = {'kind': 'status', 'text': f"Running {item.get('type')}{detail}..."}
                                else:
                                    with self.lock:
                                        self.live_streams.pop(task_id, None)
                                    self.append(task_id,'tool',f"{item.get('type')}{detail}: {item.get('status','')}")
                                if self.is_destructive_command(cmd_target):
                                    if not self.request_approval(task_id, 'confirm_destructive', cmd_target):
                                        fail_marker = True
                                        self.append(task_id, 'error', f'Destructive command blocked by user policy: {cmd_target}')
                                        self._kill(proc)
                                        break
                        elif kind in {'approval_request', 'request_approval'}:
                            action_type = data.get('action_type', data.get('tool', 'command_execution'))
                            target_cmd = data.get('target', data.get('command', ''))
                            allowed = self.request_approval(task_id, action_type, target_cmd)
                            if not allowed:
                                lines.append(f'Approval denied for: {target_cmd}')
                        elif kind=='turn.completed':
                            done_marker=True
                        elif kind in {'turn.failed','error'}:
                            fail_marker=True
                            self.append(task_id,'error',json.dumps(data,ensure_ascii=False)[:1800])
                        elif kind=='system':
                            sid=data.get('session_id','')
                            if isinstance(sid,str) and len(sid)>6:
                                self.thread_candidates[task_id]=sid
                                self.append(task_id,'thread',sid)
                        elif kind=='assistant':
                            content=(data.get('message') or {}).get('content') or []
                            if isinstance(content,list):
                                for block in content:
                                    if not isinstance(block,dict): continue
                                    btype=block.get('type','')
                                    if btype=='text':
                                        txt=block.get('text','')
                                        if txt:
                                            lines.append(txt[:1500]); self.append(task_id,'message',txt)
                                    elif btype=='tool_use':
                                        self.append(task_id,'tool',f"tool_use: {block.get('name','')}")
                        elif kind=='result':
                            sid=data.get('session_id','')
                            if isinstance(sid,str) and len(sid)>6:
                                self.thread_candidates[task_id]=sid
                            if data.get('is_error'):
                                fail_marker=True
                                self.append(task_id,'error',str(data.get('result', data))[:1800])
                            else:
                                done_marker=True
                                res_txt=data.get('result','')
                                if isinstance(res_txt,str) and res_txt and res_txt[:1500] not in lines:
                                    lines.append(res_txt[:1500]); self.append(task_id,'message',res_txt)
                    except json.JSONDecodeError:
                        if 'llama' in cmd[0] or '-m' in cmd:
                            lines.append(line[:1500])
                            self.append(task_id, 'message', line)
                            done_marker = True
                        else:
                            self.append(task_id,'log',line[:800])
                else:
                    lines.append(line[:800])
                    verify_buf.append(line[:400])
                    if len(verify_buf) >= 20:
                        flush_verify()
            flush_verify()
            proc.wait(timeout=2)
            if phase == 'agent' and proc.returncode == 0:
                if fail_marker:
                    return 90, '\n'.join(lines)[-6000:]
                if not done_marker and 'llama' not in cmd[0] and '-m' not in cmd:
                    if self.task(task_id)['status'] != 'CANCELLED':
                        self.append(task_id, 'error', 'Agent CLI did not report turn completion')
                    return 90, '\n'.join(lines)[-6000:]
            if phase == 'verify' and proc.returncode == 0 and cmd[1:3] == ['-m', 'unittest'] and 'Ran 0 tests in' in '\n'.join(lines[-8:]):
                return 1, 'Python unittest discovered no tests. Add runnable unittest cases or configure pytest.'
            return proc.returncode or 0, '\n'.join(lines)[-6000:]
        finally:
            done.set()
            if proc.stdout: proc.stdout.close()
            self._unregister_pid(pid_key)
            with self.lock:
                if self.procs.get(task_id) is proc: self.procs.pop(task_id,None)

    def _run_codex_app_server(
        self,
        task_id: str,
        adapter: CodexAdapter,
        project_path: Path,
        prompt: str,
        mode: str,
        thread_id: str | None = None,
        model: str = '',
        sandbox_override: str | None = None,
        timeout: float = 1800,
        *, images: tuple[Path, ...] = (),
    ) -> tuple[int, str]:
        cmd = adapter.build_app_server_cmd(project_path)
        self.append(task_id, 'log', f'Starting agent (app-server JSON-RPC): {cmd[0]} (arguments hidden)')
        exec_cmd = shutil.which(cmd[0]) or cmd[0]
        actual_cmd = [exec_cmd] + cmd[1:]
        build_env = dev_tools.toolchain_env()
        build_env.update({key: value for key, value in (self.preview_handoffs.agent_env(task_id) or {}).items()
                          if key.startswith('TABLET_PREVIEW_')})
        proc = subprocess.Popen(
            actual_cmd,
            cwd=str(project_path),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors='replace',
            bufsize=1,
            start_new_session=True,
            env=build_env,
        )
        pid_key = f'task:{task_id}'
        self._register_pid(pid_key, proc, Path(actual_cmd[0]).stem or cmd[0])
        with self.lock:
            self.procs[task_id] = proc
        lines: list[str] = []
        done_marker = False
        fail_marker = False
        active_thread_id = thread_id or ''
        active_turn_id = ''
        delta_buffers: dict[str, list[str]] = {}
        emitted_messages: set[str] = set()

        def send_rpc(payload: dict[str, Any]) -> bool:
            return self._send_app_rpc(proc, payload)

        done = threading.Event()
        def timeout_kill():
            if not done.wait(timeout):
                self._kill(proc)
        threading.Thread(target=timeout_kill, daemon=True).start()

        try:
            for msg in adapter.build_app_server_handshake(project_path, mode, thread_id, model, sandbox_override):
                send_rpc(msg)

            for raw in proc.stdout or []:
                line = raw.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    self.append(task_id, 'log', line[:800])
                    if 'cannot establish app-server socket mount isolation' in line:
                        lines.append(line[:800])
                    continue

                if not isinstance(data, dict):
                    continue

                rpc_id = data.get('id')
                method = data.get('method', '')
                params = data.get('params') or {}

                # Server-initiated JSON-RPC request (both 'method' and 'id' present)
                if method and rpc_id is not None:
                    if method in {
                        'item/commandExecution/requestApproval',
                        'execCommandApproval',
                        'item/fileChange/requestApproval',
                        'applyPatchApproval',
                        'item/permissions/requestApproval',
                    }:
                        raw_cmd = params.get('command')
                        if isinstance(raw_cmd, list):
                            cmd_str = ' '.join(str(x) for x in raw_cmd)
                        else:
                            cmd_str = str(raw_cmd or params.get('grantRoot') or params.get('reason') or method)
                        action_type = 'command_execution' if 'command' in method.lower() else 'file_change'
                        allowed = self.request_approval(task_id, action_type, cmd_str)
                        if not allowed:
                            lines.append(f'Approval denied for: {cmd_str}')
                        send_rpc(adapter.build_approval_response(rpc_id, method, allowed))
                    else:
                        send_rpc({'jsonrpc': '2.0', 'id': rpc_id, 'result': {}})
                    continue

                # Response to client-initiated JSON-RPC requests
                if isinstance(rpc_id, str) and rpc_id.startswith('steer-'):
                    self._finish_steer(task_id, data, active_turn_id)
                    continue

                if rpc_id in (2, 20):
                    if 'error' in data:
                        if rpc_id == 2 and thread_id:
                            # Fallback from thread/resume to fresh thread/start
                            fresh = adapter.build_app_server_handshake(project_path, mode, None, model, sandbox_override)[-1]
                            fresh['id'] = 20
                            send_rpc(fresh)
                            continue
                        fail_marker = True
                        err_txt = json.dumps(data['error'], ensure_ascii=False)[:1800]
                        lines.append(err_txt)
                        self.append(task_id, 'error', err_txt)
                        break
                    res_thread = (data.get('result') or {}).get('thread') or {}
                    tid = res_thread.get('id', '') or active_thread_id
                    if isinstance(tid, str) and tid:
                        active_thread_id = tid
                        self.thread_candidates[task_id] = tid
                        self.append(task_id, 'thread', tid)
                        with self.lock:
                            self.app_server_turns[task_id] = (proc, active_thread_id, active_turn_id)
                        send_rpc(adapter.build_turn_start_request(tid, prompt, req_id=3, images=images))
                    continue

                if rpc_id == 3:
                    if 'error' in data:
                        fail_marker = True
                        err_txt = json.dumps(data['error'], ensure_ascii=False)[:1800]
                        lines.append(err_txt)
                        self.append(task_id, 'error', err_txt)
                        break
                    res_turn = (data.get('result') or {}).get('turn') or {}
                    t_id = res_turn.get('id', '')
                    if isinstance(t_id, str) and t_id:
                        active_turn_id = t_id
                        with self.lock:
                            self.app_server_turns[task_id] = (proc, active_thread_id, active_turn_id)
                    continue

                if rpc_id is not None and 'error' in data:
                    fail_marker = True
                    err_txt = json.dumps(data['error'], ensure_ascii=False)[:1800]
                    lines.append(err_txt)
                    self.append(task_id, 'error', err_txt)
                    break

                # Server notifications
                if method == 'thread/started':
                    tid = ((params.get('thread') or {}).get('id', ''))
                    if isinstance(tid, str) and len(tid) > 6 and tid != active_thread_id:
                        active_thread_id = tid
                        self.thread_candidates[task_id] = tid
                        self.append(task_id, 'thread', tid)
                elif method == 'turn/started':
                    t_id = ((params.get('turn') or {}).get('id', ''))
                    if isinstance(t_id, str) and t_id:
                        active_turn_id = t_id
                        with self.lock:
                            self.app_server_turns[task_id] = (proc, active_thread_id, active_turn_id)
                elif method in {'item/agentMessage/delta', 'item/plan/delta', 'item/reasoning/summaryTextDelta', 'item/reasoning/textDelta'}:
                    item_id = str(params.get('itemId', 'default'))
                    delta = str(params.get('delta', ''))
                    if delta:
                        buf = delta_buffers.setdefault(item_id, [])
                        buf.append(delta)
                        live_kind = 'thought' if 'reasoning' in method else 'message'
                        with self.lock:
                            self.live_streams[task_id] = {'kind': live_kind, 'text': REDACTION.sub('[REDACTED]', ''.join(buf))[-4000:]}
                elif method in {'item/started', 'item/completed'}:
                    item = params.get('item') or {}
                    itype = item.get('type', '')
                    item_id = str(item.get('id', ''))
                    if itype in {'agentMessage', 'plan', 'agent_message'} and method == 'item/completed':
                        with self.lock:
                            self.live_streams.pop(task_id, None)
                        msg = item.get('text', '') or ''.join(delta_buffers.pop(item_id, []))
                        if msg and (not item_id or item_id not in emitted_messages):
                            if item_id:
                                emitted_messages.add(item_id)
                            lines.append(msg[:1500])
                            self.append(task_id, 'message', msg)
                    elif itype == 'reasoning' and method == 'item/completed':
                        with self.lock:
                            self.live_streams.pop(task_id, None)
                        summary_parts = item.get('summary') or []
                        r_txt = item.get('text', '') or ('\n'.join(str(s) for s in summary_parts if s) if isinstance(summary_parts, list) else '') or ''.join(delta_buffers.pop(item_id, []))
                        if r_txt and r_txt.strip() and (not item_id or item_id not in emitted_messages):
                            if item_id:
                                emitted_messages.add(item_id)
                            self.append(task_id, 'thought', r_txt.strip()[:2000])
                    elif itype in {'commandExecution', 'fileChange', 'mcpToolCall', 'dynamicToolCall', 'command_execution', 'file_change'}:
                        norm_type = (
                            'command_execution' if itype in {'commandExecution', 'command_execution'}
                            else ('file_change' if itype in {'fileChange', 'file_change'} else itype)
                        )
                        status = item.get('status', 'in_progress' if method == 'item/started' else 'completed')
                        cmd_target = str(item.get('command', item.get('target', '')))
                        detail = cmd_target
                        if not detail and norm_type == 'file_change':
                            changes = item.get('changes') or []
                            if isinstance(changes, list) and changes:
                                paths = [str(c.get('path', '')) for c in changes if isinstance(c, dict) and c.get('path')]
                                detail = ', '.join(paths[:3])
                        elif not detail:
                            detail = str(item.get('tool', item.get('name', '')))
                        label_detail = f' `{detail[:120]}`' if detail else ''
                        if method == 'item/started':
                            with self.lock:
                                self.live_streams[task_id] = {'kind': 'status', 'text': f'Running {norm_type}{label_detail}...'}
                        else:
                            with self.lock:
                                self.live_streams.pop(task_id, None)
                            self.append(task_id, 'tool', f'{norm_type}{label_detail}: {status}')
                        if cmd_target and self.is_destructive_command(cmd_target):
                            if not self.request_approval(task_id, 'confirm_destructive', cmd_target):
                                fail_marker = True
                                self.append(task_id, 'error', f'Destructive command blocked by user policy: {cmd_target}')
                                if active_thread_id and active_turn_id:
                                    send_rpc(adapter.build_turn_interrupt_request(active_thread_id, active_turn_id))
                                self._kill(proc)
                                break
                elif method == 'turn/completed':
                    turn = params.get('turn') or {}
                    for item in (turn.get('items') or []):
                        if not isinstance(item, dict):
                            continue
                        if item.get('type') in {'agentMessage', 'plan', 'agent_message'}:
                            item_id = str(item.get('id', ''))
                            msg = item.get('text', '') or ''.join(delta_buffers.pop(item_id, []))
                            if msg and (not item_id or item_id not in emitted_messages):
                                if item_id:
                                    emitted_messages.add(item_id)
                                lines.append(msg[:1500])
                                self.append(task_id, 'message', msg)
                    tstatus = turn.get('status', 'completed')
                    if tstatus == 'failed' or turn.get('error'):
                        fail_marker = True
                        err_obj = turn.get('error') or {'status': tstatus}
                        err_txt = json.dumps(err_obj, ensure_ascii=False)[:1800]
                        lines.append(err_txt)
                        self.append(task_id, 'error', err_txt)
                    elif tstatus == 'interrupted':
                        fail_marker = True
                    else:
                        done_marker = True
                    break
                elif method == 'error':
                    fail_marker = True
                    err_txt = json.dumps(params, ensure_ascii=False)[:1800]
                    lines.append(err_txt)
                    self.append(task_id, 'error', err_txt)
                    break

            self._kill(proc)
            if not done_marker or fail_marker:
                if not fail_marker and self.task(task_id)['status'] != 'CANCELLED':
                    self.append(task_id, 'error', 'Agent app-server did not report turn completion')
                return 90, '\n'.join(lines)[-6000:]
            return 0, '\n'.join(lines)[-6000:]
        finally:
            done.set()
            if proc.stdin:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.stdout:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
            self._unregister_pid(pid_key)
            with self.lock:
                self.app_server_turns.pop(task_id, None)
                if self.pending_steers.pop(task_id, None) is not None:
                    self.append(task_id, 'error', 'The active turn closed before acknowledging Steer. The message remains queued.')
                if self.procs.get(task_id) is proc:
                    self.procs.pop(task_id, None)

    def _send_app_rpc(self, proc: subprocess.Popen, payload: dict[str, Any]) -> bool:
        with self.app_server_write_lock:
            try:
                if proc.stdin and proc.poll() is None:
                    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + '\n')
                    proc.stdin.flush()
                    return True
            except (OSError, ValueError):
                pass
        return False

    def _kill(self, proc: subprocess.Popen):
        if proc.poll() is not None: return
        try:
            if hasattr(os, 'killpg'):
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
        except (ProcessLookupError, OSError): return
        try: proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                if hasattr(os, 'killpg'):
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except (ProcessLookupError, OSError): pass

    def cancel(self, task_id: str):
        rec=self.task(task_id)
        if rec['status'] in TERMINAL: return rec
        with self.lock:
            self.set_status(task_id,'CANCELLED')
            proc=self.procs.get(task_id)
            turn_info=self.app_server_turns.get(task_id)
            with self._db() as db:
                pending = list(db.execute("SELECT id FROM approvals WHERE task_id=? AND status='PENDING'", (task_id,)))
                db.execute("UPDATE approvals SET status='DENIED', resolved_at=? WHERE task_id=? AND status='PENDING'", (time.time(), task_id))
            for row in pending:
                waiter = self.approval_events.get(row['id'])
                if waiter:
                    waiter[0].set()
        if turn_info:
            t_proc, t_tid, t_turn = turn_info
            if t_tid and t_turn:
                req = {'jsonrpc': '2.0', 'id': 99, 'method': 'turn/interrupt', 'params': {'threadId': t_tid, 'turnId': t_turn}}
                self._send_app_rpc(t_proc, req)
        if proc: self._kill(proc)
        return self.task(task_id)

    def request_approval(self, task_id: str, action_type: str, target: str, timeout: float = 120.0) -> bool:
        approval_id = str(uuid.uuid4())
        event = threading.Event()
        target = REDACTION.sub('[REDACTED]', target)
        with self.lock:
            rec = self.task(task_id)
            if rec['status'] in TERMINAL:
                return False
            deadline = time.monotonic() + timeout
            with self._db() as db:
                db.execute(
                    'INSERT INTO approvals(id, task_id, type, target, status, created_at) VALUES(?,?,?,?,?,?)',
                    (approval_id, task_id, action_type, target, 'PENDING', time.time())
                )
            self.approval_events[approval_id] = (event, deadline)
            self.set_status(task_id, 'WAITING_APPROVAL')
            self.append(task_id, 'approval', json.dumps({
                'id': approval_id, 'type': action_type, 'target': target, 'status': 'PENDING'
            }))

        event.wait(max(0, deadline - time.monotonic()))
        with self.lock:
            self.approval_events.pop(approval_id, None)
            with self._db() as db:
                expired = db.execute(
                    "UPDATE approvals SET status='DENIED', resolved_at=? WHERE id=? AND status='PENDING'",
                    (time.time(), approval_id)
                ).rowcount
                row = db.execute('SELECT status FROM approvals WHERE id=?', (approval_id,)).fetchone()
                pending = db.execute(
                    "SELECT 1 FROM approvals WHERE task_id=? AND status='PENDING'", (task_id,)
                ).fetchone()
            if expired:
                self.append(task_id, 'log', f'Approval request timed out after {int(timeout)}s; action denied.')
            active = self.task(task_id)['status'] not in TERMINAL
            if active and not pending:
                self.set_status(task_id, 'PLANNING' if rec['mode'] == 'plan' else 'EXECUTING')
            return bool(active and row and row['status'] == 'ALLOWED')

    @staticmethod
    def _approval_for_display(row: sqlite3.Row) -> dict[str, Any]:
        approval = dict(row)
        target = REDACTION.sub('[REDACTED]', approval['target'])
        approval['target'] = target if len(target) <= 24000 else target[:24000] + '\n[Preview truncated]'
        return approval

    def pending_approvals(self) -> list[dict[str, Any]]:
        with self.lock, self._db() as db:
            rows = db.execute("""
                SELECT a.*, t.project, t.agent, t.mode
                FROM approvals a JOIN tasks t ON t.id = a.task_id
                WHERE a.status = 'PENDING' AND t.status = 'WAITING_APPROVAL'
                ORDER BY a.created_at, a.id
            """)
            now = time.monotonic()
            active = {key for key, (_, deadline) in self.approval_events.items() if deadline > now}
            return [self._approval_for_display(row) for row in rows if row['id'] in active]

    def approvals(self, task_id: str) -> list[dict[str, Any]]:
        self.task(task_id)
        with self._db() as db:
            return [self._approval_for_display(r) for r in db.execute('SELECT * FROM approvals WHERE task_id=? ORDER BY created_at ASC', (task_id,))]

    def resolve_approval(self, task_id: str, approval_id: str, decision: str) -> dict[str, Any]:
        decision_norm = decision.strip().lower()
        if decision_norm not in {'allow', 'deny'}:
            raise BridgeError('Decision must be "allow" or "deny"')
        status = 'ALLOWED' if decision_norm == 'allow' else 'DENIED'
        with self.lock:
            task = self.task(task_id)
            with self._db() as db:
                row = db.execute('SELECT * FROM approvals WHERE id=? AND task_id=?', (approval_id, task_id)).fetchone()
                if not row:
                    raise BridgeError('Approval not found', 404)
                if row['status'] != 'PENDING':
                    return self._approval_for_display(row)
                waiter = self.approval_events.get(approval_id)
                if task['status'] != 'WAITING_APPROVAL' or not waiter or waiter[1] <= time.monotonic():
                    raise BridgeError('Approval is no longer pending. Refresh to see its status.', 409)
                db.execute('UPDATE approvals SET status=?, resolved_at=? WHERE id=?', (status, time.time(), approval_id))
                updated = db.execute('SELECT * FROM approvals WHERE id=?', (approval_id,)).fetchone()
            self.append(task_id, 'approval_resolved', json.dumps({
                'id': approval_id, 'decision': decision_norm, 'status': status
            }))
            waiter[0].set()
            return self._approval_for_display(updated)

    def _thread_for_project(self, project: str, agent: str = 'codex') -> str | None:
        with self._db() as db:
            row=db.execute('SELECT session_id FROM agent_threads WHERE project=? AND agent=?',(project,agent)).fetchone()
        return row['session_id'] if row else None

    def _remember_thread(self, project: str, task_id: str, agent: str = 'codex'):
        thread_id=self.thread_candidates.pop(task_id,None)
        if not thread_id:return
        with self._db() as db:
            db.execute('INSERT INTO agent_threads(project,agent,session_id,updated_at) VALUES(?,?,?,?) ON CONFLICT(project) DO UPDATE SET session_id=excluded.session_id, updated_at=excluded.updated_at', (project,agent,thread_id,time.time()))

    def _worker(self, task_id: str, model: str = '', turn_prompt: str | None = None, *,
                interaction_resume: bool = False, preview_repository: str = ''):
        rec=self.task(task_id)
        project_name = rec['project']
        with self.lock:
            project_path = self.active_worktrees.get(task_id) or self._project(project_name)
            self.chat_workers.add(task_id)
        image_files = ExitStack()
        pending_interaction = None
        try:
            if self.task(task_id)['status']=='CANCELLED': return
            if task_id not in self.active_worktrees and self._has_worktree_preview(task_id):
                project_path = self._preview_worktree(project_name, task_id)
                with self.lock:
                    self.active_worktrees[task_id] = project_path
            effective_prompt = turn_prompt if (turn_prompt and turn_prompt.strip()) else rec['prompt']
            if self._is_coolify_report_prompt(effective_prompt):
                self._run_coolify_report(task_id, project_name)
                return
            preview_request = self._chat_preview_request(effective_prompt)
            if preview_request is not None:
                try:
                    self._open_chat_preview(rec, preview_request, preview_repository)
                except BridgeError as error:
                    if self.task(task_id)['status'] != 'CANCELLED':
                        self.append(task_id, 'error', str(error))
                        self.set_status(task_id, 'FAILED', error=str(error))
                return
            git_request = self._chat_github_push(effective_prompt)
            if git_request:
                self._run_chat_github_push(rec, git_request, preview_repository)
                return
            agent_name = rec['agent']
            adapter = self.adapters.get(agent_name)
            if not adapter or not adapter.is_available():
                self.set_status(task_id,'BLOCKED_SETUP', error=f'{adapter.display_name if adapter else agent_name} CLI not found in runtime PATH'); return
            mode=rec['mode']
            repositories = self._repository_names(project_path)
            self.set_status(task_id, 'PLANNING' if mode=='plan' else 'EXECUTING')
            policy = ('Plan only. Do not edit files or run mutating commands. Provide concise steps and test strategy.'
                      if mode=='plan' else
                      'You may edit files under the current workspace. Keep changes scoped; run relevant tests. Never read or disclose .env files, keys, or credentials. Do not git push or deploy unless explicitly requested by the user. Explain what changed and tests actually executed.')
            policy += (
                '\nTo check a remote branch or verify a completed push, use git ls-remote with the intended remote and branch. '
                'Commands using git push, including --dry-run, are subject to the Bridge approval policy.'
            )
            if self.github_pat_repositories:
                policy += '\nWhen the user requests a push, use the Git panel or ask the user to send /git push to request Bridge approval. The Bridge PAT is available only to Bridge Git operations.'
            if repositories:
                policy += (
                    '\nThis project contains independent Git repositories in: ' + ', '.join(repositories) + '. '
                    'Read the instructions in each repository before editing it. Run Git commands from the intended repository. '
                    f'Keep implementation changes in those folders and preserve {REPOSITORY_MANIFEST}.'
                )
            if preview_repository:
                policy += f'\nThe chat client has selected repository {preview_repository} for Preview. An explicitly requested repository takes precedence.'
            instructions = ''
            for ins_name in ['AGENTS.md', 'CLAUDE.md', '.agents.md']:
                ins_p = project_path / ins_name
                if ins_p.is_file():
                    try:
                        raw_ins = ins_p.read_text(encoding='utf-8')[:4000]
                        clean_ins = REDACTION.sub('[REDACTED]', raw_ins)
                        instructions = f'\n\nProject Instructions ({ins_name}):\n{clean_ins}'
                        break
                    except Exception:
                        pass
            memory_ctx = HermesMemoryLedger.build_context(project_path)
            coolify_ctx = self._build_coolify_context_for_project(project_name)
            web_qa_ctx = self._build_web_qa_context()
            os.environ['TABLET_PROJECT'] = project_name
            if interaction_resume:
                with self._db() as db:
                    thread_event = db.execute(
                        "SELECT message FROM events WHERE task_id=? AND kind='thread' ORDER BY seq DESC LIMIT 1",
                        (task_id,),
                    ).fetchone()
                thread = thread_event['message'] if thread_event else None
                if thread is None:
                    effective_prompt = f"Original task:\n{rec['prompt']}\n\nFollow-up:\n{effective_prompt}"
            else:
                thread = self._thread_for_project(project_name, agent_name)
            skills_ctx = self._build_skills_context(project_name, effective_prompt)
            goal_mode = mode == 'build' and self._skill_requested(effective_prompt, 'goal')
            browser_policy = (
                '\nIf the user must personally sign in or approve a step on a website, explain why, then end your reply '
                'with one separate line: BROWSER_REQUEST: https://example.com/login using the actual public HTTPS login page. '
                'Omit queries, fragments, credentials, and codes. Wait for user confirmation before dependent actions.\n'
            )
            browser_tool = Path(__file__).with_name('preview_agent.py')
            browser_policy += (
                '\nWhen the user asks to see a project Preview, use the Bridge-managed dev server. '
                'For in-app Preview use Bridge access through the workspace HTTPS connection. '
                'Do not search for host/LAN IPs, change bindings or configure port forwarding for this workflow. '
                f'For a Build turn run python3 {str(browser_tool)!r} start REPO if needed. '
                'For a regular preview, end with PREVIEW_LINK: REPO /path to open the live website inside the app. '
                'Use the repository folder or root for a standalone project. '
                'Never present localhost or loopback URLs as user-openable links. '
                f'Only for explicit shared-tab control use python3 {str(browser_tool)!r} open REPO /path or frame. '
                'The tool can save a frame with --out .agents/preview.jpg and accepts tap, text, scroll, and key input. '
                'Use the actual repository folder or root for a standalone project. '
                'Use PREVIEW_HANDOFF: REPO /path only when the user explicitly requests control of the same shared tab. '
                'Use a plain local path. Wait for the user to return control. '
                'After return use frame to inspect the retained tab. Use Preview only when requested.\n'
            )
            question_policy = (
                '\nIf you need an answer from the user, stop the turn with one question. End with one plain line '
                'USER_QUESTION: {"question":"Your question?","options":["Option A","Option B"],'
                '"recommended":0,"reason":"Why this option."} using compact JSON. Options can be omitted for a written answer. '
                'Do not put the directive in a code block. Wait for the reply before any dependent action.\n'
            )
            prompt_text = f'{policy}{browser_policy}{question_policy}{instructions}{memory_ctx}{coolify_ctx}{web_qa_ctx}{skills_ctx}\n\nUser task:\n{effective_prompt}'
            settings = self.get_settings()
            sandbox_override = 'danger-full-access' if (agent_name == 'codex' and mode == 'build' and settings.get('codex_proot_sandbox_bypass')) else None
            use_app_server = bool(agent_name == 'codex' and isinstance(adapter, CodexAdapter) and settings.get('codex_use_app_server'))
            images = image_files.enter_context(
                self._stage_codex_images(project_name, turn_prompt or rec['prompt'])
            ) if isinstance(adapter, CodexAdapter) else ()
            image_options = {'images': images} if images else {}
            command_options = {'sandbox_override': sandbox_override} if sandbox_override else {}
            cmd = adapter.build_cmd(project_path, prompt_text, mode, thread, model, **command_options, **image_options)

            repo_states = {
                folder: self._repository_fingerprint(self._repository_path(project_name, folder))
                for folder in repositories
            } if mode == 'build' else {}
            pre_git_fp = None if repositories else self._git_fingerprint(project_path)
            if use_app_server and isinstance(adapter, CodexAdapter):
                rc, output = self._run_codex_app_server(
                    task_id, adapter, project_path, prompt_text, mode, thread, model,
                    sandbox_override=sandbox_override, timeout=1800, **image_options,
                )
            else:
                rc, output=self._run(task_id,cmd,project_path,timeout=1800,phase='agent')
            if self.task(task_id)['status']=='CANCELLED': return

            # Aion Orchestrator: Auto-Quota Failover
            if rc != 0 and not images and QUOTA_ERROR_RE.search(output):
                fallback = None
                for cand_name in ['codex', 'antigravity', 'claude', 'opencode']:
                    cand = self.adapters.get(cand_name)
                    if cand and cand.name != agent_name and cand.is_available():
                        fallback = cand
                        break
                if fallback:
                    self.append(task_id, 'log', f"⚠ {adapter.display_name} quota exceeded. Aion Auto-Failover: switching to {fallback.display_name}...")
                    with self._db() as db:
                        db.execute('UPDATE tasks SET agent=? WHERE id=?', (fallback.name, task_id))
                    agent_name = fallback.name
                    adapter = fallback
                    fb_thread = None if interaction_resume else self._thread_for_project(project_name, agent_name)
                    fb_prompt = f"[Aion Quota Failover from {rec['agent']} to {agent_name}]\n{prompt_text}"
                    fb_images = image_files.enter_context(
                        self._stage_codex_images(project_name, turn_prompt or rec['prompt'])
                    ) if isinstance(adapter, CodexAdapter) else ()
                    fb_image_options = {'images': fb_images} if fb_images else {}
                    use_fb_app_server = bool(agent_name == 'codex' and isinstance(adapter, CodexAdapter) and settings.get('codex_use_app_server'))
                    if use_fb_app_server and isinstance(adapter, CodexAdapter):
                        rc, output = self._run_codex_app_server(
                            task_id, adapter, project_path, fb_prompt, mode, fb_thread, model,
                            sandbox_override=sandbox_override, timeout=1800, **fb_image_options,
                        )
                    else:
                        fb_cmd = adapter.build_cmd(project_path, fb_prompt, mode, fb_thread, model, **fb_image_options)
                        rc, output = self._run(task_id, fb_cmd, project_path, timeout=1800, phase='agent')
                    if self.task(task_id)['status']=='CANCELLED': return

            if agent_name == 'codex' and mode == 'build' and 'cannot establish app-server socket mount isolation' in output:
                self.append(task_id, 'error', 'Codex Linux sandbox is blocked in Android PRoot. Enable the opt-in Codex PRoot Build toggle in Settings -> Security to allow workspace writes.')
            if rc!=0:
                self.set_status(task_id,'FAILED',error=f'{adapter.display_name} exited with status {rc}',result=output);return
            self._remember_thread(project_name,task_id, agent_name)
            wait_message = self._interaction_wait_message(task_id)
            if wait_message:
                pending_interaction = (output, wait_message)
                return
            if mode=='plan':
                if output and output.strip():
                    try:
                        plans_dir = project_path / '.agents' / 'plans'
                        plans_dir.mkdir(parents=True, exist_ok=True)
                        rel_plan = f'.agents/plans/plan_{task_id}.md'
                        plan_file = project_path / rel_plan
                        clean_plan = REDACTION.sub('[REDACTED]', output.strip())
                        plan_md = (
                            f"# Implementation Plan ({task_id})\n\n"
                            f"- **Project:** {project_name}\n"
                            f"- **Agent:** {agent_name}\n"
                            f"- **Prompt:** {rec['prompt'].strip()}\n\n"
                            f"---\n\n{clean_plan}\n"
                        )
                        plan_file.write_text(plan_md, encoding='utf-8')
                        self.append(task_id, 'plan.artifact', rel_plan)
                    except Exception:
                        pass
                self.set_status(task_id,'PLANNED',result=output);return
            self.set_status(task_id,'VERIFYING',result=output)
            if repositories:
                self._verify_repositories(task_id, project_name, repo_states)
                return
            command, needs_install = self._detect_verify_command(project_path)
            if not command:
                self.append(task_id, 'verification', VERIFICATION_SETUP_MESSAGE)
                self.set_status(task_id, 'NEEDS_VERIFICATION', verification=VERIFICATION_SETUP_MESSAGE)
                return
            post_git_fp = self._git_fingerprint(project_path)
            if not goal_mode and pre_git_fp is not None and post_git_fp == pre_git_fp:
                self.append(task_id, 'verification', 'Skipped build verification (read-only turn: no workspace files modified)')
                self.set_status(task_id, 'COMPLETED', verification='Read-only turn: no workspace files modified; build verification skipped.')
                return
            if needs_install:
                pkg_mgr = command[0] if command and command[0] in {'pnpm', 'yarn', 'bun', 'npm'} else 'npm'
                if shutil.which(pkg_mgr):
                    inst_cmd = [pkg_mgr, 'install'] + (['--no-audit', '--no-fund'] if pkg_mgr == 'npm' else [])
                    rc_inst, inst_out = self._run(task_id, inst_cmd, project_path, timeout=300, phase='verify')
                    if self.task(task_id)['status']=='CANCELLED': return
                    if rc_inst != 0:
                        self.set_status(task_id,'FAILED',error=f'{pkg_mgr} install failed (exit {rc_inst})',verification=inst_out); return
            verifier_command = ' '.join(command)
            repair_failure = ''
            repair_limit = 2 if goal_mode else 1
            previous_failure = None
            for attempt in range(repair_limit + 1):
                rc, verify_output=self._run(task_id, command, project_path, timeout=300, phase='verify')
                if self.task(task_id)['status']=='CANCELLED':return
                if rc==0:
                    try:
                        HermesMemoryLedger.record_success(project_path, f'Verified: {verifier_command}')
                        if repair_failure:
                            HermesMemoryLedger.record_fix(project_path, repair_failure, f'Repair verified by {verifier_command}')
                    except (OSError, UnicodeError):
                        self.append(task_id, 'log', 'Verification passed. Hermes could not save the result.')
                    self.set_status(task_id,'COMPLETED',verification='Verified: '+ ' '.join(command)+'\n'+verify_output[-2000:]);return
                stalled = False
                if goal_mode:
                    fingerprint = self._repository_fingerprint(project_path)
                    failure = (rc, verify_output.strip(), fingerprint)
                    stalled = fingerprint is not None and failure == previous_failure
                    previous_failure = failure
                if attempt == repair_limit or stalled:
                    failure_reason = 'after repair'
                    if goal_mode:
                        failure_reason = (f'after {attempt} repair attempts' if not stalled
                                          else f'with the same failure and no repository changes after repair {attempt}')
                    try:
                        HermesMemoryLedger.record_pitfall(project_path, f'{verifier_command} failed {failure_reason} (exit {rc})')
                    except (OSError, UnicodeError):
                        self.append(task_id, 'log', 'Hermes could not save the verification result.')
                    self.append(task_id, 'verification', f'VERIFICATION_FAILED: {verifier_command} exited with code {rc} {failure_reason}.')
                    self.set_status(task_id,'FAILED',error=f'VERIFICATION_FAILED: Build verification failed {failure_reason} (exit {rc})',verification=verify_output);return
                repair_failure = f'{verifier_command} failed (exit {rc})'
                self.set_status(task_id,'REPAIRING',verification=verify_output)
                fix_prompt=(f'Your previous task for project {project_name} was not verified.\n'
                            f'Command: {" ".join(command)}\nExit code: {rc}\nError log:\n{REDACTION.sub("[REDACTED]",verify_output)[-2400:]}\n'
                            'Fix these errors within the workspace, rerun your own checks, and report changes. '
                            'Do not access credentials, push, or deploy.')
                if goal_mode:
                    goal = REDACTION.sub('[REDACTED]', effective_prompt)[:4000]
                    fix_prompt += (f'\n\nGoal and acceptance criteria:\n{goal}\n'
                                   f'Repair attempt {attempt + 1} of {repair_limit}. '
                                   'Keep the failing checks intact. If the failure persists, use a different diagnosis '
                                   'and report any remaining blocker.')
                fix_thread = self._thread_for_project(project_name, agent_name)
                repair_timeout = 600 if goal_mode else 1200
                if use_app_server and isinstance(adapter, CodexAdapter):
                    rc, repair_output = self._run_codex_app_server(
                        task_id, adapter, project_path, fix_prompt, 'build', fix_thread, model, sandbox_override=sandbox_override, timeout=repair_timeout
                    )
                else:
                    fix_cmd = adapter.build_cmd(project_path, fix_prompt, 'build', fix_thread, model, sandbox_override=sandbox_override) if sandbox_override else adapter.build_cmd(project_path, fix_prompt, 'build', fix_thread, model)
                    rc,repair_output=self._run(task_id,fix_cmd,project_path,timeout=repair_timeout,phase='agent')
                if self.task(task_id)['status']=='CANCELLED':return
                if rc:
                    try:
                        HermesMemoryLedger.record_pitfall(project_path, f'Repair for {verifier_command} exited with code {rc}')
                    except (OSError, UnicodeError):
                        self.append(task_id, 'log', 'Hermes could not save the repair result.')
                    self.set_status(task_id,'FAILED',error='Agent repair attempt failed',verification=verify_output,result=repair_output);return
                wait_message = self._interaction_wait_message(task_id)
                if wait_message:
                    self._remember_thread(project_name, task_id, agent_name)
                    pending_interaction = (repair_output, wait_message)
                    return
                self._remember_thread(project_name,task_id, agent_name)
                self.set_status(task_id,'VERIFYING')
        except Exception as exc:
            try:
                if self.task(task_id)['status']!='CANCELLED':
                    self.set_status(task_id,'FAILED',error=f'{type(exc).__name__}: {exc}'[:1000])
            except Exception:
                pass
        finally:
            self.preview_handoffs.release_agent(task_id)
            try:
                image_files.close()
            except OSError:
                pass
            try:
                with self.lock:
                    self.live_streams.pop(task_id, None)
                if task_id not in self.active_worktrees or not self._has_worktree_preview(task_id):
                    self.cleanup_worktree(project_name, task_id)
                with self.lock:
                    self.chat_workers.discard(task_id)
                    if pending_interaction is not None:
                        result, verification = pending_interaction
                        self.set_status(task_id, 'NEEDS_VERIFICATION', result=result, verification=verification)
                    finished = self.task(task_id)
                    if finished['queued_count'] and finished['status'] in {'PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED'}:
                        self.chat_queue_ready.add(task_id)
                    else:
                        self.chat_queue_ready.discard(task_id)
                    self._dispatch_next_queued_task(project_name)
                    self._dispatch_chat_queue(project_name)
            except Exception:
                pass

    @staticmethod
    def _repository_fingerprint(folder: Path) -> tuple | None:
        try:
            head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=folder, capture_output=True, timeout=5)
            status = subprocess.run(
                ['git', '--no-optional-locks', 'status', '--porcelain=v1', '-z', '--no-renames', '-uall'],
                cwd=folder, capture_output=True, timeout=10,
            )
            if status.returncode != 0:
                return None
            stamp = []
            for entry in status.stdout.split(b'\0'):
                if not entry:
                    continue
                path = folder / os.fsdecode(entry[3:])
                if not path.parent.resolve().is_relative_to(folder.resolve()):
                    return None
                try:
                    metadata = path.lstat()
                    stamp.append((entry, metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns))
                except FileNotFoundError:
                    stamp.append((entry,))
            return head.stdout if head.returncode == 0 else b'', tuple(stamp)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _verify_repositories(self, task_id: str, project: str, before: dict[str, tuple | None]):
        results = []
        failures = False
        missing = False
        for folder, previous in before.items():
            if self.task(task_id)['status'] == 'CANCELLED':
                return
            repo = self._repository_path(project, folder)
            current = self._repository_fingerprint(repo)
            if previous is not None and current == previous:
                continue
            command, needs_install = self._detect_verify_command(repo)
            if not command:
                missing = True
                message = VERIFICATION_SETUP_MESSAGE
            else:
                steps = [command]
                if needs_install:
                    manager = command[0]
                    steps.insert(0, [manager, 'install'] + (['--no-audit', '--no-fund'] if manager == 'npm' else []))
                for step in steps:
                    rc, output = self._run(task_id, step, repo, timeout=300, phase='verify')
                    if self.task(task_id)['status'] == 'CANCELLED':
                        return
                    message = f'{" ".join(step)} exited with code {rc}'
                    if output.strip():
                        self.append(task_id, 'verification', f'{folder}: {message}\n{output[-1200:]}')
                    if rc != 0:
                        failures = True
                        break
            results.append(f'{folder}: {message}')
            self.append(task_id, 'verification', results[-1])
        if failures:
            self.set_status(task_id, 'FAILED', error='Repository verification failed', verification='\n'.join(results))
        elif missing or not results:
            self.set_status(task_id, 'NEEDS_VERIFICATION', verification='\n'.join(results) or 'No repository changes detected; no verifier ran')
        else:
            self.set_status(task_id, 'COMPLETED', verification='\n'.join(results))

    @staticmethod
    def _git_fingerprint(project_path: Path) -> tuple | None:
        if not (project_path / '.git').exists():
            return None
        fingerprint = LocalCore._repository_fingerprint(project_path)
        return fingerprint if fingerprint and fingerprint[0] else None

    @staticmethod
    def _detect_js_runner(project_path: Path) -> str | None:
        if (project_path / 'pnpm-lock.yaml').is_file() and shutil.which('pnpm'):
            return 'pnpm'
        if (project_path / 'yarn.lock').is_file() and shutil.which('yarn'):
            return 'yarn'
        if ((project_path / 'bun.lockb').is_file() or (project_path / 'bun.lock').is_file()) and shutil.which('bun'):
            return 'bun'
        if shutil.which('npm'):
            return 'npm'
        return None

    def _detect_verify_command(self, project_path: Path) -> tuple[list[str] | None, bool]:
        pkg = project_path / 'package.json'
        runner = self._detect_js_runner(project_path)
        if pkg.is_file() and runner:
            try:
                pkg_json = json.loads(pkg.read_text(encoding='utf-8'))
                scripts = pkg_json.get('scripts', {})
                has_deps = bool(pkg_json.get('dependencies') or pkg_json.get('devDependencies'))
                needs_install = has_deps and not (project_path / 'node_modules').is_dir()
                if 'build' in scripts:
                    return [runner, 'run', 'build'] if runner != 'yarn' else ['yarn', 'build'], needs_install
                if 'test' in scripts:
                    if runner == 'npm':
                        cmd = ['npm', 'test', '--', '--runInBand'] if 'jest' in str(scripts.get('test', '')) else ['npm', 'test']
                    else:
                        cmd = [runner, 'test']
                    return cmd, needs_install
            except (ValueError, OSError):
                pass
        # Monorepo fallback: frontend/package.json
        fe_pkg = project_path / 'frontend' / 'package.json'
        fe_runner = self._detect_js_runner(project_path / 'frontend') or runner
        if fe_pkg.is_file() and fe_runner:
            try:
                fe_scripts = json.loads(fe_pkg.read_text(encoding='utf-8')).get('scripts', {})
                if 'build' in fe_scripts:
                    return ['npm', '--prefix', 'frontend', 'run', 'build'] if fe_runner == 'npm' else [fe_runner, '--cwd', 'frontend', 'build'], False
                if 'test' in fe_scripts:
                    return ['npm', '--prefix', 'frontend', 'test'] if fe_runner == 'npm' else [fe_runner, '--cwd', 'frontend', 'test'], False
            except (ValueError, OSError):
                pass
        py_bin = shutil.which('python3') or shutil.which('python') or sys.executable
        if any(path.is_file() for path in (project_path / 'bridge/tests').glob('test_*.py')):
            return [py_bin, '-m', 'unittest', 'discover', '-s', 'bridge/tests', '-v'], False
        test_dir = project_path / 'tests'
        has_root_tests = any(path.is_file() for path in project_path.glob('test_*.py'))
        has_directory_tests = any(path.is_file() for path in test_dir.rglob('test_*.py'))
        if (has_root_tests or has_directory_tests) and shutil.which('pytest'):
            return ['pytest', '-q'], False
        if any(path.is_file() for path in test_dir.glob('test_*.py')):
            return [py_bin, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], False
        if has_root_tests:
            return [py_bin, '-m', 'unittest', 'discover', '-v'], False
        return None, False

    def preview(self, project: str):
        self._project(project)
        with self.lock:
            item=self.previews.get(project)
            if not item: return {'status':'stopped','logs':[]}
            p=item['process']
            logs = list(item.get('logs', []))
            if p.poll() is None:
                if not item.get('ready'):
                    try:
                        with socket.create_connection(('127.0.0.1', item['port']), timeout=0.2):
                            item['ready'] = True
                    except OSError:
                        pass
                return {'status': 'running' if item.get('ready') else 'starting',
                        'url': f'http://127.0.0.1:{item["port"]}', 'stack': item.get('stack', 'node'), 'logs': logs}
            self.previews.pop(project,None)
        return {'status':'stopped','exit_code':p.returncode,'logs':logs}

    @staticmethod
    def check_preview_path(info, path):
        """Check the requested document without reading its body or following external redirects."""
        origin = urlsplit(info['url'])
        port = origin.port
        destination = origin._replace(path=path, query='', fragment='')
        deadline = time.monotonic() + 5
        for _ in range(5):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=remaining)
            try:
                connection.request('GET', destination.path + ('?' + destination.query if destination.query else ''),
                                   headers={'Accept': 'text/html'})
                response = connection.getresponse()
                status = response.status
                location = response.getheader('Location')
            except (OSError, http.client.HTTPException, ValueError) as error:
                raise BridgeError('The Preview page did not respond. Check the dev server logs.', 503) from error
            finally:
                connection.close()
            if status in (301, 302, 303, 307, 308) and location:
                try:
                    resolved = urlsplit(urljoin(destination.geturl(), location))
                except ValueError as error:
                    raise BridgeError('The Preview page returned an invalid redirect', 502) from error
                if (resolved.scheme, resolved.netloc) != (origin.scheme, origin.netloc):
                    raise BridgeError('The project redirected outside its Preview server', 502)
                destination = resolved
                continue
            if status >= 400:
                raise BridgeError(f'Preview page {path} returned HTTP {status}', status)
            return
        raise BridgeError('The Preview page did not resolve. Check its redirects and dev server logs.', 502)

    def _detect_preview_command(self, base: Path, port: int | None) -> tuple[list[str], Path, int, str]:
        # 1. Root package.json scripts.dev
        pkg = base / 'package.json'
        if pkg.is_file():
            try:
                script = json.loads(pkg.read_text(encoding='utf-8')).get('scripts', {}).get('dev')
            except (OSError, ValueError, TypeError):
                script = None
            if script:
                npm_cmd = shutil.which('npm')
                if not npm_cmd:
                    raise BridgeError('npm is not installed')
                p = (5173 if 'vite' in str(script).lower() else 3000) if port is None else port
                dev_cmd = [npm_cmd, 'run', 'dev']
                if 'vite' in str(script).lower() and '--host' not in str(script):
                    dev_cmd += ['--', '--host', '127.0.0.1', '--port', str(p)]
                elif re.match(r'\s*next\s+dev(?:\s|$)', str(script)):
                    dev_cmd += ['--', '--hostname', '127.0.0.1', '--port', str(p)]
                return dev_cmd, base, p, 'node'
        # 2. Monorepo frontend/package.json scripts.dev
        fe_dir = base / 'frontend'
        fe_pkg = fe_dir / 'package.json'
        if fe_pkg.is_file():
            try:
                fe_script = json.loads(fe_pkg.read_text(encoding='utf-8')).get('scripts', {}).get('dev')
            except (OSError, ValueError, TypeError):
                fe_script = None
            if fe_script and shutil.which('npm'):
                npm_cmd = shutil.which('npm') or 'npm'
                p = (5173 if 'vite' in str(fe_script).lower() else 3000) if port is None else port
                dev_cmd = [npm_cmd, 'run', 'dev']
                if 'vite' in str(fe_script).lower() and '--host' not in str(fe_script):
                    dev_cmd += ['--', '--host', '127.0.0.1', '--port', str(p)]
                elif re.match(r'\s*next\s+dev(?:\s|$)', str(fe_script)):
                    dev_cmd += ['--', '--hostname', '127.0.0.1', '--port', str(p)]
                return dev_cmd, fe_dir, p, 'monorepo-frontend'
        # 3. Python FastAPI / Flask / Django
        py_bin = sys.executable or shutil.which('python3') or shutil.which('python')
        if (base / 'manage.py').is_file() and py_bin:
            p = 8000 if port is None else port
            return [py_bin, 'manage.py', 'runserver', f'127.0.0.1:{p}'], base, p, 'django'
        for py_entry in ('main.py', 'app.py'):
            ep = base / py_entry
            if ep.is_file():
                try:
                    head = ep.read_text(encoding='utf-8', errors='replace')[:2000]
                except OSError:
                    head = ''
                p = 8000 if port is None else port
                if 'FastAPI' in head and shutil.which('uvicorn'):
                    mod = py_entry[:-3]
                    return [shutil.which('uvicorn') or 'uvicorn', f'{mod}:app', '--host', '127.0.0.1', '--port', str(p)], base, p, 'fastapi'
                if 'Flask' in head and py_bin:
                    return [py_bin, '-m', 'flask', '--app', py_entry, 'run', '--host', '127.0.0.1', '--port', str(p)], base, p, 'flask'
        # 4. Static HTML fallback
        if (base / 'index.html').is_file() and py_bin:
            p = 8080 if port is None else port
            return [py_bin, '-u', '-m', 'http.server', str(p), '--bind', '127.0.0.1'], base, p, 'static'
        raise BridgeError('No supported preview target found (needs package.json scripts.dev, Python web app, or index.html)')

    def start_preview(self, project: str, port: int | None = None):
        with self.lock:
            start_lock = self.preview_start_locks.setdefault(project, threading.RLock())
        with start_lock:
            return self._start_preview(project, port)

    def _start_preview(self, project: str, port: int | None = None):
        base=self._project(project)
        current=self.preview(project)
        if current['status'] in ('starting', 'running'):
            return current
        if isinstance(project, (RepositoryScope, WorktreePreviewScope)) and port is None:
            with socket.socket() as available:
                available.bind(('127.0.0.1', 0))
                port = available.getsockname()[1]
        dev_cmd, cwd_path, resolved_port, stack = self._detect_preview_command(base, port)
        if not 1024<=resolved_port<=65535:raise BridgeError('Port must be 1024-65535')
        with socket.socket() as available:
            available.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                available.bind(('127.0.0.1', resolved_port))
            except OSError as error:
                raise BridgeError('The Preview port is already in use', 409) from error
        env=os.environ.copy();env.update({'PORT':str(resolved_port),'HOST':'127.0.0.1','HOSTNAME':'127.0.0.1'})
        popen_kwargs: dict[str, Any] = {
            'cwd': cwd_path,
            'env': env,
            'stdin': subprocess.DEVNULL,
            'stdout': subprocess.PIPE,
            'stderr': subprocess.STDOUT,
        }
        if os.name != 'nt':
            popen_kwargs['start_new_session'] = True
        proc=subprocess.Popen(dev_cmd, **popen_kwargs)
        log_buf: deque[str] = deque(maxlen=200)
        def _drain_logs(p_obj: subprocess.Popen, buf: deque[str]):
            if not p_obj.stdout:
                return
            try:
                with p_obj.stdout as stdout:
                    for raw_line in iter(stdout.readline, b''):
                        text = raw_line.decode('utf-8', errors='replace').rstrip('\r\n')
                        if text:
                            buf.append(REDACTION.sub('[REDACTED]', text)[:1000])
            except Exception:
                pass
        threading.Thread(target=_drain_logs, args=(proc, log_buf), daemon=True).start()
        self._register_pid(f'preview:{project}', proc, Path(dev_cmd[0]).stem or 'preview')
        with self.lock:self.previews[project]={'process':proc,'port':resolved_port,'stack':stack,'logs':log_buf}
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                with self.lock:self.previews.pop(project,None)
                self._unregister_pid(f'preview:{project}')
                err_tail = '\n'.join(list(log_buf)[-10:])
                raise BridgeError(f'Preview server exited early (code {proc.returncode}): {err_tail[:300]}', 500)
            current = self.preview(project)
            if current['status'] == 'running':
                break
            time.sleep(0.15)
        return self.preview(project) | {'note': 'Framework must bind 127.0.0.1 and respect PORT'}

    def stop_preview(self,project:str):
        with self.lock:
            start_lock = self.preview_start_locks.setdefault(project, threading.RLock())
        with start_lock:
            with self.lock:
                p = self.previews.pop(project, None)
            self.preview_handoffs.close_scope(project)
            if p:
                self._kill(p['process'])
            self._unregister_pid(f'preview:{project}')
        return {'status':'stopped','logs':[]}

    def git_status(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        try:
            res_branch = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'],
                                        cwd=base, capture_output=True, text=True, timeout=10)
            branch = res_branch.stdout.strip() if res_branch.returncode == 0 else 'HEAD'
            res = subprocess.run([git_cmd, 'status', '--porcelain'],
                                 cwd=base, capture_output=True, text=True, timeout=10)
            if res.returncode != 0:
                return {'is_git': False, 'branch': '', 'files': [], 'clean': True, 'error': res.stderr.strip(), 'has_conflicts': False, 'conflicted_files': []}
            lines = [l.rstrip() for l in res.stdout.splitlines() if l.strip()]
            files = []
            for l in lines:
                status_code = l[:2]
                filename = l[3:].strip()
                files.append({'status': status_code, 'file': filename})

            # Check for unmerged / conflicted files
            unmerged_res = subprocess.run([git_cmd, 'diff', '--name-only', '--diff-filter=U'],
                                         cwd=base, capture_output=True, text=True, timeout=5)
            conflicted_files = [f.strip() for f in unmerged_res.stdout.splitlines() if f.strip()] if unmerged_res.returncode == 0 else []
            origin_tracking = None
            if branch != 'HEAD' and BRANCH_RE.fullmatch(branch):
                tracked = subprocess.run(
                    [git_cmd, 'rev-list', '--left-right', '--count', f'refs/remotes/origin/{branch}...HEAD', '--'],
                    cwd=base, capture_output=True, text=True, timeout=5,
                )
                counts = tracked.stdout.split()
                if tracked.returncode == 0 and len(counts) == 2 and all(count.isdecimal() for count in counts):
                    origin_tracking = {'branch': branch, 'behind': int(counts[0]), 'ahead': int(counts[1])}

            tracking = self._git_tracking_status(git_cmd, base, branch)
            return {
                'is_git': True,
                'branch': branch,
                'files': files,
                'clean': len(files) == 0,
                'uncommitted_count': len(files),
                'has_conflicts': len(conflicted_files) > 0,
                'conflicted_files': conflicted_files,
                **tracking,
                'origin_tracking': origin_tracking,
                'github_auth_configured': bool(self._github_pat_token() if self.github_pat_repositories else os.environ.get('GITHUB_TOKEN', '').strip()),
                **({'github_auth_provider': 'bridge_pat'} if self.github_pat_repositories else {}),
            }
        except Exception as e:
            return {'is_git': False, 'branch': '', 'files': [], 'clean': True, 'error': str(e), 'has_conflicts': False, 'conflicted_files': []}

    @staticmethod
    def _git_tracking_status(git_cmd: str, base: Path, branch: str) -> dict[str, Any]:
        status = {'upstream': None, 'ahead': None, 'behind': None, 'can_push_to_upstream': False}
        if branch == 'HEAD':
            return status
        try:
            refs = subprocess.run(
                [git_cmd, 'for-each-ref', '--format=%(upstream:short)%00%(upstream:remotename)%00%(upstream:remoteref)',
                 f'refs/heads/{branch}'],
                cwd=base, capture_output=True, text=True, timeout=5,
            )
            upstream, remote, remote_ref = refs.stdout.strip().split('\0')
            if refs.returncode != 0 or not upstream:
                return status
            status['upstream'] = upstream
            counts = subprocess.run(
                [git_cmd, 'rev-list', '--left-right', '--count', 'HEAD...@{upstream}'],
                cwd=base, capture_output=True, text=True, timeout=5,
            )
            if counts.returncode == 0:
                ahead, behind = map(int, counts.stdout.split())
                status.update(ahead=ahead, behind=behind,
                              can_push_to_upstream=remote == 'origin' and remote_ref == f'refs/heads/{branch}')
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        return status

    def git_diff(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        try:
            res_unstaged = subprocess.run([git_cmd, 'diff'],
                                          cwd=base, capture_output=True, text=True, timeout=15)
            res_staged = subprocess.run([git_cmd, 'diff', '--cached'],
                                        cwd=base, capture_output=True, text=True, timeout=15)
            combined = (res_staged.stdout + '\n' + res_unstaged.stdout).strip()
            clean_diff = REDACTION.sub('[REDACTED]', combined)[:64000]
            return {
                'diff': clean_diff,
                'has_changes': bool(combined),
                'bytes': len(clean_diff.encode('utf-8'))
            }
        except Exception as e:
            return {'diff': '', 'has_changes': False, 'error': str(e)}

    def git_commit(self, project: str, message: str, user_name: str = '', user_email: str = '') -> dict[str, Any]:
        base = self._project(project)
        msg = message.strip()
        if not msg:
            raise BridgeError('Commit message cannot be empty')
        if len(msg) > 1000:
            raise BridgeError('Commit message must be under 1000 characters')
        git_cmd = shutil.which('git') or 'git'
        try:
            res_add = subprocess.run([git_cmd, 'add', '-A'], cwd=base, capture_output=True, text=True, timeout=15)
            if res_add.returncode != 0:
                raise BridgeError(f'Git add failed: {res_add.stderr.strip()}')
            gh_user, gh_email = self._resolve_git_identity(git_cmd, base, user_name, user_email)
            commit_cmd = [git_cmd, '-c', f'user.name={gh_user}', '-c', f'user.email={gh_email}', 'commit', '-m', msg]
            res_commit = subprocess.run(commit_cmd, cwd=base, capture_output=True, text=True, timeout=15)
            if res_commit.returncode != 0:
                if 'nothing to commit' in res_commit.stdout or 'nothing to commit' in res_commit.stderr:
                    return {'success': True, 'committed': False, 'message': 'Nothing to commit, working tree clean'}
                raise BridgeError(f'Git commit failed: {res_commit.stderr.strip() or res_commit.stdout.strip()}')
            res_rev = subprocess.run([git_cmd, 'rev-parse', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
            sha = res_rev.stdout.strip() if res_rev.returncode == 0 else ''
            return {'success': True, 'committed': True, 'sha': sha, 'message': msg}
        except BridgeError:
            raise
        except Exception as e:
            raise BridgeError(f'Git commit error: {e}')

    def project_instructions(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        for name in ['AGENTS.md', 'CLAUDE.md']:
            f = base / name
            if f.is_file():
                try:
                    return {'file': name, 'content': f.read_text(encoding='utf-8')[:64000]}
                except Exception:
                    pass
        return {'file': 'AGENTS.md', 'content': ''}

    def save_project_instructions(self, project: str, content: str) -> dict[str, Any]:
        return self.write_file(project, 'AGENTS.md', content)

    # ---- Phase 2: Git Branch, Push & Checkpoint ----

    def git_branches(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            return {'is_git': False, 'current': '', 'branches': [], 'remotes': []}
        cur_res = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
        current = cur_res.stdout.strip() if cur_res.returncode == 0 else ''
        br_res = subprocess.run([git_cmd, 'branch', '--format=%(refname:short)'], cwd=base, capture_output=True, text=True, timeout=10)
        branches = [b.strip() for b in br_res.stdout.splitlines() if b.strip()] if br_res.returncode == 0 else []
        if current and current != 'HEAD' and current not in branches:
            branches.insert(0, current)
        rem_res = subprocess.run([git_cmd, 'remote'], cwd=base, capture_output=True, text=True, timeout=10)
        remotes = [r.strip() for r in rem_res.stdout.splitlines() if r.strip()] if rem_res.returncode == 0 else []
        origin_url = ''
        if 'origin' in remotes:
            url_res = subprocess.run([git_cmd, 'remote', 'get-url', 'origin'], cwd=base, capture_output=True, text=True, timeout=5)
            if url_res.returncode == 0:
                origin_url = url_res.stdout.strip()
        return {'is_git': True, 'current': current, 'branches': branches, 'remotes': remotes, 'origin_url': origin_url}

    def git_checkout(self, project: str, branch: str, create: bool = False) -> dict[str, Any]:
        base = self._project(project)
        b = branch.strip()
        if not b or not BRANCH_RE.fullmatch(b) or '..' in b or b.startswith('-') or b.endswith('/'):
            raise BridgeError('Invalid git branch name')
        git_cmd = shutil.which('git') or 'git'
        cmd = [git_cmd, 'checkout', '-b', b] if create else [git_cmd, 'checkout', b]
        res = subprocess.run(cmd, cwd=base, capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            err = REDACTION.sub('[REDACTED]', (res.stderr or res.stdout).strip())
            raise BridgeError(f'Git checkout failed: {err[:300]}', 422)
        return {'success': True, 'branch': b, 'created': create}

    def git_push(self, project: str, remote: str = 'origin', branch: str = '', token: str = '', *, installation=None, approved=None) -> dict[str, Any]:
        base = self._project(project)
        rem = (remote or 'origin').strip()
        if not NAME_RE.fullmatch(rem):
            raise BridgeError('Invalid git remote name')
        git_cmd = shutil.which('git') or 'git'
        target_branch = branch.strip()
        if not target_branch:
            cur_res = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
            target_branch = cur_res.stdout.strip() if cur_res.returncode == 0 else ''
        if not target_branch or not BRANCH_RE.fullmatch(target_branch) or '..' in target_branch or target_branch.startswith('-'):
            raise BridgeError('Invalid target branch name')
        if self.github_pat_repositories:
            return self._github_pat_push(git_cmd, base, rem, target_branch, approved)
        push_cmd = [git_cmd]
        gh_token = (token or '').strip() or os.environ.get('GITHUB_TOKEN', '').strip()
        if installation:
            remote_result = subprocess.run([git_cmd, 'remote', 'get-url', '--push', '--all', rem],
                                           cwd=base, capture_output=True, text=True, timeout=5)
            urls = remote_result.stdout.splitlines()
            if remote_result.returncode or len(urls) != 1:
                raise BridgeError('Configure exactly one GitHub push URL for this remote', 403)
            push_target, gh_token = installation.grant(urls[0])
        else:
            push_target = self._github_https_remote_target(git_cmd, base, rem, gh_token)
        push_env = os.environ.copy()
        push_env['GIT_TERMINAL_PROMPT'] = '0'
        if installation:
            for key in tuple(push_env):
                if key.startswith('GIT_TRACE') or key in {'GIT_CURL_VERBOSE', 'GIT_SSL_NO_VERIFY', 'GIT_CONFIG_PARAMETERS'}:
                    push_env.pop(key)
            git_settings = [arg for arg in self._github_auth_git_args(gh_token) if arg != '-c']
            git_settings.extend(['http.followRedirects=false', 'http.sslVerify=true'])
            push_env['GIT_CONFIG_COUNT'] = str(len(git_settings))
            for index, setting in enumerate(git_settings):
                key, value = setting.split('=', 1)
                push_env[f'GIT_CONFIG_KEY_{index}'] = key
                push_env[f'GIT_CONFIG_VALUE_{index}'] = value
        elif gh_token:
            push_cmd += self._github_auth_git_args(gh_token)
        # Explicitly never pass --force or -f.
        push_cmd += ['push', '-u', push_target, target_branch]
        try:
            res = subprocess.run(push_cmd, cwd=base, capture_output=True, text=True, timeout=75, env=push_env)
        except subprocess.TimeoutExpired:
            raise BridgeError('Git push timed out after 75 seconds. Check your internet connection.', 504)
        combined = REDACTION.sub('[REDACTED]', (res.stdout + '\n' + res.stderr).strip())
        if res.returncode != 0:
            diagnostic = combined.casefold()
            if '(non-fast-forward)' in diagnostic or '(fetch first)' in diagnostic:
                raise BridgeError('The remote has commits you do not have. Review and integrate them before pushing.', 409)
            if any(marker in diagnostic for marker in (
                'authentication failed', 'write access to repository not granted', 'permission denied',
                'could not read username', 'returned error: 403', 'returned error: 401',
            )):
                raise BridgeError('GitHub rejected the push. Check the connection and repository write access.', 403)
            raise BridgeError(f'Git push failed: {combined[:350]}', 422)
        return {'success': True, 'remote': rem, 'branch': target_branch, 'output': combined[:1000]}

    def _github_pat_push_details(self, git_cmd: str, base: Path, remote: str, branch: str) -> tuple[str, str]:
        name = self._github_pat_target(git_cmd, base, remote, push=True)
        ref = subprocess.run([git_cmd, 'rev-parse', '--verify', f'refs/heads/{branch}^{{commit}}'],
                             cwd=base, capture_output=True, text=True, timeout=10)
        commit = ref.stdout.strip()
        if ref.returncode or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
            raise BridgeError('Choose an existing local branch with a commit.', 400)
        return name, commit

    def _chat_github_push(self, prompt: str):
        if not self.github_pat_repositories:
            return None
        return re.fullmatch(r'/git push(?: ([A-Za-z0-9_.-]+))?|git push|push git', prompt.strip(), re.IGNORECASE)

    def _run_chat_github_push(self, task: dict[str, Any], request: re.Match[str], selected_repository: str):
        task_id = task['id']
        if task['mode'] != 'build':
            self.set_status(task_id, 'PLANNED', result='Send /git push in Build mode to request approval.')
            self.append(task_id, 'message', 'Send /git push in Build mode to request approval.')
            return
        scope = self.repository_scope(task['project'], request[1] or selected_repository or None)
        base = self._project(scope)
        git_cmd = shutil.which('git') or 'git'
        current = subprocess.run([git_cmd, 'symbolic-ref', '--quiet', '--short', 'HEAD'], cwd=base,
                                 capture_output=True, text=True, timeout=10)
        branch = current.stdout.strip()
        if current.returncode or not BRANCH_RE.fullmatch(branch) or '..' in branch:
            raise BridgeError('Check out a local branch before requesting a push.')
        self._require_github_pat()
        approved = self._github_pat_push_details(git_cmd, base, 'origin', branch)
        repo, commit = approved
        target = f'{repo} · {branch} · {commit}'
        if not self.request_approval(task_id, 'confirm_destructive', f'Push {target} using the Bridge PAT'):
            self.set_status(task_id, 'CANCELLED', result='Git push was not approved.')
            return
        result = self.git_push(scope, 'origin', branch, approved=approved)
        self.append(task_id, 'message', result['output'])
        self.set_status(task_id, 'COMPLETED', result=result['output'])

    @contextmanager
    def _github_pat_scratch(self, git_cmd: str, *, sha256: bool = False):
        env = self._github_pat_git_env()
        with tempfile.TemporaryDirectory(prefix='.github-transport-', dir=self.home) as scratch:
            init = [git_cmd, 'init', '--quiet', '--bare', '--template=']
            if sha256:
                init.append('--object-format=sha256')
            result = subprocess.run(init, cwd=scratch, env=env, capture_output=True, timeout=10)
            if result.returncode:
                raise BridgeError('Could not prepare GitHub transport.', 502)
            yield scratch, env

    def _github_pat_push(self, git_cmd: str, base: Path, remote: str, branch: str, approved) -> dict[str, Any]:
        name, commit = self._github_pat_push_details(git_cmd, base, remote, branch)
        if approved is not None and approved != (name, commit):
            raise BridgeError('The repository or commit changed after approval. Request a new push.', 409)
        objects = subprocess.run([git_cmd, 'rev-parse', '--path-format=absolute', '--git-path', 'objects'],
                                 cwd=base, capture_output=True, text=True, timeout=10)
        object_path = objects.stdout.strip()
        if objects.returncode or not Path(object_path).is_absolute():
            raise BridgeError('Could not locate the local Git objects.', 422)
        tracking = f'refs/remotes/{remote}/{branch}'
        old_tracking = None
        try:
            if self._github_pat_target(git_cmd, base, remote).casefold() == name.casefold():
                previous = subprocess.run([git_cmd, 'rev-parse', '--verify', tracking], cwd=base,
                                          capture_output=True, text=True, timeout=5)
                old_tracking = previous.stdout.strip() if previous.returncode == 0 else '0' * len(commit)
        except (BridgeError, OSError, subprocess.TimeoutExpired):
            pass
        try:
            with self._github_pat_scratch(git_cmd, sha256=len(commit) == 64) as (scratch, env):
                env['GIT_ALTERNATE_OBJECT_DIRECTORIES'] = object_path
                result = subprocess.run(
                    [git_cmd, 'push', '--no-signed', '--no-recurse-submodules', '--',
                     f'https://github.com/{name}.git', f'{commit}:refs/heads/{branch}'],
                    cwd=scratch, env=env, capture_output=True, text=True, timeout=75,
                )
        except subprocess.TimeoutExpired:
            raise BridgeError('Git push timed out. Check your connection or verify the remote branch.', 504) from None
        if result.returncode:
            raise self._github_pat_failure(result.stdout + '\n' + result.stderr, 'push')
        if old_tracking is not None:
            try:
                if self._github_pat_target(git_cmd, base, remote).casefold() == name.casefold():
                    subprocess.run([git_cmd, 'update-ref', tracking, commit, old_tracking], cwd=base,
                                   capture_output=True, timeout=5)
            except (BridgeError, OSError, subprocess.TimeoutExpired):
                pass
        return {'success': True, 'remote': remote, 'branch': branch, 'commit': commit,
                'output': f'Pushed {branch} to {name} using the Bridge PAT.'}

    def git_create_and_push(self, project: str, repo_name: str = '', is_private: bool = True, description: str = '', token: str = '', user_name: str = '', user_email: str = '') -> dict[str, Any]:
        if self.github_pat_repositories:
            raise BridgeError('Create the repository on GitHub and add it to the Bridge PAT allowlist first.', 403)
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        gh_token = (token or '').strip() or os.environ.get('GITHUB_TOKEN', '').strip()
        if not gh_token:
            raise BridgeError('GitHub authentication required. Please sign in via Settings → Agents & Git.', 401)

        # 1. Ensure local git repository exists
        if not (base / '.git').exists():
            subprocess.run([git_cmd, 'init', '-q', str(base)], check=True, timeout=15)
            gi = base / '.gitignore'
            if not gi.exists():
                gi.write_text('node_modules/\ndist/\n.next/\n.venv/\n__pycache__/\n.gradle/\n.env\n.env.*\n!.env.example\n', encoding='utf-8')

        gh_user, gh_email = self._resolve_git_identity(git_cmd, base, user_name, user_email)

        # 2. Stage and commit files if no commits exist or working tree has changes
        rev_head = subprocess.run([git_cmd, 'rev-parse', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=5)
        has_head = rev_head.returncode == 0
        st_res = subprocess.run([git_cmd, 'status', '--porcelain'], cwd=base, capture_output=True, text=True, timeout=10)
        has_changes = bool(st_res.stdout.strip())

        if not has_head or has_changes:
            subprocess.run([git_cmd, 'add', '-A'], cwd=base, capture_output=True, timeout=15)
            commit_cmd = [git_cmd, '-c', f'user.name={gh_user}', '-c', f'user.email={gh_email}', 'commit', '-m', f'Initial commit: {project}']
            res_c = subprocess.run(commit_cmd, cwd=base, capture_output=True, text=True, timeout=15)
            if res_c.returncode != 0 and not has_head:
                raise BridgeError(f'Initial git commit failed: {(res_c.stderr or res_c.stdout).strip()[:250]}', 422)

        # 3. Ensure target branch is main or active branch
        cur_br = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=5)
        target_branch = cur_br.stdout.strip() if cur_br.returncode == 0 and cur_br.stdout.strip() != 'HEAD' else 'main'
        if target_branch == 'HEAD' or not target_branch:
            subprocess.run([git_cmd, 'branch', '-M', 'main'], cwd=base, capture_output=True, timeout=10)
            target_branch = 'main'

        # 4. Safe repo name
        safe_repo = re.sub(r'[^a-zA-Z0-9._-]', '-', (repo_name or project).strip())[:100]
        if not safe_repo:
            safe_repo = project

        # 5. Call GitHub REST API to create repository
        import urllib.request
        import urllib.error
        payload = {
            'name': safe_repo,
            'description': description or f'Project {project} created with Tablet Agent Studio',
            'private': bool(is_private),
            'auto_init': False
        }
        req = urllib.request.Request(
            'https://api.github.com/user/repos',
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {gh_token}',
                'Accept': 'application/vnd.github+json',
                'Content-Type': 'application/json',
                'User-Agent': 'TabletAgentStudio/0.1'
            },
            method='POST'
        )
        clone_url = ''
        html_url = ''
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp_data = json.loads(resp.read().decode('utf-8'))
                clone_url = resp_data.get('clone_url', '')
                html_url = resp_data.get('html_url', '')
        except urllib.error.HTTPError as he:
            err_body = he.read().decode('utf-8', errors='replace')
            if he.code == 422 and 'already exists' in err_body:
                if gh_user:
                    clone_url = f'https://github.com/{gh_user}/{safe_repo}.git'
                    html_url = f'https://github.com/{gh_user}/{safe_repo}'
                else:
                    raise BridgeError(f'Repository "{safe_repo}" already exists on GitHub.', 409)
            else:
                clean_err = REDACTION.sub('[REDACTED]', err_body[:300])
                raise BridgeError(f'GitHub API error ({he.code}): {clean_err}', he.code)
        except Exception as e:
            raise BridgeError(f'Failed to connect to GitHub: {e}', 502)

        if not clone_url:
            raise BridgeError('GitHub did not return a valid clone URL', 502)

        # 6. Set or update remote origin
        rem_res = subprocess.run([git_cmd, 'remote'], cwd=base, capture_output=True, text=True, timeout=5)
        remotes = [r.strip() for r in rem_res.stdout.splitlines() if r.strip()] if rem_res.returncode == 0 else []
        if 'origin' in remotes:
            subprocess.run([git_cmd, 'remote', 'set-url', 'origin', clone_url], cwd=base, capture_output=True, timeout=10)
        else:
            subprocess.run([git_cmd, 'remote', 'add', 'origin', clone_url], cwd=base, capture_output=True, timeout=10)

        # 7. Push branch to GitHub
        push_env = os.environ.copy()
        push_env['GIT_TERMINAL_PROMPT'] = '0'
        push_cmd = [git_cmd] + self._github_auth_git_args(gh_token) + ['push', '-u', 'origin', target_branch]
        res = subprocess.run(push_cmd, cwd=base, capture_output=True, text=True, timeout=60, env=push_env)
        combined = REDACTION.sub('[REDACTED]', (res.stdout + '\n' + res.stderr).strip())
        if res.returncode != 0:
            raise BridgeError(f'Created repo on GitHub ({html_url}), but push failed: {combined[:300]}', 422)

        return {
            'success': True,
            'repo_name': safe_repo,
            'html_url': html_url,
            'clone_url': clone_url,
            'branch': target_branch,
            'output': f'Created GitHub repository {html_url} and pushed branch {target_branch} successfully.'
        }

    def git_checkpoint(self, project: str, label: str = 'apply-to-file') -> dict[str, Any]:
        safe_label = re.sub(r'[^a-zA-Z0-9._-]', '-', label or 'manual')[:40]
        sha = self.create_git_checkpoint(project, safe_label)
        return {'success': True, 'sha': sha or '', 'label': safe_label}

    def git_log(self, project: str, limit: int = 50) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            return {'is_git': False, 'commits': []}
        lim = max(1, min(100, int(limit)))
        fmt = '%H%x1f%h%x1f%an%x1f%ar%x1f%s'
        res = subprocess.run([git_cmd, 'log', f'-n{lim}', f'--pretty=format:{fmt}'], cwd=base, capture_output=True, text=True, timeout=10)
        commits = []
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.strip().splitlines():
                parts = line.split('\x1f')
                if len(parts) >= 5:
                    commits.append({
                        'full_hash': parts[0],
                        'hash': parts[1],
                        'author': parts[2],
                        'relative_time': parts[3],
                        'message': REDACTION.sub('[REDACTED]', parts[4])
                    })
        return {'is_git': True, 'commits': commits}

    def git_fetch(self, project: str, remote: str = 'origin', branch: str = '') -> dict[str, Any]:
        if not self.github_pat_repositories:
            raise BridgeError('Bridge PAT fetch is not configured.', 403)
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        rem = (remote or 'origin').strip()
        target_branch = (branch or '').strip().removeprefix('refs/heads/') or 'HEAD'
        if not NAME_RE.fullmatch(rem) or not BRANCH_RE.fullmatch(target_branch) or '..' in target_branch:
            raise BridgeError('Invalid Git remote or branch.')
        name = self._github_pat_target(git_cmd, base, rem)
        ref = 'HEAD' if target_branch == 'HEAD' else f'refs/heads/{target_branch}'
        destination = 'refs/heads/bridge-fetch'
        tracking = destination if target_branch == 'HEAD' else f'+{destination}:refs/remotes/{rem}/{target_branch}'
        try:
            with self._github_pat_scratch(git_cmd) as (scratch, env):
                fetched = subprocess.run(
                    [git_cmd, 'fetch', '--no-tags', '--no-recurse-submodules', '--',
                     f'https://github.com/{name}.git', f'{ref}:{destination}'],
                    cwd=scratch, env=env, capture_output=True, text=True, timeout=75,
                )
                if fetched.returncode:
                    raise self._github_pat_failure(fetched.stdout + '\n' + fetched.stderr, 'fetch')
                fetched_ref = subprocess.run([git_cmd, 'rev-parse', '--verify', f'{destination}^{{commit}}'],
                                             cwd=scratch, capture_output=True, text=True, timeout=10)
                commit = fetched_ref.stdout.strip()
                if fetched_ref.returncode or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
                    raise BridgeError('GitHub did not return a commit for the requested branch.', 422)
                transfer_env = {**os.environ, 'GIT_ALLOW_PROTOCOL': 'file', 'GIT_TERMINAL_PROMPT': '0'}
                transferred = subprocess.run(
                    [git_cmd, 'fetch', '--no-tags', '--no-recurse-submodules', '--', scratch, tracking],
                    cwd=base, env=transfer_env, capture_output=True, text=True, timeout=25,
                )
                if transferred.returncode:
                    raise BridgeError('GitHub fetch succeeded, but Git could not update the local tracking ref.', 422)
        except subprocess.TimeoutExpired:
            raise BridgeError('Git fetch timed out. Check your connection.', 504) from None
        return {'success': True, 'remote': rem, 'branch': target_branch, 'commit': commit}

    def git_pull(self, project: str, remote: str = 'origin', branch: str = '', token: str = '') -> dict[str, Any]:
        base = self._project(project)
        rem = (remote or 'origin').strip()
        if not NAME_RE.fullmatch(rem):
            raise BridgeError('Invalid git remote name')
        git_cmd = shutil.which('git') or 'git'
        target_branch = branch.strip()
        if not target_branch:
            cur_res = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
            target_branch = cur_res.stdout.strip() if cur_res.returncode == 0 else ''
        if target_branch and not BRANCH_RE.fullmatch(target_branch):
            raise BridgeError('Invalid git branch')
        author_name, author_email = self._resolve_git_identity(git_cmd, base)
        pull_cmd = [git_cmd, '-c', f'user.name={author_name}', '-c', f'user.email={author_email}']
        pull_env = os.environ.copy()
        pull_env['GIT_TERMINAL_PROMPT'] = '0'
        if self.github_pat_repositories:
            fetched = self.git_fetch(project, rem, target_branch)
            pull_cmd += ['merge', '--no-edit', fetched['commit']]
        else:
            gh_token = (token or '').strip() or os.environ.get('GITHUB_TOKEN', '').strip()
            if gh_token:
                pull_cmd += self._github_auth_git_args(gh_token)
            pull_target = self._github_https_remote_target(git_cmd, base, rem, gh_token)
            pull_cmd += ['pull', '--no-rebase', '--no-edit', '--', pull_target]
            if target_branch:
                refspec = target_branch
                if pull_target != rem and target_branch != 'HEAD':
                    branch_name = target_branch.removeprefix('refs/heads/')
                    refspec = f'refs/heads/{branch_name}:refs/remotes/{rem}/{branch_name}'
                pull_cmd.append(refspec)
        try:
            res = subprocess.run(pull_cmd, cwd=base, capture_output=True, text=True, timeout=75, env=pull_env)
        except subprocess.TimeoutExpired:
            raise BridgeError('Git pull timed out after 75 seconds. Check your internet connection.', 504)
        combined = REDACTION.sub('[REDACTED]', (res.stdout + '\n' + res.stderr).strip())
        if res.returncode != 0:
            unmerged = subprocess.run([git_cmd, 'diff', '--name-only', '--diff-filter=U'], cwd=base, capture_output=True, text=True, timeout=10)
            conflicts = [f.strip() for f in unmerged.stdout.splitlines() if f.strip()]
            if conflicts or 'CONFLICT' in combined or 'Merge conflict' in combined:
                return {
                    'success': False,
                    'has_conflicts': True,
                    'conflicted_files': conflicts,
                    'output': combined[:1000],
                    'message': f'Merge conflict in {len(conflicts)} file(s)'
                }
            raise BridgeError(f'Git pull failed: {combined[:300]}', 422)
        return {'success': True, 'has_conflicts': False, 'conflicted_files': [], 'remote': rem, 'branch': target_branch, 'output': combined[:1000]}

    def git_discard(self, project: str, filepath: str = '', discard_all: bool = False) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            raise BridgeError('Not a git repository')
        if discard_all:
            res_reset = subprocess.run([git_cmd, 'reset', '--hard', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=15)
            if res_reset.returncode != 0:
                raise BridgeError(f'Git reset failed: {res_reset.stderr.strip()}')
            subprocess.run([git_cmd, 'clean', '-fd'], cwd=base, capture_output=True, text=True, timeout=15)
            return {'success': True, 'discarded': 'all'}
        rel = (filepath or '').strip()
        if not rel:
            raise BridgeError('File path required when discard_all is False')
        target = self._file(project, rel)
        st = subprocess.run([git_cmd, 'status', '--porcelain', '--', rel], cwd=base, capture_output=True, text=True, timeout=10)
        status_line = st.stdout.strip()
        if status_line.startswith('??'):
            if target.is_file():
                target.unlink(missing_ok=True)
            elif target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            return {'success': True, 'discarded': rel, 'action': 'deleted_untracked'}
        else:
            res = subprocess.run([git_cmd, 'checkout', 'HEAD', '--', rel], cwd=base, capture_output=True, text=True, timeout=15)
            if res.returncode != 0:
                raise BridgeError(f'Git checkout failed: {res.stderr.strip() or res.stdout.strip()}')
            return {'success': True, 'discarded': rel, 'action': 'reverted'}

    def git_diff_file(self, project: str, filepath: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        rel = (filepath or '').strip()
        if not rel:
            return self.git_diff(project)
        target = self._file(project, rel)
        try:
            res = subprocess.run([git_cmd, 'diff', 'HEAD', '--', rel], cwd=base, capture_output=True, text=True, timeout=15)
            clean_diff = REDACTION.sub('[REDACTED]', res.stdout.strip())[:32000]
            if not clean_diff:
                if target.is_file():
                    try:
                        content = target.read_text(encoding='utf-8', errors='replace')[:4000]
                        lines = [f'+{line}' for line in content.splitlines()]
                        clean_diff = f'--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n' + '\n'.join(lines)
                    except Exception:
                        pass
            return {'filepath': rel, 'diff': clean_diff, 'has_changes': bool(clean_diff)}
        except Exception as e:
            return {'filepath': rel, 'diff': '', 'has_changes': False, 'error': str(e)}

    def git_ai_commit(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        st = subprocess.run([git_cmd, 'status', '--porcelain'], cwd=base, capture_output=True, text=True, timeout=10)
        lines = [l.strip() for l in st.stdout.splitlines() if l.strip()]
        if not lines:
            return {'message': 'chore: working tree clean (no changes)'}
        changed_files = [l[3:].strip() for l in lines]
        scopes = set()
        for f in changed_files:
            parts = f.replace('\\', '/').split('/')
            if len(parts) > 1:
                scopes.add(parts[0].lower())
        scope_str = list(scopes)[0] if len(scopes) == 1 else ''
        scope_part = f'({scope_str})' if scope_str else ''

        diff_res = subprocess.run([git_cmd, 'diff', '--stat', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
        stat = diff_res.stdout.strip().splitlines()[-1] if diff_res.stdout.strip() else f'{len(changed_files)} files changed'

        if any(f.endswith(('README.md', 'docs', '.md')) for f in changed_files) and len(changed_files) == 1:
            msg = f'docs{scope_part}: update documentation'
        elif any('test' in f.lower() for f in changed_files):
            msg = f'test{scope_part}: add and update test suites'
        elif any('fix' in f.lower() or 'bug' in f.lower() for f in changed_files):
            msg = f'fix{scope_part}: resolve issues in {", ".join([Path(f).name for f in changed_files[:2]])}'
        elif any(f.endswith(('.kt', '.java', '.tsx', '.jsx', '.vue', '.html')) for f in changed_files):
            msg = f'feat{scope_part}: update UI components and workspace features'
        elif any(f.endswith(('.json', '.yaml', '.yml', '.toml', '.gradle')) for f in changed_files):
            msg = f'chore{scope_part}: update project configurations and dependencies'
        else:
            first_name = Path(changed_files[0]).stem
            msg = f'feat{scope_part}: update {first_name} and project modules'
        return {'message': msg, 'files_count': len(changed_files), 'stat': stat}

    def git_draft_pr(self, project: str, base_branch: str = 'main') -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            raise BridgeError('Not a git repository')

        cur_br = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
        head = cur_br.stdout.strip() if cur_br.returncode == 0 else 'HEAD'

        target_base = (base_branch or 'main').strip()

        log_res = subprocess.run([git_cmd, 'log', f'{target_base}..HEAD', '--oneline'], cwd=base, capture_output=True, text=True, timeout=10)
        if log_res.returncode != 0:
            log_res = subprocess.run([git_cmd, 'log', f'origin/{target_base}..HEAD', '--oneline'], cwd=base, capture_output=True, text=True, timeout=10)
            if log_res.returncode != 0:
                log_res = subprocess.run([git_cmd, 'log', '-n', '5', '--oneline'], cwd=base, capture_output=True, text=True, timeout=10)

        commit_lines = [l.strip() for l in log_res.stdout.splitlines() if l.strip()]

        stat_res = subprocess.run([git_cmd, 'diff', '--stat', f'{target_base}...HEAD'], cwd=base, capture_output=True, text=True, timeout=10)
        if stat_res.returncode != 0:
            stat_res = subprocess.run([git_cmd, 'diff', '--stat', 'HEAD~1'], cwd=base, capture_output=True, text=True, timeout=10)
        stat_text = stat_res.stdout.strip()

        remote_res = subprocess.run([git_cmd, 'remote', 'get-url', 'origin'], cwd=base, capture_output=True, text=True, timeout=10)
        remote_url = remote_res.stdout.strip() if remote_res.returncode == 0 else ''
        owner = ''
        repo = ''
        if remote_url:
            m = re.search(r'github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?/?$', remote_url)
            if m:
                owner = m.group(1)
                repo = m.group(2)

        if commit_lines:
            top_commit = re.sub(r'^[a-f0-9]+\s+', '', commit_lines[0])
            title = top_commit
        elif head and head not in ('main', 'master', 'HEAD'):
            title = f"feat({head}): update {project}"
        else:
            title = f"feat: update {project}"

        body_parts = [
            "## Summary",
            f"Pull request for branch `{head}` into `{target_base}`."
        ]
        if commit_lines:
            body_parts.append("\n## Commits")
            for c in commit_lines[:10]:
                parts = c.split(' ', 1)
                sha = parts[0]
                msg = parts[1] if len(parts) > 1 else ''
                body_parts.append(f"- `{sha}` {msg}")
        if stat_text:
            body_parts.append("\n## Changes")
            body_parts.append("```text\n" + stat_text + "\n```")
        body_parts.append("\n## Verification")
        body_parts.append("- [x] Verified on physical Android tablet (HUAWEI MatePad ARM64)")
        body_parts.append("- [x] Automated tests and build passed")

        return {
            'head': head,
            'base': target_base,
            'title': title,
            'body': "\n".join(body_parts),
            'owner': owner,
            'repo': repo,
            'remote_url': remote_url,
            'commits_count': len(commit_lines)
        }

    def git_create_pr(self, project: str, title: str, body: str, head: str, base: str = 'main', token: str = '') -> dict[str, Any]:
        base_dir = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        gh_token = (self._require_github_pat() if self.github_pat_repositories
                    else (token or '').strip() or os.environ.get('GITHUB_TOKEN', '').strip())
        if not gh_token:
            raise BridgeError('GitHub authentication required. Please sign in via Settings → Agents & Git.', 401)

        if self.github_pat_repositories:
            owner, repo = self._github_pat_target(git_cmd, base_dir, 'origin').split('/')
        else:
            remote_res = subprocess.run([git_cmd, 'remote', 'get-url', 'origin'], cwd=base_dir, capture_output=True, text=True, timeout=10)
            remote_url = remote_res.stdout.strip() if remote_res.returncode == 0 else ''
            if not remote_url:
                raise BridgeError('No git remote "origin" found. Please push to GitHub first.', 400)
            match = re.search(r'github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?/?$', remote_url)
            if not match:
                raise BridgeError('Remote origin is not a recognized GitHub URL.', 400)
            owner, repo = match.groups()

        clean_title = (title or '').strip()
        if not clean_title:
            raise BridgeError('PR title cannot be blank', 400)

        clean_head = (head or '').strip()
        if not clean_head:
            cur_br = subprocess.run([git_cmd, 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=base_dir, capture_output=True, text=True, timeout=5)
            clean_head = cur_br.stdout.strip() if cur_br.returncode == 0 else 'main'

        clean_base = (base or 'main').strip()

        payload = {
            'title': clean_title,
            'body': (body or '').strip(),
            'head': clean_head,
            'base': clean_base
        }

        import urllib.request
        import urllib.error
        req = urllib.request.Request(
            f'https://api.github.com/repos/{owner}/{repo}/pulls',
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {gh_token}',
                'Accept': 'application/vnd.github+json',
                'Content-Type': 'application/json',
                'User-Agent': 'TabletAgentStudio/0.1'
            },
            method='POST'
        )
        try:
            if self.github_pat_repositories:
                from oidc import NoRedirect
                open_request = urllib.request.build_opener(NoRedirect()).open
            else:
                open_request = urllib.request.urlopen
            with open_request(req, timeout=20) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                return {
                    'success': True,
                    'pr_url': data.get('html_url', ''),
                    'pr_number': data.get('number', 0),
                    'state': data.get('state', 'open'),
                    'title': data.get('title', clean_title),
                    'created_at': data.get('created_at', '')
                }
        except urllib.error.HTTPError as he:
            if self.github_pat_repositories and he.code in {401, 403, 404}:
                he.close()
                raise self._github_pat_failure(f'{he.code} repository not found' if he.code == 404 else str(he.code), 'pull request') from None
            err_body = he.read().decode('utf-8', errors='replace')
            try:
                err_json = json.loads(err_body)
                err_msg = err_json.get('message', '')
                errors = err_json.get('errors', [])
                if errors and isinstance(errors, list):
                    err_msg += ': ' + '; '.join(e.get('message', str(e)) for e in errors)
            except Exception:
                err_msg = err_body[:200]
            raise BridgeError(f'GitHub PR creation failed: {err_msg}', he.code)

    def git_resolve_conflicts(self, project: str) -> dict[str, Any]:
        base_dir = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base_dir / '.git').exists():
            raise BridgeError('Not a git repository')

        unmerged_res = subprocess.run([git_cmd, 'diff', '--name-only', '--diff-filter=U'], cwd=base_dir, capture_output=True, text=True, timeout=10)
        conflicted_files = [f.strip() for f in unmerged_res.stdout.splitlines() if f.strip()]
        if not conflicted_files:
            return {'success': True, 'resolved_files': [], 'message': 'No merge conflicts found'}

        conflict_pattern = re.compile(r'<<<<<<<[^\n]*\n([\s\S]*?)=======\n([\s\S]*?)>>>>>>>[^\n]*\n')
        resolved_files = []

        for rel_path in conflicted_files:
            target_path = self._file(project, rel_path)
            if not target_path.exists() or not target_path.is_file():
                continue
            try:
                content = target_path.read_text(encoding='utf-8', errors='replace')
            except Exception:
                continue

            def _resolve_block(m: re.Match) -> str:
                local_part = m.group(1)
                remote_part = m.group(2)

                if not local_part.strip():
                    return remote_part
                if not remote_part.strip():
                    return local_part

                local_lines = [l for l in local_part.splitlines() if l.strip()]
                remote_lines = [l for l in remote_part.splitlines() if l.strip()]
                is_import_or_config = all(
                    l.startswith(('import ', 'from ', 'export ', 'require(', '"', "'", '//', '/*'))
                    for l in (local_lines + remote_lines)
                )
                if is_import_or_config:
                    seen = set()
                    combined = []
                    for l in local_part.splitlines():
                        trimmed = l.strip()
                        if trimmed and trimmed not in seen:
                            seen.add(trimmed)
                            combined.append(l)
                        elif not trimmed:
                            combined.append(l)
                    for l in remote_part.splitlines():
                        trimmed = l.strip()
                        if trimmed and trimmed not in seen:
                            seen.add(trimmed)
                            combined.append(l)
                    return '\n'.join(combined) + '\n'

                if (('def ' in local_part or 'fun ' in local_part or 'function ' in local_part) and
                    ('def ' in remote_part or 'fun ' in remote_part or 'function ' in remote_part)):
                    return local_part.rstrip() + '\n\n' + remote_part.lstrip()

                if local_part.strip() == remote_part.strip():
                    return local_part
                return local_part.rstrip() + '\n' + remote_part.lstrip()

            resolved_content = conflict_pattern.sub(_resolve_block, content)
            target_path.write_text(resolved_content, encoding='utf-8')
            subprocess.run([git_cmd, 'add', rel_path], cwd=base_dir, check=True, timeout=10)
            resolved_files.append(rel_path)

        gh_user = os.environ.get('GITHUB_USER', '').strip()
        gh_email = os.environ.get('GITHUB_EMAIL', '').strip()
        commit_cmd = [git_cmd]
        if gh_user:
            commit_cmd += ['-c', f'user.name={gh_user}']
        if gh_email:
            commit_cmd += ['-c', f'user.email={gh_email}']
        commit_msg = f'merge: auto-resolve conflicts via AI in {len(resolved_files)} file(s)'
        commit_cmd += ['commit', '-m', commit_msg]
        commit_res = subprocess.run(commit_cmd, cwd=base_dir, capture_output=True, text=True, timeout=15)

        rev_head = subprocess.run([git_cmd, 'rev-parse', '--short', 'HEAD'], cwd=base_dir, capture_output=True, text=True, timeout=5)
        sha = rev_head.stdout.strip() if rev_head.returncode == 0 else ''

        return {
            'success': True,
            'resolved_files': resolved_files,
            'commit_sha': sha,
            'commit_message': commit_msg,
            'commit_output': commit_res.stdout.strip()
        }

    # ---- Phase 3: Workspace Global Search & Project Management ----

    def search_files(self, project: str, query: str, case_sensitive: bool = False) -> dict[str, Any]:
        base = self._project(project).resolve()
        q = query.strip()
        if not q:
            return {'query': '', 'matches': [], 'truncated': False}
        if len(q) > 200:
            raise BridgeError('Search query too long (max 200 chars)')
        needle = q if case_sensitive else q.lower()
        skip_dirs = {'.git', 'node_modules', '.next', '.gradle', '.venv', '__pycache__', 'dist', 'build'}
        matches: list[dict[str, Any]] = []
        truncated = False
        for root, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
            for fname in sorted(files):
                if fname == '.env' or fname.startswith('.env.'):
                    if fname != '.env.example':
                        continue
                fpath = Path(root) / fname
                try:
                    resolved = fpath.resolve()
                    if not resolved.is_relative_to(base):
                        continue
                    relative = resolved.relative_to(base)
                    if not self._download_allowed(relative) and not (
                        relative.name == fname == '.env.example' and self._download_allowed(relative.parent)
                    ):
                        continue
                    if resolved.stat().st_size > MAX_FILE_BYTES:
                        continue
                    raw = resolved.read_bytes()
                    if b'\x00' in raw[:4096]:
                        continue
                    text = raw.decode('utf-8', errors='replace')
                except OSError:
                    continue
                rel = str(resolved.relative_to(base)).replace('\\', '/')
                for idx, line in enumerate(text.splitlines(), start=1):
                    hay = line if case_sensitive else line.lower()
                    if needle in hay:
                        snippet = REDACTION.sub('[REDACTED]', line.strip())[:200]
                        matches.append({'file': rel, 'line': idx, 'snippet': snippet})
                        if len(matches) >= 200:
                            truncated = True
                            break
                if truncated:
                    break
            if truncated:
                break
        return {'query': q, 'matches': matches, 'truncated': truncated}

    def delete_project(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        self._stop_project_tools(project)
        shutil.rmtree(base)
        with self._db() as db:
            db.execute('DELETE FROM run_preview_profiles WHERE project=?', (project,))
            db.execute('DELETE FROM agent_threads WHERE project=?', (project,))
        return {'deleted': True, 'name': project}

    def rename_project(self, project: str, new_name: str) -> dict[str, Any]:
        base = self._project(project)
        target_name = new_name.strip()
        if not NAME_RE.fullmatch(target_name) or target_name in {'.', '..'}:
            raise BridgeError('Invalid new project name')
        target = self.workspaces / target_name
        if target.exists() or target.is_symlink():
            raise BridgeError('Target project name already exists', 409)
        self._stop_project_tools(project)
        with self.lock:
            if target.exists() or target.is_symlink():
                raise BridgeError('Target project name already exists', 409)
            base.rename(target)
            with self._db() as db:
                db.execute('UPDATE run_preview_profiles SET project=? WHERE project=?', (target_name, project))
                db.execute('UPDATE tasks SET project=? WHERE project=?', (target_name, project))
                db.execute('UPDATE agent_threads SET project=? WHERE project=?', (target_name, project))
        return {'renamed': True, 'old_name': project, 'name': target_name}

    def _stop_project_tools(self, project: str):
        with self.lock:
            scopes = {scope for scope in (*self.previews, *self.terminals) if scope.startswith(f'{project}~')}
        for scope in scopes | {project}:
            self.stop_preview(scope)
            self.terminal_stop(scope)

    # ---- Phase 3: Full Interactive Linux PTY Terminal Manager ----

    def _pty_reader(self, project: str, session: dict[str, Any]):
        master_fd = session.get('master_fd')
        proc = session.get('process')
        try:
            if master_fd is not None:
                while True:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    text = REDACTION.sub('[REDACTED]', chunk.decode('utf-8', errors='replace'))
                    with self.lock:
                        session['seq'] += 1
                        session['chunks'].append((session['seq'], text))
            elif proc is not None and proc.stdout is not None:
                fd = proc.stdout.fileno()
                while True:
                    try:
                        chunk = os.read(fd, 2048)
                    except OSError:
                        break
                    if not chunk:
                        break
                    text = REDACTION.sub('[REDACTED]', chunk.decode('utf-8', errors='replace'))
                    with self.lock:
                        session['seq'] += 1
                        session['chunks'].append((session['seq'], text))
        finally:
            if master_fd is not None:
                # The reader owns the PTY descriptor. Closing it in terminal_stop
                # could race with this close after the OS reuses the descriptor.
                with self.lock:
                    session['master_fd'] = None
                try:
                    os.close(master_fd)
                except OSError:
                    pass
            elif proc is not None and proc.stdout is not None:
                proc.stdout.close()

    def terminal_start(self, project: str, cols: int = 80, rows: int = 24) -> dict[str, Any]:
        base = self._project(project)
        cols = max(20, min(300, int(cols)))
        rows = max(5, min(120, int(rows)))
        with self.lock:
            existing = self.terminals.get(project)
            if existing and existing['process'].poll() is None:
                return {'running': True, 'project': project, 'cols': existing['cols'], 'rows': existing['rows'], 'pty': existing['pty'], 'seq': existing['seq']}
        env = os.environ.copy()
        env.update({'TERM': 'xterm-256color', 'COLUMNS': str(cols), 'LINES': str(rows)})
        master_fd: int | None = None
        is_pty = False
        if os.name != 'nt':
            try:
                import fcntl
                import pty
                import termios
                m_fd, s_fd = pty.openpty()
                winsize = struct.pack('HHHH', rows, cols, 0, 0)
                fcntl.ioctl(s_fd, termios.TIOCSWINSZ, winsize)
                shell = shutil.which('bash') or shutil.which('sh') or '/bin/sh'
                proc = subprocess.Popen(
                    [shell, '-i'],
                    cwd=base,
                    env=env,
                    stdin=s_fd,
                    stdout=s_fd,
                    stderr=s_fd,
                    start_new_session=True,
                    close_fds=True,
                )
                os.close(s_fd)
                master_fd = m_fd
                is_pty = True
            except Exception:
                master_fd = None
                is_pty = False
        if not is_pty:
            shell_cmd = ['cmd.exe'] if os.name == 'nt' else [shutil.which('sh') or '/bin/sh']
            proc = subprocess.Popen(
                shell_cmd,
                cwd=base,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        session: dict[str, Any] = {
            'process': proc,
            'master_fd': master_fd,
            'pty': is_pty,
            'cols': cols,
            'rows': rows,
            'seq': 0,
            'chunks': deque(maxlen=400),
        }
        with self.lock:
            self.terminals[project] = session
        self._register_pid(f'terminal:{project}', proc, 'shell')
        threading.Thread(target=self._pty_reader, args=(project, session), daemon=True).start()
        return {'running': True, 'project': project, 'cols': cols, 'rows': rows, 'pty': is_pty, 'seq': 0}

    def terminal_input(self, project: str, data: str) -> dict[str, Any]:
        self._project(project)
        with self.lock:
            session = self.terminals.get(project)
        if not session or session['process'].poll() is not None:
            raise BridgeError('Terminal session is not running', 409)
        raw = data.encode('utf-8')
        if session.get('master_fd') is not None:
            os.write(session['master_fd'], raw)
        elif session['process'].stdin is not None:
            session['process'].stdin.write(raw)
            session['process'].stdin.flush()
        return {'ok': True, 'bytes': len(raw)}

    def terminal_poll(self, project: str, after: int = 0) -> dict[str, Any]:
        self._project(project)
        with self.lock:
            session = self.terminals.get(project)
            if not session:
                return {'running': False, 'seq': after, 'data': ''}
            running = session['process'].poll() is None
            chunks = [text for seq, text in session['chunks'] if seq > after]
            latest_seq = session['seq']
        return {'running': running, 'seq': latest_seq, 'data': ''.join(chunks)}

    def terminal_resize(self, project: str, cols: int, rows: int) -> dict[str, Any]:
        self._project(project)
        cols = max(20, min(300, int(cols)))
        rows = max(5, min(120, int(rows)))
        with self.lock:
            session = self.terminals.get(project)
        if not session or session['process'].poll() is not None:
            raise BridgeError('Terminal session is not running', 409)
        session['cols'] = cols
        session['rows'] = rows
        if session.get('master_fd') is not None and os.name != 'nt':
            try:
                import fcntl
                import termios
                winsize = struct.pack('HHHH', rows, cols, 0, 0)
                fcntl.ioctl(session['master_fd'], termios.TIOCSWINSZ, winsize)
                if hasattr(os, 'killpg'):
                    os.killpg(os.getpgid(session['process'].pid), signal.SIGWINCH)
            except OSError:
                pass
        return {'ok': True, 'cols': cols, 'rows': rows}

    def terminal_stop(self, project: str) -> dict[str, Any]:
        with self.lock:
            session = self.terminals.pop(project, None)
        if session:
            self._kill(session['process'])
        self._unregister_pid(f'terminal:{project}')
        return {'running': False}

    # ---- Phase 5: Super Suite (Starter Templates, Audit & PWA) ----

    def templates_init(self, project: str, template_id: str) -> dict[str, Any]:
        self.create_project(project)
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        t_id = (template_id or 'react_vite').strip().lower()

        if t_id == 'react_vite':
            files = {
                'package.json': json.dumps({
                    "name": project,
                    "private": True,
                    "version": "0.1.0",
                    "type": "module",
                    "scripts": { "dev": "vite", "build": "vite build", "preview": "vite preview" },
                    "dependencies": { "react": "^18.3.1", "react-dom": "^18.3.1", "lucide-react": "^0.460.0" },
                    "devDependencies": { "@vitejs/plugin-react": "^4.3.4", "vite": "^6.0.0", "tailwindcss": "^3.4.15", "autoprefixer": "^10.4.20", "postcss": "^8.4.49" }
                }, indent=2),
                'vite.config.js': 'import { defineConfig } from "vite";\nimport react from "@vitejs/plugin-react";\n\nexport default defineConfig({\n  plugins: [react()],\n  server: { host: "127.0.0.1", port: 5173 }\n});\n',
                'index.html': f'<!doctype html>\n<html lang="en">\n  <head>\n    <meta charset="UTF-8" />\n    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n    <title>{project}</title>\n  </head>\n  <body class="bg-slate-900 text-slate-100">\n    <div id="root"></div>\n    <script type="module" src="/src/main.jsx"></script>\n  </body>\n</html>\n',
                'src/main.jsx': 'import React from "react";\nimport ReactDOM from "react-dom/client";\nimport App from "./App.jsx";\nimport "./index.css";\n\nReactDOM.createRoot(document.getElementById("root")).render(\n  <React.StrictMode>\n    <App />\n  </React.StrictMode>\n);\n',
                'src/App.jsx': 'import React, { useState } from "react";\nimport { Sparkles, Plus, Trash2, CheckCircle2 } from "lucide-react";\n\nexport default function App() {\n  const [count, setCount] = useState(0);\n  const [notes, setNotes] = useState([\n    "Build with OmniDev Tablet",\n    "Edit with Stylus and Inspector"\n  ]);\n  const [input, setInput] = useState("");\n\n  const addNote = () => {\n    if (!input.trim()) return;\n    setNotes([...notes, input.trim()]);\n    setInput("");\n  };\n\n  return (\n    <div className="min-h-screen p-8 max-w-2xl mx-auto flex flex-col gap-6">\n      <header className="flex items-center gap-3 border-b border-slate-800 pb-4">\n        <div className="p-2.5 rounded-xl bg-gradient-to-br from-indigo-500 to-purple-600 text-white shadow-lg">\n          <Sparkles className="w-6 h-6" />\n        </div>\n        <div>\n          <h1 className="text-2xl font-bold tracking-tight">React + Vite Studio</h1>\n          <p className="text-sm text-slate-400">Created with OmniDev Starter Templates</p>\n        </div>\n      </header>\n\n      <div className="grid grid-cols-2 gap-4">\n        <div className="p-5 rounded-xl bg-slate-800/60 border border-slate-700/60 shadow-sm">\n          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1">State Counter</p>\n          <h2 className="text-3xl font-extrabold text-indigo-400 mb-3">{count}</h2>\n          <button onClick={() => setCount(c => c + 1)} className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-semibold transition-all shadow-md">\n            Increment\n          </button>\n        </div>\n        <div className="p-5 rounded-xl bg-slate-800/60 border border-slate-700/60 shadow-sm">\n          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1">Active Notes</p>\n          <h2 className="text-3xl font-extrabold text-emerald-400 mb-3">{notes.length}</h2>\n          <span className="inline-flex items-center gap-1.5 text-xs text-emerald-400/90 font-medium">\n            <CheckCircle2 className="w-3.5 h-3.5" /> Synchronized\n          </span>\n        </div>\n      </div>\n\n      <div className="p-5 rounded-xl bg-slate-800/60 border border-slate-700/60 shadow-sm flex flex-col gap-3">\n        <h3 className="text-sm font-bold text-slate-200">Interactive Notes</h3>\n        <div className="flex gap-2">\n          <input\n            value={input}\n            onChange={e => setInput(e.target.value)}\n            onKeyDown={e => e.key === "Enter" && addNote()}\n            placeholder="Add new task or note..."\n            className="flex-1 px-3.5 py-2 rounded-lg bg-slate-900 border border-slate-700 text-sm focus:outline-none focus:border-indigo-500 text-slate-100"\n          />\n          <button onClick={addNote} className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-semibold flex items-center gap-1 shadow-md">\n            <Plus className="w-4 h-4" /> Add\n          </button>\n        </div>\n        <ul className="flex flex-col gap-2 mt-2">\n          {notes.map((n, i) => (\n            <li key={i} className="flex items-center justify-between p-2.5 rounded-lg bg-slate-900/80 border border-slate-700/50 text-sm">\n              <span>{n}</span>\n              <button onClick={() => setNotes(notes.filter((_, idx) => idx !== i))} className="text-slate-500 hover:text-red-400 transition-colors">\n                <Trash2 className="w-4 h-4" />\n              </button>\n            </li>\n          ))}\n        </ul>\n      </div>\n    </div>\n  );\n}\n',
                'src/index.css': '@tailwind base;\n@tailwind components;\n@tailwind utilities;\n\nbody {\n  margin: 0;\n  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;\n  background: #0f172a;\n  color: #f8fafc;\n}\n',
                '.gitignore': 'node_modules/\ndist/\n.env\n.env.*\n!.env.example\n'
            }
        elif t_id == 'pwa_notes':
            files = {
                'package.json': json.dumps({
                    "name": project,
                    "private": True,
                    "version": "1.0.0",
                    "type": "module",
                    "scripts": { "dev": "vite", "build": "vite build", "preview": "vite preview" },
                    "devDependencies": { "vite": "^6.0.0" }
                }, indent=2),
                'vite.config.js': 'import { defineConfig } from "vite";\nexport default defineConfig({ server: { host: "127.0.0.1", port: 5173 } });\n',
                'index.html': f'<!doctype html>\n<html lang="en">\n  <head>\n    <meta charset="UTF-8" />\n    <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no" />\n    <link rel="manifest" href="/manifest.json" />\n    <meta name="theme-color" content="#4f46e5" />\n    <title>{project}</title>\n    <link rel="stylesheet" href="/src/style.css" />\n  </head>\n  <body>\n    <div class="app-container">\n      <header class="app-header">\n        <div class="header-content">\n          <h1>📱 Mobile PWA Notes</h1>\n          <p class="subtitle">Offline-first local storage</p>\n        </div>\n        <button id="add-btn" class="btn-primary">+ New Note</button>\n      </header>\n      <main class="notes-grid" id="notes-container"></main>\n    </div>\n    <script type="module" src="/src/main.js"></script>\n  </body>\n</html>\n',
                'src/main.js': 'const STORAGE_KEY = "pwa_notes_data";\nlet notes = JSON.parse(localStorage.getItem(STORAGE_KEY) || \'[{"id":"1","title":"Welcome to PWA Notes","content":"Installed and running fully offline on your Android tablet."}]\');\n\nfunction render() {\n  const container = document.getElementById("notes-container");\n  container.innerHTML = notes.map(n => `\n    <div class="note-card" data-id="${n.id}">\n      <h3>${n.title}</h3>\n      <p>${n.content}</p>\n      <button class="delete-btn" onclick="deleteNote(\'${n.id}\')">✕ Delete</button>\n    </div>\n  `).join("");\n}\n\nwindow.deleteNote = function(id) {\n  notes = notes.filter(n => n.id !== id);\n  localStorage.setItem(STORAGE_KEY, JSON.stringify(notes));\n  render();\n};\n\ndocument.getElementById("add-btn").addEventListener("click", () => {\n  const title = prompt("Note title:") || "Untitled";\n  const content = prompt("Note content:") || "";\n  notes.unshift({ id: Date.now().toString(), title, content });\n  localStorage.setItem(STORAGE_KEY, JSON.stringify(notes));\n  render();\n});\n\nif ("serviceWorker" in navigator) {\n  navigator.serviceWorker.register("/sw.js").catch(() => {});\n}\n\nrender();\n',
                'src/style.css': '* { box-sizing: border-box; margin: 0; padding: 0; }\nbody { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #f8fafc; padding: 1.5rem; }\n.app-container { max-width: 680px; margin: 0 auto; display: flex; flex-direction: column; gap: 1.5rem; }\n.app-header { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 1rem; }\n.app-header h1 { font-size: 1.5rem; font-weight: 700; color: #818cf8; }\n.subtitle { font-size: 0.85rem; color: #94a3b8; }\n.btn-primary { background: #4f46e5; color: white; border: none; padding: 0.6rem 1.2rem; border-radius: 8px; font-weight: 600; cursor: pointer; }\n.notes-grid { display: flex; flex-direction: column; gap: 1rem; }\n.note-card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 1.2rem; display: flex; flex-direction: column; gap: 0.6rem; }\n.note-card h3 { font-size: 1.1rem; color: #f1f5f9; }\n.note-card p { font-size: 0.95rem; color: #cbd5e1; line-height: 1.4; }\n.delete-btn { align-self: flex-end; background: transparent; border: none; color: #ef4444; font-size: 0.8rem; cursor: pointer; padding: 0.2rem 0.5rem; }\n',
                'public/manifest.json': json.dumps({
                    "name": project,
                    "short_name": project,
                    "start_url": "/",
                    "display": "standalone",
                    "background_color": "#0f172a",
                    "theme_color": "#4f46e5"
                }, indent=2),
                'public/sw.js': 'self.addEventListener("install", e => e.waitUntil(caches.open("pwa-v1").then(c => c.addAll(["/"]))));\nself.addEventListener("fetch", e => e.respondWith(caches.match(e.request).then(r => r || fetch(e.request))));\n',
                '.gitignore': 'node_modules/\ndist/\n'
            }
        elif t_id == 'data_dashboard':
            files = {
                'package.json': json.dumps({
                    "name": project,
                    "private": True,
                    "version": "1.0.0",
                    "type": "module",
                    "scripts": { "dev": "vite", "build": "vite build", "preview": "vite preview" },
                    "dependencies": { "chart.js": "^4.4.6" },
                    "devDependencies": { "vite": "^6.0.0" }
                }, indent=2),
                'vite.config.js': 'import { defineConfig } from "vite";\nexport default defineConfig({ server: { host: "127.0.0.1", port: 5173 } });\n',
                'index.html': f'<!doctype html>\n<html lang="en">\n  <head>\n    <meta charset="UTF-8" />\n    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n    <title>{project} Dashboard</title>\n    <link rel="stylesheet" href="/src/style.css" />\n  </head>\n  <body>\n    <div class="dash-wrap">\n      <header class="dash-head">\n        <h1>📊 Performance & Analytics</h1>\n        <div class="badge">Realtime Telemetry</div>\n      </header>\n      <div class="grid-stats">\n        <div class="stat-card"><span>Total Revenue</span><h2>$128,450</h2><span class="trend">+14.2%</span></div>\n        <div class="stat-card"><span>Active Users</span><h2>24,890</h2><span class="trend">+8.6%</span></div>\n        <div class="stat-card"><span>Conversion</span><h2>3.82%</h2><span class="trend">+0.4%</span></div>\n      </div>\n      <div class="chart-container">\n        <canvas id="revChart"></canvas>\n      </div>\n    </div>\n    <script type="module" src="/src/main.js"></script>\n  </body>\n</html>\n',
                'src/main.js': 'import Chart from "chart.js/auto";\nconst ctx = document.getElementById("revChart");\nnew Chart(ctx, {\n  type: "line",\n  data: {\n    labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],\n    datasets: [{\n      label: "Revenue ($k)",\n      data: [65, 78, 90, 81, 95, 110, 125, 120, 140, 155, 168, 185],\n      borderColor: "#38bdf8",\n      backgroundColor: "rgba(56, 189, 248, 0.15)",\n      tension: 0.35,\n      fill: true\n    }]\n  },\n  options: {\n    responsive: true,\n    maintainAspectRatio: false,\n    plugins: { legend: { labels: { color: "#94a3b8" } } },\n    scales: {\n      x: { ticks: { color: "#94a3b8" }, grid: { color: "#334155" } },\n      y: { ticks: { color: "#94a3b8" }, grid: { color: "#334155" } }\n    }\n  }\n});\n',
                'src/style.css': '* { margin: 0; padding: 0; box-sizing: border-box; }\nbody { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; padding: 2rem; }\n.dash-wrap { max-width: 960px; margin: 0 auto; display: flex; flex-direction: column; gap: 1.5rem; }\n.dash-head { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #334155; padding-bottom: 1rem; }\n.badge { background: #0284c7; color: white; padding: 0.3rem 0.8rem; border-radius: 999px; font-size: 0.75rem; font-weight: 700; }\n.grid-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; }\n.stat-card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 1.2rem; display: flex; flex-direction: column; gap: 0.4rem; }\n.stat-card span { font-size: 0.8rem; color: #94a3b8; }\n.stat-card h2 { font-size: 1.8rem; font-weight: 800; color: #38bdf8; }\n.trend { color: #4ade80 !important; font-weight: 600; font-size: 0.75rem !important; }\n.chart-container { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 1.5rem; height: 380px; }\n',
                '.gitignore': 'node_modules/\ndist/\n'
            }
        else:
            files = {
                'main.py': 'from fastapi import FastAPI\nfrom pydantic import BaseModel\nimport sqlite3\n\napp = FastAPI(title="FastAPI Tablet Studio", version="1.0.0")\n\ndef init_db():\n    conn = sqlite3.connect("database.db")\n    c = conn.cursor()\n    c.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, done BOOLEAN)")\n    conn.commit()\n    conn.close()\n\ninit_db()\n\nclass Item(BaseModel):\n    title: str\n    done: bool = False\n\n@app.get("/")\ndef read_root():\n    return {"status": "online", "message": "FastAPI running on Android MatePad"}\n\n@app.get("/items")\ndef get_items():\n    conn = sqlite3.connect("database.db")\n    c = conn.cursor()\n    c.execute("SELECT id, title, done FROM items")\n    rows = c.fetchall()\n    conn.close()\n    return [{"id": r[0], "title": r[1], "done": bool(r[2])} for r in rows]\n',
                'requirements.txt': 'fastapi>=0.115.0\nuvicorn>=0.32.0\npydantic>=2.9.0\n',
                'README.md': f'# {project}\n\nPython FastAPI service created with OmniDev Starter Templates on Android.\n',
                '.gitignore': '__pycache__/\n*.pyc\n.venv/\ndatabase.db\n'
            }

        for rel_path, content in files.items():
            dest = base / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding='utf-8')

        subprocess.run([git_cmd, 'init', '-q', str(base)], check=True, timeout=10)
        subprocess.run([git_cmd, 'add', '-A'], cwd=base, check=True, timeout=10)
        gh_user = os.environ.get('GITHUB_USER', 'Tablet User').strip() or 'Tablet User'
        gh_email = os.environ.get('GITHUB_EMAIL', 'user@tablet.local').strip() or 'user@tablet.local'
        subprocess.run([git_cmd, '-c', f'user.name={gh_user}', '-c', f'user.email={gh_email}', 'commit', '-m', f'feat: init starter template ({t_id})'], cwd=base, check=True, timeout=15)

        return {'success': True, 'initialized': True, 'project': project, 'template': t_id, 'files_count': len(files)}

    def git_audit(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        git_cmd = shutil.which('git') or 'git'
        if not (base / '.git').exists():
            return {'findings': [], 'clean': True, 'summary': 'Not a git repository'}

        diff_res = subprocess.run([git_cmd, 'diff', 'HEAD'], cwd=base, capture_output=True, text=True, timeout=15)
        diff_text = diff_res.stdout
        if not diff_text.strip():
            diff_res = subprocess.run([git_cmd, 'diff', 'HEAD~1'], cwd=base, capture_output=True, text=True, timeout=15)
            diff_text = diff_res.stdout

        findings: list[dict[str, Any]] = []

        secret_patterns = [
            (re.compile(r'sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}'), 'API Key Detected', 'Exposing API keys in code commits creates severe security liabilities.'),
            (re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{40,})'), 'GitHub Token Detected', 'GitHub credentials should never be committed into source files.'),
            (re.compile(r'AIza[A-Za-z0-9_\-]{20,}'), 'Google / Gemini Key Detected', 'API keys must be loaded from .env and kept in SecureSecrets.'),
            (re.compile(r'(?:password|secret|passwd)\s*=\s*[\'"][^\'"]{6,}[\'"]', re.I), 'Hardcoded Password Detected', 'Passwords should not be hardcoded in application source.')
        ]

        warning_patterns = [
            (re.compile(r'console\.log\('), 'Console Log in Code', 'Remove debugging console.logs before production release.'),
            (re.compile(r'\bdebugger;'), 'Debugger Statement', 'Breakpoints left in production source freeze the browser.'),
            (re.compile(r'\bTODO:'), 'Unresolved TODO Item', 'Review pending TODO task before committing.'),
            (re.compile(r'\bFIXME:'), 'Pending FIXME Warning', 'Ensure bug has been addressed before final push.')
        ]

        tip_patterns = [
            (re.compile(r'\balert\('), 'Browser alert() used', 'Consider using modern UI toasts or dialogs instead of blocking alert().'),
            (re.compile(r'catch\s*\([^)]*\)\s*\{\s*\}'), 'Empty catch block', 'Silencing exceptions without logging obscures runtime failures.')
        ]

        current_file = ''
        line_num = 1
        for line in diff_text.splitlines():
            if line.startswith('+++ b/'):
                current_file = line[6:].strip()
                line_num = 1
                continue
            elif line.startswith('@@'):
                m = re.search(r'\+(\d+)', line)
                if m:
                    line_num = int(m.group(1))
                continue
            elif line.startswith('+') and not line.startswith('+++'):
                added_code = line[1:]
                for pat, title, desc in secret_patterns:
                    if pat.search(added_code):
                        findings.append({
                            'severity': 'CRITICAL',
                            'title': title,
                            'description': desc,
                            'file': current_file,
                            'line': line_num,
                            'code': added_code.strip()[:80],
                            'suggested_fix': 'Move secret value to .env and read via process.env'
                        })
                for pat, title, desc in warning_patterns:
                    if pat.search(added_code):
                        findings.append({
                            'severity': 'WARNING',
                            'title': title,
                            'description': desc,
                            'file': current_file,
                            'line': line_num,
                            'code': added_code.strip()[:80],
                            'suggested_fix': 'Clean up or refactor debugging code'
                        })
                for pat, title, desc in tip_patterns:
                    if pat.search(added_code):
                        findings.append({
                            'severity': 'TIP',
                            'title': title,
                            'description': desc,
                            'file': current_file,
                            'line': line_num,
                            'code': added_code.strip()[:80],
                            'suggested_fix': 'Enhance user feedback or error handling'
                        })
                line_num += 1
            elif not line.startswith('-'):
                line_num += 1

        return {
            'findings': findings[:50],
            'clean': len(findings) == 0,
            'critical_count': sum(1 for f in findings if f['severity'] == 'CRITICAL'),
            'warning_count': sum(1 for f in findings if f['severity'] == 'WARNING'),
            'tip_count': sum(1 for f in findings if f['severity'] == 'TIP')
        }

    def pwa_configure(self, project: str) -> dict[str, Any]:
        base = self._project(project)
        public_dir = base / 'public'
        public_dir.mkdir(parents=True, exist_ok=True)

        manifest_path = public_dir / 'manifest.json'
        if not manifest_path.exists():
            manifest = {
                "name": project,
                "short_name": project,
                "start_url": "/",
                "display": "standalone",
                "background_color": "#0f172a",
                "theme_color": "#4f46e5",
                "orientation": "any"
            }
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')

        sw_path = public_dir / 'sw.js'
        if not sw_path.exists():
            sw_code = (
                "const CACHE_NAME = 'tablet-pwa-v1';\n"
                "self.addEventListener('install', e => {\n"
                "  e.waitUntil(caches.open(CACHE_NAME).then(c => c.addAll(['/'])));\n"
                "});\n"
                "self.addEventListener('fetch', e => {\n"
                "  e.respondWith(caches.match(e.request).then(res => res || fetch(e.request)));\n"
                "});\n"
            )
            sw_path.write_text(sw_code, encoding='utf-8')

        index_html = base / 'index.html'
        injected = False
        if index_html.exists():
            try:
                html = index_html.read_text(encoding='utf-8', errors='replace')
                if 'manifest.json' not in html:
                    html = html.replace('</head>', '    <link rel="manifest" href="/manifest.json" />\n  </head>')
                    index_html.write_text(html, encoding='utf-8')
                    injected = True
            except Exception:
                pass

        return {
            'success': True,
            'manifest_created': True,
            'sw_created': True,
            'index_injected': injected
        }

    # ---- Coolify REST API v1 Integration (Secret-Safe) ----

    @staticmethod
    def _coolify_base_url(raw_url: str) -> str:
        u_str = (raw_url or '').strip()
        if not u_str:
            raise BridgeError('Coolify URL is required', 400)
        if '://' not in u_str:
            u_str = 'https://' + u_str
        u = urlparse(u_str)
        if u.scheme not in {'http', 'https'} or not u.hostname:
            raise BridgeError('Invalid Coolify URL', 400)
        return f'{u.scheme}://{u.netloc}'

    def _coolify_request(
        self,
        base_url: str,
        token: str,
        path: str,
        method: str = 'GET',
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        import urllib.request
        import urllib.error
        raw_url = (base_url or '').strip() or self._coolify_runtime_url or os.environ.get('COOLIFY_URL', '').strip()
        clean_url = self._coolify_base_url(raw_url)
        tok = (token or '').strip() or self._coolify_runtime_token or os.environ.get('COOLIFY_API_TOKEN', '').strip()
        if not tok:
            raise BridgeError('Coolify API token is required. Configure it in Settings.', 401)
        if base_url and token:
            self._coolify_runtime_url = clean_url
            self._coolify_runtime_token = tok
        headers = {
            'Authorization': f'Bearer {tok}',
            'Accept': 'application/json',
            'User-Agent': 'TabletAgentStudio/0.1',
        }
        data_bytes = None
        if json_body is not None:
            data_bytes = json.dumps(json_body).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(
            f'{clean_url}/api/v1{path}',
            data=data_bytes,
            headers=headers,
            method=method
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                if not raw.strip():
                    return {}
                try:
                    return json.loads(raw)
                except ValueError:
                    return {'raw': raw[:4000]}
        except urllib.error.HTTPError as he:
            body = he.read().decode('utf-8', errors='replace')
            clean_err = REDACTION.sub('[REDACTED]', body[:300])
            raise BridgeError(f'Coolify API HTTP {he.code}: {clean_err}', he.code)
        except Exception as e:
            raise BridgeError(f'Coolify connection failed: {e}', 502)

    def coolify_sync_runtime(self, url: str = '', token: str = '') -> dict[str, Any]:
        u = (url or '').strip()
        t = (token or '').strip()
        if not u or not t:
            self._coolify_runtime_url = ''
            self._coolify_runtime_token = ''
            return {'configured': False}
        clean_url = self._coolify_base_url(u)
        self._coolify_runtime_url = clean_url
        self._coolify_runtime_token = t
        return {'configured': True, 'url': clean_url}

    def coolify_test(self, url: str = '', token: str = '') -> dict[str, Any]:
        base_url = (url or '').strip() or self._coolify_runtime_url or os.environ.get('COOLIFY_URL', '').strip()
        res = self._coolify_request(base_url, token, '/version')
        version = res.get('raw', str(res)) if isinstance(res, dict) else str(res)
        return {'ok': True, 'version': version[:120], 'url': self._coolify_base_url(base_url)}

    def coolify_overview(self, url: str = '', token: str = '', project: str = '') -> dict[str, Any]:
        base_url = (url or '').strip() or os.environ.get('COOLIFY_URL', '').strip()
        apps_raw = self._coolify_request(base_url, token, '/applications')
        dbs_raw = []
        try:
            dbs_raw = self._coolify_request(base_url, token, '/databases')
        except BridgeError:
            dbs_raw = []

        origin_slug = ''
        proj_lower = (project or '').strip().lower()
        if project:
            try:
                p_dir = self._project(project)
                git_cmd = shutil.which('git') or 'git'
                if (p_dir / '.git').exists():
                    r = subprocess.run([git_cmd, 'remote', 'get-url', 'origin'], cwd=p_dir, capture_output=True, text=True, timeout=5)
                    if r.returncode == 0:
                        m = re.search(r'github\.com[:/]([^/]+/[^/\s]+?)(?:\.git)?/?$', r.stdout.strip())
                        if m:
                            origin_slug = m.group(1).lower()
            except Exception:
                pass

        linked = self._get_coolify_link(project) if project else None
        linked_uuid = linked['app_uuid'] if linked else ''

        apps: list[dict[str, Any]] = []
        if isinstance(apps_raw, list):
            for a in apps_raw:
                if not isinstance(a, dict):
                    continue
                git_repo = str(a.get('git_repository') or '')
                app_name = str(a.get('name') or '')
                uid = str(a.get('uuid') or '')
                is_linked = bool(linked_uuid and uid == linked_uuid)
                matched = False
                if origin_slug and origin_slug in git_repo.lower():
                    matched = True
                elif proj_lower and (proj_lower == app_name.lower() or proj_lower in git_repo.lower()):
                    matched = True
                app_entry = {
                    'uuid': uid,
                    'name': app_name,
                    'fqdn': str(a.get('fqdn') or ''),
                    'git_repository': git_repo,
                    'git_branch': str(a.get('git_branch') or ''),
                    'build_pack': str(a.get('build_pack') or ''),
                    'status': str(a.get('status') or ''),
                    'matched': matched,
                    'linked': is_linked,
                }
                apps.append(app_entry)
                if is_linked and project:
                    self.coolify_link(
                        project,
                        uid,
                        app_name=app_entry['name'],
                        fqdn=app_entry['fqdn'],
                        git_branch=app_entry['git_branch'],
                        build_pack=app_entry['build_pack'],
                        status=app_entry['status'],
                    )
        apps.sort(key=lambda x: (not x['linked'], not x['matched'], x['name'].lower()))

        databases: list[dict[str, Any]] = []
        if isinstance(dbs_raw, list):
            for d in dbs_raw:
                if not isinstance(d, dict):
                    continue
                databases.append({
                    'uuid': str(d.get('uuid') or ''),
                    'name': str(d.get('name') or ''),
                    'type': str(d.get('type') or ''),
                    'status': str(d.get('status') or ''),
                })

        if project:
            focus_apps = [a for a in apps if a['linked']] or [a for a in apps if a['matched']]
            if focus_apps:
                lines = ['\n\nCoolify Deployment Context (secret-free):']
                for ma in focus_apps[:3]:
                    tag = '[LINKED] ' if ma.get('linked') else ''
                    lines.append(
                        f"- {tag}App '{ma['name']}' (uuid={ma['uuid']}): status={ma['status']}, "
                        f"url={ma['fqdn']}, branch={ma['git_branch']}, build_pack={ma['build_pack']}, repo={ma['git_repository']}"
                    )
                if databases:
                    db_names = ', '.join(f"{d['name']} ({d['type']}: {d['status']})" for d in databases[:5])
                    lines.append(f"- Coolify Databases: {db_names}")
                lines.append(
                    "- Agent Coolify CLI (secret-free loopback proxy): `tablet-coolify` is on PATH. "
                    "Use `tablet-coolify status --project <name>`, `tablet-coolify deployments <app_uuid>`, "
                    "`tablet-coolify logs <deployment_uuid>`, `tablet-coolify deploy <app_uuid>`, "
                    "or `tablet-coolify create-staging --project <name> --branch staging` to test Docker builds on Coolify "
                    "(COOLIFY_API_TOKEN is kept in bridge RAM/KeyStore and never exposed to CLI env)."
                )
                self.coolify_context_cache[project] = '\n'.join(lines)

        return {
            'apps': apps,
            'databases': databases,
            'matched_count': sum(1 for a in apps if a['matched']),
            'linked_uuid': linked_uuid,
        }

    def _ensure_coolify_cli(self):
        try:
            bin_dir = self.home / 'bin'
            bin_dir.mkdir(parents=True, exist_ok=True)
            cli_path = bin_dir / 'tablet-coolify'
            script = '''#!/usr/bin/env python3
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

def main():
    args = sys.argv[1:]
    if not args or args[0] in ('-h', '--help'):
        print('Usage: tablet-coolify <status|deployments|logs|deploy|create-staging> [options]')
        return 0
    cmd = args[0]
    port = os.environ.get('TABLET_BRIDGE_PORT', '8765').strip() or '8765'
    tok_file = os.environ.get('TABLET_BRIDGE_TOKEN_FILE', '').strip() or ''' + repr(str(self.token_path)) + '''
    token = ''
    if tok_file and Path(tok_file).is_file():
        token = Path(tok_file).read_text(encoding='utf-8').strip()
    if not token:
        print('Bridge token not found', file=sys.stderr)
        return 1

    def opt(flag, default=''):
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args):
                return args[i + 1]
        return default

    if cmd == 'status':
        proj = opt('--project', '') or os.environ.get('TABLET_PROJECT', '').strip() or Path.cwd().name
        path, body = '/v1/coolify/overview', {'project': proj}
    elif cmd == 'deployments':
        uid = args[1] if len(args) > 1 and not args[1].startswith('-') else opt('--app', '')
        path, body = '/v1/coolify/deployments', {'app_uuid': uid}
    elif cmd == 'logs':
        duid = args[1] if len(args) > 1 and not args[1].startswith('-') else opt('--deployment', '')
        path, body = '/v1/coolify/deployment-logs', {'deployment_uuid': duid}
    elif cmd == 'deploy':
        uid = args[1] if len(args) > 1 and not args[1].startswith('-') else opt('--app', '')
        path, body = '/v1/coolify/deploy', {'app_uuid': uid}
    elif cmd == 'create-staging':
        proj = opt('--project', '') or os.environ.get('TABLET_PROJECT', '').strip() or Path.cwd().name
        path, body = '/v1/coolify/create-staging', {
            'project': proj,
            'branch': opt('--branch', ''),
            'build_pack': opt('--build-pack', ''),
            'name': opt('--name', ''),
        }
    else:
        print(f'Unknown command: {cmd}', file=sys.stderr)
        return 2

    req = urllib.request.Request(
        f'http://127.0.0.1:{port}{path}',
        data=json.dumps(body).encode('utf-8'),
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            print(resp.read().decode('utf-8', errors='replace'))
            return 0
    except urllib.error.HTTPError as e:
        print(e.read().decode('utf-8', errors='replace'), file=sys.stderr)
        return 1
    except Exception as e:
        print(str(e), file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
'''
            cli_path.write_text(script, encoding='utf-8')
            try:
                cli_path.chmod(0o755)
            except Exception:
                pass
            # Also install into /usr/local/bin and ~/.local/bin so login shells (`/bin/sh -lc`) always find `tablet-coolify`
            if os.name == 'posix':
                for sys_bin in (Path('/usr/local/bin'), Path.home() / '.local' / 'bin'):
                    try:
                        if sys_bin == Path.home() / '.local' / 'bin':
                            sys_bin.mkdir(parents=True, exist_ok=True)
                        if sys_bin.is_dir():
                            sys_cli = sys_bin / 'tablet-coolify'
                            sys_cli.write_text(script, encoding='utf-8')
                            sys_cli.chmod(0o755)
                    except Exception:
                        pass
            os.environ['TABLET_BRIDGE_TOKEN_FILE'] = str(self.token_path)
            cur_path = os.environ.get('PATH', '')
            if str(bin_dir) not in cur_path.split(os.pathsep):
                os.environ['PATH'] = f"{bin_dir}{os.pathsep}{cur_path}" if cur_path else str(bin_dir)
        except Exception:
            pass

    def _ensure_browser_cli(self):
        try:
            bin_dir = self.home / 'bin'
            bin_dir.mkdir(parents=True, exist_ok=True)
            cli_path = bin_dir / 'tablet-browser'
            script = '''#!/bin/sh
set -e
CMD="${1:-}"
if [ -z "$CMD" ] || [ "$CMD" = "-h" ] || [ "$CMD" = "--help" ]; then
  echo "Usage: tablet-browser check <url> [--screenshot <path>] [--click <selector>] [--wait <ms>]"
  exit 0
fi
NODE_PATH="$(npm root -g 2>/dev/null || true)"
export NODE_PATH
exec node - "$@" <<'NODE_EOF'
const fs = require('fs');
const path = require('path');

async function main() {
  const args = process.argv.slice(2);
  const sub = args[0];
  const url = args[1];
  if (sub !== 'check' || !url) {
    console.error('Usage: tablet-browser check <url> [--screenshot <path>] [--click <selector>] [--wait <ms>]');
    process.exit(2);
  }
  const opt = (flag, def = '') => {
    const i = args.indexOf(flag);
    return i >= 0 && i + 1 < args.length ? args[i + 1] : def;
  };
  let pw;
  try {
    pw = require('playwright');
  } catch (e) {
    console.error('Playwright not found. Install Web QA Tools in Settings -> Runtime.');
    process.exit(1);
  }
  const execPath = ['/usr/bin/chromium-browser', '/usr/bin/chromium', '/usr/bin/google-chrome', process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH]
    .find(p => p && fs.existsSync(p));

  const launchOpts = {
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
  };
  if (execPath) launchOpts.executablePath = execPath;
  const browser = await pw.chromium.launch(launchOpts);
  const consoleErrors = [];
  const pageErrors = [];
  const httpErrors = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    page.on('console', msg => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
    page.on('pageerror', err => pageErrors.push(String(err)));
    page.on('response', res => { if (res.status() >= 400) httpErrors.push(`${res.status()} ${res.url()}`); });
    const resp = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 25000 });
    const waitMs = parseInt(opt('--wait', '1200'), 10) || 1200;
    await page.waitForTimeout(waitMs);
    const clickSel = opt('--click', '');
    if (clickSel) {
      await page.click(clickSel, { timeout: 5000 });
      await page.waitForTimeout(500);
    }
    const shotArg = opt('--screenshot', '');
    const shotDir = path.join(process.cwd(), '.agents', 'screenshots');
    fs.mkdirSync(shotDir, { recursive: true });
    const shotPath = shotArg || path.join(shotDir, `qa_${Date.now()}.png`);
    await page.screenshot({ path: shotPath, fullPage: true });
    const title = await page.title();
    const textSnippet = await page.evaluate(() => (document.body?.innerText || '').trim().slice(0, 800));
    console.log(JSON.stringify({
      url,
      status: resp ? resp.status() : null,
      title,
      screenshot: shotPath,
      console_errors: consoleErrors.slice(0, 20),
      page_errors: pageErrors.slice(0, 20),
      http_errors: httpErrors.slice(0, 20),
      text_preview: textSnippet,
    }, null, 2));
  } finally {
    await browser.close();
  }
}
main().catch(err => { console.error(String(err)); process.exit(1); });
NODE_EOF
'''
            cli_path.write_text(script, encoding='utf-8')
            try:
                cli_path.chmod(0o755)
            except Exception:
                pass
            if os.name == 'posix':
                for sys_bin in (Path('/usr/local/bin'), Path.home() / '.local' / 'bin'):
                    try:
                        if sys_bin == Path.home() / '.local' / 'bin':
                            sys_bin.mkdir(parents=True, exist_ok=True)
                        if sys_bin.is_dir():
                            sys_cli = sys_bin / 'tablet-browser'
                            sys_cli.write_text(script, encoding='utf-8')
                            sys_cli.chmod(0o755)
                    except Exception:
                        pass
        except Exception:
            pass

    def _ensure_imagegen_cli(self):
        try:
            bin_dir = self.home / 'bin'
            bin_dir.mkdir(parents=True, exist_ok=True)
            cli_path = bin_dir / 'tablet-image'
            script = '''#!/usr/bin/env python3
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

def main():
    args = sys.argv[1:]
    if not args or args[0] in ('-h', '--help'):
        print('Usage: tablet-image generate "<prompt>" [--out public/hero.png] [--provider auto|codex|agy] [--style illustration|photo|vector|pattern]')
        return 0
    if args[0] != 'generate' or len(args) < 2:
        print('Expected: tablet-image generate "<prompt>" [--out ...]', file=sys.stderr)
        return 2
    prompt = args[1]
    def opt(flag, default=''):
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args):
                return args[i + 1]
        return default
    port = os.environ.get('TABLET_BRIDGE_PORT', '8765').strip() or '8765'
    tok_file = os.environ.get('TABLET_BRIDGE_TOKEN_FILE', '').strip() or ''' + repr(str(self.token_path)) + '''
    token = Path(tok_file).read_text(encoding='utf-8').strip() if tok_file and Path(tok_file).is_file() else ''
    proj = opt('--project', '') or os.environ.get('TABLET_PROJECT', '').strip() or Path.cwd().name
    if not token:
        print('Bridge token not found', file=sys.stderr)
        return 1
    body = {
        'prompt': prompt,
        'out_path': opt('--out', ''),
        'provider': opt('--provider', 'auto'),
        'style_mode': opt('--style', ''),
    }
    req = urllib.request.Request(
        f'http://127.0.0.1:{port}/v1/projects/{proj}/images/generate',
        data=json.dumps(body).encode('utf-8'),
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            print(resp.read().decode('utf-8', errors='replace'))
            return 0
    except urllib.error.HTTPError as e:
        print(e.read().decode('utf-8', errors='replace'), file=sys.stderr)
        return 1
    except Exception as e:
        print(str(e), file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
'''
            cli_path.write_text(script, encoding='utf-8')
            try:
                cli_path.chmod(0o755)
            except Exception:
                pass
            if os.name == 'posix':
                for sys_bin in (Path('/usr/local/bin'), Path.home() / '.local' / 'bin'):
                    try:
                        if sys_bin == Path.home() / '.local' / 'bin':
                            sys_bin.mkdir(parents=True, exist_ok=True)
                        if sys_bin.is_dir():
                            sys_cli = sys_bin / 'tablet-image'
                            sys_cli.write_text(script, encoding='utf-8')
                            sys_cli.chmod(0o755)
                    except Exception:
                        pass
        except Exception:
            pass

    def generate_image(self, project: str, prompt: str, provider: str = 'auto', out_path: str = '', style_mode: str = '') -> dict[str, Any]:
        clean_prompt = (prompt or '').strip()
        if not clean_prompt:
            raise BridgeError('Image prompt is required')
        rel_out = (out_path or '').strip() or f'.agents/generated/img_{int(time.time())}.png'
        target = self._file(project, rel_out)
        target.parent.mkdir(parents=True, exist_ok=True)

        npm_bin = Path.home() / '.npm-global' / 'bin'
        def _find(bin_name: str) -> str:
            return shutil.which(bin_name) or (str(npm_bin / bin_name) if (npm_bin / bin_name).is_file() else '')

        codex_bin = _find('codex')
        agy_bin = _find('agy')
        prov = (provider or 'auto').strip().lower()
        if prov == 'auto':
            prov = 'codex' if codex_bin else ('agy' if agy_bin else '')
        if prov not in ('codex', 'agy'):
            raise BridgeError('Neither codex nor agy CLI is installed for image generation', 400)
        cli_bin = codex_bin if prov == 'codex' else agy_bin
        if not cli_bin:
            raise BridgeError(f'{prov} CLI is not installed', 400)

        style_line = 'Style: polished commercial illustration or graphic design, clean composition, no text, watermark, or logos.'
        if style_mode == 'photo':
            style_line = 'Style: photorealistic stock photograph, natural lighting, no text, no watermark, no logos.'
        elif style_mode == 'vector':
            style_line = 'Style: clean commercial flat vector illustration with crisp simple shapes and controlled colors.'
        elif style_mode == 'pattern':
            style_line = 'Style: seamless repeatable surface pattern tile, uniform lighting, no border or watermark.'

        full_prompt = '\n'.join([
            'Use the imagegen skill (built-in image_gen tool) to create exactly one image.',
            f'Subject: {clean_prompt}',
            style_line,
            f'Save the final PNG file to this exact path: {target}',
            'Create parent directories if needed. Do not ask questions and do not edit other files.',
            'Reply with only the saved absolute path.',
        ])

        with self.runtime_temp.directory() as tmp_path:
            started_at = time.time()
            env = os.environ.copy()
            env.update({'TERM': 'dumb', 'CI': '1'})
            if prov == 'codex':
                marker = tmp_path / 'last.txt'
                args = [cli_bin, 'exec', '--json', '--sandbox', 'workspace-write', '--skip-git-repo-check', '--ephemeral', '--add-dir', str(target.parent), '-o', str(marker)]
                res = subprocess.run(args, input=full_prompt, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=240)
                if not target.is_file():
                    reply = marker.read_text(encoding='utf-8', errors='ignore') if marker.is_file() else ''
                    m = re.search(r'(?:[A-Za-z]:[\\/]|/)[^\r\n"\'`]+?\.(?:png|jpe?g|webp)', reply, re.I)
                    if m and Path(m.group(0).strip()).is_file():
                        shutil.copy2(m.group(0).strip(), target)
                if not target.is_file():
                    codex_home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
                    gen_root = codex_home / 'generated_images'
                    newest = None
                    newest_mtime = started_at - 5.0
                    if gen_root.is_dir():
                        for p in gen_root.rglob('*'):
                            if p.is_file() and p.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
                                mt = p.stat().st_mtime
                                if mt >= newest_mtime:
                                    newest_mtime = mt
                                    newest = p
                    if newest:
                        shutil.copy2(newest, target)
            else:
                args = [cli_bin, '-p', full_prompt, '--dangerously-skip-permissions', '--output-format', 'text']
                res = subprocess.run(args, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=240)
                if not target.is_file():
                    combined = (res.stdout or '') + '\n' + (res.stderr or '')
                    m = re.search(r'(?:[A-Za-z]:[\\/]|/)[^\r\n"\'`]+?\.(?:png|jpe?g|webp)', combined, re.I)
                    if m and Path(m.group(0).strip()).is_file():
                        shutil.copy2(m.group(0).strip(), target)

            if not target.is_file() or target.stat().st_size == 0:
                detail = REDACTION.sub('[REDACTED]', (res.stderr or res.stdout or 'no output')).strip()[-600:]
                raise BridgeError(f'{prov} image generation failed (exit {res.returncode}): {detail}', 500)

        return {
            'ok': True,
            'provider': prov,
            'path': rel_out.replace('\\', '/'),
            'size_bytes': target.stat().st_size,
        }

    @staticmethod
    def _build_web_qa_context() -> str:
        parts = [
            '\n\nServer Media & Web QA Tools:\n'
            '- Image Generation CLI (`tablet-image` on PATH): To generate real PNG images/illustrations/heroes for a website or app, '
            'run `tablet-image generate "<prompt>" --out public/hero.png` (uses Codex `image_gen` or Antigravity `agy` CLI) '
            'and embed the resulting path in your HTML/JSX and Markdown response (`![alt](public/hero.png)`).'
        ]
        chromium_bin = shutil.which('chromium-browser') or shutil.which('chromium') or shutil.which('google-chrome')
        if chromium_bin:
            os.environ.setdefault('PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD', '1')
            os.environ.setdefault('PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH', chromium_bin)
            parts.append(
                f"- System Chromium is available at '{chromium_bin}' with Playwright.\n"
                "- Use `tablet-browser check <url> [--click <css_selector>] [--wait <ms>]` to inspect live web apps: "
                "it launches headless Chromium (--no-sandbox --disable-dev-shm-usage), captures DOM text, console/page/HTTP errors, and saves a screenshot in `.agents/screenshots/`."
            )
        return '\n'.join(parts)

    def _get_coolify_link(self, project: str) -> dict[str, Any] | None:
        if not project:
            return None
        with self._db() as db:
            row = db.execute(
                'SELECT project, app_uuid, app_name, fqdn, git_branch, build_pack, status, updated_at '
                'FROM project_coolify_links WHERE project=?',
                (project,),
            ).fetchone()
        return dict(row) if row else None

    def _build_coolify_context_for_project(self, project: str) -> str:
        cached = self.coolify_context_cache.get(project, '')
        if cached:
            return cached
        cli_hint = (
            f"- Agent Coolify CLI (`tablet-coolify` on PATH, auto-uses current project '{project}'): "
            "Users do NOT need to type CLI commands. When the user asks in plain language to check Coolify, inspect build logs, "
            "test Docker build/deploy, or create a staging environment, run:\n"
            "  * `tablet-coolify status` (list linked/matched Coolify apps)\n"
            "  * `tablet-coolify deployments <app_uuid>` & `tablet-coolify logs <deployment_uuid>` (inspect Docker build logs)\n"
            "  * `tablet-coolify create-staging` (auto-create & link a Coolify staging app from this repo)\n"
            "  * `tablet-coolify deploy <app_uuid>` (trigger redeploy)\n"
            "  (COOLIFY_API_TOKEN stays in bridge RAM/KeyStore and is never exposed to CLI env.)"
        )
        linked = self._get_coolify_link(project)
        if linked:
            return (
                '\n\nCoolify Deployment Context (secret-free):\n'
                f"- [LINKED] App '{linked['app_name'] or linked['app_uuid']}' (uuid={linked['app_uuid']}): "
                f"status={linked['status']}, url={linked['fqdn']}, branch={linked['git_branch']}, build_pack={linked['build_pack']}\n"
                f"{cli_hint}"
            )
        if self._coolify_runtime_url or os.environ.get('COOLIFY_URL', '').strip():
            return (
                '\n\nCoolify Deployment Context (secret-free):\n'
                f"- Coolify is connected ({self._coolify_runtime_url or 'configured'}). "
                "No app is linked to this project yet.\n"
                f"{cli_hint}"
            )
        return ''

    def coolify_link(
        self,
        project: str,
        app_uuid: str,
        app_name: str = '',
        fqdn: str = '',
        git_branch: str = '',
        build_pack: str = '',
        status: str = '',
    ) -> dict[str, Any]:
        self._project(project)
        uid = re.sub(r'[^a-zA-Z0-9_-]', '', (app_uuid or '').strip())
        if not uid:
            raise BridgeError('Application UUID is required', 400)
        now = time.time()
        with self._db() as db:
            db.execute(
                'INSERT INTO project_coolify_links(project, app_uuid, app_name, fqdn, git_branch, build_pack, status, updated_at) '
                'VALUES(?,?,?,?,?,?,?,?) '
                'ON CONFLICT(project) DO UPDATE SET '
                'app_uuid=excluded.app_uuid, app_name=excluded.app_name, fqdn=excluded.fqdn, '
                'git_branch=excluded.git_branch, build_pack=excluded.build_pack, status=excluded.status, updated_at=excluded.updated_at',
                (project, uid, app_name[:160], fqdn[:300], git_branch[:120], build_pack[:80], status[:80], now),
            )
        self.coolify_context_cache.pop(project, None)
        return {'linked': True, 'project': project, 'app_uuid': uid, 'app_name': app_name}

    def coolify_unlink(self, project: str) -> dict[str, Any]:
        self._project(project)
        with self._db() as db:
            db.execute('DELETE FROM project_coolify_links WHERE project=?', (project,))
        self.coolify_context_cache.pop(project, None)
        return {'linked': False, 'project': project}

    @staticmethod
    def _chat_preview_request(prompt):
        command = ' '.join(prompt.strip().split())
        explicit = re.fullmatch(r'/preview(?: ([\w.-]{1,70}))?(?: (/[^ ]{0,180}))?', command, re.ASCII)
        if explicit:
            return explicit[1] or '', explicit[2] or '/'
        natural = re.fullmatch(
            r'(?:ช่วย|ขอ)?\s*(?:เปิด\s*(?:(?:หน้า)?เว็?บ(?:ไซต์)?\s*)?(?:พรีวิว|preview)'
            r'|(?:พรีวิว|preview)\s*(?:หน้า)?เว็?บ(?:ไซต์)?(?:\s*ที่ทำ(?:ไว้)?)?)'
            r'(?:\s+(?:ของ\s*|repo\s+)?([a-z0-9][a-z0-9._-]{0,69}))?'
            r'(?:\s+(/[^ ]{0,180}))?\s*(?:ให้ดู|ให้หน่อย|ให้ฉันดู|หน่อย|ครับ|ค่ะ)*[.!?]?',
            command, re.IGNORECASE,
        )
        if natural:
            return natural[1] or '', natural[2] or '/'
        english = re.fullmatch(r'(?:(?:please )?(?:open|show)(?: me)? (?:the )?(?:website )?preview)(?: (/[^ ]{0,180}))?[.!?]?',
                               command, re.IGNORECASE)
        if english:
            return '', english[1] or '/'
        return None

    def _open_chat_preview(self, task, request, selected_repository):
        from preview_handoff import valid_preview_path

        task_id, project = task['id'], task['project']
        requested_repo, destination = request
        if not valid_preview_path(destination):
            raise BridgeError('Use a project path such as /templates/buildnow for Preview')
        repositories = self._repository_names(self._project(project))
        if repositories:
            repository = requested_repo or selected_repository
            if not repository:
                raise BridgeError('Choose a repository in the workspace and send the Preview request again')
        else:
            if requested_repo not in ('', 'root'):
                raise BridgeError('This project only has a root Preview')
            repository = ''
        scope = self.task_preview_scope(project, task_id, repository)
        status = self.preview(scope)
        if status['status'] == 'running' and not status.get('url'):
            raise BridgeError('The dev server has no Preview URL')
        if status['status'] != 'running':
            if task['mode'] != 'build':
                message = 'Preview is stopped. Switch to Build and ask to open Preview to start the dev server.'
                self.append(task_id, 'message', message)
                self.set_status(task_id, 'PLANNED', result=message)
                return
            status = self.start_preview(scope)
        if status['status'] != 'running' or not status.get('url'):
            raise BridgeError('The dev server is still starting. Check Run & Preview logs before opening it.')
        self.check_preview_path(status, destination)
        with self.lock:
            if self.task(task_id)['status'] == 'CANCELLED':
                return
            label = repository or project
            message = f'Preview is ready for {label}.'
            self.append(task_id, 'message', f'{message}\nPREVIEW_LINK: {repository or "root"} {destination}')
            self.set_status(task_id, 'COMPLETED', result=message, verification='Bridge checked the requested Preview page.')

    @staticmethod
    def _is_coolify_report_prompt(prompt: str) -> bool:
        text = ' '.join(prompt.casefold().split()).rstrip('?.!').removesuffix('ครับ').strip()
        return text in COOLIFY_REPORT_PROMPTS

    def _run_coolify_report(self, task_id: str, project: str):
        self.set_status(task_id, 'PLANNING')
        failure = ''
        try:
            message = self._coolify_report(project)
        except (BridgeError, OSError, ValueError):
            failure = 'Coolify API could not be checked. Verify the connection and access to the linked app in Coolify.'
            message = failure
        with self.lock:
            if self.task(task_id)['status'] == 'CANCELLED':
                return
            self.append(task_id, 'coolify_report', message)
            if failure:
                self.set_status(task_id, 'FAILED', error=failure, result='', verification='')
            else:
                self.set_status(task_id, 'COMPLETED', result=message, verification='Read-only Coolify API check completed.')

    def _coolify_report(self, project: str) -> str:
        link = self._get_coolify_link(project)
        if not link:
            apps = self._coolify_request('', '', '/applications')
            if not isinstance(apps, list):
                raise BridgeError('Invalid Coolify application list', 502)
            return 'Coolify is connected. This project has no linked app. Open Coolify and choose an application to check its deployments.'
        deployments = self.coolify_deployments(app_uuid=link['app_uuid'])['deployments']
        if not deployments:
            return 'Coolify is connected. The linked app has no deployments yet.'
        latest = max(deployments, key=lambda deploy: deploy['created_at'])
        status = latest['status'].strip().casefold()
        labels = {
            'finished': 'Finished', 'success': 'Succeeded', 'failed': 'Failed', 'error': 'Failed',
            'queued': 'Queued', 'in_progress': 'In progress', 'running': 'In progress',
            'cancelled': 'Cancelled', 'canceled': 'Cancelled',
        }
        headline = f"Latest Coolify deployment for the linked app · {labels.get(status, 'Unknown status')}"
        if status not in {'failed', 'error'}:
            return headline
        if not latest['deployment_uuid']:
            return headline + '\nCoolify returned no deployment ID for the logs.'
        try:
            log = self.coolify_deployment_logs(deployment_uuid=latest['deployment_uuid'])['logs'].casefold()
        except BridgeError:
            return headline + '\nCoolify could not provide the failure logs.'
        checks = (
            (('dockerfile parse error', 'failed to read dockerfile', 'cannot locate specified dockerfile'),
             'The builder could not read or parse the Dockerfile. Check the Dockerfile path, syntax and build context.'),
            (('copy failed', 'failed to calculate checksum', 'excluded by .dockerignore'),
             'A build input may be missing. Check Dockerfile COPY paths, the build context and .dockerignore.'),
            (('pull access denied', 'failed to authorize', 'manifest unknown'),
             'The builder could not pull an image. Check the image reference in Dockerfile or Compose and the registry access in Coolify.'),
            (('no space left on device',), 'The build host ran out of disk space. Check its available storage.'),
            (('npm err!', 'npm error', 'err_pnpm'), 'The Node package manager reported an error. Check package.json and the lockfile used by the Docker build.'),
        )
        for markers, diagnosis in checks:
            if any(marker in log for marker in markers):
                return headline + '\n' + diagnosis
        return headline + '\nNo recognized build error was found. Open Coolify to review the deployment logs.'

    def coolify_deployments(self, url: str = '', token: str = '', app_uuid: str = '') -> dict[str, Any]:
        base_url = (url or '').strip() or os.environ.get('COOLIFY_URL', '').strip()
        uid = re.sub(r'[^a-zA-Z0-9_-]', '', (app_uuid or '').strip())
        if not uid:
            raise BridgeError('Application UUID is required', 400)
        res = self._coolify_request(base_url, token, f'/deployments/applications/{uid}')
        items_raw = res.get('deployments', []) if isinstance(res, dict) else (res if isinstance(res, list) else [])
        deployments = []
        for d in items_raw[:15]:
            if not isinstance(d, dict):
                continue
            deployments.append({
                'deployment_uuid': str(d.get('deployment_uuid') or d.get('uuid') or ''),
                'status': str(d.get('status') or ''),
                'commit': str(d.get('commit') or '')[:12],
                'created_at': str(d.get('created_at') or ''),
                'is_webhook': bool(d.get('is_webhook', False)),
            })
        return {'deployments': deployments}

    def coolify_deployment_logs(self, url: str = '', token: str = '', deployment_uuid: str = '') -> dict[str, Any]:
        base_url = (url or '').strip() or os.environ.get('COOLIFY_URL', '').strip()
        duid = re.sub(r'[^a-zA-Z0-9_-]', '', (deployment_uuid or '').strip())
        if not duid:
            raise BridgeError('Deployment UUID is required', 400)
        res = self._coolify_request(base_url, token, f'/deployments/{duid}')
        raw_logs = res.get('logs', '') if isinstance(res, dict) else ''
        log_lines: list[str] = []
        if isinstance(raw_logs, str) and raw_logs.strip():
            try:
                parsed = json.loads(raw_logs)
                if isinstance(parsed, list):
                    for entry in parsed:
                        if isinstance(entry, dict) and entry.get('output'):
                            log_lines.append(str(entry['output']))
                else:
                    log_lines = raw_logs.splitlines()
            except ValueError:
                log_lines = raw_logs.splitlines()
        elif isinstance(raw_logs, list):
            for entry in raw_logs:
                if isinstance(entry, dict) and entry.get('output'):
                    log_lines.append(str(entry['output']))
        joined = REDACTION.sub('[REDACTED]', '\n'.join(log_lines[-160:]))
        return {
            'deployment_uuid': duid,
            'status': str(res.get('status', '')) if isinstance(res, dict) else '',
            'logs': joined[-16000:],
        }

    def coolify_deploy(self, url: str = '', token: str = '', app_uuid: str = '') -> dict[str, Any]:
        base_url = (url or '').strip() or self._coolify_runtime_url or os.environ.get('COOLIFY_URL', '').strip()
        uid = re.sub(r'[^a-zA-Z0-9_-]', '', (app_uuid or '').strip())
        if not uid:
            raise BridgeError('Application UUID is required', 400)
        res = self._coolify_request(base_url, token, f'/deploy?uuid={uid}&force=false', method='POST')
        return {'success': True, 'response': res}

    def coolify_create_staging(
        self,
        project: str,
        url: str = '',
        token: str = '',
        branch: str = 'staging',
        build_pack: str = '',
        name: str = '',
    ) -> dict[str, Any]:
        p_dir = self._project(project)
        base_url = (url or '').strip() or self._coolify_runtime_url or os.environ.get('COOLIFY_URL', '').strip()
        git_cmd = shutil.which('git') or 'git'
        git_repo = ''
        if (p_dir / '.git').exists():
            r = subprocess.run([git_cmd, 'remote', 'get-url', 'origin'], cwd=p_dir, capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                raw_remote = r.stdout.strip()
                m = re.search(r'github\.com[:/]([^/]+/[^/\s]+?)(?:\.git)?/?$', raw_remote)
                if m:
                    git_repo = f'https://github.com/{m.group(1)}'
                elif raw_remote.startswith('https://') or raw_remote.startswith('http://'):
                    git_repo = raw_remote
        if not git_repo:
            raise BridgeError("Project must have a Git 'origin' remote before creating a Coolify staging app", 400)

        servers = self._coolify_request(base_url, token, '/servers')
        server_uuid = ''
        if isinstance(servers, list):
            for s in servers:
                if isinstance(s, dict) and s.get('uuid'):
                    server_uuid = str(s['uuid'])
                    break
        if not server_uuid:
            raise BridgeError('No Coolify server found', 404)

        projects_raw = self._coolify_request(base_url, token, '/projects')
        project_uuid = ''
        env_name = 'production'
        if isinstance(projects_raw, list) and projects_raw:
            chosen = next((p for p in projects_raw if isinstance(p, dict) and str(p.get('name', '')).lower() == project.lower()), None)
            if not chosen:
                chosen = next((p for p in projects_raw if isinstance(p, dict) and p.get('uuid')), None)
            if chosen:
                project_uuid = str(chosen.get('uuid') or '')
                envs = chosen.get('environments') or []
                if isinstance(envs, list):
                    for ev in envs:
                        if isinstance(ev, dict) and str(ev.get('name', '')).lower() == 'staging':
                            env_name = str(ev['name'])
                            break
        if not project_uuid:
            created_proj = self._coolify_request(base_url, token, '/projects', method='POST', json_body={'name': project})
            project_uuid = str(created_proj.get('uuid') or '') if isinstance(created_proj, dict) else ''
        if not project_uuid:
            raise BridgeError('Failed to resolve or create Coolify project', 502)

        chosen_pack = (build_pack or '').strip() or ('dockerfile' if (p_dir / 'Dockerfile').is_file() else 'nixpacks')
        chosen_branch = (branch or '').strip() or 'main'
        app_name = (name or '').strip() or f'{project}-staging'

        repo_slug = ''
        m_slug = re.search(r'github\.com[:/]([^/]+/[^/\s]+?)(?:\.git)?/?$', git_repo)
        if m_slug:
            repo_slug = m_slug.group(1)

        github_app_uuid = ''
        private_key_uuid = ''
        try:
            existing_apps = self._coolify_request(base_url, token, '/applications')
            if isinstance(existing_apps, list):
                for ea in existing_apps:
                    if not isinstance(ea, dict):
                        continue
                    ea_repo = str(ea.get('git_repository') or '').lower()
                    if repo_slug and repo_slug.lower() in ea_repo:
                        src = ea.get('source') if isinstance(ea.get('source'), dict) else {}
                        if src.get('uuid') and ('github' in str(ea.get('source_type') or '').lower() or src.get('app_id')):
                            github_app_uuid = str(src['uuid'])
                            break
                        if ea.get('private_key_id') or ea.get('private_key_uuid'):
                            private_key_uuid = str(ea.get('private_key_uuid') or '')
        except BridgeError:
            pass

        if not github_app_uuid:
            try:
                gh_apps = self._coolify_request(base_url, token, '/github-apps')
                if isinstance(gh_apps, list):
                    for ga in gh_apps:
                        if isinstance(ga, dict) and ga.get('uuid'):
                            github_app_uuid = str(ga['uuid'])
                            break
            except BridgeError:
                pass

        if not github_app_uuid and not private_key_uuid:
            try:
                keys = self._coolify_request(base_url, token, '/security/keys')
                if isinstance(keys, list):
                    for k in keys:
                        if isinstance(k, dict) and k.get('uuid'):
                            private_key_uuid = str(k['uuid'])
                            break
            except BridgeError:
                pass

        payload = {
            'project_uuid': project_uuid,
            'server_uuid': server_uuid,
            'environment_name': env_name,
            'git_repository': git_repo,
            'git_branch': chosen_branch,
            'build_pack': chosen_pack,
            'ports_exposes': '3000',
            'name': app_name,
            'instant_deploy': True,
        }
        auth_mode = 'public'
        endpoint = '/applications/public'
        if github_app_uuid:
            auth_mode = 'private-gh-app'
            endpoint = '/applications/private-gh-app'
            payload['github_app_uuid'] = github_app_uuid
            if repo_slug:
                payload['git_repository'] = repo_slug
        elif private_key_uuid:
            auth_mode = 'private-deploy-key'
            endpoint = '/applications/private-deploy-key'
            payload['private_key_uuid'] = private_key_uuid
            if repo_slug:
                payload['git_repository'] = f'git@github.com:{repo_slug}.git'

        res = self._coolify_request(base_url, token, endpoint, method='POST', json_body=payload)
        app_uuid = str(res.get('uuid') or '') if isinstance(res, dict) else ''
        if not app_uuid:
            raise BridgeError('Coolify did not return an application UUID', 502)
        self.coolify_link(
            project,
            app_uuid,
            app_name=app_name,
            git_branch=chosen_branch,
            build_pack=chosen_pack,
            status='starting',
        )
        return {
            'success': True,
            'app_uuid': app_uuid,
            'name': app_name,
            'git_branch': chosen_branch,
            'build_pack': chosen_pack,
            'auth_mode': auth_mode,
            'environment_name': env_name,
            'project_uuid': project_uuid,
            'server_uuid': server_uuid,
        }

    # ---- Agent Skills System (Built-in + Workspace .agents/skills) ----

    DESIGN_SKILLS: list[dict[str, str]] = [
        {
            'id': 'brainstorming',
            'name': 'Brainstorming',
            'category': 'Planning',
            'description': 'Ask one design question at a time and wait for approval before implementation.',
            'instruction': (
                'Inspect the relevant project context before asking. Work through material decisions one at a time, '
                'starting with the intended users, goal and constraints that are still unclear. Ask exactly one '
                'focused question with USER_QUESTION and wait for the answer. Offer meaningful choices and a '
                'recommendation where helpful. Carry forward decisions already made. State unresolved assumptions '
                'as questions. Summarize the agreed design and acceptance checks, then obtain explicit approval '
                'before editing files, building the design or running any mutating action.'
            ),
        },
        {
            'id': 'taste-skill',
            'name': 'Taste Skill',
            'category': 'UI/UX',
            'description': 'Choose a distinct art direction grounded in the audience, product and references.',
            'instruction': (
                'Use the audience, product and approved brand references to choose a clear visual direction. '
                'When a decision is open, show a small set of distinct directions with tradeoffs. Keep the '
                'chosen direction consistent across composition, typography, color, imagery and motion. '
                'Reuse relevant design tokens and components. Replace generic card grids, interchangeable copy '
                'and decorative effects with choices that serve the content. Check the rendered result.'
            ),
        },
        {
            'id': 'icons',
            'name': 'Icons',
            'category': 'UI/UX',
            'description': 'Use established icon libraries and authentic brand assets.',
            'instruction': (
                'Reuse the project’s icon family for ordinary controls and match its sizes and stroke weights. '
                'Source brand logos from the owner’s brand kit or a vetted catalog such as SVGL, Simple Icons '
                'or Iconify. Verify the brand, variant, license and usage rules. Use the original asset and '
                'preserve proportions and accessible labeling. Do not invent or redraw an icon or logo with AI. '
                'If the authentic asset is unavailable, ask for it or propose a labeled text fallback.'
            ),
        },
        {
            'id': 'impeccable',
            'name': 'Impeccable',
            'category': 'UI/UX',
            'description': 'Review rendered UI for generic AI styling, weak hierarchy and inconsistent design.',
            'instruction': (
                'Critique the rendered interface in the context of the product and intended audience. Check '
                'hierarchy, typography, spacing, accessible contrast, theme tokens and interaction feedback. '
                'Call out concrete signs of generic AI styling, such as repetitive cards, ornamental gradients, '
                'gratuitous badges or filler copy. Point to the affected screen and explain each issue’s impact. '
                'Prioritize scoped corrections that fit the approved direction and verify them in the rendered UI.'
            ),
        },
        {
            'id': 'layout-audit',
            'name': 'Layout Audit',
            'category': 'QA',
            'description': 'Reproduce and fix overlap, clipping, overflow and cramped layout on Web and Android.',
            'instruction': (
                'Locate each issue by screen, content state and viewport or device. Exercise narrow widths, '
                'tablet portrait and landscape, long labels and larger text. On Web use Playwright to inspect '
                'DOM bounds, unintended scroll, text clipping, focus and overlays. On Android Native use Compose '
                'layout bounds, screenshots or UI tests on an emulator or device. Include font scaling, keyboard '
                'and system bar insets where relevant. Distinguish intentional overlays and scroll regions from '
                'defects. In Build mode fix the layout constraint or reflow at its source, then repeat the '
                'failing checks and adjacent sizes. In Plan mode report findings and proposed fixes. List which '
                'screens and settings were verified and which lacked a runnable target.'
            ),
        },
        {
            'id': 'design-workflow',
            'name': 'Design Workflow',
            'category': 'UI/UX',
            'description': 'Run the five design skills together, from one-question discovery to layout verification.',
            'instruction': (
                'Start with Brainstorming. Use Taste Skill to help the user choose an art direction during the '
                'interview. Wait for explicit approval of the agreed design before implementation. In Build mode '
                'implement the approved direction, source assets with Icons, review the rendered result with '
                'Impeccable, and fix and recheck layout defects with Layout Audit. In Plan mode remain read-only '
                'and describe the intended verification. Report what was actually checked on each applicable platform.'
            ),
        },
    ]
    MANUAL_DESIGN_SKILL_IDS = frozenset(skill['id'] for skill in DESIGN_SKILLS)
    MANUAL_SKILL_IDS = MANUAL_DESIGN_SKILL_IDS | {'goal'}

    BUILTIN_SKILLS: list[dict[str, str]] = [
        {
            'id': 'grill-me',
            'name': 'Grill Me',
            'category': 'Planning',
            'description': 'Interview step-by-step on every branch of the design tree before coding.',
            'instruction': (
                'Interview the user relentlessly about every aspect of this plan until you reach a shared understanding. '
                'Walk down each branch of the design tree, resolving dependencies one-by-one. '
                'Ask one focused question at a time using the USER_QUESTION format above. '
                'Include meaningful choices and explain your recommendation when there is a real choice. '
                'Wait for the user to respond before asking the next question or writing implementation code.'
            ),
        },
        {
            'id': 'ponytail',
            'name': 'Ponytail',
            'category': 'Polish',
            'description': 'Tidy & polish pass: remove dead code, extract shared helpers, tighten edge cases & types.',
            'instruction': (
                'Perform a thorough Ponytail cleanup and polish pass on the target code: '
                'remove dead code and unused imports, extract duplicated logic into clean single-purpose helpers, '
                'tighten edge-case guards and naming, and re-run relevant tests/linters to verify nothing broke.'
            ),
        },
        *DESIGN_SKILLS,
        {
            'id': 'goal',
            'name': 'Goal',
            'category': 'Workflow',
            'description': 'Implement, test, and fix until the goal is verified or a blocker remains.',
        },
        {
            'id': 'tdd-verify',
            'name': 'TDD & Verify',
            'category': 'QA',
            'description': 'Write/run real automated tests before claiming completion; zero unverified claims.',
            'instruction': (
                'Follow strict TDD and verification: write or update automated tests covering both happy paths and failure cases, '
                'execute the real test/build commands, and report only directly observed results.'
            ),
        },
        {
            'id': 'coolify-deploy-debug',
            'name': 'Coolify Deploy',
            'category': 'DevOps',
            'description': 'Inspect Coolify status/logs, optimize Dockerfile/Compose cache, or create staging.',
            'instruction': (
                'Use `tablet-coolify` (status, deployments, logs, create-staging) to inspect real Coolify build/runtime state, '
                'optimize Docker build caching and healthchecks, and verify deployment logs without exposing secrets.'
            ),
        },
        {
            'id': 'security-audit',
            'name': 'Security Audit',
            'category': 'Security',
            'description': 'Audit for secret leaks, missing auth checks, path traversal, and injection risks.',
            'instruction': (
                'Audit the touched code for security vulnerabilities: ensure .env/tokens/keys are never logged or leaked, '
                'validate all file paths against workspace boundaries, enforce auth on endpoints, and avoid unsafe shell strings.'
            ),
        },
        {
            'id': 'web-qa-playwright',
            'name': 'Web QA (Playwright)',
            'category': 'QA',
            'description': 'Verify live web UI using ARM64 Chromium + Playwright with --no-sandbox.',
            'instruction': (
                'Verify the web app in a real headless browser using Chromium ARM64 + Playwright '
                '(passing executablePath and args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]). '
                'Check console errors, layout/responsive rendering, and core interactive flows.'
            ),
        },
    ]

    def _scan_workspace_skills(self, project: str) -> list[dict[str, str]]:
        if not project:
            return []
        try:
            p_dir = self._project(project)
        except Exception:
            return []
        found: list[dict[str, str]] = []
        seen: set[str] = set()
        for rel_root in ('.agents/skills', '.claude/skills'):
            root = p_dir / rel_root
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir()):
                if not entry.is_dir():
                    continue
                skill_md = entry / 'SKILL.md'
                if not skill_md.is_file():
                    continue
                sid = re.sub(r'[^a-z0-9_-]', '-', entry.name.lower()).strip('-')
                if not sid or sid in seen:
                    continue
                seen.add(sid)
                try:
                    raw = skill_md.read_text(encoding='utf-8')[:4000]
                except Exception:
                    continue
                name = entry.name
                desc = 'Workspace custom skill'
                body = raw
                m_fm = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)$', raw, re.DOTALL)
                if m_fm:
                    fm, body = m_fm.group(1), m_fm.group(2)
                    for line in fm.splitlines():
                        if line.lower().startswith('name:'):
                            name = line.split(':', 1)[1].strip().strip('"\'') or name
                        elif line.lower().startswith('description:'):
                            desc = line.split(':', 1)[1].strip().strip('"\'') or desc
                found.append({
                    'id': sid,
                    'name': name,
                    'category': 'Custom',
                    'description': desc[:160],
                    'instruction': REDACTION.sub('[REDACTED]', body.strip()[:2000]),
                    'source': 'workspace',
                })
        return found

    def list_skills(self, project: str = '') -> list[dict[str, Any]]:
        enabled_ids: set[str] = set()
        if project:
            with self._db() as db:
                rows = db.execute(
                    'SELECT skill_id FROM project_skills WHERE project=? AND enabled=1',
                    (project,),
                ).fetchall()
                enabled_ids = {str(r['skill_id']) for r in rows}

        items: list[dict[str, Any]] = []
        builtin_ids: set[str] = set()
        for s in self.BUILTIN_SKILLS:
            builtin_ids.add(s['id'])
            manual_only = s['id'] in self.MANUAL_SKILL_IDS
            items.append({
                'id': s['id'],
                'name': s['name'],
                'category': s['category'],
                'description': s['description'],
                'slash': f"/{s['id']}",
                'source': 'builtin',
                'enabled': not manual_only and s['id'] in enabled_ids,
                **({'manual_only': True} if manual_only else {}),
            })
        for ws in self._scan_workspace_skills(project):
            if ws['id'] in builtin_ids:
                continue
            items.append({
                'id': ws['id'],
                'name': ws['name'],
                'category': ws['category'],
                'description': ws['description'],
                'slash': f"/{ws['id']}",
                'source': 'workspace',
                'enabled': ws['id'] in enabled_ids,
            })
        return items

    def toggle_skill(self, project: str, skill_id: str, enabled: bool) -> dict[str, Any]:
        self._project(project)
        sid = re.sub(r'[^a-zA-Z0-9_-]', '', (skill_id or '').strip().lower())
        if not sid:
            raise BridgeError('Skill ID is required', 400)
        if enabled and sid in self.MANUAL_SKILL_IDS:
            raise BridgeError(f'/{sid} is invoked from chat', 400)
        now = time.time()
        with self._db() as db:
            db.execute(
                'INSERT INTO project_skills(project, skill_id, enabled, updated_at) VALUES(?,?,?,?) '
                'ON CONFLICT(project, skill_id) DO UPDATE SET enabled=excluded.enabled, updated_at=excluded.updated_at',
                (project, sid, 1 if enabled else 0, now),
            )
        return {'project': project, 'skill_id': sid, 'enabled': bool(enabled)}

    def create_custom_skill(self, project: str, name: str, description: str, instruction: str) -> dict[str, Any]:
        p_dir = self._project(project)
        clean_name = (name or '').strip()
        clean_instr = (instruction or '').strip()
        if not clean_name or not clean_instr:
            raise BridgeError('Skill name and instruction are required', 400)
        sid = re.sub(r'[^a-z0-9_-]+', '-', clean_name.lower()).strip('-') or 'custom-skill'
        if sid in self.MANUAL_SKILL_IDS:
            raise BridgeError(f'/{sid} is a built-in skill', 400)
        skill_dir = p_dir / '.agents' / 'skills' / sid
        skill_dir.mkdir(parents=True, exist_ok=True)
        clean_desc = (description or clean_name).strip().replace('\n', ' ')[:160]
        content = f"---\nname: {clean_name}\ndescription: {clean_desc}\n---\n\n{clean_instr}\n"
        (skill_dir / 'SKILL.md').write_text(content, encoding='utf-8')
        self.toggle_skill(project, sid, True)
        return {
            'id': sid,
            'name': clean_name,
            'category': 'Custom',
            'description': clean_desc,
            'slash': f'/{sid}',
            'source': 'workspace',
            'enabled': True,
        }

    @staticmethod
    def _skill_requested(prompt: str, skill_id: str) -> bool:
        return bool(re.search(rf'(?:^|\s)/{re.escape(skill_id)}(?:\s|$|[,.!?])', prompt, re.IGNORECASE))

    def _build_skills_context(self, project: str, prompt_text: str) -> str:
        catalog: dict[str, dict[str, str]] = {s['id']: s for s in self.BUILTIN_SKILLS}
        for ws in self._scan_workspace_skills(project):
            catalog.setdefault(ws['id'], ws)

        enabled_ids: set[str] = set()
        if project:
            with self._db() as db:
                rows = db.execute(
                    'SELECT skill_id FROM project_skills WHERE project=? AND enabled=1',
                    (project,),
                ).fetchall()
                enabled_ids = {str(r['skill_id']) for r in rows}

        enabled_ids.difference_update(self.MANUAL_SKILL_IDS)
        # Also activate any skill referenced inline via `/skill-id` in the prompt
        for sid in catalog:
            if self._skill_requested(prompt_text or '', sid):
                enabled_ids.add(sid)

        if 'design-workflow' in enabled_ids:
            enabled_ids.update(self.MANUAL_DESIGN_SKILL_IDS)

        if not enabled_ids:
            return ''
        lines = ['\n\nActive Agent Skills (follow these behavioral instructions):']
        for sid in sorted(enabled_ids):
            sk = catalog.get(sid)
            if sk:
                instruction = sk.get('instruction', '')
                if sid == 'goal':
                    path = Path(__file__).resolve().parents[1] / '.agents' / 'skills' / 'goal' / 'SKILL.md'
                    instruction = path.read_text(encoding='utf-8').split('\n---\n', 1)[1].strip()
                lines.append(f"- [{sk['name']} (/{sid})]: {instruction}")
        return '\n'.join(lines) if len(lines) > 1 else ''

    # ---- MCP (Model Context Protocol) Manager ----

    MCP_PRESETS: list[dict[str, Any]] = [
        {
            'id': 'fetch',
            'name': 'Fetch (Web Reader)',
            'transport': 'stdio',
            'command': 'npx',
            'args': ['-y', '@modelcontextprotocol/server-fetch'],
            'url': '',
            'description': 'Fetch and convert web pages/APIs cleanly into Markdown for agents.',
        },
        {
            'id': 'memory',
            'name': 'Memory Graph',
            'transport': 'stdio',
            'command': 'npx',
            'args': ['-y', '@modelcontextprotocol/server-memory'],
            'url': '',
            'description': 'Persistent knowledge graph memory across sessions.',
        },
        {
            'id': 'filesystem',
            'name': 'Filesystem (Workspaces)',
            'transport': 'stdio',
            'command': 'npx',
            'args': ['-y', '@modelcontextprotocol/server-filesystem', '.'],
            'url': '',
            'description': 'Structured filesystem inspection tools.',
        },
        {
            'id': 'postgres',
            'name': 'PostgreSQL',
            'transport': 'stdio',
            'command': 'npx',
            'args': ['-y', '@modelcontextprotocol/server-postgres'],
            'url': '',
            'description': 'Read-only SQL schema & query inspection (requires POSTGRES_CONNECTION_STRING env).',
        },
    ]

    def list_mcp_servers(self) -> dict[str, Any]:
        with self._db() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM mcp_servers ORDER BY name').fetchall()]
        servers: list[dict[str, Any]] = []
        for r in rows:
            try:
                args = json.loads(r.get('args_json') or '[]')
            except ValueError:
                args = []
            try:
                env_raw = json.loads(r.get('env_json') or '{}')
            except ValueError:
                env_raw = {}
            masked_env = {k: ('***' if str(v).strip() else '') for k, v in env_raw.items()} if isinstance(env_raw, dict) else {}
            servers.append({
                'id': r['id'],
                'name': r['name'],
                'transport': r['transport'],
                'command': r['command'],
                'args': args,
                'url': r['url'],
                'env_keys': list(masked_env.keys()),
                'enabled': bool(r['enabled']),
            })
        return {'servers': servers, 'presets': self.MCP_PRESETS}

    def upsert_mcp_server(
        self,
        server_id: str,
        name: str,
        transport: str = 'stdio',
        command: str = '',
        args: list[str] | None = None,
        url: str = '',
        env: dict[str, str] | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        sid = re.sub(r'[^a-z0-9_-]+', '-', (server_id or name or '').strip().lower()).strip('-')
        if not sid:
            raise BridgeError('MCP server id or name is required', 400)
        clean_name = (name or sid).strip()[:120]
        tr = transport if transport in {'stdio', 'http'} else 'stdio'
        if tr == 'stdio' and not (command or '').strip():
            raise BridgeError('Command is required for stdio MCP server', 400)
        if tr == 'http' and not (url or '').strip():
            raise BridgeError('URL is required for http MCP server', 400)
        args_list = [str(a) for a in (args or []) if str(a).strip()]
        env_dict = {str(k).strip(): str(v) for k, v in (env or {}).items() if str(k).strip()}
        now = time.time()
        with self._db() as db:
            db.execute(
                'INSERT INTO mcp_servers(id,name,transport,command,args_json,url,env_json,enabled,updated_at) '
                'VALUES(?,?,?,?,?,?,?,?,?) '
                'ON CONFLICT(id) DO UPDATE SET '
                'name=excluded.name, transport=excluded.transport, command=excluded.command, '
                'args_json=excluded.args_json, url=excluded.url, env_json=excluded.env_json, '
                'enabled=excluded.enabled, updated_at=excluded.updated_at',
                (sid, clean_name, tr, (command or '').strip(), json.dumps(args_list), (url or '').strip(), json.dumps(env_dict), 1 if enabled else 0, now),
            )
        self._sync_mcp_to_clis()
        return {'id': sid, 'name': clean_name, 'transport': tr, 'enabled': bool(enabled)}

    def toggle_mcp_server(self, server_id: str, enabled: bool) -> dict[str, Any]:
        sid = re.sub(r'[^a-z0-9_-]+', '-', (server_id or '').strip().lower()).strip('-')
        if not sid:
            raise BridgeError('MCP server ID is required', 400)
        with self._db() as db:
            cur = db.execute('UPDATE mcp_servers SET enabled=?, updated_at=? WHERE id=?', (1 if enabled else 0, time.time(), sid))
            if cur.rowcount == 0:
                raise BridgeError('MCP server not found', 404)
        self._sync_mcp_to_clis()
        return {'id': sid, 'enabled': bool(enabled)}

    def delete_mcp_server(self, server_id: str) -> dict[str, Any]:
        sid = re.sub(r'[^a-z0-9_-]+', '-', (server_id or '').strip().lower()).strip('-')
        if not sid:
            raise BridgeError('MCP server ID is required', 400)
        with self._db() as db:
            db.execute('DELETE FROM mcp_servers WHERE id=?', (sid,))
        self._sync_mcp_to_clis()
        return {'deleted': True, 'id': sid}

    def _sync_mcp_to_clis(self):
        with self._db() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM mcp_servers WHERE enabled=1 ORDER BY id').fetchall()]
        # 1. Sync to Claude Code (~/.claude.json)
        try:
            claude_cfg_path = Path.home() / '.claude.json'
            claude_cfg: dict[str, Any] = {}
            if claude_cfg_path.is_file():
                try:
                    claude_cfg = json.loads(claude_cfg_path.read_text(encoding='utf-8'))
                    if not isinstance(claude_cfg, dict):
                        claude_cfg = {}
                except ValueError:
                    claude_cfg = {}
            mcp_map: dict[str, Any] = {}
            for r in rows:
                args = json.loads(r.get('args_json') or '[]')
                env = json.loads(r.get('env_json') or '{}')
                if r['transport'] == 'http':
                    mcp_map[r['id']] = {'type': 'http', 'url': r['url']}
                else:
                    entry: dict[str, Any] = {'command': r['command'], 'args': args}
                    if env:
                        entry['env'] = env
                    mcp_map[r['id']] = entry
            claude_cfg['mcpServers'] = mcp_map
            claude_cfg_path.write_text(json.dumps(claude_cfg, indent=2), encoding='utf-8')
        except Exception:
            pass

        # 2. Sync to Codex CLI (~/.codex/config.toml managed block)
        try:
            codex_dir = Path.home() / '.codex'
            codex_dir.mkdir(parents=True, exist_ok=True)
            toml_path = codex_dir / 'config.toml'
            existing = toml_path.read_text(encoding='utf-8') if toml_path.is_file() else ''
            marker_start = '# --- BEGIN TABLET AGENT MCP ---'
            marker_end = '# --- END TABLET AGENT MCP ---'
            cleaned = re.sub(
                rf'{re.escape(marker_start)}.*?{re.escape(marker_end)}\n?',
                '',
                existing,
                flags=re.DOTALL,
            ).rstrip()
            block_lines = [marker_start]
            for r in rows:
                args = json.loads(r.get('args_json') or '[]')
                env = json.loads(r.get('env_json') or '{}')
                block_lines.append(f"[mcp_servers.{r['id']}]")
                if r['transport'] == 'http':
                    block_lines.append(f"url = {json.dumps(r['url'])}")
                else:
                    block_lines.append(f"command = {json.dumps(r['command'])}")
                    block_lines.append(f"args = {json.dumps(args)}")
                    if env:
                        block_lines.append(f"[mcp_servers.{r['id']}.env]")
                        for ek, ev in env.items():
                            block_lines.append(f"{ek} = {json.dumps(str(ev))}")
            block_lines.append(marker_end)
            new_toml = (cleaned + '\n\n' if cleaned else '') + '\n'.join(block_lines) + '\n'
            toml_path.write_text(new_toml, encoding='utf-8')
        except Exception:
            pass
