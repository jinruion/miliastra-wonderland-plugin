"""`game play WORK --open` for a game played on its screen: its play page, served on this computer so that what is
tried there goes straight back into the work folder.

Parameters and regression cases go through `game update --review` into a new version beside the folder, from the
sources the level was made from; feedback goes into the folder's `feedback/`. The page then reloads on the new version.
"""
import json
from pathlib import Path
import re
import tempfile
import threading
import time

from authoring_io import read_json, write_json
from game_history import playtest_entry, read_snapshot

IDLE = 1800                     # seconds without a page before the server stops
LIMIT = 256 * 1024              # bytes of one message from the page


def next_folder(folder):
    """A new folder beside FOLDER for the version written back: 作品, 作品-2, 作品-3 …"""
    stem = re.sub(r'-\d+$', '', folder.name)
    for n in range(2, 1000):
        candidate = folder.with_name(f'{stem}-{n}')
        if not candidate.exists():
            return candidate
    raise ValueError('作品旁的版本目录太多了')


def write_back(folder, export):
    """Make the next version of FOLDER with the parameters or cases a play page exported."""
    from game_build import BASELINE
    from game_history import archive_sources, resume
    from game_update import update

    if not isinstance(export, dict):
        raise ValueError('页面发来的修改无效')
    snapshot, _ = read_snapshot(folder)
    target = next_folder(folder)
    with tempfile.TemporaryDirectory(prefix='mw-write-back-') as work:
        # The sources the level was made from, never the draft in source/: only what was tried goes in.
        source = Path(work) / 'source'
        archive_sources(snapshot[BASELINE], source)
        write_json(Path(work) / 'review.json', export)
        update(source / 'game.json', folder, target, review=Path(work) / 'review.json')
    notes = []
    if resume(folder)['unbuilt_changes']:
        notes.append('作品文件夹 source 里还有没制作的改动，这次没有带上。')
    return target, notes


def make_server(folder, port=0):
    """A server on this computer for the play page of FOLDER, not yet serving. Its `current` is the version shown."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from miliastra.play.live import keep

    current, lock, seen = [Path(folder).resolve()], threading.Lock(), [time.time()]

    def page():
        folder = current[0]
        version = read_json(folder / 'level/manifest.json').get('version') or {}
        entry = playtest_entry(folder, version.get('level_sha256'))
        if not entry:
            raise ValueError('这一版没有可用的试玩页')
        return (folder / entry['path']).read_bytes()

    def handle(message):
        kind = message.get('type')
        if kind == 'feedback':
            value = message.get('value')
            if not isinstance(value, dict) or value.get('schema') != 'miliastra-feedback/v1':
                raise ValueError('反馈无效')
            return {'type': 'saved', 'path': keep(current[0] / 'feedback', value)}
        if kind == 'apply':
            target, notes = write_back(current[0], message.get('export'))
            version = read_json(target / 'level/manifest.json').get('version') or {}
            reload = bool(playtest_entry(target, version.get('level_sha256')))
            if reload:
                current[0] = target
            else:
                notes.append('新版本没有试玩页，请让 AI 看看。')
            return {'type': 'applied', 'folder': str(target), 'name': target.name, 'notes': notes, 'reload': reload}
        raise ValueError('未知的请求')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _send(self, status, body, kind):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != '/':
                return self._send(404, b'', 'text/plain')
            seen[0] = time.time()
            with lock:
                try:
                    body = page()
                except (OSError, ValueError) as exc:
                    return self._send(500, str(exc).encode('utf-8'), 'text/plain; charset=utf-8')
            self._send(200, body, 'text/html; charset=utf-8')

        def do_POST(self):
            if self.path != '/api' or self.headers.get('Origin') not in (None, f'http://{self.headers.get("Host")}'):
                return self._send(403, b'', 'text/plain')
            size = int(self.headers.get('Content-Length', 0))
            if size > LIMIT:
                return self._send(413, b'', 'text/plain')
            try:
                message = json.loads(self.rfile.read(size) or b'{}')
                with lock:
                    seen[0] = time.time()
                    replies = [handle(message)]
            except Exception as exc:
                replies = [{'type': 'failure', 'message': str(exc)[:300] or type(exc).__name__}]
            self._send(200, json.dumps(replies, ensure_ascii=False).encode('utf-8'), 'application/json')

    page()
    found = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    found.current, found.seen = current, seen
    return found


def serve(folder, *, port=0, browser=True):
    """Serve the play page of FOLDER until it is left alone for half an hour or stopped with Ctrl+C."""
    import webbrowser

    server = make_server(folder, port)
    current, seen = server.current, server.seen
    address = f'http://127.0.0.1:{server.server_address[1]}/'
    print(json.dumps({'status': 'serving', 'url': address, 'stop': 'Ctrl+C，或半小时没有打开页面时自动结束'}, ensure_ascii=False), flush=True)
    if browser:
        webbrowser.open(address)

    def watch():
        while time.time() - seen[0] < IDLE:
            time.sleep(5)
        server.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return {'status': 'stopped', 'url': address, 'folder': str(current[0])}
