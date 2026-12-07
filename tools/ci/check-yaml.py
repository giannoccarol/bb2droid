#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks the YAML files under .github/: workflows and issue forms.

    python3 -I tools/ci/check-yaml.py

Needs the PyYAML package (tools/ci/setup.sh installs it); it is the one check here that
uses more than the Python standard library.

Every file must load as YAML without a repeated key. On top of that:

  workflows (.github/workflows/)
    - top-level `permissions` is exactly `contents: read`, and no job asks for more;
    - no `pull_request_target` trigger, no self-hosted runner;
    - no use of the `secrets` or `vars` context;
    - every action is pinned to a full commit id (`owner/name@<40 hex digits>`);
    - every checkout step sets `persist-credentials: false`;
    - `concurrency` cancels a run in progress, and every job has `timeout-minutes`.
  issue forms (.github/ISSUE_TEMPLATE/, except config.yml)
    - `name`, `description` and a `body` list; every element has a known `type`, elements
      other than markdown have a label, ids are unique, dropdowns and checkboxes have
      options. GitHub drops a form that breaks these rules from the chooser without a word.
  .github/ISSUE_TEMPLATE/config.yml
    - `blank_issues_enabled` is a boolean; every contact link has name, url and about.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402

try:
    import yaml
except ImportError:
    print('FAIL yaml: the PyYAML package is not installed (run tools/ci/setup.sh)')
    sys.exit(1)

PINNED = re.compile(r'^[\w.-]+/[\w./-]+@[0-9a-f]{40}$')
FORM_TYPES = {'markdown', 'textarea', 'input', 'dropdown', 'checkboxes'}


class Loader(yaml.SafeLoader):
    """SafeLoader that refuses a mapping with a repeated key."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, 'repeated key %r' % (key,), key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)


def workflow(path, text, data, fail):
    if not isinstance(data, dict):
        return fail('%s: not a mapping' % path)
    # YAML 1.1 reads the key `on` as the boolean true.
    triggers = data.get('on', data.get(True))
    if triggers is None or 'jobs' not in data:
        return fail('%s: needs `on` and `jobs`' % path)
    names = triggers if isinstance(triggers, (list, dict)) else [triggers]
    if 'pull_request_target' in names:
        fail('%s: pull_request_target is not allowed' % path)
    if data.get('permissions') != {'contents': 'read'}:
        fail('%s: top-level permissions must be exactly "contents: read"' % path)
    if re.search(r'\$\{\{[^}]*\b(secrets|vars)\s*[.\[]', text):
        fail('%s: uses the secrets or vars context' % path)
    concurrency = data.get('concurrency')
    if not (isinstance(concurrency, dict) and concurrency.get('cancel-in-progress') is True):
        fail('%s: needs concurrency with cancel-in-progress: true' % path)
    jobs = data['jobs'] if isinstance(data['jobs'], dict) else {}
    for name, job in jobs.items():
        if not isinstance(job, dict):
            fail('%s: job %s is not a mapping' % (path, name))
            continue
        where = '%s: job %s' % (path, name)
        if 'permissions' in job and job['permissions'] not in ({}, {'contents': 'read'}):
            fail('%s asks for more than contents: read' % where)
        if 'self-hosted' in str(job.get('runs-on', '')):
            fail('%s runs on a self-hosted runner' % where)
        if 'timeout-minutes' not in job:
            fail('%s has no timeout-minutes' % where)
        if 'uses' in job:
            fail('%s calls another workflow' % where)
        for index, step in enumerate(job.get('steps') or [], 1):
            uses = step.get('uses') if isinstance(step, dict) else None
            if uses is None:
                continue
            if not PINNED.match(str(uses)):
                fail('%s step %d: action is not pinned to a full commit id' % (where, index))
            if str(uses).startswith('actions/checkout@') and \
                    (step.get('with') or {}).get('persist-credentials') is not False:
                fail('%s step %d: checkout without persist-credentials: false' % (where, index))


def issue_form(path, data, fail):
    if not isinstance(data, dict):
        return fail('%s: not a mapping' % path)
    for key in ('name', 'description'):
        if not isinstance(data.get(key), str) or not data[key].strip():
            fail('%s: needs a non-empty %s' % (path, key))
    body = data.get('body')
    if not isinstance(body, list) or not body:
        return fail('%s: needs a body list' % path)
    ids = set()
    answered = False
    for index, element in enumerate(body, 1):
        where = '%s: body element %d' % (path, index)
        if not isinstance(element, dict) or element.get('type') not in FORM_TYPES:
            fail('%s has no known type' % where)
            continue
        kind = element['type']
        attributes = element.get('attributes') or {}
        if kind == 'markdown':
            if not isinstance(attributes.get('value'), str):
                fail('%s (markdown) has no value' % where)
            continue
        answered = True
        if not isinstance(attributes.get('label'), str) or not attributes['label'].strip():
            fail('%s (%s) has no label' % (where, kind))
        if 'id' in element:
            if element['id'] in ids or not re.match(r'^[A-Za-z0-9_-]+$', str(element['id'])):
                fail('%s has a repeated or malformed id' % where)
            ids.add(element['id'])
        if kind in ('dropdown', 'checkboxes'):
            options = attributes.get('options')
            if not isinstance(options, list) or not options:
                fail('%s (%s) has no options' % (where, kind))
            elif kind == 'checkboxes' and not all(
                    isinstance(option, dict) and option.get('label') for option in options):
                fail('%s (checkboxes) has an option without a label' % where)
            elif kind == 'dropdown' and len(set(map(str, options))) != len(options):
                fail('%s (dropdown) repeats an option' % where)
    if not answered:
        fail('%s: has nothing to fill in' % path)


def issue_config(path, data, fail):
    if not isinstance(data, dict):
        return fail('%s: not a mapping' % path)
    if not isinstance(data.get('blank_issues_enabled', False), bool):
        fail('%s: blank_issues_enabled is not a boolean' % path)
    for index, link in enumerate(data.get('contact_links') or [], 1):
        if not isinstance(link, dict) or not all(
                isinstance(link.get(key), str) and link[key] for key in ('name', 'url', 'about')):
            fail('%s: contact link %d needs name, url and about' % (path, index))


def main():
    result = cilib.Result('yaml')
    files = [path for path in cilib.tracked_files()
             if path.startswith('.github/') and path.endswith(('.yml', '.yaml'))]
    for path in files:
        text = cilib.read(path).decode('utf-8', 'replace')
        try:
            data = yaml.load(text, Loader=Loader)
        except yaml.YAMLError as error:
            mark = getattr(error, 'problem_mark', None)
            problem = getattr(error, 'problem', None) or 'not valid YAML'
            result.fail('%s:%s: %s' % (path, mark.line + 1 if mark else '?', problem))
            continue
        if path.startswith('.github/workflows/'):
            workflow(path, text, data, result.fail)
        elif path == '.github/ISSUE_TEMPLATE/config.yml':
            issue_config(path, data, result.fail)
        elif path.startswith('.github/ISSUE_TEMPLATE/'):
            issue_form(path, data, result.fail)
    result.finish('%d YAML files under .github/' % len(files))


if __name__ == '__main__':
    main()
