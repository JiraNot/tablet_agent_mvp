import base64
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from urllib.parse import quote
from urllib.request import Request, urlopen

from bridge.core import LocalCore
from bridge.server import Handler


TEST_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+aD1sAAAAASUVORK5CYII="
)


FAKE_CODEX_APP_SERVER = """#!/usr/bin/env python3
import base64
import json
import os
import pathlib
import sys
import time

root = pathlib.Path(os.environ["FAKE_CODEX_LOG_DIR"])
calls_file = root / "rpc_calls.jsonl"
mode_env = os.environ.get("FAKE_APP_SERVER_SCENARIO", "normal")

if len(sys.argv) < 2 or sys.argv[1] != "app-server":
    sys.exit(2)

def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

active_thread = "thread-appserver-123456"
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    if msg.get("method") == "turn/start":
        for item in msg["params"]["input"]:
            if item["type"] == "localImage":
                item["received_data_b64"] = base64.b64encode(pathlib.Path(item["path"]).read_bytes()).decode()
    with calls_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(msg) + "\\n")

    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        emit({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "userAgent": "tablet-agent/0.171.0",
                "codexHome": str(root),
                "platformFamily": "unix",
                "platformOs": "linux",
            },
        })
    elif method in ("thread/start", "thread/resume"):
        if method == "thread/resume":
            active_thread = params.get("threadId") or "thread-resumed-999999"
        else:
            active_thread = "thread-appserver-123456"
        emit({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "thread": {"id": active_thread, "sessionId": active_thread},
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "thread/started",
            "params": {"thread": {"id": active_thread}},
        })
    elif method == "turn/start":
        turn_id = "turn-001"
        emit({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"turn": {"id": turn_id, "status": "inProgress"}},
        })
        emit({
            "jsonrpc": "2.0",
            "method": "turn/started",
            "params": {"threadId": active_thread, "turn": {"id": turn_id, "status": "inProgress"}},
        })

        if mode_env == "error":
            emit({
                "jsonrpc": "2.0",
                "method": "turn/completed",
                "params": {
                    "threadId": active_thread,
                    "turn": {
                        "id": turn_id,
                        "status": "failed",
                        "error": {"code": "model_error", "message": "Simulated upstream model failure"},
                        "items": [],
                    },
                },
            })
            continue

        if mode_env == "cancel":
            # Wait for turn/interrupt or termination
            for cancel_line in sys.stdin:
                cmsg = json.loads(cancel_line.strip())
                with calls_file.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(cmsg) + "\\n")
                if cmsg.get("method") == "turn/interrupt":
                    emit({
                        "jsonrpc": "2.0",
                        "method": "turn/completed",
                        "params": {
                            "threadId": active_thread,
                            "turn": {"id": turn_id, "status": "interrupted", "items": []},
                        },
                    })
                    break
            continue

        if mode_env == "steer":
            for steer_line in sys.stdin:
                steer = json.loads(steer_line)
                with calls_file.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(steer) + "\\n")
                if (steer.get("method") != "turn/steer"
                        or steer["params"].get("expectedTurnId") != turn_id):
                    sys.exit(3)
                if steer["params"]["input"][0]["text"] == "Reject fixture":
                    emit({"jsonrpc": "2.0", "id": steer["id"], "error": {"code": -32602}})
                    continue
                emit({"jsonrpc": "2.0", "id": steer["id"], "result": {"turnId": turn_id}})
                break

        if mode_env == "approval":
            emit({
                "jsonrpc": "2.0",
                "id": "srv-approval-1",
                "method": "item/commandExecution/requestApproval",
                "params": {
                    "kind": "command",
                    "threadId": active_thread,
                    "turnId": turn_id,
                    "itemId": "cmd-1",
                    "startedAtMs": 1000,
                    "environmentId": "local",
                    "command": "npm test",
                    "cwd": params.get("cwd", "."),
                },
            })
            resp_line = sys.stdin.readline().strip()
            resp = json.loads(resp_line)
            with calls_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(resp) + "\\n")
            decision = (resp.get("result") or {}).get("decision")
            if decision != "accept":
                emit({
                    "jsonrpc": "2.0",
                    "method": "turn/completed",
                    "params": {
                        "threadId": active_thread,
                        "turn": {
                            "id": turn_id,
                            "status": "failed",
                            "error": {"message": f"Approval declined: {decision}"},
                            "items": [],
                        },
                    },
                })
                continue

        # Stream tool + delta + completed message
        emit({
            "jsonrpc": "2.0",
            "method": "item/started",
            "params": {
                "threadId": active_thread,
                "turnId": turn_id,
                "startedAtMs": 1000,
                "item": {
                    "type": "commandExecution",
                    "id": "item-tool-1",
                    "command": "ls -la",
                    "status": "inProgress",
                },
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "item/completed",
            "params": {
                "threadId": active_thread,
                "turnId": turn_id,
                "completedAtMs": 1010,
                "item": {
                    "type": "commandExecution",
                    "id": "item-tool-1",
                    "command": "ls -la",
                    "status": "completed",
                },
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "item/started",
            "params": {
                "threadId": active_thread,
                "turnId": turn_id,
                "startedAtMs": 1020,
                "item": {"type": "agentMessage", "id": "msg-1", "text": ""},
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "item/agentMessage/delta",
            "params": {
                "threadId": active_thread,
                "turnId": turn_id,
                "itemId": "msg-1",
                "delta": "Structured ",
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "item/agentMessage/delta",
            "params": {
                "threadId": active_thread,
                "turnId": turn_id,
                "itemId": "msg-1",
                "delta": "app-server response.",
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "item/completed",
            "params": {
                "threadId": active_thread,
                "turnId": turn_id,
                "completedAtMs": 1030,
                "item": {
                    "type": "agentMessage",
                    "id": "msg-1",
                    "text": "Structured app-server response.",
                },
            },
        })
        emit({
            "jsonrpc": "2.0",
            "method": "turn/completed",
            "params": {
                "threadId": active_thread,
                "turn": {
                    "id": turn_id,
                    "status": "completed",
                    "items": [
                        {
                            "type": "agentMessage",
                            "id": "msg-1",
                            "text": "Structured app-server response.",
                        }
                    ],
                },
            },
        })
"""


class CodexAppServerHarnessTests(unittest.TestCase):
    """M3 Adapter Test Harness covering start, stream, cancel, resume, error, approval, and reconnect."""

    def setUp(self):
        import sys
        kwargs = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}
        self.tmp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        codex_py = self.bin_dir / "codex.py"
        codex_py.write_text(FAKE_CODEX_APP_SERVER, encoding="utf-8")
        codex_py.chmod(codex_py.stat().st_mode | stat.S_IEXEC)
        if os.name == "nt":
            import sys
            (self.bin_dir / "codex.cmd").write_text(f'@"{sys.executable}" "%~dp0codex.py" %*\r\n', encoding="utf-8")
        else:
            sh = self.bin_dir / "codex"
            sh.write_text(FAKE_CODEX_APP_SERVER, encoding="utf-8")
            sh.chmod(sh.stat().st_mode | stat.S_IEXEC)
        self.env = {
            "PATH": f"{self.bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "FAKE_CODEX_LOG_DIR": str(self.root),
        }
        self.core = LocalCore(self.root / "home")
        self.core.update_settings({"codex_use_app_server": True})
        self.core.create_project("app_proj")

    def until_terminal(self, tid: str, timeout: float = 8.0) -> str:
        end = time.time() + timeout
        while time.time() < end:
            st = self.core.task(tid)["status"]
            if st in {"PLANNED", "COMPLETED", "NEEDS_VERIFICATION", "FAILED", "CANCELLED", "BLOCKED_SETUP", "INTERRUPTED"}:
                return st
            time.sleep(0.04)
        self.fail(f"Task {tid} did not reach terminal state; still {self.core.task(tid)['status']}")

    def read_rpc_calls(self) -> list[dict]:
        p = self.root / "rpc_calls.jsonl"
        if not p.exists():
            return []
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]

    def test_start_stream_and_resume_over_app_server_json_rpc(self):
        with patch.dict(os.environ, self.env):
            t1 = self.core.start_task("app_proj", "First app-server plan", "plan")
            self.assertEqual(self.until_terminal(t1["id"]), "PLANNED")
            events = self.core.events_page(t1["id"], 0)["events"]
            kinds = [e["kind"] for e in events]
            self.assertIn("thread", kinds)
            self.assertIn("tool", kinds)
            self.assertIn("message", kinds)
            msgs = [e["message"] for e in events if e["kind"] == "message"]
            self.assertIn("Structured app-server response.", msgs)

            # Second turn in same project resumes the persisted thread via thread/resume
            t2 = self.core.start_task("app_proj", "Follow-up via app-server", "plan", task_id=t1["id"])
            self.assertEqual(self.until_terminal(t2["id"]), "PLANNED")

        calls = self.read_rpc_calls()
        methods = [c.get("method") for c in calls if "method" in c]
        self.assertIn("initialize", methods)
        self.assertIn("initialized", methods)
        self.assertIn("thread/start", methods)
        self.assertIn("turn/start", methods)
        self.assertIn("thread/resume", methods)
        resume_call = next(c for c in calls if c.get("method") == "thread/resume")
        self.assertEqual(resume_call["params"]["threadId"], "thread-appserver-123456")

    def test_steer_rejection_preserves_queue_and_acknowledgment_consumes_it(self):
        def wait_until(condition):
            for _ in range(300):
                if condition():
                    return
                time.sleep(0.01)
            self.fail("Steer fixture did not reach the expected state")

        with patch.dict(os.environ, self.env | {"FAKE_APP_SERVER_SCENARIO": "steer"}):
            tid = self.core.start_task("app_proj", "Start fixture", "plan")["id"]
            self.addCleanup(self.core.cancel, tid)
            self.core.start_task("app_proj", "Original fixture", "plan", task_id=tid, queue_if_busy=True)
            wait_until(lambda: self.core.chat_queue(tid)["items"][0]["can_steer"])
            item = self.core.chat_queue(tid)["items"][0]["id"]
            self.core.steer_chat_queue(tid, item, "Reject fixture")
            wait_until(lambda: self.core.chat_queue(tid)["items"][0]["can_steer"])
            self.assertEqual(self.core.task(tid)["queued_count"], 1)
            self.assertEqual(self.core.chat_queue(tid)["items"][0]["prompt"], "Reject fixture")
            self.core.steer_chat_queue(tid, item, "Accepted fixture")
            self.assertEqual(self.until_terminal(tid), "PLANNED")
            self.assertEqual(self.core.chat_queue(tid)["items"], [])
            self.assertEqual([event["message"] for event in self.core.events(tid) if event["kind"] == "user"],
                             ["Accepted fixture"])
        calls = self.read_rpc_calls()
        self.assertEqual(sum(call.get("method") == "turn/start" for call in calls), 1)
        self.assertEqual(sum(call.get("method") == "turn/steer" for call in calls), 2)

    def test_exec_passes_image_bytes_and_keeps_prompt_separate_on_resume(self):
        self.core.update_settings({"codex_use_app_server": False})
        image_data = b"\x89PNG\r\n\x1a\nfixture"
        self.core.save_attachment("app_proj", "screenshot.png", base64.b64encode(image_data).decode())
        commands = []

        def run(task_id, command, *args, **kwargs):
            commands.append(command)
            image_path = Path(command[command.index("--image") + 1])
            self.assertEqual(image_path.read_bytes(), image_data)
            self.core.thread_candidates[task_id] = "example-thread"
            return 0, ""

        with patch.dict(os.environ, self.env), patch.object(self.core, "_run", side_effect=run):
            first = self.core.start_task("app_proj", "[Attachment Image: screenshot.png]", "plan")
            self.assertEqual(self.until_terminal(first["id"]), "PLANNED")
            followup = self.core.start_task(
                "app_proj", "Again\n[Attachment Image: screenshot.png]", "plan", task_id=first["id"]
            )
            self.assertEqual(self.until_terminal(followup["id"]), "PLANNED")

        self.assertNotIn("resume", commands[0])
        self.assertEqual(commands[1][commands[1].index("resume") + 1], "example-thread")
        for command in commands:
            self.assertEqual(command[-2], "--")
            self.assertIn("[Attachment Image: screenshot.png]", command[-1])

    def test_image_attachments_reach_new_and_resumed_app_server_turns(self):
        image = self.core.save_attachment("app_proj", "รูป test.png", TEST_PNG)["path"]
        with patch.dict(os.environ, self.env):
            first = self.core.start_task("app_proj", "Describe this\n[Attachment Image: รูป test.png]", "plan")
            self.assertEqual(self.until_terminal(first["id"]), "PLANNED")
            followup = self.core.start_task(
                "app_proj", f"Look again\n[Attached: {image}]", "plan", task_id=first["id"]
            )
            self.assertEqual(self.until_terminal(followup["id"]), "PLANNED")
            text_only = self.core.start_task("app_proj", "Thanks", "plan", task_id=first["id"])
            self.assertEqual(self.until_terminal(text_only["id"]), "PLANNED")
        turns = [call["params"]["input"] for call in self.read_rpc_calls() if call.get("method") == "turn/start"]
        for inputs in turns[:2]:
            self.assertEqual([item["type"] for item in inputs], ["text", "localImage"])
            self.assertEqual(inputs[1]["received_data_b64"], TEST_PNG)
        self.assertEqual([item["type"] for item in turns[2]], ["text"])

    def test_android_chat_image_upload_download_and_task_over_http(self):
        class TestHandler(Handler):
            core = self.core

        with ThreadingHTTPServer(("127.0.0.1", 0), TestHandler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"
            headers = {"Authorization": "Bearer " + self.core.token, "Content-Type": "application/json"}

            def post(path, payload, expected_status):
                request = Request(url + path, json.dumps(payload).encode(), headers, method="POST")
                with urlopen(request, timeout=4) as response:
                    self.assertEqual(response.status, expected_status)
                    return json.load(response)

            try:
                project_url = "/v1/projects/app_proj"
                uploaded = post(project_url + "/attachments", {"filename": "capture.png", "data_b64": TEST_PNG}, 201)
                path = uploaded["path"]
                preview_url = url + project_url + "/file/download?path=" + quote(path, safe="")
                with urlopen(Request(preview_url, headers=headers), timeout=4) as preview:
                    self.assertTrue(preview.headers["Content-Disposition"].startswith("attachment;"))
                    self.assertEqual(preview.read(), base64.b64decode(TEST_PNG))

                prompt = f"Describe this capture.\n\n[Attachment Image: {path}]"
                with patch.dict(os.environ, self.env):
                    task = post("/v1/tasks", {"project": "app_proj", "prompt": prompt, "mode": "plan"}, 202)
                    self.assertEqual(self.until_terminal(task["id"]), "PLANNED")

                task_url = url + f"/v1/tasks/{task['id']}"
                with urlopen(Request(task_url, headers=headers), timeout=4) as persisted:
                    self.assertEqual(json.load(persisted)["prompt"], prompt)
                turn = next(call for call in self.read_rpc_calls() if call.get("method") == "turn/start")
                text_input, image_input = turn["params"]["input"]
                self.assertEqual(text_input["type"], "text")
                self.assertEqual(image_input["type"], "localImage")
                self.assertEqual(image_input["received_data_b64"], TEST_PNG)
            finally:
                server.shutdown()
                thread.join()

    def test_invalid_image_attachments_do_not_reach_codex(self):
        project = self.core.workspaces / "app_proj"
        self.core.save_attachment("app_proj", "bad.png", base64.b64encode(b"not an image").decode())
        (project / "other.png").write_bytes(b"outside the attachments directory")
        (project / ".agents/attachments/link.png").symlink_to("../../other.png")
        references = ("../../other.png", "link.png", "bad.png", "missing.png")
        with patch.dict(os.environ, self.env):
            for reference in references:
                with self.subTest(reference=reference):
                    task = self.core.start_task("app_proj", f"[Attachment Image: {reference}]", "plan")
                    self.assertEqual(self.until_terminal(task["id"]), "FAILED")
        self.assertEqual(self.read_rpc_calls(), [])

    def test_app_server_approval_allow_and_deny(self):
        env_allow = {**self.env, "FAKE_APP_SERVER_SCENARIO": "approval"}
        with patch.dict(os.environ, env_allow):
            task = self.core.start_task("app_proj", "Run command requiring approval", "plan")
            # Wait until WAITING_APPROVAL and pending approval row appear
            deadline = time.time() + 5.0
            pending = []
            while time.time() < deadline:
                pending = [a for a in self.core.approvals(task["id"]) if a["status"] == "PENDING"]
                if pending:
                    break
                time.sleep(0.04)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["type"], "command_execution")
            self.assertEqual(pending[0]["target"], "npm test")

            # Approve via native supervisor API -> sends JSON-RPC result {decision: "accept"} to app-server stdin
            self.core.resolve_approval(task["id"], pending[0]["id"], "allow")
            self.assertEqual(self.until_terminal(task["id"]), "PLANNED")

        calls = self.read_rpc_calls()
        approval_resps = [c for c in calls if c.get("id") == "srv-approval-1"]
        self.assertEqual(len(approval_resps), 1)
        self.assertEqual(approval_resps[0]["result"]["decision"], "accept")

        # Now test denial
        (self.root / "rpc_calls.jsonl").unlink(missing_ok=True)
        with patch.dict(os.environ, env_allow):
            task2 = self.core.start_task("app_proj", "Run command that will be denied", "plan")
            deadline = time.time() + 5.0
            pending2 = []
            while time.time() < deadline:
                pending2 = [a for a in self.core.approvals(task2["id"]) if a["status"] == "PENDING"]
                if pending2:
                    break
                time.sleep(0.04)
            self.assertEqual(len(pending2), 1)
            self.core.resolve_approval(task2["id"], pending2[0]["id"], "deny")
            self.assertEqual(self.until_terminal(task2["id"]), "FAILED")

        calls2 = self.read_rpc_calls()
        deny_resps = [c for c in calls2 if c.get("id") == "srv-approval-1"]
        self.assertEqual(len(deny_resps), 1)
        self.assertEqual(deny_resps[0]["result"]["decision"], "decline")

    def test_app_server_error_and_cancel_and_reconnect_replay(self):
        # 1. Error handling
        env_err = {**self.env, "FAKE_APP_SERVER_SCENARIO": "error"}
        with patch.dict(os.environ, env_err):
            t_err = self.core.start_task("app_proj", "Trigger model error", "plan")
            self.assertEqual(self.until_terminal(t_err["id"]), "FAILED")
            err_events = [e for e in self.core.events_page(t_err["id"], 0)["events"] if e["kind"] == "error"]
            self.assertTrue(any("Simulated upstream model failure" in e["message"] for e in err_events))

        # 2. Mid-turn Cancel sending turn/interrupt
        (self.root / "rpc_calls.jsonl").unlink(missing_ok=True)
        env_cancel = {**self.env, "FAKE_APP_SERVER_SCENARIO": "cancel"}
        with patch.dict(os.environ, env_cancel):
            t_cancel = self.core.start_task("app_proj", "Long running turn to cancel", "plan")
            deadline = time.time() + 5.0
            while time.time() < deadline:
                if any(c.get("method") == "turn/start" for c in self.read_rpc_calls()):
                    break
                time.sleep(0.04)
            time.sleep(0.08)
            cancelled = self.core.cancel(t_cancel["id"])
            self.assertEqual(cancelled["status"], "CANCELLED")
            self.assertEqual(self.until_terminal(t_cancel["id"]), "CANCELLED")

        # 3. Reconnect cursor replay across pages
        full_page = self.core.events_page(t_err["id"], 0)
        self.assertTrue(len(full_page["events"]) >= 2)
        first_seq = full_page["events"][0]["seq"]
        page2 = self.core.events_page(t_err["id"], first_seq)
        all_seqs = [first_seq] + [e["seq"] for e in page2["events"]]
        self.assertEqual(all_seqs, [e["seq"] for e in full_page["events"]])
        self.assertFalse(page2["gap_detected"])


if __name__ == "__main__":
    unittest.main()
