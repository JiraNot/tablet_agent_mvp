"""Local agent client for its own Bridge-managed project Preview tab."""
import argparse
import base64
import json
import os
from pathlib import Path
import socket


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('start', 'open', 'frame', 'tap', 'text', 'key', 'scroll'))
    parser.add_argument('args', nargs='*')
    parser.add_argument('--out', type=Path)
    options = parser.parse_args()
    args = options.args
    action = options.action
    request = {'action': action, 'event': {'kind': 'frame' if action == 'open' else action}}
    try:
        if action == 'start':
            request['repository'], = args
        if action == 'open':
            request['repository'], request['path'] = args
        if action == 'tap':
            x, y = map(float, args)
            request['event'].update(x=x, y=y)
        if action in ('text', 'key'):
            request['event'][action] = ' '.join(args)
        if action == 'scroll':
            request['event'].update(x=0.5, y=0.5, dy=int(args[0]))
        if options.out and (action == 'start' or options.out.suffix.lower() not in {'.jpg', '.jpeg'}
                            or not options.out.resolve().is_relative_to(Path.cwd())):
            parser.error('Use a workspace-relative .jpg or .jpeg output path')
        endpoint = os.environ['TABLET_PREVIEW_SOCKET']
        request.update(task=os.environ['TABLET_PREVIEW_TASK'], grant=os.environ['TABLET_PREVIEW_GRANT'])
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(30)
            client.connect('\0' + endpoint[1:])
            client.sendall(json.dumps(request).encode() + b'\n')
            with client.makefile('rb') as stream:
                reply = json.loads(stream.readline(2 * 1024 * 1024))
        if reply.get('error'):
            parser.exit(1, reply['error'] + '\n')
        if action == 'start':
            print('Managed project preview: ' + reply['status'])
        elif options.out:
            options.out.parent.mkdir(parents=True, exist_ok=True)
            # Use exclusive creation so an existing file or symlink cannot be overwritten.
            with options.out.open('xb') as target:
                target.write(base64.b64decode(reply['image'], validate=True))
            print(options.out)
        else:
            print('Preview tab ready')
    except (OSError, ValueError, KeyError, IndexError):
        parser.exit(1, 'Project Preview unavailable or invalid input. Check that its dev server is running.\n')


if __name__ == '__main__':
    main()
