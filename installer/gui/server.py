# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""The desktop installer: installer/bb2droid in a window.

A small web server on 127.0.0.1 serves one page (static/) and a JSON interface; the page is
opened as an app window of Edge or Chrome when one is installed, otherwise in the default
browser. Every run goes through installer/lib exactly as the command line does
(`cli.main(arguments, ui)`): the same checks, the same steps, the same log, the same typed
confirmation before the card is erased. The window only shows the lines the command line would
print and asks the questions it would ask.

Who can talk to the server: it listens on 127.0.0.1 only; every request must carry the random
token of this start (in the page address, then in the X-B2D-Token header); the Host header must
name 127.0.0.1 or localhost at this port, against DNS rebinding; POST bodies must be JSON, so a
page elsewhere cannot send them without a CORS preflight, which this server never answers.

Python 3.8 or later, standard library only.
"""
import hmac
import http.server
import json
import os
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(HERE)
STATIC = os.path.join(HERE, 'static')
if INSTALLER not in sys.path:
    sys.path.insert(0, INSTALLER)
from lib import VERSION, cli, emmc as emmclib, profile, release as releaselib, transport  # noqa: E402

TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml'}
PHRASE = re.compile(r'type exactly:\s+(.+?)\s*$')
CONFIG_KEYS = ('ssh_key', 'login_user', 'root_helper', 'phone_address', 'host_address')
_VALUE = re.compile(r'[^\r\n\x00]{0,400}\Z')
_ADDRESS = re.compile(r'([0-9]{1,3}\.){3}[0-9]{1,3}\Z')
STATUS_WORDS = {0: 'done', 2: 'usage', 3: 'refused', 4: 'failed'}


def config_dir():
    return os.environ.get('BB2DROID_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.config', 'bb2droid')


class Runs:
    """What the page sees: the lines of the current run, its result, and a pending question."""

    def __init__(self):
        self.lock = threading.Lock()
        self.lines = []
        self.run_id = 0
        self.busy = None
        self.result = None
        self.question = None
        self._answer = None
        self._answered = threading.Event()
        self.last_seen = None

    def start(self, command):
        with self.lock:
            if self.busy:
                return False
            self.run_id += 1
            self.busy = command
            self.lines = []
            self.result = None
            self.question = None
            return True

    def say(self, text):
        with self.lock:
            self.lines.extend(str(text).split('\n'))

    def ask(self):
        """Block the run until the page answers. The question is the lines since the last question."""
        with self.lock:
            shown = self.lines[-12:]
            phrase = None
            for line in reversed(shown):
                found = PHRASE.search(line)
                if found:
                    phrase = found.group(1)
                    break
            self._answered.clear()
            self._answer = None
            self.question = {'lines': shown, 'phrase': phrase}
        self._answered.wait()
        with self.lock:
            self.question = None
            answer, self._answer = self._answer, None
        return answer

    def answer(self, text):
        with self.lock:
            if self.question is None:
                return False
            self._answer = text
        self._answered.set()
        return True

    def finish(self, command, status):
        with self.lock:
            self.busy = None
            self.result = {'command': command, 'status': status, 'word': STATUS_WORDS.get(status, 'failed')}

    def snapshot(self, since):
        with self.lock:
            self.last_seen = time.monotonic()
            return {'run': self.run_id, 'busy': self.busy, 'result': self.result, 'question': self.question,
                    'lines': self.lines[since:], 'count': len(self.lines)}


class Ui:
    """cli.Ui for the window: say() goes to the page, ask() waits for the page."""

    def __init__(self, runs):
        self.runs = runs

    def say(self, text):
        self.runs.say(text)

    def ask(self):
        return self.runs.ask()


def arguments_for(command, options):
    """The command line of a run asked for by the page. Unknown or malformed options are refused."""
    flag = lambda name: bool(options.get(name))  # noqa: E731
    if command == 'status':
        return ['status']
    if command == 'collect-logs':
        return ['logs', '--collect']
    if command == 'install':
        folder = options.get('release')
        if not isinstance(folder, str) or not folder or not os.path.isdir(folder):
            raise ValueError('choose a release folder')
        flavour = options.get('flavour', 'standard')
        if flavour not in releaselib.FLAVOURS:
            raise ValueError('unknown flavour')
        argv = ['install', '--release', folder, '--flavour', flavour]
        storage = options.get('storage', 'sd')
        if storage not in ('sd', 'emmc'):
            raise ValueError('unknown storage')
        wipe = options.get('wipe', 'keep')
        if wipe == 'android':
            argv.append('--wipe-android-data')
        elif wipe == 'card' and storage == 'sd':
            argv.append('--wipe-data')
        elif wipe != 'keep':
            raise ValueError('unknown wipe choice')
        if storage == 'emmc':
            argv += ['--storage', 'emmc']
            # 0 or none: no size given, the installer keeps what is there (or makes the default size)
            size = options.get('userdata_gib') or 0
            if isinstance(size, bool) or not isinstance(size, int) or \
                    (size and not emmclib.MIN_USERDATA_GIB <= size <= emmclib.MAX_USERDATA_GIB):
                raise ValueError('the user data size is out of range')
            if size:
                argv += ['--userdata-gib', str(size)]
        if flag('with_autostart'):
            argv.append('--with-autostart')
        if flag('without_app'):
            argv.append('--without-app')
        for check in ('battery', 'space'):
            if flag('skip_' + check):
                argv += ['--skip-check', check]
    elif command == 'uninstall':
        argv = ['uninstall']
        if flag('keep_hook'):
            argv.append('--keep-hook')
        if flag('blank_card'):
            argv.append('--blank-card')
    else:
        raise ValueError('unknown command')
    if flag('dry_run'):
        argv.append('--dry-run')
    if flag('break_lock'):
        argv.append('--break-lock')
    return argv


def run_command(runs, command, argv):
    status = 4
    try:
        status = cli.main(argv, Ui(runs))
    except Exception as problem:        # noqa: BLE001 - shown in the window, the run ends as failed
        runs.say('')
        runs.say('FAILED: the installer stopped on an unexpected error: %s' % problem.__class__.__name__)
    finally:
        runs.finish(command, status)


# ---- what the page reads ----

def read_config():
    values = {key: '' for key in CONFIG_KEYS}
    try:
        found = transport.read_config(config_dir())
    except transport.Refusal as problem:
        return values, str(problem)
    for key in CONFIG_KEYS:
        values[key] = found.get(key, '')
    return values, None


def write_config(values):
    """Write the keys the window manages into `config`, keeping every other line of the file as it is."""
    for key, value in values.items():
        if key not in CONFIG_KEYS or not isinstance(value, str) or not _VALUE.match(value):
            raise ValueError('bad value for %s' % key)
    for key in ('phone_address', 'host_address'):
        if values.get(key) and not _ADDRESS.match(values[key]):
            raise ValueError('%s is not an IPv4 address' % key)
    if values.get('login_user') and not re.match(r'[a-z_][a-z0-9_-]{0,31}\Z', values['login_user']):
        raise ValueError('login_user is not a user name')
    if values.get('root_helper') and not re.match(r'/[A-Za-z0-9._/-]{1,200}\Z', values['root_helper']):
        raise ValueError('root_helper must be an absolute path on the phone')
    folder = config_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, 'config')
    kept = []
    if os.path.exists(path):
        with open(path, encoding='utf-8') as old:
            for line in old:
                key = line.split('=', 1)[0].strip()
                if key not in CONFIG_KEYS:
                    kept.append(line.rstrip('\r\n'))
    lines = kept + ['%s=%s' % (key, values[key]) for key in CONFIG_KEYS if values.get(key)]
    descriptor = os.open(path + '.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as new:
        new.write('\n'.join(lines) + '\n')
    os.replace(path + '.new', path)
    if os.name != 'nt':
        os.chmod(path, 0o600)


def checks():
    """What the computer has for a run, without touching the phone."""
    values, problem = read_config()
    ssh = shutil.which('ssh')
    host = values['host_address'] or profile.HOST_ADDRESS
    usb = True
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind((host, 0))
    except OSError:
        usb = False
    finally:
        probe.close()
    key = values['ssh_key']
    key_ok = bool(key) and os.path.isfile(os.path.expanduser(key))
    helper = bool(values['root_helper'])
    return {
        'version': VERSION,
        'platform': sys.platform,
        'python': '%d.%d.%d' % sys.version_info[:3],
        'ssh': ssh or '',
        'usb': usb,
        'host_address': host,
        'phone_address': values['phone_address'] or profile.PHONE_ADDRESS,
        'key': key,
        'key_ok': key_ok,
        'access': 'helper' if helper else 'root',
        'login_user': values['login_user'] or ('devuser' if helper else 'root'),
        'root_helper': values['root_helper'],
        'config_dir': config_dir(),
        'config_problem': problem,
        'override': bool(os.environ.get('BB2DROID_SSH')),
    }


def browse(path, want_files):
    """A folder's sub-folders (and files, for picking the key), for the page's own file chooser."""
    if not path:
        if os.name == 'nt':
            drives = ['%s:\\' % letter for letter in string.ascii_uppercase if os.path.isdir('%s:\\' % letter)]
            return {'path': '', 'parent': None, 'entries': [{'name': drive, 'dir': True} for drive in drives],
                    'home': os.path.expanduser('~')}
        path = os.path.expanduser('~')
    path = os.path.abspath(os.path.expanduser(path))
    entries = []
    try:
        names = os.listdir(path)
    except OSError as problem:
        return {'path': path, 'parent': os.path.dirname(path), 'error': problem.strerror or 'cannot open',
                'entries': [], 'home': os.path.expanduser('~')}
    for name in sorted(names, key=lambda item: (item.startswith('.'), item.lower())):
        full = os.path.join(path, name)
        is_dir = os.path.isdir(full)
        if is_dir or want_files:
            entries.append({'name': name, 'dir': is_dir})
    parent = os.path.dirname(path)
    return {'path': path, 'parent': parent if parent != path else ('' if os.name == 'nt' else None),
            'entries': entries, 'home': os.path.expanduser('~'),
            'release': os.path.isfile(os.path.join(path, 'release.json'))}


def describe_release(folder):
    """release.json of a folder, read and checked without hashing the files."""
    found = {}
    for flavour in releaselib.FLAVOURS:
        try:
            chosen = releaselib.Release(folder, flavour)
        except transport.Refusal as problem:
            found[flavour] = {'ok': False, 'why': str(problem)}
            continue
        size = 0
        for role in chosen.assets:
            try:
                size += os.path.getsize(chosen.path(role))
            except OSError:
                pass
        found[flavour] = {'ok': True, 'release': chosen.id, 'assets': len(chosen.assets), 'bytes': size,
                          'emmc': chosen.has_emmc()}
    return found


def last_log():
    folder = os.path.join(config_dir(), 'logs')
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    logs = [name for name in names if name.endswith('.log')]
    collected = [name for name in names if name.startswith('phone-logs-')]
    found = {'path': '', 'text': '', 'folder': folder,
             'collected': os.path.join(folder, collected[-1]) if collected else ''}
    if logs:
        found['path'] = os.path.join(folder, logs[-1])
        with open(found['path'], encoding='ascii', errors='replace') as log:
            found['text'] = log.read()[-200000:]
    return found


def open_folder(path):
    if not os.path.isdir(path):
        return False
    if os.name == 'nt':
        os.startfile(path)      # noqa: S606 - a folder of the user's own, in their file manager
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', path])
    else:
        subprocess.Popen(['xdg-open', path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


# ---- the server ----

class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0):
        http.server.ThreadingHTTPServer.__init__(self, ('127.0.0.1', port), Handler)
        self.token = secrets.token_urlsafe(24)
        self.runs = Runs()
        self.quit = threading.Event()

    @property
    def url(self):
        return 'http://127.0.0.1:%d/?t=%s' % (self.server_address[1], self.token)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'bb2droid-desktop'
    sys_version = ''

    def log_message(self, format, *args):     # noqa: A002 - the signature of BaseHTTPRequestHandler
        pass

    # ---- guards ----
    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get('Host', '') in ('127.0.0.1:%d' % port, 'localhost:%d' % port)

    def _token_ok(self, given):
        return isinstance(given, str) and hmac.compare_digest(given.encode(), self.server.token.encode())

    def _send(self, code, body, kind='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; "
                                                    "style-src 'self'; script-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _refuse(self):
        self._send(403, b'Open the address bb2droid-desktop printed when it started.\n', 'text/plain; charset=utf-8')

    # ---- requests ----
    def do_GET(self):        # noqa: N802 - the name BaseHTTPRequestHandler calls
        if not self._host_ok():
            return self._refuse()
        address = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(address.query)
        if address.path == '/':
            if not self._token_ok(query.get('t', [''])[0]):
                return self._refuse()
            return self._static('index.html')
        if address.path.startswith('/static/'):
            return self._static(address.path[len('/static/'):])
        if not address.path.startswith('/api/') or not self._token_ok(self.headers.get('X-B2D-Token')):
            return self._refuse()
        value = lambda name, default='': query.get(name, [default])[0]  # noqa: E731
        name = address.path[len('/api/'):]
        if name == 'state':
            try:
                since = max(0, int(value('since', '0')))
            except ValueError:
                since = 0
            return self._send(200, self.server.runs.snapshot(since))
        if name == 'checks':
            return self._send(200, checks())
        if name == 'config':
            values, problem = read_config()
            return self._send(200, {'values': values, 'problem': problem, 'folder': config_dir()})
        if name == 'browse':
            return self._send(200, browse(value('path'), value('files') == '1'))
        if name == 'release':
            folder = value('path')
            if not os.path.isfile(os.path.join(folder, 'release.json')):
                return self._send(200, {'found': False})
            return self._send(200, {'found': True, 'flavours': describe_release(folder)})
        if name == 'log':
            return self._send(200, last_log())
        return self._send(404, {'error': 'unknown'})

    def do_POST(self):       # noqa: N802
        if not self._host_ok() or not self._token_ok(self.headers.get('X-B2D-Token')):
            return self._refuse()
        if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
            return self._refuse()
        try:
            length = int(self.headers.get('Content-Length', '0'))
            body = json.loads(self.rfile.read(min(length, 1 << 16)) or b'{}')
        except ValueError:
            return self._send(400, {'error': 'not JSON'})
        if not isinstance(body, dict):
            return self._send(400, {'error': 'not an object'})
        name = urllib.parse.urlsplit(self.path).path[len('/api/'):]
        runs = self.server.runs
        if name == 'run':
            command = body.get('command')
            try:
                argv = arguments_for(command, body.get('options') or {})
            except ValueError as problem:
                return self._send(400, {'error': str(problem)})
            if not runs.start(command):
                return self._send(409, {'error': 'a run is already going on'})
            threading.Thread(target=run_command, args=(runs, command, argv), daemon=True).start()
            return self._send(200, {'started': command, 'arguments': argv})
        if name == 'answer':
            text = body.get('text')
            if not isinstance(text, str) or '\n' in text:
                return self._send(400, {'error': 'one line of text'})
            return self._send(200, {'accepted': runs.answer(text)})
        if name == 'config':
            try:
                write_config(body)
            except ValueError as problem:
                return self._send(400, {'error': str(problem)})
            return self._send(200, {'saved': True})
        if name == 'open-logs':
            return self._send(200, {'opened': open_folder(os.path.join(config_dir(), 'logs'))})
        if name == 'quit':
            if runs.busy:
                return self._send(409, {'error': 'a run is going on'})
            self._send(200, {'quitting': True})
            self.server.quit.set()
            return None
        return self._send(404, {'error': 'unknown'})

    def _static(self, name):
        if not re.match(r'[a-z0-9-]+\.(html|css|js|svg)\Z', name):
            return self._send(404, {'error': 'unknown'})
        path = os.path.join(STATIC, name)
        if not os.path.isfile(path):
            return self._send(404, {'error': 'unknown'})
        with open(path, 'rb') as data:
            return self._send(200, data.read(), TYPES[os.path.splitext(name)[1]])


# ---- the window ----

def _app_browsers():
    """Browsers that can open a page as an app window (--app), best first."""
    found = []
    if os.name == 'nt':
        roots = [os.environ.get(name, '') for name in ('ProgramFiles(x86)', 'ProgramFiles', 'LocalAppData')]
        for root in filter(None, roots):
            for relative in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
                if os.path.isfile(os.path.join(root, relative)):
                    found.append(os.path.join(root, relative))
    elif sys.platform == 'darwin':
        for path in ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                     '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
                     '/Applications/Chromium.app/Contents/MacOS/Chromium'):
            if os.path.isfile(path):
                found.append(path)
    for name in ('msedge', 'microsoft-edge', 'microsoft-edge-stable', 'google-chrome', 'google-chrome-stable',
                 'chromium', 'chromium-browser', 'brave', 'brave-browser', 'vivaldi'):
        path = shutil.which(name)
        if path and path not in found:
            found.append(path)
    return found


def open_window(url, profile_dir):
    """Open the page as an app window of its own and return the process, or open it in the default browser and
    return None."""
    for browser in _app_browsers():
        try:
            return subprocess.Popen([browser, '--app=' + url, '--user-data-dir=' + profile_dir,
                                     '--no-first-run', '--no-default-browser-check', '--window-size=1280,720'],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            continue
    webbrowser.open(url)
    return None


def serve(port=0, browser=True, idle=45):
    """Run until the window closes, the page asks to quit, or (with the default browser) the page has not been seen
    for `idle` seconds while no run is going on."""
    server = Server(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if sys.stdout is not None:      # None under pythonw on Windows, which has no console
        print('bb2droid desktop installer %s' % VERSION)
        print('Open: %s' % server.url)
        sys.stdout.flush()
    window = None
    if browser:
        window = open_window(server.url, os.path.join(config_dir(), 'window'))
    try:
        while not server.quit.wait(1):
            runs = server.runs
            if runs.busy:
                continue
            if window is not None and window.poll() is not None and runs.last_seen is not None:
                # the app window was closed; give a page in another window a moment to show it is still there
                if time.monotonic() - runs.last_seen > 5:
                    break
            if window is None and runs.last_seen is not None and time.monotonic() - runs.last_seen > idle:
                break
    except KeyboardInterrupt:
        pass
    server.shutdown()
    return 0
