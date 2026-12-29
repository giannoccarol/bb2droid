#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of the updater app (app/, Q20Updater). Run by run.sh.

Static checks: what the manifest asks for and shows to other apps; the module and the image's list; the texts in both
languages; that the app, q20-update, init.classic.rc and q20-boot.sh use the same names, words and places; which
addresses it opens. The patterns for a release's name are taken out of the Java source and tried on real names. With a
JDK on the computer Version.java is compiled and checked too (VersionCheck.java). What the app does on a phone is not
tested here.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree

HERE = os.path.dirname(os.path.abspath(__file__))
UPDATE = os.path.dirname(HERE)
DEVICE = os.path.dirname(UPDATE)
SRC = os.path.join(UPDATE, 'app', 'src', 'org', 'bb2droid', 'updater')
NS = '{http://schemas.android.com/apk/res/android}'
sys.dont_write_bytecode = True


def text(*path):
    with open(os.path.join(*path), encoding='utf-8') as source:
        return source.read()


def code(name):
    """A Java source without its comments."""
    source = re.sub(r'/\*.*?\*/', '', text(SRC, name + '.java'), flags=re.S)
    return re.sub(r'(?<!:)//[^\n]*', '', source)


def constant(source, name):
    """A Java string constant, or the string of a Pattern.compile, as the program sees it."""
    literal = re.search(r'\b%s\s*=\s*(?:Pattern\.compile\()?"((?:[^"\\]|\\.)*)"' % name, source).group(1)
    return re.sub(r'\\(.)', r'\1', literal)


JAVA = sorted(name[:-len('.java')] for name in os.listdir(SRC))
PROGRAM = text(UPDATE, 'q20-update.cpp')


class Module(unittest.TestCase):
    def test_manifest(self):
        manifest = ElementTree.fromstring(text(UPDATE, 'app', 'AndroidManifest.xml'))
        self.assertEqual((manifest.get('package'), manifest.get(NS + 'sharedUserId')),
                         ('org.bb2droid.updater', 'android.uid.system'))
        self.assertEqual(sorted(element.get(NS + 'name') for element in manifest.iter('uses-permission')),
                         ['android.permission.' + name for name in (
                             'ACCESS_NETWORK_STATE', 'ACCESS_WIFI_STATE', 'FOREGROUND_SERVICE', 'INTERNET', 'REBOOT',
                             'RECEIVE_BOOT_COMPLETED', 'WAKE_LOCK')])
        application = manifest.find('application')
        self.assertEqual(application.get(NS + 'allowBackup'), 'false')
        # other apps can open the screen, which does nothing by itself, and nothing else
        self.assertEqual([(child.tag, child.get(NS + 'name'), child.get(NS + 'exported')) for child in application],
                         [('activity', '.MainActivity', 'true'), ('service', '.UpdateService', 'false'),
                          ('service', '.LookJob', 'false'), ('receiver', '.LookJob$Boot', 'false')])
        # the job scheduler takes only a service with this permission
        self.assertEqual([child.get(NS + 'permission') for child in application],
                         [None, None, 'android.permission.BIND_JOB_SERVICE', None])
        filters = [(sorted(e.get(NS + 'name') for e in one.iter('action')), sorted(e.get(NS + 'name') for e in one.iter('category')))
                   for one in application.find('activity').iter('intent-filter')]
        self.assertEqual(filters, [(['android.settings.SYSTEM_UPDATE_SETTINGS'], ['android.intent.category.DEFAULT']),
                                   (['android.intent.action.MAIN'], ['android.intent.category.LAUNCHER'])])
        # what another app puts into the intent is not looked at
        self.assertNotIn('getIntent', code('MainActivity'))
        self.assertNotIn('onNewIntent', code('MainActivity'))

    def test_build_files(self):
        blueprint = text(UPDATE, 'Android.bp')
        app = blueprint[blueprint.index('android_app {'):]
        for line in ('name: "Q20Updater"', 'vendor: true', 'certificate: "platform"', 'sdk_version: "current"',
                     'overrides: ["Updater"]'):
            self.assertIn('    %s,\n' % line, app)
        tool = blueprint[blueprint.index('cc_binary {'):blueprint.index('android_app {')]
        self.assertIn('    name: "q20-update",\n    vendor: true,\n', tool)
        self.assertEqual(sorted(re.findall(r'"([\w-]+\.cpp)"', tool)),
                         sorted(name for name in os.listdir(UPDATE) if name.endswith('.cpp')))
        # off_t of 32 bits would cut the devices short; q20-update.cpp refuses to be built without this
        self.assertIn('"-D_FILE_OFFSET_BITS=64"', tool)
        self.assertRegex(text(DEVICE, 'device.mk'), r'\nPRODUCT_PACKAGES \+= \\\n    q20-update \\\n    Q20Updater\n')


class Texts(unittest.TestCase):
    def test_both_languages(self):
        languages = []
        for folder in ('values', 'values-it'):
            strings = ElementTree.fromstring(text(UPDATE, 'app', 'res', folder, 'strings.xml'))
            languages.append(dict((one.get('name'), one.text) for one in strings))
        english, italian = languages
        self.assertEqual(sorted(english), sorted(italian))
        for name in english:
            places = [sorted(re.findall(r'%\d\$[sd]', one[name])) for one in languages]
            self.assertEqual(places[0], places[1], name)
            for one in languages:
                self.assertNotRegex(one[name], r"(?<!\\)'", name)
                self.assertNotRegex(re.sub(r'%\d\$[sd]', '', one[name]), r'%(?! )(?!$)(?!\.)', name)
        used = set(re.findall(r'(?<!android\.)\bR\.string\.(\w+)', ''.join(code(name) for name in JAVA)))
        for path in (('AndroidManifest.xml',), ('res', 'layout', 'main.xml')):
            used |= set(re.findall(r'@string/(\w+)', text(UPDATE, 'app', *path)))
        self.assertEqual(sorted(used), sorted(english))


class Together(unittest.TestCase):
    """The app's side of what q20-update, init.classic.rc and q20-boot.sh do."""

    def test_places_and_words(self):
        root, service, activity = code('Root'), code('UpdateService'), code('MainActivity')
        self.assertIn('new File("/data/q20-update")', root)
        self.assertIn('return "/data/q20-update";', text(UPDATE, 'platform.cpp'))
        for name in ('package.zip', 'request', 'stop'):
            self.assertRegex(root, r'new File\(APP, "%s"\)' % re.escape(name))
            self.assertRegex(PROGRAM, r'"(app/|/)?%s"' % re.escape(name))
        # what it asks for
        self.assertIn('Root.ask("prepare " + Root.certificate(this))', service)
        self.assertEqual(sorted(re.findall(r'\bask\("(\w+)"', activity)), ['clear', 'install'])
        for word in ('prepare', 'install', 'clear'):
            self.assertRegex(PROGRAM, r'"%s"' % word)
        # the states and reasons it knows are ones that q20-update writes
        states = set(re.findall(r'\bis\("(\w+)"\)', root + service + activity)) | set(
            re.findall(r'case "(ready|asked|installed)":', activity))
        self.assertEqual(states, {'working', 'ready', 'asked', 'installed', 'done', 'undone'})
        self.assertEqual(set(re.findall(r'\n// status: (.*?)\n//         from', PROGRAM, re.S)[0].split()) & states, states)
        listed = re.search(r'\n// why: (.*?)\n#include', PROGRAM, re.S).group(1)
        reasons = set(re.findall(r'\w+', re.sub(r'\([^)]*\)', '', listed.replace('\n//', ' '))))
        known = set(re.findall(r'case "(\w+)"', activity[activity.index('private String problem('):activity.index('private void look(')]))
        self.assertGreaterEqual(len(known), 10)
        self.assertEqual(known - reasons, set())

    def test_properties(self):
        rc = text(DEVICE, 'rootdir', 'etc', 'init.classic.rc')
        script = text(DEVICE, 'rootdir', 'bin', 'q20-boot.sh')
        root = code('Root')
        self.assertIn('Props.set("sys.q20.update", id)', root)
        self.assertIn('\non property:sys.q20.update=*\n    start q20-update\n', rc)
        self.assertIn('Props.get("init.svc.q20-update")', root)
        self.assertIn('\nservice q20-update /vendor/bin/q20-update serve\n', rc)
        self.assertIn('    mkdir /data/q20-update/app 0700 system system\n', rc)
        read = set(re.findall(r'Props\.get\("(vendor\.[\w.]+)"\)', root))
        self.assertEqual(read, {'vendor.q20.release', 'vendor.q20.flavour', 'vendor.q20.update', 'vendor.q20.marker'})
        for name in read:
            self.assertIn(name, script)

    def test_the_network(self):
        everything = ''.join(code(name) for name in JAVA)
        # one address of its own; the rest comes from GitHub's answer to it
        self.assertEqual(re.findall(r'"https?://[^"]*"', everything),
                         ['"https://api.github.com/repos/giannoccarol/bb2droid/releases?per_page=20"'])
        # and nothing about the phone or its user goes along
        self.assertEqual(sorted(re.findall(r'setRequestProperty\(("[^"]*", [^;]*)\);', everything)),
                         ['"Accept", "application/vnd.github+json"', '"Range", "bytes=" + done + "-"',
                          '"User-Agent", "bb2droid-updater"'])


class OnceADay(unittest.TestCase):
    """LookJob: how often it connects, and what it does when it finds something."""

    def test_what_it_asks_of_the_scheduler(self):
        job = code('LookJob')
        self.assertIn('DAY = 24 * HOUR;', job)
        for call in ('.setPeriodic(DAY)', '.setPersisted(true)', '.setRequiresBatteryNotLow(true)',
                     '.setRequiredNetworkType(JobInfo.NETWORK_TYPE_NOT_ROAMING)'):
            self.assertIn(call, job)
        # turned off means no job, and a job that is there is not planned anew at every start
        self.assertRegex(job, r'if \(!on\(context\)\) \{\s*jobs\.cancel\(JOB\);\s*\} else if \(jobs\.getPendingJob\(JOB\) == null\)')

    def test_it_only_tells(self):
        job, service = code('LookJob'), code('UpdateService')
        for word in ('Root.ask', 'UpdateService', 'reboot', 'Root.PACKAGE'):
            self.assertNotIn(word, job)
        # its notification does not take the place of the other one's, and makes no sound
        self.assertNotEqual(*(re.search(r'\bNOTE = (\d+);', one).group(1) for one in (job, service)))
        self.assertNotEqual(*(constant(one, 'CHANNEL') for one in (job, service)))
        self.assertIn('NotificationManager.IMPORTANCE_LOW', job)
        # one for each release: what the activity has shown counts as told
        self.assertIn('LookJob.tell(this, found.name);', service)


class Names(unittest.TestCase):
    def test_the_zips_of_the_releases(self):
        zips = re.compile(constant(code('Release'), 'ZIP'))
        for name, parts in {
                'bb2droid-classic-0.3.6-testkeys-standard-test-keys.zip': ('0.3.6-testkeys', 'standard', '-test-keys'),
                'bb2droid-classic-0.3.7-testkeysrc2-standard-test-keys.zip': ('0.3.7-testkeysrc2', 'standard', '-test-keys'),
                'bb2droid-classic-1.0.0-standard.zip': ('1.0.0', 'standard', None),
                'bb2droid-classic-1.0.0-standard-test-keys.zip': ('1.0.0', 'standard', '-test-keys'),
                'bb2droid-classic-0.4.0-dev.zip': ('0.4.0', 'dev', None)}.items():
            self.assertEqual(zips.fullmatch(name).groups(), parts, name)
        for name in ('bb2droid-classic-0.3.6-testkeys-standard-test-keys.zip.sha256', 'bb2droid-installer-0.3.6-win64.zip',
                     'bb2droid-passport-0.3.6-standard.zip', 'x-bb2droid-classic-0.3.6-standard.zip'):
            self.assertIsNone(zips.fullmatch(name), name)

    def test_version_check(self):
        javac, java = shutil.which('javac'), shutil.which('java')
        if not javac or not java or subprocess.run([javac, '-version'], capture_output=True).returncode != 0:
            self.skipTest('no JDK on this computer')
        with tempfile.TemporaryDirectory() as out:
            built = subprocess.run([javac, '-encoding', 'UTF-8', '-Xlint:all', '-Werror', '-d', out, os.path.join(SRC, 'Version.java'),
                                    os.path.join(HERE, 'VersionCheck.java')], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            run = subprocess.run([java, '-cp', out, 'org.bb2droid.updater.VersionCheck'], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertRegex(run.stdout, r'VersionCheck: \d+ checks, 0 failed')


if __name__ == '__main__':
    unittest.main(verbosity=1)
