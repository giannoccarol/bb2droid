#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks the links and the repository paths written in the Markdown files.

    python3 -I tools/ci/check-links.py              relative links, anchors, paths in backticks
    python3 -I tools/ci/check-links.py --external   http(s) links (needs the network)

Default mode, no network:
  - a relative link `[text](path)` must name a tracked file or folder; with `#anchor` the
    target (or the file itself for `(#anchor)`) must have a heading with that anchor;
  - text in backticks that reads as a path must exist. It is taken as a path when its
    first component is a top-level folder or file of the repository, or when it has a "/"
    and its first component exists beside the Markdown file. Such a path must exist from
    the root, from the Markdown file's folder, or as the tail of a tracked path (so that
    `bb10/device-profile.h` may stand for the file of that name in a device folder). Text
    with wildcards, placeholders (<...>, $, {}) or blanks is not a path, and neither is
    anything under a git-ignored folder (local/, out/).
  A path that is meant to be missing (it names a file of another project) is granted in
  .github/check-allow.txt as `<Markdown file> missing-path <count>`.

--external fetches every http(s) URL once (HEAD, then GET) and reports the ones that do
not answer with a 2xx or 3xx status. A dead link may be the far end's fault, so this mode
is for a scheduled run, not for gating a change.
  The run fails for an answer that says the page is gone (404, 410 and the other 4xx
  codes) and for a host name that does not resolve. What says nothing about the page is
  printed as a note and does not fail the run: 401, 403 and 429 (the far end refuses
  this client: a login wall, a filter against automated requests, a rate limit; a 429
  gets one more try after a pause first), a 5xx answer, and a connection that could not
  be made or timed out (seen from the hosted runners for hosts that answer elsewhere).
"""

import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402

FENCE = re.compile(r'^(\s*)(```|~~~)')
LINK = re.compile(r'(?<!\\)\[(?:[^\]\[]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)')
# answers that say "not for this client" and nothing about whether the page exists
REFUSES_THE_CLIENT = (401, 403, 429)
CODE = re.compile(r'(?<!`)`([^`\n]+)`(?!`)')
HEADING = re.compile(r'^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$')
# A URL that runs into an ellipsis is a shortened example, not a link.
ELLIPSIS = chr(0x2026)
URL = re.compile(r'https?://[A-Za-z0-9._~:/?#@!$&*+,;=%-]+')
PATH_TEXT = re.compile(r'^[A-Za-z0-9._/+@-]+$')


def prose_lines(text):
    """(line number, line) for every line outside fenced code blocks."""
    fence = None
    for number, line in enumerate(text.split('\n'), 1):
        match = FENCE.match(line)
        if match:
            if fence is None:
                fence = match.group(2)
            elif match.group(2) == fence:
                fence = None
            continue
        if fence is None:
            yield number, line


def anchors(text):
    """Heading anchors the way GitHub derives them."""
    seen = {}
    result = set()
    for _, line in prose_lines(text):
        match = HEADING.match(line)
        if not match:
            continue
        title = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', match.group(2))
        title = re.sub(r'[`*]', '', title).strip().lower()
        slug = re.sub(r'[^\w\- ]', '', title).replace(' ', '-')
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        result.add(slug if count == 0 else '%s-%d' % (slug, count))
    return result


def main():
    external = '--external' in sys.argv[1:]
    files = cilib.tracked_files()
    known = set(files)
    folders = set()
    for path in files:
        while '/' in path:
            path = path.rsplit('/', 1)[0]
            folders.add(path)
    top = {path.split('/', 1)[0] for path in files}
    markdown = [path for path in files if path.endswith('.md')]
    texts = {path: cilib.read(path).decode('utf-8', 'replace') for path in markdown}
    anchor_cache = {}

    tails = set()
    for path in known | folders:
        parts = path.split('/')
        for index in range(1, len(parts)):
            tails.add('/'.join(parts[index:]))

    def exists(path):
        return path in known or path in folders

    def ignored(path):
        parts = path.split('/')
        return parts[0] == 'local' or 'out' in parts

    result = cilib.Result('links-external' if external else 'links')
    allow = cilib.AllowList('.github/check-allow.txt')
    links = paths = 0
    urls = {}
    for source in markdown:
        base = os.path.dirname(source)
        missing = []
        for number, line in prose_lines(texts[source]):
            if external:
                for match in URL.finditer(line):
                    if line[match.end():match.end() + 1] != ELLIPSIS:
                        urls.setdefault(match.group().rstrip('.,;:'), '%s:%d' % (source, number))
                continue
            for match in LINK.finditer(line):
                target = match.group(1)
                if re.match(r'[a-z][a-z0-9+.-]*:', target, re.I):
                    continue
                links += 1
                path, _, anchor = target.partition('#')
                if path.startswith('/'):
                    resolved = path.lstrip('/')
                elif path:
                    resolved = os.path.normpath(os.path.join(base, path)).replace(os.sep, '/')
                else:
                    resolved = source
                resolved = resolved.rstrip('/')
                if resolved.startswith('..') or not (exists(resolved) or resolved == '.'):
                    result.fail('%s:%d: link target does not exist: %s' % (source, number, target))
                    continue
                if anchor and resolved.endswith('.md') and resolved in texts:
                    if resolved not in anchor_cache:
                        anchor_cache[resolved] = anchors(texts[resolved])
                    if anchor.lower() not in anchor_cache[resolved]:
                        result.fail('%s:%d: no heading for the anchor: %s' % (source, number, target))
            for match in CODE.finditer(LINK.sub('', line)):
                word = match.group(1).strip()
                if not PATH_TEXT.match(word) or word.startswith(('/', '.', '-')) or '//' in word:
                    continue
                word = word.rstrip('/')
                first = word.split('/', 1)[0]
                prefix = base + '/' if base else ''
                beside = prefix + word
                rooted = first in top and ('/' in word or first in folders)
                if not rooted and not ('/' in word and exists(prefix + first)):
                    continue
                if ignored(word):
                    continue
                paths += 1
                if not (exists(word) or exists(beside) or word in tails):
                    missing.append((number, word))
        granted = allow.allowed(source, 'missing-path')
        if len(missing) > granted:
            for number, word in missing:
                result.fail('%s:%d: path in backticks does not exist: %s (%d in this file, %d allowed)'
                            % (source, number, word, len(missing), granted))
    if not external:
        for error in allow.errors:
            result.fail(error)
        result.finish('%d Markdown files, %d relative links, %d paths in backticks'
                      % (len(markdown), links, paths))

    opener = urllib.request.build_opener()
    opener.addheaders = [('User-Agent', 'Mozilla/5.0 (compatible; link-check)')]
    for url, where in sorted(urls.items()):
        status = None
        # HEAD, then GET; a connection-level error gets one more GET after a pause (some hosts
        # time out or refuse the hosted runners now and then). The reason is reported.
        for method in ('HEAD', 'GET', 'GET'):
            if method == 'GET' and status is not None and not isinstance(status, int):
                time.sleep(5)
            try:
                request = urllib.request.Request(url, method=method)
                with opener.open(request, timeout=30) as response:
                    status = response.status
            except urllib.error.HTTPError as error:
                status = error.code
            except urllib.error.URLError as error:
                reason = getattr(error, 'reason', error)
                status = '%s (%s)' % ('no such host' if isinstance(reason, socket.gaierror)
                                      else 'URLError', reason)
            except (OSError, ValueError) as error:
                status = '%s (%s)' % (type(error).__name__, error)
            if isinstance(status, int) and (status < 400 or method == 'GET'):
                break
        if status == 429:
            # a rate limit: one more GET after a pause
            time.sleep(30)
            try:
                with opener.open(urllib.request.Request(url, method='GET'), timeout=30) as response:
                    status = response.status
            except urllib.error.HTTPError as error:
                status = error.code
            except (OSError, ValueError) as error:
                status = '%s (%s)' % (type(error).__name__, error)
        if isinstance(status, int) and status < 400:
            continue
        if status in REFUSES_THE_CLIENT:
            result.note('not checked, the far end refuses this client: %s: %s -> %s'
                        % (where, url, status))
        elif isinstance(status, int) and status >= 500:
            result.note('not checked, the far end has an error of its own: %s: %s -> %s'
                        % (where, url, status))
        elif isinstance(status, int) or str(status).startswith('no such host'):
            result.fail('%s: %s -> %s' % (where, url, status))
        else:
            result.note('not checked, no connection from here: %s: %s -> %s'
                        % (where, url, status))
    result.finish('%d Markdown files, %d distinct URLs' % (len(markdown), len(urls)))


if __name__ == '__main__':
    main()
