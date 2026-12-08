#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host tests of the desktop installer's server (installer/gui/server.py) against the installer's fake phone.

    installer/gui/hosttest/run.sh

What is tested: who may talk to the server (token, Host header, JSON bodies), which command lines the page can
ask for, the settings file, the file chooser, and whole runs through the window: status, an installation that
stops for the typed phrase and goes on when the page answers it, a refused answer, a removal. The page itself
(static/) is not run here.
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fakesetup  # noqa: E402
import server  # noqa: E402

W = {}


def setUpModule():
    W['work'] = tempfile.mkdtemp(prefix='b2d-desktop-test-')
    W['release'], W['phone'], W['config'] = fakesetup.make(W['work'])
    W['server'] = server.Server(0)
    threading.Thread(target=W['server'].serve_forever, daemon=True).start()
    W['port'] = W['server'].server_address[1]


def tearDownModule():
    W['server'].shutdown()
    W['server'].server_close()
    shutil.rmtree(W['work'], ignore_errors=True)


def request(method, path, body=None, token=True, host=None, kind='application/json'):
    connection = http.client.HTTPConnection('127.0.0.1', W['port'], timeout=60)
    headers = {'Host': host or '127.0.0.1:%d' % W['port']}
    if token:
        headers['X-B2D-Token'] = W['server'].token if token is True else token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = kind
    connection.request(method, path, body=data, headers=headers)
    response = connection.getresponse()
    payload = response.read()
    connection.close()
    try:
        return response.status, json.loads(payload)
    except ValueError:
        return response.status, payload.decode('utf-8', 'replace')


def wait_run(answers=()):
    """Follow the current run to its end, answering questions in order. Returns (result, every line)."""
    answers = list(answers)
    lines = []
    for _ in range(6000):
        status, state = request('GET', '/api/state?since=%d' % len(lines))
        assert status == 200, state
        lines += state['lines']
        if state['question'] is not None:
            assert answers, 'an unexpected question: %r' % state['question']
            assert request('POST', '/api/answer', {'text': answers.pop(0)})[1]['accepted']
        if not state['busy'] and state['result'] is not None:
            return state['result'], lines
        time.sleep(0.05)
    raise AssertionError('the run did not end')


def start(command, options=None):
    status, answer = request('POST', '/api/run', {'command': command, 'options': options or {}})
    assert status == 200, answer
    return answer


class Guards(unittest.TestCase):
    def test_the_page_needs_the_token(self):
        self.assertEqual(request('GET', '/', token=False)[0], 403)
        self.assertEqual(request('GET', '/?t=wrong', token=False)[0], 403)
        status, page = request('GET', '/?t=' + W['server'].token, token=False)
        self.assertEqual(status, 200)
        self.assertIn('bb2droid installer', page)

    def test_the_interface_needs_the_token(self):
        for path in ('/api/state', '/api/checks', '/api/config', '/api/browse', '/api/log'):
            with self.subTest(path=path):
                self.assertEqual(request('GET', path, token=False)[0], 403)
                self.assertEqual(request('GET', path, token='x' * 32)[0], 403)
        self.assertEqual(request('POST', '/api/run', {'command': 'status'}, token=False)[0], 403)

    def test_another_host_name_is_refused(self):
        # a page of another site whose name was made to point at 127.0.0.1 (DNS rebinding)
        self.assertEqual(request('GET', '/api/state', host='attacker.example:%d' % W['port'])[0], 403)
        self.assertEqual(request('GET', '/?t=' + W['server'].token, token=False, host='attacker.example')[0], 403)

    def test_a_post_must_be_json(self):
        self.assertEqual(request('POST', '/api/run', {'command': 'status'}, kind='text/plain')[0], 403)
        self.assertEqual(request('POST', '/api/run', {'command': 'status'},
                                 kind='application/x-www-form-urlencoded')[0], 403)

    def test_static_files_only_by_name(self):
        self.assertEqual(request('GET', '/static/app.js', token=False)[0], 200)
        self.assertEqual(request('GET', '/static/../server.py', token=False)[0], 404)
        self.assertEqual(request('GET', '/static/%2e%2e%2fserver.py', token=False)[0], 404)

    def test_the_server_listens_on_loopback_only(self):
        self.assertEqual(W['server'].server_address[0], '127.0.0.1')


class Arguments(unittest.TestCase):
    def test_install_options(self):
        argv = server.arguments_for('install', {'release': W['release'], 'flavour': 'dev', 'wipe': 'android',
                                                'with_autostart': True, 'skip_battery': True, 'dry_run': True})
        self.assertEqual(argv, ['install', '--release', W['release'], '--flavour', 'dev', '--wipe-android-data',
                                '--with-autostart', '--skip-check', 'battery', '--dry-run'])
        self.assertIn('--wipe-data', server.arguments_for('install', {'release': W['release'], 'wipe': 'card'}))
        # the internal storage: its user data size, and no card to erase
        argv = server.arguments_for('install', {'release': W['release'], 'storage': 'emmc', 'userdata_gib': 8,
                                                'wipe': 'android', 'without_app': True})
        self.assertEqual(argv, ['install', '--release', W['release'], '--flavour', 'standard', '--wipe-android-data',
                                '--storage', 'emmc', '--userdata-gib', '8', '--without-app'])
        # no size: the installer keeps the size of the user data that is there
        self.assertEqual(server.arguments_for('install', {'release': W['release'], 'storage': 'emmc',
                                                          'userdata_gib': 0})[-2:], ['--storage', 'emmc'])

    def test_what_the_page_cannot_ask_for(self):
        for command, options in (('install', {}), ('install', {'release': '/nonexistent'}),
                                 ('install', {'release': W['release'], 'flavour': 'other'}),
                                 ('install', {'release': W['release'], 'wipe': 'everything'}),
                                 ('install', {'release': W['release'], 'storage': 'nand'}),
                                 ('install', {'release': W['release'], 'storage': 'emmc', 'wipe': 'card'}),
                                 ('install', {'release': W['release'], 'storage': 'emmc', 'userdata_gib': 99}),
                                 ('install', {'release': W['release'], 'storage': 'emmc', 'userdata_gib': '4'}),
                                 ('install', {'release': W['release'], 'storage': 'emmc', 'userdata_gib': True}),
                                 ('logs', {}), ('rm', {}), (None, {})):
            with self.subTest(command=command, options=options):
                with self.assertRaises(ValueError):
                    server.arguments_for(command, options)
        status, answer = request('POST', '/api/run', {'command': 'install', 'options': {'release': '/nonexistent'}})
        self.assertEqual(status, 400, answer)

    def test_uninstall_options(self):
        self.assertEqual(server.arguments_for('uninstall', {'keep_hook': True, 'blank_card': True, 'dry_run': True}),
                         ['uninstall', '--keep-hook', '--blank-card', '--dry-run'])


class Settings(unittest.TestCase):
    def test_saved_values_and_other_lines_kept(self):
        os.makedirs(W['config'], exist_ok=True)
        path = os.path.join(W['config'], 'config')
        with open(path, 'w') as config:
            config.write('# mine\nssh_option=ServerAliveCountMax=3\nssh_key=/old\n')
        key = os.path.join(W['work'], 'id_test')
        with open(key, 'w') as data:
            data.write('not read\n')
        status, answer = request('POST', '/api/config', {'ssh_key': key, 'login_user': 'devuser',
                                                         'root_helper': '/base/bin/__root', 'phone_address': '',
                                                         'host_address': '127.0.0.1'})
        self.assertEqual(status, 200, answer)
        with open(path) as config:
            text = config.read()
        self.assertIn('# mine\nssh_option=ServerAliveCountMax=3\n', text)
        self.assertNotIn('/old', text)
        self.assertIn('root_helper=/base/bin/__root\n', text)
        self.assertNotIn('phone_address', text)
        if os.name != 'nt':
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        status, found = request('GET', '/api/checks')
        self.assertEqual(found['access'], 'helper')
        self.assertTrue(found['key_ok'])
        os.remove(path)

    def test_bad_values_are_refused(self):
        for values in ({'ssh_key': 'a\nroot_helper=/x'}, {'phone_address': 'phone'}, {'login_user': 'Dev User'},
                       {'root_helper': 'base/bin/__root'}, {'unknown': 'x'}):
            with self.subTest(values=values):
                self.assertEqual(request('POST', '/api/config', values)[0], 400)


class Chooser(unittest.TestCase):
    def test_folders_and_files(self):
        status, found = request('GET', '/api/browse?path=' + W['work'])
        self.assertEqual(status, 200)
        names = [entry['name'] for entry in found['entries']]
        self.assertIn('release', names)
        self.assertNotIn('sha256-file', names)      # folders only, unless files=1
        status, found = request('GET', '/api/browse?files=1&path=' + W['work'])
        self.assertIn('sha256-file', [entry['name'] for entry in found['entries']])
        status, found = request('GET', '/api/browse?path=' + W['release'])
        self.assertTrue(found['release'])

    def test_release_description(self):
        status, found = request('GET', '/api/release?path=' + W['release'])
        self.assertEqual(status, 200)
        self.assertTrue(found['found'])
        self.assertTrue(found['flavours']['standard']['ok'], found)
        self.assertEqual(found['flavours']['standard']['release'], '0.1.0-test')
        self.assertFalse(request('GET', '/api/release?path=' + W['work'])[1]['found'])


class Runs(unittest.TestCase):
    """Whole runs through the window, in order: they share the one fake phone."""

    def test_runs(self):
        result, lines = self.run_status()
        self.assertEqual(result['word'], 'done', lines)
        self.assertIn('root shell:        yes', lines)

        # an installation stops at the typed phrase; a wrong answer is refused and nothing is written
        start('install', {'release': W['release']})
        self.assertEqual(request('POST', '/api/run', {'command': 'status'})[0], 409)   # one run at a time
        result, lines = wait_run(['erase it'])
        self.assertEqual(result['word'], 'refused', lines)
        self.assertTrue(any('Not confirmed' in line for line in lines), lines)

        # the right phrase: the installation runs to its end
        start('install', {'release': W['release']})
        result, lines = wait_run([fakesetup.PHRASE])
        self.assertEqual((result['command'], result['status']), ('install', 0), '\n'.join(lines))
        self.assertTrue(os.path.isfile(os.path.join(W['phone'], 'var/addons/bb2droid/manifest')))

        # the window shows the log the run wrote
        status, log = request('GET', '/api/log')
        self.assertTrue(log['path'].endswith('.log'), log)
        self.assertIn('end result=ok', log['text'])

        # a second installation changes nothing and asks nothing
        start('install', {'release': W['release']})
        result, lines = wait_run()
        self.assertEqual(result['word'], 'done', lines)
        self.assertTrue(any('Nothing to do' in line for line in lines), lines)

        start('uninstall', {'dry_run': True})
        result, lines = wait_run()
        self.assertEqual(result['word'], 'done', lines)
        self.assertTrue(os.path.isfile(os.path.join(W['phone'], 'var/addons/bb2droid/manifest')))

        start('uninstall', {})
        result, lines = wait_run()
        self.assertEqual(result['word'], 'done', lines)
        self.assertFalse(os.path.exists(os.path.join(W['phone'], 'var/addons/bb2droid')))

    def run_status(self):
        start('status')
        return wait_run()


if __name__ == '__main__':
    unittest.main(verbosity=2)
