"""Resolve the Bridge user's CLI and Android toolchain consistently."""
import os
from pathlib import Path
import re
import shutil
import subprocess

AGY_INSTALLER = 'https://antigravity.google/cli/install.sh'


def executable(binary):
    path = shutil.which(binary)
    if path:
        return path
    for folder in ('.local/bin', '.npm-global/bin'):
        path = Path.home() / folder / binary
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return ''


def version(command, flag='--version'):
    if not command:
        return ''
    try:
        result = subprocess.run([*command, flag], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return ''
    if result.returncode:
        return ''
    lines = (result.stdout + '\n' + result.stderr).splitlines()
    for line in lines:
        match = re.search(r'(?<!\d)v?(\d+\.\d+(?:[.\-+][a-zA-Z0-9]+)*)(?!\d)', line)
        if match:
            return match.group(1)
    return ''


def sdk_candidates():
    candidates = [os.environ.get('ANDROID_HOME'), os.environ.get('ANDROID_SDK_ROOT'),
                  str(Path.home() / 'Android/Sdk'), str(Path.home() / 'android-sdk')]
    return tuple(dict.fromkeys(Path(value).expanduser() for value in candidates if value))


def sdk_ready(path):
    return bool(path and (path / 'platforms/android-35/android.jar').is_file()
                and (path / 'build-tools/35.0.0/aapt2').is_file()
                and (path / 'platform-tools/adb').is_file()
                and os.access(path / 'platform-tools/adb', os.X_OK))


def sdk_path():
    paths = sdk_candidates()
    return next((p for p in paths if sdk_ready(p)), None) or next((p for p in paths if p.is_dir()), None)


def java17():
    home = os.environ.get('JAVA_HOME')
    candidates = ([Path(home) / 'bin/java'] if home else [])
    found = executable('java')
    if found:
        candidates.append(Path(found))
    candidates += [Path.home() / 'Android/jdk-17/bin/java']
    candidates += sorted(Path('/usr/lib/jvm').glob('*17*/bin/java'))
    for path in dict.fromkeys(candidates):
        if not path.is_file() or not os.access(path, os.X_OK):
            continue
        resolved = path.resolve()
        found_version = version([str(resolved)], '-version')
        if found_version.startswith('17.'):
            return resolved, found_version
    return None, ''


def toolchain_env():
    """Process-local overrides. Shell startup files are unnecessary for Bridge jobs."""
    env = os.environ.copy()
    java, _ = java17()
    sdk = sdk_path()
    directories = []
    if java:
        env['JAVA_HOME'] = str(java.parent.parent)
        directories.append(str(java.parent))
    if sdk:
        env.update(ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk))
        directories.append(str(sdk / 'platform-tools'))
    if directories:
        env['PATH'] = os.pathsep.join([*directories, env.get('PATH', '')])
    return env
