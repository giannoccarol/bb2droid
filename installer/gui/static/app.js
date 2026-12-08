// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
// The desktop installer's page. It shows what installer/lib says and asks what it asks; every
// decision stays with the installer (server.py runs it). No framework, no network beyond the
// local server.
'use strict';

(() => {
  const token = new URLSearchParams(location.search).get('t') || '';
  const $ = (id) => document.getElementById(id);
  const all = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  async function api(path, body) {
    const options = { headers: { 'X-B2D-Token': token } };
    if (body !== undefined) {
      options.method = 'POST';
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    const response = await fetch('/api/' + path, options);
    let data = {};
    try { data = await response.json(); } catch (problem) { data = {}; }
    if (!response.ok) throw new Error(data.error || ('the installer answered ' + response.status));
    return data;
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function icon(name, className) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    if (className) svg.setAttribute('class', className);
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', '#' + name);
    svg.appendChild(use);
    return svg;
  }

  let toastTimer = null;
  function toast(text) {
    const box = $('toast');
    box.textContent = text;
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.hidden = true; }, 3800);
  }

  // ---- tabs and the signature action ----
  const TABS = {
    phone: { title: 'Phone', label: 'Check', icon: 'i-refresh', action: () => startRun('status', {}) },
    install: { title: 'Install', label: 'Install', icon: 'i-install', action: () => confirmInstall() },
    remove: { title: 'Remove', label: 'Remove', icon: 'i-remove', action: () => confirmRemove() },
    logs: { title: 'Logs', label: 'Collect', icon: 'i-logs', action: () => startRun('collect-logs', {}) },
  };
  let tab = 'phone';

  function setTab(name) {
    tab = name;
    all('.page').forEach((page) => { page.hidden = page.id !== 'page-' + name; });
    all('.tab').forEach((button) => button.classList.toggle('active', button.dataset.tab === name));
    $('title').textContent = TABS[name].title;
    const signature = $('signature');
    signature.querySelector('.label').textContent = TABS[name].label;
    signature.querySelector('use').setAttribute('href', '#' + TABS[name].icon);
    $('pages').scrollTop = 0;
    if (name === 'logs') loadLog();
    if (name === 'phone') loadChecks();
  }

  // ---- the computer and the way in ----
  let lastChecks = null;
  function setItem(id, kind, text, stateIcon) {
    const item = $(id);
    item.classList.remove('ok', 'warn', 'bad');
    if (kind) item.classList.add(kind);
    item.querySelector('.d').textContent = text;
    const state = item.querySelector('.state use');
    if (state && stateIcon) state.setAttribute('href', '#' + stateIcon);
  }

  async function loadChecks() {
    let found;
    try { found = await api('checks'); } catch (problem) { toast(problem.message); return; }
    lastChecks = found;
    $('about-version').textContent = found.version;
    if (found.ssh) setItem('chk-ssh', 'ok', found.ssh, 'i-check');
    else setItem('chk-ssh', 'bad', found.platform.startsWith('win')
      ? 'Not found. Add it in Settings, Apps, Optional features, OpenSSH Client.'
      : 'Not found. Install the OpenSSH client of your system.', 'i-cross');
    if (found.override) {
      setItem('chk-usb', 'warn', 'BB2DROID_SSH is set: the installer talks to the program it names, not to a phone.', 'i-warn');
    } else if (found.usb) {
      setItem('chk-usb', 'ok', 'This computer is at ' + found.host_address + ' on the phone\'s USB network.', 'i-check');
    } else {
      setItem('chk-usb', 'bad', 'No address ' + found.host_address + ' on this computer. Connect the phone with a data cable, unlock it'
        + (found.access === 'helper' ? ' and turn on Development Mode.' : '.'), 'i-cross');
    }
    $('chk-access').querySelector('.d').textContent = found.access === 'helper'
      ? 'Development Mode: ' + found.login_user + '@' + found.phone_address + ', then ' + found.root_helper
      : 'Root SSH: root@' + found.phone_address;
    if (found.config_problem) setItem('chk-key', 'bad', found.config_problem, 'i-cross');
    else if (found.key_ok) setItem('chk-key', 'ok', found.key, 'i-check');
    else if (found.key) setItem('chk-key', 'bad', 'Not found: ' + found.key, 'i-cross');
    else setItem('chk-key', 'warn', 'Not chosen. Choose the private key the phone accepts.', 'i-warn');
  }

  // ---- `bb2droid status` as rows ----
  function showStatus(lines) {
    const box = $('phone-status');
    box.textContent = '';
    let last = null;
    lines.forEach((line) => {
      const pair = /^([A-Za-z][A-Za-z0-9 /.-]{1,20}):\s+(.*)$/.exec(line);
      if (pair) {
        const row = element('div', 'kv');
        row.appendChild(element('span', 'k', pair[1].trim()));
        last = element('span', 'v', pair[2]);
        if (/NOT|LOCKED|PRESENT|held/.test(pair[2])) last.classList.add('bad');
        row.appendChild(last);
        box.appendChild(row);
      } else if (/^\s{6,}\S/.test(line) && last) {
        last.textContent += ' ' + line.trim();
      } else if (line.trim() && !/^Log: |^Looking at the phone/.test(line)) {
        box.appendChild(element('p', 'note', line));
      }
    });
    if (!box.childNodes.length) box.appendChild(element('p', 'empty', 'The phone gave no summary.'));
  }

  // ---- runs ----
  const run = { active: false, command: null, id: 0, count: 0, lines: [], asked: false };
  const RUN_TITLES = { status: 'Checking the phone', install: 'Installing', uninstall: 'Removing', 'collect-logs': 'Collecting logs' };
  const VERDICTS = {
    done: 'Done.',
    refused: 'Refused. Nothing, or nothing more, was changed.',
    failed: 'A step failed. What was done so far is recorded on the phone: Install continues from there, Remove removes it.',
    usage: 'The installer did not accept the request.',
  };

  async function startRun(command, options) {
    if (run.active) return;
    try {
      await api('run', { command, options });
    } catch (problem) {
      toast(problem.message);
      return;
    }
    openRunSheet(command, options.dry_run ? 'Dry run' : null);
    poll();
  }

  function openRunSheet(command, title) {
    run.active = true;
    run.command = command;
    run.count = 0;
    run.lines = [];
    $('run-title').textContent = title || RUN_TITLES[command] || 'Working';
    $('run-log').textContent = '';
    $('run-step').textContent = 'Starting …';
    $('run-head').hidden = false;
    $('run-banner').hidden = true;
    $('run-close').disabled = true;
    $('signature').disabled = true;
    $('run').hidden = false;
  }

  // installer/lib/install.py prints a step as '%-9s %s' with one of these texts
  const STEP_TEXTS = { 'already in place': 'skip', done: 'done', 'would be done (dry run)': 'would', 'is the supported build': 'skip',
    'left out (--without-app)': 'skip' };

  function stepOf(line) {
    const name = line.slice(0, 9);
    const text = line.slice(10);
    if (line[9] !== ' ' || !/^[a-z][a-z0-9-]*\s*$/.test(name) || !(text in STEP_TEXTS)) return null;
    return { name: name.trim(), text, kind: STEP_TEXTS[text] };
  }

  function lineNode(line) {
    if (!line.trim()) return element('div', 'line blank');
    if (/^(REFUSED|FAILED):/.test(line)) return element('div', 'line problem', line);
    const step = stepOf(line);
    if (step) {
      const node = element('div', 'line step ' + step.kind);
      node.appendChild(icon(step.kind === 'done' ? 'i-check' : step.kind === 'would' ? 'i-info' : 'i-check', 'mark'));
      node.appendChild(element('span', 'name', step.name));
      node.appendChild(element('span', 'text', step.text));
      return node;
    }
    const pair = /^([A-Za-z][A-Za-z0-9 /.-]{1,20}):(\s{2,})(\S.*)$/.exec(line);
    if (pair) {
      const node = element('div', 'line kv');
      node.appendChild(element('span', 'k', pair[1]));
      node.appendChild(element('span', 'v', pair[3]));
      return node;
    }
    if (/ \.\.\.$|^Done|^Nothing to do/.test(line)) return element('div', 'line loud', line);
    return element('div', 'line', line);
  }

  function addLines(lines) {
    const log = $('run-log');
    const atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
    lines.forEach((line) => {
      run.lines.push(line);
      log.appendChild(lineNode(line));
      const step = stepOf(line);
      if (line.trim()) $('run-step').textContent = step ? step.name + ': ' + step.text : line;
    });
    if (atEnd) log.scrollTop = log.scrollHeight;
  }

  function finishRun(result) {
    run.active = false;
    $('run-head').hidden = true;
    const banner = $('run-banner');
    banner.className = 'banner ' + result.word;
    banner.querySelector('use').setAttribute('href', '#' + (result.word === 'done' ? 'i-check' : result.word === 'refused' ? 'i-warn' : 'i-cross'));
    $('run-verdict').textContent = VERDICTS[result.word] || VERDICTS.failed;
    banner.hidden = false;
    $('run-close').disabled = false;
    $('signature').disabled = false;
    if (result.command === 'status') showStatus(run.lines);
    if (result.command === 'collect-logs') loadLog();
    loadChecks();
  }

  let pollTimer = null;
  async function poll() {
    clearTimeout(pollTimer);
    try {
      const state = await api('state?since=' + run.count);
      if (state.busy && !run.active) {
        // a run started before this page was opened (or reloaded): show it from its start
        openRunSheet(state.busy);
        const again = await api('state?since=0');
        addLines(again.lines);
        run.count = again.count;
      } else if (run.active) {
        addLines(state.lines);
        run.count = state.count;
      } else {
        run.count = state.count;
      }
      if (state.question && !run.asked) {
        run.asked = true;
        answerQuestion(state.question);
      }
      if (run.active && !state.busy && state.result) finishRun(state.result);
    } catch (problem) {
      $('run-step').textContent = 'The installer does not answer: ' + problem.message;
    }
    pollTimer = setTimeout(poll, run.active ? 500 : 4000);
  }

  async function answerQuestion(question) {
    const shown = question.lines.filter((line) => !/type exactly:/.test(line) && line.trim() && !stepOf(line));
    const text = await dialog({
      title: question.phrase ? 'Type to confirm' : 'The installer asks',
      body: shown.slice(-8).join('\n'),
      phrase: question.phrase,
      input: true,
      ok: 'Confirm',
      danger: true,
    });
    try {
      await api('answer', { text: text === null ? '' : text });
    } catch (problem) {
      toast(problem.message);
    }
    run.asked = false;
  }

  // ---- install and remove ----
  function installOptions() {
    return {
      release: state.release,
      flavour: state.flavour,
      storage: storageChoice(),
      // 0: no size given, the installer keeps the size of user data that is there (4 GiB for a new installation)
      userdata_gib: Number((document.querySelector('input[name="userdata"]:checked') || {}).value || 0),
      wipe: (document.querySelector('input[name="wipe"]:checked') || {}).value || 'keep',
      with_autostart: $('opt-autostart').checked,
      without_app: $('opt-noapp').checked,
      dry_run: $('opt-dry').checked,
      skip_battery: $('opt-battery').checked,
      skip_space: $('opt-space').checked,
    };
  }

  function storageChoice() {
    return (document.querySelector('input[name="storage"]:checked') || {}).value || 'sd';
  }

  // The internal storage has no card to erase, and asks how much room Android's user data gets.
  function showStorage() {
    const emmc = storageChoice() === 'emmc';
    $('userdata-group').hidden = !emmc;
    $('wipe-card').hidden = emmc;
    $('wipe-note').hidden = emmc;
    $('wipe-header').textContent = emmc ? 'If the phone already has bb2droid' : 'If the card already has bb2droid';
    if (emmc && $('wipe-card').querySelector('input').checked) {
      document.querySelector('input[name="wipe"][value="keep"]').checked = true;
    }
  }

  async function confirmInstall() {
    if (!state.release) {
      toast('Choose the release folder first.');
      openChooser('release');
      return;
    }
    const options = installOptions();
    const emmc = options.storage === 'emmc';
    const wipe = emmc
      ? { keep: 'An installation on the internal storage is updated: system and vendor are replaced, the user data stays.',
        android: 'The Android user data on the internal storage is erased.' }[options.wipe]
      : { keep: 'An installed card is updated: system and vendor are replaced, the user data stays.',
        android: 'The Android user data on the card is erased.', card: 'THE WHOLE CARD is erased and written anew.' }[options.wipe];
    const body = [
      'Release folder: ' + options.release,
      'Flavour: ' + options.flavour + '.   Android goes to: ' + (emmc
        ? 'the internal storage, ' + (options.userdata_gib ? options.userdata_gib + ' GiB'
          : 'the size it has (4 GiB when new)') + ' for its user data (BB10 stays as it is).'
        : 'the microSD card.'),
      wipe,
      options.with_autostart ? 'The autostart hook is placed if the phone has none.' : '',
      options.without_app ? 'The Boot Chooser app is left out.' : '',
      options.dry_run ? 'Dry run: the installer only looks and reports.'
        : 'Keep the phone connected and unlocked until the end. ' + (emmc
          ? 'Writing the image files and reading every sector back takes several minutes.'
          : 'Writing the card takes about a second per MiB.'),
    ].filter(Boolean).join('\n');
    const yes = await dialog({ title: options.dry_run ? 'Look at what would be done?' : 'Install bb2droid?', body,
      ok: options.dry_run ? 'Dry run' : 'Install', danger: options.wipe === 'card' });
    if (yes !== null) startRun('install', options);
  }

  async function confirmRemove() {
    const options = { keep_hook: $('rm-keephook').checked, blank_card: $('rm-blank').checked, dry_run: $('rm-dry').checked };
    const body = [
      'The installer removes what the manifest on the phone lists, and nothing else.',
      options.keep_hook ? 'An autostart hook it placed stays.' : 'An autostart hook it placed is removed.',
      options.blank_card ? 'The card\'s partition table is overwritten (you will type a phrase first).' : 'The card is left as it is.',
      options.dry_run ? 'Dry run: nothing is changed.' : '',
    ].filter(Boolean).join('\n');
    const yes = await dialog({ title: options.dry_run ? 'Look at what would be removed?' : 'Remove bb2droid?', body,
      ok: options.dry_run ? 'Dry run' : 'Remove', danger: !options.dry_run });
    if (yes !== null) startRun('uninstall', options);
  }

  // ---- release folder ----
  const state = { release: localStorage.getItem('b2d-release') || '', flavour: localStorage.getItem('b2d-flavour') || 'standard' };

  async function showRelease() {
    const item = $('release-item');
    const info = $('release-info');
    info.textContent = '';
    item.classList.remove('ok', 'bad', 'warn');
    if (!state.release) {
      item.querySelector('.d').textContent = 'Choose the folder with release.json';
      return;
    }
    item.querySelector('.d').textContent = state.release;
    let found;
    try { found = await api('release?path=' + encodeURIComponent(state.release)); } catch (problem) { toast(problem.message); return; }
    if (!found.found) {
      info.appendChild(element('p', 'note', 'There is no release.json in this folder.'));
      return;
    }
    Object.keys(found.flavours).forEach((flavour) => {
      const entry = found.flavours[flavour];
      const row = element('div', 'kv');
      row.appendChild(element('span', 'k', flavour === 'standard' ? 'Standard' : 'Dev'));
      const value = element('span', 'v', entry.ok
        ? 'release ' + entry.release + ', ' + entry.assets + ' files, ' + (entry.bytes / 1048576).toFixed(0) + ' MiB'
          + (entry.emmc ? ', internal storage too' : ', microSD only')
        : entry.why);
      if (!entry.ok) value.classList.add('bad');
      row.appendChild(value);
      info.appendChild(row);
    });
    info.appendChild(element('p', 'note', 'Every file is checked against release.json again when the installation starts.'));
  }

  function setFlavour(value) {
    state.flavour = value;
    localStorage.setItem('b2d-flavour', value);
    const box = $('flavour');
    all('.dd-option', box).forEach((option) => option.classList.toggle('selected', option.dataset.value === value));
    box.querySelector('.dd-head .v').textContent = value === 'dev' ? 'Dev' : 'Standard';
    box.querySelector('.dd-list').hidden = true;
    box.classList.remove('open');
  }

  // ---- file chooser ----
  const chooser = { mode: null, path: '', parent: null, home: '' };

  async function openChooser(mode) {
    chooser.mode = mode;
    const files = mode !== 'release';
    $('chooser-title').textContent = files ? 'Choose the SSH key' : 'Choose the release folder';
    $('chooser-accept').hidden = files;
    $('chooser').hidden = false;
    let start = '';
    if (mode === 'release' && state.release) start = state.release;
    if (files) start = (lastChecks && lastChecks.key) ? dirname(lastChecks.key) : '~/.ssh';
    await browseTo(start, true);
  }

  function dirname(path) {
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    return cut > 0 ? path.slice(0, cut) : path;
  }

  async function browseTo(path, fallbackHome) {
    let found;
    try {
      found = await api('browse?files=1&path=' + encodeURIComponent(path));
    } catch (problem) { toast(problem.message); return; }
    if (found.error && fallbackHome) return browseTo('', false);
    chooser.path = found.path;
    chooser.parent = found.parent;
    chooser.home = found.home;
    $('chooser-path').value = found.path;
    $('chooser-path').placeholder = found.path ? '' : 'This computer';
    $('chooser-up').disabled = found.parent === null || found.parent === undefined;
    $('chooser-accept').disabled = !found.path;
    const list = $('chooser-list');
    list.textContent = '';
    if (found.error) list.appendChild(element('p', 'note', 'Cannot open this folder: ' + found.error));
    if (chooser.mode === 'release' && found.release) {
      list.appendChild(element('p', 'note', 'This folder has a release.json. Choose it with the button at the top right.'));
    }
    found.entries.forEach((entry) => {
      const pickable = entry.dir || chooser.mode !== 'release';
      const item = element('div', pickable ? 'item tap' : 'item dim');
      item.appendChild(icon(entry.dir ? 'i-folder' : 'i-file', 'icon'));
      const text = element('div', 'text');
      text.appendChild(element('div', 't', entry.name));
      item.appendChild(text);
      if (pickable) {
        item.addEventListener('click', () => {
          const full = found.path ? join(found.path, entry.name) : entry.name;
          if (entry.dir) browseTo(full, false);
          else chooseFile(full);
        });
      }
      list.appendChild(item);
    });
    if (!found.entries.length && !found.error) list.appendChild(element('p', 'empty', 'Empty folder.'));
    list.scrollTop = 0;
  }

  function join(folder, name) {
    const slash = folder.includes('\\') && !folder.includes('/') ? '\\' : '/';
    return folder.endsWith(slash) ? folder + name : folder + slash + name;
  }

  async function chooseFile(path) {
    $('chooser').hidden = true;
    if (chooser.mode === 'key-field') {
      $('f-key').value = path;
      return;
    }
    try {
      const current = await api('config');
      const values = Object.assign({}, current.values, { ssh_key: path });
      await api('config', values);
      toast('SSH key saved.');
    } catch (problem) { toast(problem.message); }
    loadChecks();
  }

  function chooseFolder() {
    $('chooser').hidden = true;
    state.release = chooser.path;
    localStorage.setItem('b2d-release', state.release);
    showRelease();
  }

  // ---- settings ----
  async function openSettings() {
    let current;
    try { current = await api('config'); } catch (problem) { toast(problem.message); return; }
    const values = current.values;
    const helper = Boolean(values.root_helper);
    all('input[name="access"]').forEach((input) => { input.checked = input.value === (helper ? 'helper' : 'root'); });
    $('f-key').value = values.ssh_key;
    $('f-login').value = values.login_user || (helper ? 'devuser' : '');
    $('f-helper').value = values.root_helper;
    $('f-phone').value = values.phone_address;
    $('f-host').value = values.host_address;
    $('cfg-folder').textContent = current.folder;
    if (current.problem) toast(current.problem);
    showAccess();
    $('settings').hidden = false;
  }

  function showAccess() {
    const helper = (document.querySelector('input[name="access"]:checked') || {}).value === 'helper';
    all('.helper-only').forEach((field) => { field.hidden = !helper; });
    $('helper-note').hidden = !helper;
    if (helper && !$('f-login').value) $('f-login').value = 'devuser';
    if (helper && !$('f-helper').value) $('f-helper').value = '/base/bin/__root';
  }

  async function saveSettings() {
    const helper = (document.querySelector('input[name="access"]:checked') || {}).value === 'helper';
    const values = {
      ssh_key: $('f-key').value.trim(),
      login_user: helper ? $('f-login').value.trim() : '',
      root_helper: helper ? $('f-helper').value.trim() : '',
      phone_address: $('f-phone').value.trim(),
      host_address: $('f-host').value.trim(),
    };
    try {
      await api('config', values);
    } catch (problem) { toast(problem.message); return; }
    $('settings').hidden = true;
    toast('Settings saved.');
    loadChecks();
  }

  // ---- logs ----
  async function loadLog() {
    let found;
    try { found = await api('log'); } catch (problem) { toast(problem.message); return; }
    $('log-path').textContent = found.path || 'None yet. Every run writes one.';
    const text = $('log-text');
    text.textContent = found.text || '';
    text.scrollTop = text.scrollHeight;
    $('log-collected').textContent = found.collected || 'Nothing collected yet';
  }

  // ---- dialog ----
  let dialogDone = null;
  function dialog(spec) {
    return new Promise((resolve) => {
      $('dialog-title').textContent = spec.title;
      $('dialog-body').textContent = spec.body || '';
      const box = $('dialog-phrase-box');
      const input = $('dialog-input');
      box.hidden = !spec.input;
      $('dialog-phrase').hidden = !spec.phrase;
      $('dialog-phrase').textContent = spec.phrase || '';
      box.querySelector('.small').hidden = !spec.phrase;
      input.value = '';
      const ok = $('dialog-ok');
      ok.textContent = spec.ok || 'OK';
      ok.classList.toggle('danger', Boolean(spec.danger));
      const check = () => { ok.disabled = Boolean(spec.phrase) && input.value !== spec.phrase; };
      input.oninput = check;
      check();
      $('dialog-scrim').hidden = false;
      $('dialog').hidden = false;
      if (spec.input) input.focus(); else ok.focus();
      dialogDone = (value) => {
        $('dialog').hidden = true;
        $('dialog-scrim').hidden = true;
        input.oninput = null;
        dialogDone = null;
        resolve(value === null ? null : (spec.input ? input.value : ''));
      };
    });
  }

  // ---- menu ----
  function menu(open) {
    $('menu').hidden = !open;
    $('menu-scrim').hidden = !open;
  }

  async function quit() {
    menu(false);
    try { await api('quit', {}); } catch (problem) { toast(problem.message); return; }
    clearTimeout(pollTimer);
    document.body.textContent = '';
    const done = element('div', 'note', 'The installer has stopped. You can close this window.');
    document.body.appendChild(done);
  }

  // ---- wiring ----
  function wire() {
    all('.tab').forEach((button) => button.addEventListener('click', () => setTab(button.dataset.tab)));
    $('signature').addEventListener('click', () => TABS[tab].action());
    $('overflow').addEventListener('click', () => menu($('menu').hidden));
    $('menu-scrim').addEventListener('click', () => menu(false));
    $('quit').addEventListener('click', quit);
    all('[data-open]').forEach((button) => button.addEventListener('click', () => {
      menu(false);
      if (button.dataset.open === 'settings') openSettings();
      else $(button.dataset.open).hidden = false;
    }));
    all('[data-close]').forEach((button) => button.addEventListener('click', () => { $(button.dataset.close).hidden = true; }));
    all('[data-pick]').forEach((item) => item.addEventListener('click', () => openChooser(item.dataset.pick)));
    $('run-close').addEventListener('click', () => { if (!run.active) $('run').hidden = true; });
    $('settings-save').addEventListener('click', saveSettings);
    all('input[name="access"]').forEach((input) => input.addEventListener('change', showAccess));
    all('input[name="storage"]').forEach((input) => input.addEventListener('change', showStorage));
    showStorage();
    $('chooser-accept').addEventListener('click', chooseFolder);
    $('chooser-up').addEventListener('click', () => { if (chooser.parent !== null) browseTo(chooser.parent, false); });
    $('chooser-home').addEventListener('click', () => browseTo(chooser.home, false));
    $('chooser-path').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') browseTo($('chooser-path').value.trim(), false);
    });
    $('flavour').querySelector('.dd-head').addEventListener('click', () => {
      const list = $('flavour').querySelector('.dd-list');
      list.hidden = !list.hidden;
      $('flavour').classList.toggle('open', !list.hidden);
    });
    all('.dd-option').forEach((option) => option.addEventListener('click', () => setFlavour(option.dataset.value)));
    $('log-refresh').addEventListener('click', loadLog);
    $('log-open').addEventListener('click', async () => {
      try {
        const opened = await api('open-logs', {});
        if (!opened.opened) toast('There is no log folder yet.');
      } catch (problem) { toast(problem.message); }
    });
    $('dialog-ok').addEventListener('click', () => { if (dialogDone && !$('dialog-ok').disabled) dialogDone(true); });
    $('dialog-cancel').addEventListener('click', () => { if (dialogDone) dialogDone(null); });
    $('dialog-input').addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && dialogDone && !$('dialog-ok').disabled) dialogDone(true);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      if (dialogDone) dialogDone(null);
      else if (!$('menu').hidden) menu(false);
      else ['chooser', 'settings', 'about'].some((id) => { if (!$(id).hidden) { $(id).hidden = true; return true; } return false; });
    });
  }

  wire();
  setFlavour(state.flavour);
  setTab('phone');
  showRelease();
  poll();
})();
