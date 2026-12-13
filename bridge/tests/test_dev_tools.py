import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import BridgeError, LocalCore
import dev_tools
from server import create_server


class DevToolsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.core = LocalCore(self.root)

    def test_cli_inventory_uses_the_actual_adapter_path(self):
        binary = self.root / '.npm-global/bin/agy'
        binary.parent.mkdir(parents=True)
        binary.write_text('#!/bin/sh\nprintf "agy 1.4.2\\n"\n')
        binary.chmod(0o700)
        with patch('dev_tools.Path.home', return_value=self.root), patch('dev_tools.shutil.which', return_value=None):
            agents = {item['name']: item for item in self.core.available_agents()}
            ops = self.core.server_ops_status()
            self.assertEqual(agents['antigravity']['path'], str(binary))
            self.assertEqual(agents['antigravity']['version'], '1.4.2')
            self.assertTrue(ops['clis']['agy'])
            self.assertEqual(ops['cli_details']['agy']['path'], str(binary))

    def test_official_agy_installer_requires_a_verifiable_binary(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'fixture script'
        adapter = self.core.adapters['antigravity']
        for verified in ('', '1.4.2'):
            logs = []
            with patch.object(adapter, 'is_available', return_value=False), \
                    patch('urllib.request.urlopen', return_value=response) as download, \
                    patch('core.subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as execute, \
                    patch('dev_tools.version', return_value=verified):
                self.assertEqual(self.core._install_agy(logs.append), bool(verified))
                self.assertEqual(download.call_args.args[0], dev_tools.AGY_INSTALLER)
                self.assertEqual(execute.call_args.args[0], ['bash', '-s'])
                self.assertEqual(execute.call_args.kwargs['input'], b'fixture script')
                self.assertNotIn('GEMINI_API_KEY', execute.call_args.kwargs['env'])

    def test_complete_existing_toolchain_skips_download(self):
        fake_java = self.root / 'jdk/bin/java'
        sdk = self.root / 'custom-sdk'
        for rel in ('platforms/android-35/android.jar', 'build-tools/35.0.0/aapt2', 'platform-tools/adb'):
            path = sdk / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            path.chmod(0o700)
        with patch('dev_tools.Path.home', return_value=self.root), patch.dict(os.environ, {'ANDROID_HOME': str(sdk)}), \
                patch('dev_tools.java17', return_value=(fake_java, '17.0.13')), \
                patch('core.threading.Thread') as thread, patch('urllib.request.urlopen') as download:
            self.core.server_ops_install_android_toolchain()
            thread.call_args.kwargs['target']()
            download.assert_not_called()
            self.assertTrue(self.core.toolchain_job['ok'])
            self.assertEqual(dev_tools.toolchain_env()['JAVA_HOME'], str(fake_java.parent.parent))
            self.assertEqual(self.core._find_adb_binary(), str(sdk / 'platform-tools/adb'))

    def test_pairing_passes_code_on_stdin_and_discards_adb_output(self):
        code = '654321'
        with patch.object(self.core, '_find_adb_binary', return_value='/fixture/adb'), \
                patch('core.subprocess.run') as adb:
            adb.return_value = subprocess.CompletedProcess([], 0, f'Successfully paired {code}', '')
            result = self.core.server_ops_adb_pair('192.168.1.20:37123', code)
            self.assertTrue(result['ok'])
            self.assertNotIn(code, json.dumps(result))
            self.assertEqual(adb.call_args.args[0], ['/fixture/adb', 'pair', '192.168.1.20:37123'])
            self.assertEqual(adb.call_args.kwargs['input'], code + '\n')
            with self.assertRaises(BridgeError):
                self.core.server_ops_adb_pair('8.8.8.8:37123', code)
            with self.assertRaises(BridgeError):
                self.core.server_ops_adb_pair('192.168.1.20:70000', code)
            self.assertEqual(adb.call_count, 1)
            adb.return_value = subprocess.CompletedProcess([], 1, code, '')
            with self.assertRaises(BridgeError) as rejected:
                self.core.server_ops_adb_pair('192.168.1.20:37123', code)
            self.assertNotIn(code, str(rejected.exception))

    def test_missing_mdns_leaves_manual_connection_available(self):
        with patch.object(self.core, '_find_adb_binary', return_value='/fixture/adb'), \
                patch.object(self.core, '_cli_detail', return_value={'version': '1.0.41'}), \
                patch('core.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 0, 'List of devices attached\n', ''),
                    subprocess.CompletedProcess([], 1, '', ''),
                    subprocess.CompletedProcess([], 0, 'connected to 192.168.1.20:45123', ''),
                    subprocess.CompletedProcess([], 0, '192.168.1.20:45123 device model:Tablet\n', ''),
                ]):
            scan = self.core.server_ops_adb_devices(discover=True)
            self.assertTrue(scan['adb_available'])
            self.assertEqual(scan['devices'], [])
            connected = self.core.server_ops_adb_connect('192.168.1.20:45123')
            self.assertTrue(connected['ok'])
            self.assertEqual(connected['devices'][0]['state'], 'device')

    def test_install_route_accepts_legacy_and_current_client_payloads(self):
        server, core = create_server(self.root, 0)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}/v1/server/ops'
        headers = {'Authorization': 'Bearer ' + core.token, 'Content-Type': 'application/json'}
        with patch.object(core, 'server_ops_install_cli', return_value={'started': True}) as install:
            for field in ('cli', 'target'):
                request = Request(url + '/install-cli', json.dumps({field: 'agy'}).encode(), headers)
                with urlopen(request, timeout=2) as response:
                    self.assertTrue(json.load(response)['started'])
            self.assertEqual([call.args for call in install.call_args_list], [('agy',), ('agy',)])
        with self.assertRaises(HTTPError) as error:
            urlopen(Request(url + '/adb/pair', b'{}'), timeout=2)
        with error.exception as response:
            self.assertEqual(response.code, 401)
