'use strict';
/* KirraPlay Suite frontend — KirraPlay · KirraMedia · KirraCast.
   Concept, idea, product vision and project management — Rasel Mahmud
   (founder, KirraSyncAU); developers Ashi and Arizrah. No subscription.
   Vanilla JS, no build step, no external requests beyond this server's API. */

var $ = function (id) { return document.getElementById(id); };

var state = {
  status: null,
  user: null,
  area: 'play',
  queue: [],          // {kind:'track'|'local'|'stream', title, artist, track?, url?, resumeAt?}
  queueIndex: -1,
  shuffle: false,
  repeat: 'off',      // off | all | one
  tracks: [],
  tracksOffset: 0,
  tracksTotal: 0,
  tracksLimit: 100,
  libraries: [],
  playlists: [],
  openPlaylist: null, // {id,name,tracks}
  rooms: [],
  kirraRooms: [],
  editRoomId: null,
  openMenu: null,
  diagnostics: [],
  diagnosticsDetail: null,
  castTimer: null,
  folder: { path: '', parent: null, mode: 'library', selected: '', editId: null },
  pendingPlaylistTrack: null,
  playOn: null,       // {trackIds:[], title, startIndex}
  lastProgressSent: 0,
  triedTranscodeFor: null,
  typeFilter: '',
  shows: [],
  transcodeTimer: null
};

/* ---------- helpers ---------- */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}
function fmtTime(sec) {
  sec = Math.max(0, Math.floor(Number(sec) || 0));
  var m = Math.floor(sec / 60), s = sec % 60;
  return m + ':' + (s < 10 ? '0' : '') + s;
}
function fmtDate(v) {
  if (!v) return 'never';
  var d = new Date(v);
  return isNaN(d.getTime()) ? String(v) : d.toLocaleString();
}
function toast(message, isError) {
  var el = document.createElement('div');
  el.className = 'toast' + (isError ? ' error' : '');
  el.textContent = message;
  $('toastWrap').appendChild(el);
  setTimeout(function () { el.remove(); }, isError ? 7000 : 4000);
}
function api(path, options) {
  options = options || {};
  var init = { method: options.method || 'GET', headers: {}, credentials: 'same-origin' };
  if (options.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.body);
  }
  if (window.AbortController) {
    var ctl = new AbortController();
    init.signal = ctl.signal;
    setTimeout(function () { ctl.abort(); }, options.timeout || 20000);
  }
  return fetch(path, init).then(function (res) {
    return res.text().then(function (text) {
      var data = null;
      if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
      if (!res.ok) {
        var msg = (data && data.error) || ('Request failed (' + res.status + ')');
        var err = new Error(msg);
        err.status = res.status;
        /* Any 401 (session missing/expired) returns to the landing
           screen and clears loading states — never leave the app shell
           or a modal spinning. Login/setup 401s are wrong-credential
           answers shown in their own form, so they are excluded. */
        var authAttempt = path.indexOf('/api/login') === 0 ||
          path.indexOf('/api/setup') === 0 || path.indexOf('/api/status') === 0;
        if (res.status === 401 && !authAttempt && !options.allow401) {
          showLogin('Please sign in first — your session is not active.');
        }
        throw err;
      }
      return data;
    });
  }).catch(function (err) {
    if (err && err.name === 'AbortError') {
      throw new Error('That took too long and was stopped. Check the server is running, then try again.');
    }
    throw err;
  });
}
function busy(btn, label) {
  if (!btn) return function () {};
  var old = btn.textContent;
  btn.disabled = true;
  if (label) btn.textContent = label;
  return function () { btn.disabled = false; btn.textContent = old; };
}
function isVideo(t) { return t && t.media_type === 'video'; }
function trackSub(t) {
  if (isVideo(t)) {
    var vbits = [];
    if (t.show) vbits.push(t.show + (t.season ? ' · S' + t.season + 'E' + t.episode : ''));
    if (t.year) vbits.push(t.year);
    if (t.width && t.height) vbits.push(t.width + '×' + t.height);
    if (t.duration) vbits.push(fmtTime(t.duration));
    if (t.format) vbits.push(String(t.format).replace('.', '').toUpperCase());
    if (t.needs_transcode) vbits.push('converts on first play');
    return vbits.join(' · ');
  }
  var bits = [t.artist, t.album, t.genre, t.year].filter(function (x) { return x; });
  if (t.duration) bits.push(fmtTime(t.duration));
  if (t.format) bits.push(String(t.format).toUpperCase());
  return bits.join(' · ');
}

/* ---------- theme ---------- */
function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  try { localStorage.setItem('kirraplay-theme', theme); } catch (e) {}
}
(function initTheme() {
  var saved = null;
  try { saved = localStorage.getItem('kirraplay-theme'); } catch (e) {}
  if (saved === 'light' || saved === 'dark') applyTheme(saved);
  else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) applyTheme('light');
  else applyTheme('dark');
})();
$('themeToggle').addEventListener('click', function () {
  var now = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
  applyTheme(now);
  toast(now === 'light' ? 'Light theme on.' : 'Dark theme on.');
});

/* ---------- navigation ---------- */
function setArea(area) {
  if (!state.user) { showLogin('Please sign in first — your session is not active.'); return; }
  state.area = area;
  ['play', 'media', 'cast', 'help'].forEach(function (a) {
    $('area-' + a).hidden = a !== area;
  });
  document.querySelectorAll('[data-area]').forEach(function (btn) {
    btn.classList.toggle('is-active', btn.getAttribute('data-area') === area);
  });
  closeSideNav();
  if (area === 'cast') { loadRooms(); loadScanSettings(); startCastPolling(); } else { stopCastPolling(); }
  if (area === 'media') { loadLibraries().then(function () { setMediaTab(state.mediaTab || 'home'); }); }
  if (area === 'play') { loadRecent(); }
  window.scrollTo(0, 0);
}
document.querySelectorAll('[data-area]').forEach(function (btn) {
  btn.addEventListener('click', function () { setArea(btn.getAttribute('data-area')); });
});
$('brandLink').addEventListener('click', function (e) { e.preventDefault(); if (state.user) setArea(defaultArea()); else showLogin(); });
/* Standalone modes: server reports mode/areas/default_area in status.
   Single-app installs open on their app and hide the other apps' nav
   (Help always stays). Suite mode shows everything. */
function defaultArea() {
  return (state.status && state.status.default_area) || 'play';
}
function applyMode() {
  var areas = (state.status && state.status.areas) || ['play', 'media', 'cast'];
  document.querySelectorAll('[data-area]').forEach(function (btn) {
    var a = btn.getAttribute('data-area');
    btn.hidden = a !== 'help' && areas.indexOf(a) === -1;
  });
  if (state.status && state.status.app) {
    document.title = state.status.app;
    var brand = $('brandName');
    if (brand) brand.textContent = state.status.app;
  }
}
function openSideNav() {
  $('sideNav').hidden = false;
  $('navBackdrop').hidden = false;
  $('menuBtn').setAttribute('aria-expanded', 'true');
}
function closeSideNav() {
  $('sideNav').hidden = true;
  $('navBackdrop').hidden = true;
  $('menuBtn').setAttribute('aria-expanded', 'false');
}
$('menuBtn').addEventListener('click', openSideNav);
$('navClose').addEventListener('click', closeSideNav);
$('navBackdrop').addEventListener('click', closeSideNav);

/* ---------- boot / auth ---------- */
function showOnly(id) {
  $('bootLoading').hidden = true;
  $('wizardView').hidden = id !== 'wizardView';
  $('loginView').hidden = id !== 'loginView';
  $('appView').hidden = id !== 'appView';
}
function closeAllModals() {
  ['folderModal', 'playlistModal', 'playOnModal'].forEach(function (id) {
    var el = $(id); if (el) el.hidden = true;
  });
  closeSideNav();
  /* Clear any loading placeholders so nothing spins behind landing. */
  if ($('playOnList')) $('playOnList').innerHTML = '';
  if ($('folderList')) $('folderList').innerHTML = '';
  state.playOn = null;
}
function showLogin(message) {
  state.user = null;
  $('userChip').hidden = true;
  $('logoutBtn').hidden = true;
  $('topNav').hidden = true;
  $('menuBtn').hidden = true;
  closeAllModals();
  stopCastPolling();
  var lm = $('landingMessage');
  if (lm) lm.textContent = message || '';
  var oidc = !!(state.status && state.status.oidc_enabled);
  var needsSetup = !!(state.status && state.status.needs_setup);
  $('oidcBtn').hidden = !oidc;
  $('oidcOr').hidden = !oidc || needsSetup;
  /* Landing rule (Rasel 26 Dec 2026): before setup, offer the setup
     wizard for app-only users beside SSO; once setup is done, only
     SSO or app-user sign-in remain. */
  $('setupChoice').hidden = !needsSetup;
  $('loginForm').hidden = needsSetup;
  showOnly('loginView');
  if (!state.status) {
    api('/api/status').then(function (status) {
      state.status = status;
      if (!state.user) showLogin(message);
    }).catch(function () { /* landing already shown with message */ });
  }
}
function enterApp() {
  var u = state.user;
  if (!u) { showLogin('Please sign in first — your session is not active.'); return; }
  $('topNav').hidden = false;
  $('menuBtn').hidden = false;
  $('userChip').hidden = false;
  $('userChip').textContent = u.username + (u.is_admin ? ' · admin' : '');
  $('logoutBtn').hidden = false;
  showOnly('appView');
  updateHelpStatus();
  applyMode();
  setArea(defaultArea());
  ytInit();
}
/* Help -> About standard (Rasel, 30 Dec 2026): no separate About tab;
   About lives inside Help, mode-aware (standalone play/media/cast name
   their own app + repo). Small version in header/footer opens it. */
var ABOUT_FALLBACK = {
  suite: { app: 'KirraPlay Suite', repo: 'KirraPlaySuite' },
  play: { app: 'KirraPlay', repo: 'KirraPlay' },
  media: { app: 'KirraMedia', repo: 'KirraMedia' },
  cast: { app: 'KirraCast', repo: 'KirraCast' }
};
function aboutInfo() {
  var s = state.status || {};
  var a = s.about || {};
  var fb = ABOUT_FALLBACK[s.mode || 'suite'] || ABOUT_FALLBACK.suite;
  var repo = a.repo || fb.repo;
  var base = a.repo_url || ('https://github.com/KirraSyncAU/' + repo);
  return {
    app: a.app || s.app || fb.app, version: a.version || s.version || '0.7.9',
    build: a.build || s.build || '0.7.9+20261231', mode: a.mode || s.mode || 'suite',
    repo: repo, repo_url: base, org_url: a.org_url || 'https://github.com/KirraSyncAU',
    releases_url: a.releases_url || (base + '/releases'),
    changelog_url: a.changelog_url || (base + '/blob/main/CHANGELOG.md'),
    issues_url: a.issues_url || (base + '/issues')
  };
}
function updateAbout() {
  var a = aboutInfo();
  var chip = $('versionChip'); if (chip) chip.textContent = 'v' + a.version;
  var foot = $('footerVersion');
  if (foot) foot.textContent = a.app + ' v' + a.version + ' \u00b7 KirraSyncAU';
  ['aboutAppName', 'aboutAppName2'].forEach(function (id) {
    var el = $(id); if (el) el.textContent = a.app;
  });
  var v = $('aboutVersion'); if (v) v.textContent = a.version;
  var b = $('aboutBuild'); if (b) b.textContent = a.build;
  var links = { aboutRepoLink: a.repo_url, aboutReleasesLink: a.releases_url,
                aboutChangelogLink: a.changelog_url, aboutIssuesLink: a.issues_url };
  Object.keys(links).forEach(function (id) {
    var el = $(id); if (el) el.href = links[id];
  });
}
function openAbout() {
  if (state.user) { setArea('help'); }
  else {
    /* Help/About is not sensitive: readable before sign-in too.
       Brand link returns to the sign-in screen. */
    showOnly('appView');
    ['play', 'media', 'cast', 'help'].forEach(function (x) {
      $('area-' + x).hidden = x !== 'help';
    });
    closeSideNav();
  }
  updateAbout();
  var el = $('about');
  if (el && el.scrollIntoView) el.scrollIntoView();
}
function copySystemInfo() {
  var a = aboutInfo();
  var s = state.status || {};
  /* No passwords, tokens, usernames or secrets — safe to paste in an issue. */
  var lines = [
    a.app + ' ' + a.version + ' (build ' + a.build + ', mode ' + a.mode + ')',
    'GitHub: ' + a.repo_url,
    'Browser: ' + (navigator.userAgent || 'unknown'),
    'Platform: ' + (navigator.platform || 'unknown') +
      ' \u00b7 Language: ' + (navigator.language || 'unknown'),
    'Theme: ' + (document.documentElement.getAttribute('data-theme') || 'dark'),
    'FFmpeg on server: ' + (s.ffmpeg ? 'yes' : 'no'),
    'Online metadata: off (by design)'
  ];
  var text = lines.join('\n');
  var box = $('sysInfoBox');
  function showBox() {
    if (box) { box.hidden = false; box.value = text; box.select(); }
    toast('System info shown below — copy it (no secrets included).');
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(function () {
      toast('System info copied — no passwords or tokens included.');
    }).catch(showBox);
  } else { showBox(); }
}
['versionChip', 'footerVersion'].forEach(function (id) {
  var el = $(id); if (el) el.addEventListener('click', openAbout);
});
var copyBtn = $('copySysInfoBtn');
if (copyBtn) copyBtn.addEventListener('click', copySystemInfo);
function updateHelpStatus() {
  var s = state.status || {};
  $('ffmpegStatus').textContent = s.ffmpeg
    ? 'Audio conversion (FFmpeg) is available on this server, so formats a speaker cannot play can be converted for it.'
    : 'Audio conversion (FFmpeg) was not found on this server, so a speaker that cannot play a file format may refuse it. Installing FFmpeg on the server enables conversion.';
  var a = aboutInfo();
  $('versionStatus').textContent = a.app + ' version ' + a.version +
    ' (build ' + a.build + '). See Help \u2192 About below.';
  updateAbout();
}
function boot() {
  api('/api/status').then(function (status) {
    state.status = status;
    state.user = status.user || null;
    updateHelpStatus();
    applyMode();
    if (!state.user || status.needs_setup) { showLogin(); }
    else { enterApp(); }
  }).catch(function (err) {
    $('bootLoading').textContent = 'Could not reach the KirraPlay Suite server: ' + err.message + ' — check the server is running, then reload.';
  });
}
$('loginForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var done = busy($('loginSubmit'), 'Signing in…');
  $('loginError').textContent = '';
  api('/api/login', { method: 'POST', body: { username: $('loginUsername').value.trim(), password: $('loginPassword').value } })
    .then(function (data) {
      state.user = (data && data.user) || data;
      return api('/api/status');
    })
    .then(function (status) {
      state.status = status;
      state.user = status.user || state.user;
      toast('Welcome back, ' + state.user.username + '.');
      enterApp();
    })
    .catch(function (err) { $('loginError').textContent = err.message; })
    .then(done);
});
$('setupBtn').addEventListener('click', function () { showOnly('wizardView'); });
$('wizBackBtn').addEventListener('click', function () { showLogin(); });
$('logoutBtn').addEventListener('click', function () {
  api('/api/logout', { method: 'POST', body: {} })
    .then(function () { toast('Signed out.'); showLogin(); })
    .catch(function (err) { toast(err.message, true); });
});

/* ---------- first-run wizard ---------- */
var wizardSelected = { path: '', name: '' };
$('setupForm').addEventListener('submit', function (e) {
  e.preventDefault();
  $('setupError').textContent = '';
  if ($('setupPassword').value !== $('setupPassword2').value) {
    $('setupError').textContent = 'The two passwords do not match.';
    return;
  }
  var done = busy($('setupSubmit'), 'Creating…');
  api('/api/setup', { method: 'POST', body: { username: $('setupUsername').value.trim(), password: $('setupPassword').value } })
    .then(function (data) {
      state.user = (data && data.user) || data;
      if (!state.user || !state.user.username) return api('/api/me').then(function (me) { state.user = (me && me.user) || me; });
    })
    .then(function () {
      toast('Admin account created. Now add your music folder.');
      $('wizStep1').hidden = true;
      $('wizStep2').hidden = false;
    })
    .catch(function (err) { $('setupError').textContent = err.message; })
    .then(done);
});
$('wizBrowseBtn').addEventListener('click', function () { openFolderPicker('wizard'); });
$('wizSkipBtn').addEventListener('click', function () {
  toast('Skipped — add a music folder any time in KirraMedia.');
  refreshStatusThenEnter();
});
$('wizAddScanBtn').addEventListener('click', function () {
  if (!wizardSelected.path) return;
  var done = busy($('wizAddScanBtn'), 'Adding…');
  api('/api/libraries', { method: 'POST', body: { name: wizardSelected.name || 'Music', path: wizardSelected.path } })
    .then(function (lib) {
      $('wizStep2').hidden = true;
      $('wizStep3').hidden = false;
      return startScan(lib.id, {
        status: $('wizScanStatus'), bar: $('wizScanBar'),
        counts: $('wizScanCounts'), errors: $('wizScanErrors')
      });
    })
    .then(function () { $('wizFinishBtn').disabled = false; })
    .catch(function (err) {
      toast(err.message, true);
      $('wizStep3').hidden = true;
      $('wizStep2').hidden = false;
    })
    .then(done);
});
$('wizFinishBtn').addEventListener('click', refreshStatusThenEnter);
function refreshStatusThenEnter() {
  api('/api/status').then(function (status) {
    state.status = status;
    state.user = status.user || state.user;
    enterApp();
  }).catch(function () { enterApp(); });
}

/* ---------- folder picker (browse only — never type a path) ---------- */
function openFolderPicker(mode, lib) {
  if (!state.user) { showLogin('Please sign in first — your session is not active.'); return; }
  state.folder.mode = mode;
  state.folder.editId = (mode === 'edit' && lib) ? lib.id : null;
  $('folderNameInput').value = mode === 'wizard' ? 'Music'
    : (mode === 'edit' && lib ? lib.name : '');
  $('folderKindInput').value = (mode === 'edit' && lib && lib.kind)
    ? lib.kind : 'mixed';
  $('folderTitle').textContent = mode === 'edit'
    ? 'Edit library' : 'Choose a music folder';
  $('folderHelp').textContent = mode === 'edit'
    ? 'Rename it, change what it mostly holds, or browse to a different ' +
      'folder and select it — then it rescans. Your files are not moved ' +
      'or deleted.'
    : 'Tap a folder to open it, then choose it. No typing paths.';
  $('folderSelectBtn').textContent = mode === 'edit'
    ? 'Save with this folder & rescan' : 'Select this folder';
  $('folderSaveOnlyBtn').hidden = mode !== 'edit';
  $('folderModal').hidden = false;
  browseFolder(mode === 'edit' && lib ? lib.path : '');
}
function closeFolderPicker() { $('folderModal').hidden = true; }
$('folderCloseBtn').addEventListener('click', closeFolderPicker);
$('folderModal').addEventListener('click', function (e) { if (e.target === $('folderModal')) closeFolderPicker(); });

function browseFolder(path) {
  $('folderList').innerHTML = '<p class="muted">Loading folders…</p>';
  api('/api/browse?path=' + encodeURIComponent(path || ''), { timeout: 10000 })
    .then(function (data) {
      state.folder.path = data.path || '';
      state.folder.parent = (data.parent === undefined ? null : data.parent);
      var dirs = data.dirs || [];
      var roots = data.roots || [];
      var items = (path ? dirs : (roots.length ? roots : dirs));
      $('folderPathLabel').textContent = state.folder.path || 'Starting points — choose where your music lives';
      $('folderUpBtn').disabled = !state.folder.path;
      $('folderSelectBtn').disabled = !state.folder.path;
      if (!items.length) {
        $('folderList').innerHTML = '<p class="muted">No sub-folders here. Use “Select this folder” to choose this one.</p>';
        return;
      }
      $('folderList').innerHTML = items.map(function (d) {
        return '<div class="folder-row" data-folder-open="' + esc(d.path) + '">' +
          '<span aria-hidden="true">📁</span><span class="grow"><strong>' + esc(d.name) + '</strong></span>' +
          '<button type="button" class="btn small-btn" data-folder-select="' + esc(d.path) + '" data-folder-name="' + esc(d.name) + '">Select</button>' +
          '<button type="button" class="btn small-btn" data-folder-open-btn="' + esc(d.path) + '">Open ›</button></div>';
      }).join('');
    })
    .catch(function (err) {
      $('folderList').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>' +
        '<p class="muted">Folder browsing is for admin accounts. If you are signed in as admin and still see this, check the server can read that location.</p>';
    });
}
$('folderList').addEventListener('click', function (e) {
  var sel = e.target.closest('[data-folder-select]');
  if (sel) { chooseFolder(sel.getAttribute('data-folder-select'), sel.getAttribute('data-folder-name')); return; }
  var open = e.target.closest('[data-folder-open-btn]') || e.target.closest('[data-folder-open]');
  if (open) browseFolder(open.getAttribute('data-folder-open-btn') || open.getAttribute('data-folder-open'));
});
$('folderUpBtn').addEventListener('click', function () {
  browseFolder(state.folder.parent || '');
});
$('folderSelectBtn').addEventListener('click', function () {
  if (state.folder.path) chooseFolder(state.folder.path, '');
});
function saveLibraryEdit(path) {
  var id = state.folder.editId;
  var name = $('folderNameInput').value.trim();
  if (!id) return;
  if (!name) { toast('Give the library a name.', true); return; }
  var body = { name: name, kind: $('folderKindInput').value };
  if (path) body.path = path;
  closeFolderPicker();
  api('/api/libraries/' + encodeURIComponent(id), { method: 'PUT', body: body })
    .then(function (lib) {
      toast('Library “' + lib.name + '” updated. Rescanning…');
      return loadLibraries().then(function () { return ytLoadLibraries(); })
        .then(function () { return scanLibrary(lib.id); })
        .then(function () { loadHome(); });
    })
    .catch(function (err) { toast(err.message, true); });
}
$('folderSaveOnlyBtn').addEventListener('click', function () {
  saveLibraryEdit(null);
});
function chooseFolder(path, suggestedName) {
  if (state.folder.mode === 'edit') { saveLibraryEdit(path); return; }
  var name = $('folderNameInput').value.trim() || suggestedName || 'Music';
  closeFolderPicker();
  if (state.folder.mode === 'wizard') {
    wizardSelected = { path: path, name: name };
    $('wizSelectedPath').textContent = 'Chosen folder: ' + path + '  (library name: ' + name + ')';
    $('wizAddScanBtn').disabled = false;
    toast('Folder chosen. Tap “Add folder & scan”.');
  } else {
    var btn = $('addLibraryBtn');
    var done = busy(btn, 'Adding…');
    api('/api/libraries', { method: 'POST', body: { name: name, path: path, kind: $('folderKindInput').value } })
      .then(function (lib) {
        toast('Folder “' + name + '” added. Scanning…');
        return loadLibraries().then(function () { return ytLoadLibraries(); })
          .then(function () { $('ytLibrary').value = String(lib.id); return scanLibrary(lib.id); });
      })
      .catch(function (err) { toast(err.message, true); })
      .then(done);
  }
}

/* ---------- KirraPlay: in-app player ---------- */
var audio = $('audioEl');
var video = $('videoEl');
var media = audio;   // active element: audioEl for music, videoEl for video
function setMediaElement(item) {
  var wantVideo = !!(item && (item.mediaType === 'video' ||
    (item.track && isVideo(item.track))));
  var next = wantVideo ? video : audio;
  if (next !== media) { media.pause(); media.removeAttribute('src'); media.load(); }
  media = next;
  $('videoWrap').hidden = !wantVideo;
  $('ytWrap').hidden = true;
  $('ytFrame').removeAttribute('src');
  $('fullscreenBtn').hidden = !wantVideo;
  $('castHonestNote').hidden = !wantVideo;
  media.volume = Number($('volumeBar').value) / 100;
  media.playbackRate = Number($('speedSelect').value) || 1;
  return wantVideo;
}
function currentItem() { return state.queue[state.queueIndex] || null; }

function renderQueue() {
  var list = $('queueList');
  if (!state.queue.length) {
    list.innerHTML = '<p class="muted" id="queueEmpty">Queue is empty. Add tracks from KirraMedia or open files above.</p>';
    return;
  }
  list.innerHTML = state.queue.map(function (item, i) {
    return '<div class="track-row' + (i === state.queueIndex ? ' is-current' : '') + '">' +
      '<span class="badge">' + (i + 1) + '</span>' +
      '<div class="track-main"><div class="track-title">' + esc(item.title) + '</div>' +
      '<div class="track-sub">' + esc(item.artist || (item.kind === 'local' ? 'File on this device' : item.kind === 'stream' ? 'Open stream' : '')) + '</div></div>' +
      '<div class="track-actions">' +
      '<button type="button" class="btn small-btn" data-queue-play="' + i + '">▶ Play now</button>' +
      (item.kind === 'track' && item.track
        ? '<button type="button" class="btn small-btn" data-queue-cast="' + i + '">Play on…</button>' : '') +
      '<button type="button" class="btn small-btn" data-queue-remove="' + i + '" aria-label="Remove from queue">✕ Remove</button>' +
      '</div></div>';
  }).join('');
}
$('queueList').addEventListener('click', function (e) {
  var play = e.target.closest('[data-queue-play]');
  var remove = e.target.closest('[data-queue-remove]');
  var cast = e.target.closest('[data-queue-cast]');
  if (cast) { var qi = state.queue[Number(cast.getAttribute('data-queue-cast'))];
    if (qi && qi.track) { trackCache[qi.track.id] = qi.track; openPlayOn([qi.track.id], qi.track.title); } return; }
  if (play) playQueueIndex(Number(play.getAttribute('data-queue-play')), 0);
  if (remove) {
    var i = Number(remove.getAttribute('data-queue-remove'));
    var wasCurrent = i === state.queueIndex;
    state.queue.splice(i, 1);
    if (i < state.queueIndex) state.queueIndex -= 1;
    if (wasCurrent) { media.pause(); media.removeAttribute('src'); state.queueIndex = -1; setNowPlaying(null); }
    renderQueue();
  }
});
$('clearQueueBtn').addEventListener('click', function () {
  media.pause(); media.removeAttribute('src');
  state.queue = []; state.queueIndex = -1;
  setNowPlaying(null); renderQueue();
  toast('Queue cleared.');
});
function setNowPlaying(item) {
  $('nowTitle').textContent = item ? item.title : 'Nothing playing yet';
  $('nowArtist').textContent = item
    ? (item.artist || (item.kind === 'local' ? 'File on this device' : item.kind === 'stream' ? 'Open stream' : ''))
    : 'Pick a track in KirraMedia, open a file, or resume below.';
  document.title = item ? (item.title + ' · KirraPlay Suite') : 'KirraPlay Suite — KirraPlay · KirraMedia · KirraCast';
  $('miniPlayer').hidden = !item;
  if (item) { $('miniTitle').textContent = item.title;
    $('miniArtist').textContent = item.artist || ''; }
  updatePlayPauseBtn();
}
function updatePlayPauseBtn() {
  $('playPauseBtn').textContent = (!media.paused && !media.ended) ? '⏸' : '▶';
  $('miniPlayPause').textContent = $('playPauseBtn').textContent;
}
function queueTrack(track, playNow, resumeAt) {
  var item = { kind: 'track', title: track.title || 'Untitled', artist: isVideo(track) ? trackSub(track) : (track.artist || ''), track: track, mediaType: track.media_type || 'audio', resumeAt: resumeAt || 0 };
  state.queue.push(item);
  renderQueue();
  if (playNow) playQueueIndex(state.queue.length - 1, resumeAt || 0);
  return item;
}
function playQueueIndex(index, startAt) {
  var item = state.queue[index];
  if (!item) return;
  state.queueIndex = index;
  state.triedTranscodeFor = null;
  clearTimeout(state.transcodeTimer);
  $('transcodeBox').hidden = true;
  setMediaElement(item);
  $('playerError').textContent = '';
  setNowPlaying(item);
  renderQueue();
  var seekTo = startAt || item.resumeAt || 0;
  var start = function (url) {
    media.src = url;
    var onMeta = function () {
      media.removeEventListener('loadedmetadata', onMeta);
      if (seekTo > 0 && isFinite(media.duration) && seekTo < media.duration - 2) media.currentTime = seekTo;
    };
    media.addEventListener('loadedmetadata', onMeta);
    media.play().catch(function (err) {
      $('playerError').textContent = 'Playback was blocked or failed: ' + err.message + ' Tap ▶ to try again.';
      updatePlayPauseBtn();
    });
  };
  if (item.kind === 'track' && isVideo(item.track) && item.track.needs_transcode) {
    convertThenPlay(item, start);
  } else if (item.kind === 'track') {
    api('/api/tracks/' + encodeURIComponent(item.track.id) + '/stream-url', { method: 'POST', body: {} })
      .then(function (data) { attachSubtitles(item); start(data.url); })
      .catch(function (err) { $('playerError').textContent = err.message; toast(err.message, true); });
  } else {
    start(item.url);
  }
}
function attachSubtitles(item) {
  Array.prototype.forEach.call(video.querySelectorAll('track'), function (t) { t.remove(); });
  if (!item.track || !isVideo(item.track)) return;
  (item.track.subtitles || []).forEach(function (sub, i) {
    var el = document.createElement('track');
    el.kind = 'subtitles';
    el.label = sub.label || 'Subtitles';
    el.srclang = sub.lang || 'en';
    el.src = sub.url;
    if (i === 0) el.default = true;
    video.appendChild(el);
  });
}
function convertThenPlay(item, start) {
  var id = encodeURIComponent(item.track.id);
  $('transcodeBox').hidden = false;
  $('transcodeBar').style.width = '0%';
  $('transcodeStatus').textContent = 'Converting this video for your browser — first play only…';
  var poll = function () {
    api('/api/tracks/' + id + '/transcode').then(function (job) {
      $('transcodeBar').style.width = (job.progress || 0) + '%';
      $('transcodeStatus').textContent = job.status === 'ready'
        ? 'Converted — playing now.'
        : 'Converting this video for your browser — ' + (job.progress || 0) + '% (first play only)';
      if (job.status === 'ready') {
        $('transcodeBox').hidden = true;
        return api('/api/tracks/' + id + '/stream-url', { method: 'POST', body: { transcode: true } })
          .then(function (data) { attachSubtitles(item); start(data.url); });
      }
      if (job.status === 'error') throw new Error(job.error || 'Conversion failed.');
      state.transcodeTimer = setTimeout(poll, 1500);
    }).catch(function (err) {
      $('transcodeBox').hidden = true;
      $('playerError').textContent = err.message;
      toast(err.message, true);
    });
  };
  api('/api/tracks/' + id + '/transcode', { method: 'POST', body: {} })
    .then(poll)
    .catch(function (err) { $('transcodeBox').hidden = true; $('playerError').textContent = err.message; });
}
function nextIndex(auto) {
  if (!state.queue.length) return -1;
  if (state.shuffle && state.queue.length > 1) {
    var i;
    do { i = Math.floor(Math.random() * state.queue.length); } while (i === state.queueIndex);
    return i;
  }
  var next = state.queueIndex + 1;
  if (next >= state.queue.length) {
    if (state.repeat === 'all' || !auto) return 0;
    return -1;
  }
  return next;
}
function playNext(auto) {
  var i = nextIndex(auto);
  if (i === -1) { updatePlayPauseBtn(); return; }
  playQueueIndex(i, 0);
}
function playPrev() {
  if (!state.queue.length) return;
  if (media.currentTime > 4) { media.currentTime = 0; return; }
  var i = state.queueIndex - 1;
  if (i < 0) i = state.queue.length - 1;
  playQueueIndex(i, 0);
}
$('playPauseBtn').addEventListener('click', togglePlay);
function togglePlay() {
  if (!media.src) {
    if (state.queue.length) playQueueIndex(state.queueIndex >= 0 ? state.queueIndex : 0, 0);
    else toast('Nothing to play yet — add a track from KirraMedia or open a file.');
    return;
  }
  if (media.paused) media.play().catch(function (err) { $('playerError').textContent = err.message; });
  else media.pause();
}
$('nextBtn').addEventListener('click', function () { playNext(false); });
$('miniNext').addEventListener('click', function () { playNext(false); });
$('miniPrev').addEventListener('click', playPrev);
$('miniPlayPause').addEventListener('click', togglePlay);
$('miniOpen').addEventListener('click', function () { setArea('play'); });
$('prevBtn').addEventListener('click', playPrev);
$('shuffleBtn').addEventListener('click', function () {
  state.shuffle = !state.shuffle;
  $('shuffleBtn').setAttribute('aria-pressed', String(state.shuffle));
  $('shuffleBtn').classList.toggle('is-on', state.shuffle);
  toast('Shuffle ' + (state.shuffle ? 'on.' : 'off.'));
});
$('repeatBtn').addEventListener('click', function () {
  state.repeat = state.repeat === 'off' ? 'all' : state.repeat === 'all' ? 'one' : 'off';
  $('repeatBtn').textContent = '↻ Repeat: ' + state.repeat;
  $('repeatBtn').classList.toggle('is-on', state.repeat !== 'off');
});
$('seekBar').addEventListener('input', function () {
  if (isFinite(media.duration) && media.duration > 0) {
    media.currentTime = (Number($('seekBar').value) / 1000) * media.duration;
  }
});
$('seekBar').addEventListener('change', function () {
  var ys = state.ytStream;
  if (ys && ys.mode === 'mux' && ys.duration > 0 && media === video) {
    ytPlayStream(ys.streamUrl,
                 (Number($('seekBar').value) / 1000) * ys.duration);
  }
});
$('volumeBar').addEventListener('input', function () {
  media.volume = Number($('volumeBar').value) / 100;
  media.muted = false;
  $('muteBtn').textContent = media.volume === 0 ? '🔇' : '🔊';
});
$('muteBtn').addEventListener('click', toggleMute);
function toggleMute() {
  media.muted = !media.muted;
  $('muteBtn').textContent = media.muted ? '🔇' : '🔊';
}
$('speedSelect').addEventListener('change', function () {
  media.playbackRate = Number($('speedSelect').value) || 1;
  toast('Speed ' + $('speedSelect').value + '×');
});
$('fullscreenBtn').addEventListener('click', function () {
  var wrap = $('videoWrap');
  if (document.fullscreenElement) document.exitFullscreen();
  else if (wrap.requestFullscreen) wrap.requestFullscreen();
  else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
});
audio.volume = 0.9; video.volume = 0.9;
[audio, video].forEach(function (el) {
el.addEventListener('play', updatePlayPauseBtn);
el.addEventListener('pause', function () { updatePlayPauseBtn(); saveProgress(true); });
el.addEventListener('timeupdate', function () {
  $('curTime').textContent = fmtTime(media.currentTime);
  $('durTime').textContent = fmtTime(media.duration);
  if (isFinite(media.duration) && media.duration > 0) {
    $('seekBar').value = String(Math.round((media.currentTime / media.duration) * 1000));
  }
  saveProgress(false);
});
media.addEventListener('loadedmetadata', function () {
  $('durTime').textContent = fmtTime(media.duration);
});
[audio, video].forEach(function (el) {
  el.addEventListener('ended', function () {
    if (el !== media) return;
    saveProgress(true);
    if (state.repeat === 'one') { media.currentTime = 0; media.play(); return; }
    playNext(true);   // autoplay next in queue
    loadRecent();
  });
});
media.addEventListener('error', function () {
  if (!media.src) return;
  var item = currentItem();
  // One honest retry: ask the server for a converted stream if available.
  if (item && item.kind === 'track' && state.triedTranscodeFor !== item.track.id) {
    state.triedTranscodeFor = item.track.id;
    api('/api/tracks/' + encodeURIComponent(item.track.id) + '/stream-url', { method: 'POST', body: { transcode: true } })
      .then(function (data) { media.src = data.url; return media.play(); })
      .catch(function () {
        $('playerError').textContent = 'This track could not be played in the browser' +
          (state.status && !state.status.ffmpeg ? ' and audio conversion (FFmpeg) is not available on the server.' : '.');
      });
  } else {
    $('playerError').textContent = 'Playback failed. The file or stream may be unavailable or in a format this browser cannot play.';
  }
  updatePlayPauseBtn();
});
});
function saveProgress(force) {
  var item = currentItem();
  if (!item || item.kind !== 'track' || !media.src) return;
  var now = Date.now();
  if (!force && now - state.lastProgressSent < 10000) return;
  state.lastProgressSent = now;
  api('/api/progress', {
    method: 'POST',
    body: { track_id: item.track.id, position: media.currentTime || 0, duration: isFinite(media.duration) ? media.duration : (item.track.duration || 0) }
  }).catch(function () { /* progress is best-effort; never interrupt playback */ });
}

/* local files + drag & drop + stream URL */
function addLocalFiles(files) {
  var added = 0;
  Array.prototype.forEach.call(files || [], function (file) {
    var isVid = (file.type && file.type.indexOf('video') === 0) ||
      /\.(mp4|m4v|mkv|webm|avi|mov|wmv|mpg|mpeg|ts|3gp|ogv)$/i.test(file.name);
    if (!isVid && file.type && file.type.indexOf('audio') !== 0 &&
        !/\.(mp3|flac|m4a|aac|ogg|opus|wav)$/i.test(file.name)) return;
    state.queue.push({
      kind: 'local',
      title: file.name.replace(/\.[^.]+$/, ''),
      artist: 'File on this device',
      mediaType: isVid ? 'video' : 'audio',
      url: URL.createObjectURL(file)
    });
    added += 1;
  });
  if (!added) { toast('No audio or video files found in that selection.', true); return; }
  renderQueue();
  toast(added + (added === 1 ? ' file' : ' files') + ' added to the queue.');
  if (state.queueIndex === -1) playQueueIndex(state.queue.length - added, 0);
  setArea('play');
}
$('openFilesBtn').addEventListener('click', function () { $('localFileInput').click(); });
$('localFileInput').addEventListener('change', function () {
  addLocalFiles($('localFileInput').files);
  $('localFileInput').value = '';
});
var dragDepth = 0;
window.addEventListener('dragenter', function (e) { e.preventDefault(); dragDepth += 1; $('dropOverlay').hidden = false; });
window.addEventListener('dragover', function (e) { e.preventDefault(); });
window.addEventListener('dragleave', function (e) {
  dragDepth -= 1;
  if (dragDepth <= 0) { dragDepth = 0; $('dropOverlay').hidden = true; }
});
window.addEventListener('drop', function (e) {
  e.preventDefault();
  dragDepth = 0;
  $('dropOverlay').hidden = true;
  if (e.dataTransfer && e.dataTransfer.files.length) addLocalFiles(e.dataTransfer.files);
});
$('streamForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var url = $('streamUrlInput').value.trim();
  if (!url) return;
  var title = url;
  try { title = decodeURIComponent(new URL(url).pathname.split('/').filter(Boolean).pop() || url); } catch (err) {}
  state.queue.push({ kind: 'stream', title: title, artist: 'Open stream', url: url });
  renderQueue();
  playQueueIndex(state.queue.length - 1, 0);
  $('streamUrlInput').value = '';
});

/* keyboard shortcuts (never while typing) */
document.addEventListener('keydown', function (e) {
  var tag = (e.target && e.target.tagName) || '';
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || (e.target && e.target.isContentEditable)) return;
  if (!$('appView') || $('appView').hidden) return;
  if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
  else if (e.key === 'ArrowRight') { media.currentTime = Math.min((media.duration || 0), media.currentTime + 10); }
  else if (e.key === 'ArrowLeft') { media.currentTime = Math.max(0, media.currentTime - 10); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); media.volume = Math.min(1, media.volume + 0.1); $('volumeBar').value = String(Math.round(media.volume * 100)); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); media.volume = Math.max(0, media.volume - 0.1); $('volumeBar').value = String(Math.round(media.volume * 100)); }
  else if (e.key === 'n' || e.key === 'N') playNext(false);
  else if (e.key === 'p' || e.key === 'P') playPrev();
  else if (e.key === 'm' || e.key === 'M') toggleMute();
  else if (e.key === 'Escape') { closeSideNav(); closeFolderPicker(); $('playlistModal').hidden = true; $('playOnModal').hidden = true; }
});

/* ---------- recently played / resume ---------- */
function recentRow(item) {
  var pos = Number(item.position) || 0;
  var canResume = pos > 5 && (!item.duration || pos < item.duration - 5);
  return '<div class="track-row"><div class="track-main">' +
    '<div class="track-title">' + esc(item.title || 'Untitled') + '</div>' +
    '<div class="track-sub">' + esc(trackSub(item)) +
    (canResume ? ' · stopped at ' + fmtTime(pos) : '') +
    (item.played_at ? ' · ' + esc(fmtDate(item.played_at)) : '') + '</div></div>' +
    '<div class="track-actions">' +
    (canResume ? '<button type="button" class="btn small-btn btn-primary" data-recent-resume="' + esc(item.id) + '" data-position="' + pos + '">▶ Resume ' + fmtTime(pos) + '</button>' : '') +
    '<button type="button" class="btn small-btn" data-recent-play="' + esc(item.id) + '">▶ Play</button>' +
    '</div></div>';
}
var recentCache = {};
function loadRecent() {
  if (!state.user) return Promise.resolve();
  return api('/api/recent').then(function (items) {
    items = Array.isArray(items) ? items : (items.recent || []);
    recentCache = {};
    items.forEach(function (t) { recentCache[t.id] = t; });
    var html = items.length ? items.map(recentRow).join('')
      : '<p class="muted">Nothing yet — played library tracks will appear here so you can pick up where you left off.</p>';
    $('recentPlayList').innerHTML = html;
    $('recentMediaList').innerHTML = items.length ? html : '<p class="muted">Nothing played yet.</p>';
  }).catch(function () { /* recent is non-critical */ });
}
function handleRecentClick(e) {
  var resume = e.target.closest('[data-recent-resume]');
  var play = e.target.closest('[data-recent-play]');
  var btn = resume || play;
  if (!btn) return;
  var track = recentCache[btn.getAttribute(resume ? 'data-recent-resume' : 'data-recent-play')];
  if (!track) return;
  queueTrack(track, true, resume ? Number(btn.getAttribute('data-position')) : 0);
  setArea('play');
}
$('recentPlayList').addEventListener('click', handleRecentClick);
$('recentMediaList').addEventListener('click', handleRecentClick);

/* ---------- KirraMedia: libraries & scanning ---------- */
function addLibrary() {
  if (state.user && !state.user.is_admin) { toast('Only an admin can add libraries.', true); return; }
  openFolderPicker('library');
}
['addLibraryBtn', 'addLibraryBtnTop', 'addLibraryBtnHome'].forEach(function (id) {
  var btn = $(id);
  if (btn) btn.addEventListener('click', addLibrary);
});
document.addEventListener('click', function (e) {
  if (e.target.closest && e.target.closest('[data-add-library]')) addLibrary();
});
function libraryActions(lib, withScan) {
  if (!state.user) return '';
  if (!state.user.is_admin) return '<p class="muted small">Only an admin can edit or remove libraries.</p>';
  return '<div class="row wrap" style="margin-top:.5rem">' +
    (withScan ? '<button type="button" class="btn small-btn btn-primary" data-lib-scan="' +
      esc(lib.id) + '">Scan now</button>' : '') +
    '<button type="button" class="btn small-btn" data-lib-edit="' +
    esc(lib.id) + '">Edit</button>' +
    '<button type="button" class="btn small-btn btn-danger" data-lib-delete="' +
    esc(lib.id) + '" data-lib-name="' + esc(lib.name) + '">Remove</button></div>';
}
function editLibrary(id) {
  if (state.user && !state.user.is_admin) {
    toast('Only an admin can edit libraries.', true); return;
  }
  var lib = state.libraries.filter(function (l) {
    return String(l.id) === String(id);
  })[0];
  if (!lib) { toast('Library not found — refresh and try again.', true); return; }
  openFolderPicker('edit', lib);
}
function removeLibrary(btn) {
  var name = btn.getAttribute('data-lib-name');
  kirraConfirm('Remove library “' + name + '” from KirraMedia?\n\n' +
      'Your files will NOT be deleted. Only this library entry and its ' +
      'indexed tracks, favourites and resume points are removed.').then(function (ok) { if (!ok) return;
  var done = busy(btn, 'Removing…');
  api('/api/libraries/' + encodeURIComponent(btn.getAttribute('data-lib-delete')),
      { method: 'DELETE' })
    .then(function () {
      toast('Library removed. Your files were not deleted.');
      return loadLibraries().then(function () { return ytLoadLibraries(); })
        .then(function () { loadTracks(true); loadFacets(); loadHome(); });
    })
    .catch(function (err) { toast(err.message, true); })
    .then(done);
  });
}
document.addEventListener('click', function (e) {
  if (!e.target.closest) return;
  var mod = e.target.closest('[data-lib-edit]');
  var del = e.target.closest('[data-lib-delete]');
  if (mod) editLibrary(mod.getAttribute('data-lib-edit'));
  if (del) removeLibrary(del);
});
function loadLibraries() {
  return api('/api/libraries').then(function (libs) {
    state.libraries = Array.isArray(libs) ? libs : (libs.libraries || []);
    var libSel = $('catalogLibrary');
    if (libSel) {
      var cur = libSel.value;
      libSel.innerHTML = '<option value="">All libraries</option>' + state.libraries.map(function (lib) {
        return '<option value="' + esc(lib.id) + '">' + esc(lib.name) + ' (' + esc(lib.kind || 'mixed') + ')</option>';
      }).join('');
      libSel.value = cur;
    }
    var fv = $('folderViewLibrary');
    if (fv) {
      var fvCur = fv.value;
      fv.innerHTML = state.libraries.map(function (lib) {
        return '<option value="' + esc(lib.id) + '">' + esc(lib.name) + '</option>';
      }).join('');
      if (fvCur) fv.value = fvCur;
    }
    renderCatalogLibraryActions();
    if (!state.libraries.length) {
      $('librariesList').innerHTML = '<p class="muted">No libraries yet. Add your first folder — browse and select where your movies, shows or music live.</p>' +
        '<button type="button" class="btn btn-primary" data-add-library="1">＋ Add library</button>';
      return;
    }
    $('librariesList').innerHTML = state.libraries.map(function (lib) {
      return '<div class="library-row">' +
        '<div class="row space-between wrap"><strong>' + esc(lib.name) + '</strong>' +
        '<span class="badge">' + esc(lib.kind || 'mixed') + '</span>' +
        '<span class="badge">' + (lib.movie_count || 0) + ' movies · ' + (lib.episode_count || 0) + ' episodes · ' + (lib.song_count || 0) + ' songs</span></div>' +
        '<div class="path">' + esc(lib.path) + '</div>' +
        '<div class="muted small">Last scan: ' + esc(fmtDate(lib.last_scan)) + '</div>' +
        libraryActions(lib, true) +
        '<div class="scan-box" id="scan-box-' + esc(lib.id) + '" hidden>' +
        '<p data-scan-status>Scanning…</p>' +
        '<div class="progress" role="progressbar" aria-label="Scan progress"><div class="progress-bar indeterminate" data-scan-bar></div></div>' +
        '<p class="muted" data-scan-counts></p><ul class="error-list" data-scan-errors></ul></div>' +
        '</div>';
    }).join('');
  }).catch(function (err) { $('librariesList').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>'; });
}
$('librariesList').addEventListener('click', function (e) {
  var scan = e.target.closest('[data-lib-scan]');
  if (scan) scanLibrary(scan.getAttribute('data-lib-scan'));
});
function scanLibrary(id) {
  var box = $('scan-box-' + id);
  var els = null;
  if (box) {
    box.hidden = false;
    els = {
      status: box.querySelector('[data-scan-status]'),
      bar: box.querySelector('[data-scan-bar]'),
      counts: box.querySelector('[data-scan-counts]'),
      errors: box.querySelector('[data-scan-errors]')
    };
  }
  return startScan(id, els).then(function () {
    loadLibraries(); loadTracks(true); loadFacets(); loadHome();
  }).catch(function (err) { toast(err.message, true); });
}
function startScan(libraryId, els) {
  return api('/api/libraries/' + encodeURIComponent(libraryId) + '/scan', { method: 'POST', body: {} })
    .then(function (data) {
      var scanId = data.scan_id || data.id;
      if (!scanId) throw new Error('The server did not return a scan to follow.');
      return pollScan(scanId, els);
    });
}
function pollScan(scanId, els) {
  return new Promise(function (resolve, reject) {
    var tick = function () {
      api('/api/scans/' + encodeURIComponent(scanId)).then(function (scan) {
        if (els) {
          var found = scan.found || 0;
          var processed = (scan.added || 0) + (scan.updated || 0);
          if (els.status) els.status.textContent = scan.done ? 'Scan finished.' : ('Scanning… ' + (scan.status || 'working'));
          if (els.bar) {
            if (scan.done) { els.bar.classList.remove('indeterminate'); els.bar.style.width = '100%'; }
            else if (found > 0) { els.bar.classList.remove('indeterminate'); els.bar.style.width = Math.min(100, Math.round((processed / found) * 100)) + '%'; }
          }
          if (els.counts) {
            els.counts.textContent = 'Found ' + found + ' · added ' + (scan.added || 0) +
              ' · updated ' + (scan.updated || 0) + ' · removed ' + (scan.removed || 0);
          }
          if (els.errors) {
            var errs = scan.errors || [];
            els.errors.innerHTML = errs.map(function (x) {
              return '<li>' + esc(x.file || 'file') + ' — ' + esc(x.reason || 'could not be read') + '</li>';
            }).join('');
          }
        }
        if (scan.done) {
          toast('Scan finished: ' + (scan.added || 0) + ' added, ' + (scan.updated || 0) + ' updated, ' + (scan.removed || 0) + ' removed.');
          resolve(scan);
        } else {
          setTimeout(tick, 1200);
        }
      }).catch(reject);
    };
    tick();
  });
}

/* ---------- KirraMedia: tracks, search, filters ---------- */
function fillFacet(select, values, allLabel) {
  var current = select.value;
  select.innerHTML = '<option value="">' + esc(allLabel) + '</option>' + (values || []).map(function (v) {
    return '<option value="' + esc(v) + '">' + esc(v) + '</option>';
  }).join('');
  select.value = current;
}
function loadFacets() {
  return api('/api/facets').then(function (f) {
    fillFacet($('filterArtist'), f.artists, 'All artists');
    fillFacet($('filterAlbum'), f.albums, 'All albums');
    fillFacet($('filterGenre'), f.genres, 'All genres');
    fillFacet($('filterYear'), f.years, 'All years');
  }).catch(function () { /* filters stay empty until a scan provides values */ });
}
function trackRow(t) {
  return '<div class="track-row">' +
    (t.art_url ? '<img class="track-thumb" alt="" loading="lazy" src="' + esc(t.art_url) + '">' : '') +
    '<div class="track-main">' +
    '<div class="track-title">' + esc(t.title || 'Untitled') + '</div>' +
    '<div class="track-sub">' + esc(trackSub(t)) + '</div></div>' +
    '<div class="track-actions">' +
    '<button type="button" class="btn small-btn btn-primary" data-track-play="' + esc(t.id) + '">▶ Play</button>' +
    '<button type="button" class="btn small-btn" data-track-queue="' + esc(t.id) + '">+ Queue</button>' +
    '<button type="button" class="btn small-btn" data-track-playlist="' + esc(t.id) + '">+ Playlist</button>' +
    stateButtons(t) +
    '<button type="button" class="btn small-btn" data-track-cast="' + esc(t.id) + '">Play on…</button>' +
    '</div></div>';
}
var trackCache = {};
function loadTracks(reset) {
  if (reset) { state.tracksOffset = 0; state.tracks = []; }
  var params = new URLSearchParams();
  if ($('searchInput').value.trim()) params.set('q', $('searchInput').value.trim());
  if ($('filterArtist').value) params.set('artist', $('filterArtist').value);
  if ($('filterAlbum').value) params.set('album', $('filterAlbum').value);
  if ($('filterGenre').value) params.set('genre', $('filterGenre').value);
  if ($('filterYear').value) params.set('year', $('filterYear').value);
  if (state.typeFilter) params.set('type', state.typeFilter);
  params.set('sort', state.typeFilter === 'video' ? 'show' : $('sortSelect').value);
  params.set('limit', String(state.tracksLimit));
  params.set('offset', String(state.tracksOffset));
  if (reset) $('tracksList').innerHTML = '<p class="muted">Loading tracks…</p>';
  return api('/api/tracks?' + params.toString()).then(function (data) {
    var tracks = data.tracks || [];
    state.tracksTotal = data.total == null ? tracks.length : data.total;
    state.tracks = state.tracks.concat(tracks);
    state.tracksOffset = state.tracks.length;
    tracks.forEach(function (t) { trackCache[t.id] = t; });
    $('tracksTotal').textContent = state.tracksTotal + (state.tracksTotal === 1 ? ' track' : ' tracks') +
      (state.tracks.length < state.tracksTotal ? ' · showing ' + state.tracks.length : '');
    $('tracksList').innerHTML = state.tracks.length ? state.tracks.map(trackRow).join('')
      : '<p class="muted">No tracks match. Add a music folder and scan it, or clear the search and filters.</p>';
    $('loadMoreBtn').hidden = state.tracks.length >= state.tracksTotal;
  }).catch(function (err) { $('tracksList').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>'; });
}
var searchDebounce = null;
$('searchInput').addEventListener('input', function () {
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(function () { loadTracks(true); }, 350);
});
['filterArtist', 'filterAlbum', 'filterGenre', 'filterYear', 'sortSelect'].forEach(function (id) {
  $(id).addEventListener('change', function () { loadTracks(true); });
});
document.querySelectorAll('[data-type-filter]').forEach(function (btn) {
  btn.addEventListener('click', function () {
    state.typeFilter = btn.getAttribute('data-type-filter');
    document.querySelectorAll('[data-type-filter]').forEach(function (b) {
      b.classList.toggle('is-on', b === btn);
    });
    loadTracks(true);
  });
});
$('refreshTracksBtn').addEventListener('click', function () { loadFacets(); loadTracks(true); loadLibraries(); loadHome(); });
$('loadMoreBtn').addEventListener('click', function () { loadTracks(false); });
$('tracksList').addEventListener('click', function (e) {
  var play = e.target.closest('[data-track-play]');
  var queue = e.target.closest('[data-track-queue]');
  var playlist = e.target.closest('[data-track-playlist]');
  var cast = e.target.closest('[data-track-cast]');
  var btn = play || queue || playlist || cast;
  if (!btn) return;
  var id = btn.getAttribute('data-track-play') || btn.getAttribute('data-track-queue') ||
           btn.getAttribute('data-track-playlist') || btn.getAttribute('data-track-cast');
  var track = trackCache[id];
  if (!track) return;
  if (play) { queueTrack(track, true, 0); setArea('play'); }
  else if (queue) { queueTrack(track, false, 0); toast('Added to queue: ' + track.title); }
  else if (playlist) openPlaylistPicker(track);
  else if (cast) openPlayOn([track.id], track.title);
});


/* ---------- KirraMedia: playlists ---------- */
function loadPlaylists() {
  return api('/api/playlists').then(function (lists) {
    state.playlists = Array.isArray(lists) ? lists : (lists.playlists || []);
    $('playlistsList').innerHTML = state.playlists.length ? state.playlists.map(function (p) {
      return '<div class="track-row"><div class="track-main"><div class="track-title">' + esc(p.name) + '</div>' +
        '<div class="track-sub">' + esc(p.track_count == null ? 0 : p.track_count) + ' tracks</div></div>' +
        '<div class="track-actions"><button type="button" class="btn small-btn" data-playlist-open="' + esc(p.id) + '">Open</button></div></div>';
    }).join('') : '<p class="muted">No playlists yet. Create one above, then add tracks with “+ Playlist”.</p>';
  }).catch(function (err) { $('playlistsList').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>'; });
}
$('playlistsList').addEventListener('click', function (e) {
  var btn = e.target.closest('[data-playlist-open]');
  if (btn) openPlaylist(btn.getAttribute('data-playlist-open'));
});
$('createPlaylistForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var name = $('newPlaylistName').value.trim();
  if (!name) return;
  api('/api/playlists', { method: 'POST', body: { name: name } })
    .then(function (p) { $('newPlaylistName').value = ''; toast('Playlist “' + name + '” created.'); loadPlaylists(); if (p && p.id) openPlaylist(p.id); })
    .catch(function (err) { toast(err.message, true); });
});
function openPlaylist(id) {
  return api('/api/playlists/' + encodeURIComponent(id)).then(function (p) {
    state.openPlaylist = p;
    (p.tracks || []).forEach(function (t) { trackCache[t.id] = t; });
    renderPlaylistDetail();
  }).catch(function (err) { toast(err.message, true); });
}
function renderPlaylistDetail() {
  var p = state.openPlaylist;
  if (!p) { $('playlistDetail').hidden = true; return; }
  $('playlistDetail').hidden = false;
  $('playlistDetailTitle').textContent = p.name;
  $('renamePlaylistInput').value = p.name;
  $('exportPlaylistBtn').href = '/api/playlists/' + encodeURIComponent(p.id) + '/export.m3u';
  var tracks = p.tracks || [];
  $('playlistTracks').innerHTML = tracks.length ? tracks.map(function (t, i) {
    return '<div class="track-row"><span class="badge">' + (i + 1) + '</span>' +
      '<div class="track-main"><div class="track-title">' + esc(t.title || 'Untitled') + '</div>' +
      '<div class="track-sub">' + esc(trackSub(t)) + '</div></div>' +
      '<div class="track-actions">' +
      '<button type="button" class="btn small-btn" data-pl-play="' + i + '">▶</button>' +
      '<button type="button" class="btn small-btn" data-pl-up="' + i + '" aria-label="Move up"' + (i === 0 ? ' disabled' : '') + '>↑</button>' +
      '<button type="button" class="btn small-btn" data-pl-down="' + i + '" aria-label="Move down"' + (i === tracks.length - 1 ? ' disabled' : '') + '>↓</button>' +
      '<button type="button" class="btn small-btn" data-pl-remove="' + i + '">✕ Remove</button>' +
      '</div></div>';
  }).join('') : '<p class="muted">This playlist is empty. Add tracks with “+ Playlist” in the track list.</p>';
}
function savePlaylistOrder() {
  var p = state.openPlaylist;
  var ids = (p.tracks || []).map(function (t) { return t.id; });
  return api('/api/playlists/' + encodeURIComponent(p.id), { method: 'PUT', body: { track_ids: ids } })
    .then(function () { renderPlaylistDetail(); loadPlaylists(); })
    .catch(function (err) { toast(err.message, true); openPlaylist(p.id); });
}
$('playlistTracks').addEventListener('click', function (e) {
  var p = state.openPlaylist;
  if (!p) return;
  var play = e.target.closest('[data-pl-play]');
  var up = e.target.closest('[data-pl-up]');
  var down = e.target.closest('[data-pl-down]');
  var remove = e.target.closest('[data-pl-remove]');
  if (play) { queueTrack(p.tracks[Number(play.getAttribute('data-pl-play'))], true, 0); setArea('play'); return; }
  if (up || down || remove) {
    var i = Number((up || down || remove).getAttribute(up ? 'data-pl-up' : down ? 'data-pl-down' : 'data-pl-remove'));
    if (remove) p.tracks.splice(i, 1);
    else {
      var j = up ? i - 1 : i + 1;
      var tmp = p.tracks[i]; p.tracks[i] = p.tracks[j]; p.tracks[j] = tmp;
    }
    renderPlaylistDetail();
    savePlaylistOrder();
  }
});
$('renamePlaylistForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var p = state.openPlaylist;
  var name = $('renamePlaylistInput').value.trim();
  if (!p || !name) return;
  api('/api/playlists/' + encodeURIComponent(p.id), {
    method: 'PUT',
    body: { name: name, track_ids: (p.tracks || []).map(function (t) { return t.id; }) }
  }).then(function () { p.name = name; renderPlaylistDetail(); loadPlaylists(); toast('Playlist renamed.'); })
    .catch(function (err) { toast(err.message, true); });
});
$('playPlaylistBtn').addEventListener('click', function () {
  var p = state.openPlaylist;
  if (!p || !(p.tracks || []).length) { toast('This playlist has no tracks yet.', true); return; }
  var start = state.queue.length;
  p.tracks.forEach(function (t) { queueTrack(t, false, 0); });
  playQueueIndex(start, 0);
  setArea('play');
});
$('shufflePlaylistBtn').addEventListener('click', function () {
  var p = state.openPlaylist;
  if (!p || !(p.tracks || []).length) { toast('This playlist has no tracks yet.', true); return; }
  playTracks(shuffled(p.tracks), false);
});
$('castPlaylistBtn').addEventListener('click', function () {
  var p = state.openPlaylist;
  if (!p || !(p.tracks || []).length) { toast('This playlist has no tracks yet.', true); return; }
  openPlayOn(p.tracks.map(function (t) { return t.id; }), p.name);
});
$('deletePlaylistBtn').addEventListener('click', function () {
  var p = state.openPlaylist;
  if (!p) return;
  kirraConfirm('Delete playlist “' + p.name + '”? Your music files are not deleted.').then(function (ok) { if (!ok) return;
  api('/api/playlists/' + encodeURIComponent(p.id), { method: 'DELETE' })
    .then(function () { state.openPlaylist = null; renderPlaylistDetail(); loadPlaylists(); toast('Playlist deleted.'); })
    .catch(function (err) { toast(err.message, true); });
  });
});
$('closePlaylistBtn').addEventListener('click', function () {
  state.openPlaylist = null;
  renderPlaylistDetail();
});
$('importPlaylistBtn').addEventListener('click', function () { $('importPlaylistInput').click(); });
$('importPlaylistInput').addEventListener('change', function () {
  var file = $('importPlaylistInput').files[0];
  $('importPlaylistInput').value = '';
  if (!file) return;
  var name = file.name.replace(/\.m3u8?$/i, '');
  file.text().then(function (content) {
    return api('/api/playlists/import', { method: 'POST', body: { name: name, content: content } });
  }).then(function (result) {
    toast('Imported “' + name + '”: ' + (result.matched || 0) + ' matched, ' + (result.unmatched || 0) + ' not found in your library.');
    loadPlaylists();
    if (result.id) openPlaylist(result.id);
  }).catch(function (err) { toast(err.message, true); });
});

/* add-to-playlist picker */
function openPlaylistPicker(track) {
  state.pendingPlaylistTrack = track;
  $('playlistPickTitle').textContent = 'Add “' + track.title + '” to playlist';
  $('playlistModal').hidden = false;
  $('playlistPickList').innerHTML = '<p class="muted">Loading playlists…</p>';
  loadPlaylists().then(function () {
    $('playlistPickList').innerHTML = state.playlists.length ? state.playlists.map(function (p) {
      return '<div class="track-row"><div class="track-main"><div class="track-title">' + esc(p.name) + '</div>' +
        '<div class="track-sub">' + esc(p.track_count == null ? 0 : p.track_count) + ' tracks</div></div>' +
        '<button type="button" class="btn small-btn btn-primary" data-pick-playlist="' + esc(p.id) + '">Add</button></div>';
    }).join('') : '<p class="muted">No playlists yet — create one below.</p>';
  });
}
$('playlistPickClose').addEventListener('click', function () { $('playlistModal').hidden = true; });
$('playlistModal').addEventListener('click', function (e) { if (e.target === $('playlistModal')) $('playlistModal').hidden = true; });
function addTrackToPlaylist(playlistId, track) {
  return api('/api/playlists/' + encodeURIComponent(playlistId)).then(function (p) {
    var ids = (p.tracks || []).map(function (t) { return t.id; });
    if (ids.indexOf(track.id) !== -1) { toast('Already in “' + p.name + '”.'); return p; }
    ids.push(track.id);
    return api('/api/playlists/' + encodeURIComponent(playlistId), { method: 'PUT', body: { track_ids: ids } })
      .then(function () { toast('Added to “' + p.name + '”.'); return p; });
  });
}
$('playlistPickList').addEventListener('click', function (e) {
  var btn = e.target.closest('[data-pick-playlist]');
  if (!btn || !state.pendingPlaylistTrack) return;
  var done = busy(btn, 'Adding…');
  addTrackToPlaylist(btn.getAttribute('data-pick-playlist'), state.pendingPlaylistTrack)
    .then(function () { $('playlistModal').hidden = true; loadPlaylists(); })
    .catch(function (err) { toast(err.message, true); })
    .then(done);
});
$('playlistPickCreateForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var name = $('playlistPickNewName').value.trim();
  if (!name || !state.pendingPlaylistTrack) return;
  api('/api/playlists', { method: 'POST', body: { name: name } })
    .then(function (p) { return addTrackToPlaylist(p.id, state.pendingPlaylistTrack); })
    .then(function () { $('playlistPickNewName').value = ''; $('playlistModal').hidden = true; loadPlaylists(); })
    .catch(function (err) { toast(err.message, true); });
});


/* ---------- KirraMedia library GUI (Phase 2 step 2) ---------- */
state.mediaTab = 'home';
state.catalogItems = [];
state.detailTracks = [];

function posterArt(item, cls) {
  var url = item.art_url || item.thumb_url || '';
  if (url) return '<img class="' + cls + '" alt="" loading="lazy" src="' + esc(url) + '">';
  var label = isVideo(item) ? '▶' : '♪';
  return '<div class="' + cls + ' poster-fallback" aria-hidden="true">' + label + '</div>';
}
function stateButtons(t) {
  return '<button type="button" class="btn small-btn' + (t.favorite ? ' is-on' : '') +
    '" data-fav="' + esc(t.id) + '" aria-pressed="' + !!t.favorite + '" title="Favourite">♥</button>' +
    '<button type="button" class="btn small-btn' + (t.played ? ' is-on' : '') +
    '" data-played="' + esc(t.id) + '" aria-pressed="' + !!t.played + '" title="' +
    (isVideo(t) ? 'Watched' : 'Played') + '">✓</button>';
}
function trackCard(t, resume) {
  trackCache[t.id] = t;
  var pct = t.progress_pct || (t.duration && t.position ? Math.round(100 * t.position / t.duration) : 0);
  return '<article class="poster-card">' + posterArt(t, 'poster-img') +
    '<div class="poster-body"><div class="track-title">' + esc(t.title || 'Untitled') + '</div>' +
    '<div class="track-sub">' + esc(trackSub(t)) + '</div>' +
    (pct > 0 && pct < 100 ? '<div class="mini-progress"><div style="width:' + pct + '%"></div></div>' +
      '<div class="muted small">' + pct + '% · stopped at ' + fmtTime(t.position) + '</div>' : '') +
    (t.played ? '<span class="badge ok">✓ ' + (isVideo(t) ? 'Watched' : 'Played') + '</span>' : '') +
    '<div class="row wrap poster-actions">' +
    '<button type="button" class="btn small-btn btn-primary" data-card-play="' + esc(t.id) + '" data-resume="' +
      (resume && t.position ? t.position : 0) + '">▶ ' + (resume && t.position > 5 ? 'Resume' : 'Play') + '</button>' +
    '<button type="button" class="btn small-btn" data-card-queue="' + esc(t.id) + '">+ Queue</button>' +
    stateButtons(t) +
    (isVideo(t) ? '<button type="button" class="btn small-btn" data-card-detail="movie" data-detail-id="' + esc(t.id) + '">Details</button>' : '') +
    '<button type="button" class="btn small-btn" data-card-cast="' + esc(t.id) + '">Play on…</button>' +
    '</div></div></article>';
}
function groupCard(g) {
  var sub = g.kind === 'show'
    ? g.episode_count + (g.episode_count === 1 ? ' episode' : ' episodes') +
      (g.seasons && g.seasons.length ? ' · Season ' + g.seasons.join(', ') : '') +
      (g.unplayed_count ? ' · ' + g.unplayed_count + ' unwatched' : ' · ✓ watched')
    : g.kind === 'album'
      ? (g.artist || '') + (g.year ? ' · ' + g.year : '') + ' · ' + g.track_count + ' tracks'
      : (g.albums ? g.albums.length + ' albums · ' : '') + g.track_count + ' tracks';
  (g.tracks || g.episodes || []).forEach(function (t) { trackCache[t.id] = t; });
  return '<article class="poster-card">' + posterArt(g, 'poster-img') +
    '<div class="poster-body"><div class="track-title">' + esc(g.name) + '</div>' +
    '<div class="track-sub">' + esc(sub) + '</div>' +
    (g.favorite ? '<span class="badge ok">♥ Favourite</span>' : '') +
    '<div class="row wrap poster-actions">' +
    '<button type="button" class="btn small-btn btn-primary" data-group-play="' + esc(g.kind) +
      '" data-group-name="' + esc(g.name) + '" data-group-artist="' + esc(g.artist || '') + '">▶ Play</button>' +
    '<button type="button" class="btn small-btn" data-group-detail="' + esc(g.kind) +
      '" data-group-name="' + esc(g.name) + '" data-group-artist="' + esc(g.artist || '') + '">Details</button>' +
    '</div></div></article>';
}
function rail(el, items, empty, resume) {
  el.innerHTML = items && items.length
    ? items.map(function (t) { return trackCard(t, resume); }).join('')
    : '<p class="muted">' + esc(empty) + '</p>';
}
function loadHome() {
  return api('/api/home').then(function (h) {
    rail($('homeContinueWatching'), h.continue_watching, 'Nothing in progress — start a movie or episode and it will wait for you here.', true);
    rail($('homeContinueListening'), h.continue_listening, 'Nothing in progress — play a song and you can pick it up here.', true);
    rail($('homeRecent'), h.recently_added, 'Nothing added yet — tap ＋ Add library above, browse to a folder and scan it.', false);
    rail($('homeFavorites'), h.favorites, 'Tap ♥ on any movie, episode or song and it will live here.', false);
    var c = h.counts || {};
    $('homeLibraries').innerHTML =
      '<div class="row wrap">' +
      [['Movies', c.movies, 'movies'], ['Shows', c.shows, 'shows'], ['Music Videos', c.music_videos, 'music_videos'],
       ['Albums', c.albums, 'albums'], ['Artists', c.artists, 'artists'],
       ['Songs', c.songs, 'albums']].map(function (x) {
        return '<button type="button" class="btn" data-home-tab="' + x[2] + '">' +
          esc(x[0]) + ' · ' + (x[1] || 0) + '</button>';
      }).join('') + '</div>' +
      (state.libraries.length ? state.libraries.map(function (lib) {
        return '<div class="library-row"><strong>' + esc(lib.name) + '</strong> ' +
          '<span class="badge">' + esc(lib.kind || 'mixed') + '</span> ' +
          '<span class="muted small">' + (lib.movie_count || 0) + ' movies · ' +
          (lib.episode_count || 0) + ' episodes · ' + (lib.song_count || 0) + ' songs</span>' +
          '<div class="path">' + esc(lib.path || '') + '</div>' +
          libraryActions(lib, false) + '</div>';
      }).join('') : '<p class="muted">No libraries yet — add your first folder to fill KirraMedia.</p>' +
        '<button type="button" class="btn btn-primary" data-add-library="1">＋ Add library</button>');
  }).catch(function (err) {
    $('homeContinueWatching').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>';
  });
}
function setMediaTab(tab) {
  state.mediaTab = tab;
  document.querySelectorAll('[data-media-tab]').forEach(function (b) {
    b.classList.toggle('is-on', b.getAttribute('data-media-tab') === tab);
  });
  $('mediaDetail').hidden = true;
  $('mediaTab-home').hidden = tab !== 'home';
  $('mediaTab-catalog').hidden = ['movies', 'shows', 'music_videos', 'albums', 'artists'].indexOf(tab) === -1;
  $('mediaTab-search').hidden = tab !== 'search';
  $('mediaTab-folders').hidden = tab !== 'folders';
  if (tab === 'home') loadHome();
  else if (tab === 'folders') { loadLibraries().then(function () { loadFolderView(); }); loadFacets(); loadTracks(true); loadPlaylists(); loadRecent(); }
  else if (tab !== 'search') loadCatalog();
}
document.querySelectorAll('[data-media-tab]').forEach(function (b) {
  b.addEventListener('click', function () { setMediaTab(b.getAttribute('data-media-tab')); });
});

function renderCatalogLibraryActions() {
  var box = $('catalogLibraryActions');
  if (!box) return;
  var id = $('catalogLibrary') ? $('catalogLibrary').value : '';
  var lib = state.libraries.filter(function (l) {
    return String(l.id) === String(id);
  })[0];
  box.innerHTML = lib
    ? '<div class="row wrap"><span class="muted small">Library: <strong>' +
      esc(lib.name) + '</strong></span>' + libraryActions(lib, true) + '</div>'
    : (state.libraries.length
        ? '<p class="muted small">Select a library above to edit or remove it — or use Edit / Remove on its card in Home or Folders.</p>'
        : '');
}

/* ---------- library folder view ---------- */
state.folderView = { folder: '', tracks: [] };
function loadFolderView(folder) {
  var sel = $('folderViewLibrary');
  if (!sel || !sel.value) {
    $('folderViewGrid').innerHTML = '<p class="muted">Add a library first, then browse it by folder here.</p>';
    $('folderViewTracks').innerHTML = ''; $('folderViewCrumbs').innerHTML = '';
    return Promise.resolve();
  }
  if (folder !== undefined) state.folderView.folder = folder;
  var params = new URLSearchParams();
  params.set('library_id', sel.value);
  params.set('folder', state.folderView.folder || '');
  if ($('folderViewSearch').value.trim()) params.set('q', $('folderViewSearch').value.trim());
  if ($('folderViewType').value) params.set('type', $('folderViewType').value);
  $('folderViewGrid').innerHTML = '<p class="muted">Loading folders…</p>';
  return api('/api/library-folders?' + params.toString()).then(function (d) {
    state.folderView.tracks = d.play_all_tracks || [];
    state.folderView.tracks.forEach(function (tr) { trackCache[tr.id] = tr; });
    $('folderViewCrumbs').innerHTML = (d.breadcrumbs || []).map(function (c, i) {
      return (i ? '<span aria-hidden="true">›</span>' : '') +
        '<button type="button" class="btn small-btn" data-folder-view="' +
        esc(c.folder) + '">' + esc(c.name) + '</button>';
    }).join('') + '<span class="muted small">' + d.total + ' item(s) in this folder and below</span>';
    $('folderViewGrid').innerHTML = (d.folders || []).length
      ? d.folders.map(function (f) {
          return '<article class="poster-card"><div class="poster-img poster-fallback" aria-hidden="true">📁</div>' +
            '<div class="poster-body"><div class="track-title">' + esc(f.name) + '</div>' +
            '<div class="track-sub">' + f.count + ' item(s)</div>' +
            '<div class="row wrap poster-actions">' +
            '<button type="button" class="btn small-btn btn-primary" data-folder-view="' + esc(f.folder) + '">Open ›</button>' +
            '<button type="button" class="btn small-btn" data-folder-playall="' + esc(f.folder) + '">▶ Play All</button>' +
            '</div></div></article>';
        }).join('')
      : '<p class="muted">No subfolders here.</p>';
    $('folderViewTracks').innerHTML = (d.tracks || []).length
      ? d.tracks.map(detailRow).join('')
      : '<p class="muted">No items directly in this folder' +
        ($('folderViewSearch').value.trim() ? ' matching your search/filter' : '') + '.</p>';
  }).catch(function (err) {
    $('folderViewGrid').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>';
  });
}
document.addEventListener('click', function (e) {
  if (!e.target.closest) return;
  var open = e.target.closest('[data-folder-view]');
  var playAll = e.target.closest('[data-folder-playall]');
  if (playAll) {
    loadFolderView(playAll.getAttribute('data-folder-playall')).then(function () {
      playTracks(state.folderView.tracks, false);
    });
  } else if (open) loadFolderView(open.getAttribute('data-folder-view'));
});
['folderViewLibrary', 'folderViewType'].forEach(function (id) {
  var el = $(id);
  if (el) el.addEventListener('change', function () {
    if (id === 'folderViewLibrary') state.folderView.folder = '';
    loadFolderView();
  });
});
var folderViewDebounce = null;
if ($('folderViewSearch')) $('folderViewSearch').addEventListener('input', function () {
  clearTimeout(folderViewDebounce);
  folderViewDebounce = setTimeout(loadFolderView, 350);
});
if ($('folderViewPlayAll')) $('folderViewPlayAll').addEventListener('click', function () {
  playTracks(state.folderView.tracks, false);
});
if ($('folderViewShuffleAll')) $('folderViewShuffleAll').addEventListener('click', function () {
  playTracks(shuffled(state.folderView.tracks), false);
});

function loadCatalog() {
  renderCatalogLibraryActions();
  var params = new URLSearchParams();
  params.set('kind', state.mediaTab);
  if ($('catalogSearch').value.trim()) params.set('q', $('catalogSearch').value.trim());
  if ($('catalogOnly').value) params.set('only', $('catalogOnly').value);
  if ($('catalogLibrary').value) params.set('library_id', $('catalogLibrary').value);
  params.set('sort', $('catalogSort').value);
  $('catalogGrid').innerHTML = '<p class="muted">Loading…</p>';
  return api('/api/catalog?' + params.toString()).then(function (data) {
    state.catalogItems = data.items || [];
    $('catalogTotal').textContent = data.total + (data.total === 1 ? ' item' : ' items') +
      ' in ' + state.mediaTab + ' · artwork and details from your files';
    $('catalogGrid').innerHTML = state.catalogItems.length
      ? state.catalogItems.map(function (i) {
          return i.kind ? groupCard(i) : trackCard(i, false);
        }).join('')
      : '<p class="muted">Nothing here yet. Add a media folder in Folders &amp; playlists, scan it, or clear the search/filters.</p>';
  }).catch(function (err) {
    $('catalogGrid').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>';
  });
}
var catalogDebounce = null;
$('catalogSearch').addEventListener('input', function () {
  clearTimeout(catalogDebounce);
  catalogDebounce = setTimeout(loadCatalog, 350);
});
function catalogTracks() {
  var out = [];
  (state.catalogItems || []).forEach(function (i) {
    if (i.episodes) out = out.concat(i.episodes);
    else if (i.tracks) out = out.concat(i.tracks);
    else if (i.id) out.push(i);
  });
  out.forEach(function (t) { trackCache[t.id] = t; });
  return out;
}
function shuffled(list) {
  var a = list.slice();
  for (var i = a.length - 1; i > 0; i--) {
    var k = Math.floor(Math.random() * (i + 1)), tmp = a[i]; a[i] = a[k]; a[k] = tmp;
  }
  return a;
}
$('catalogPlayAll').addEventListener('click', function () { playTracks(catalogTracks(), false); });
$('catalogShuffleAll').addEventListener('click', function () { playTracks(shuffled(catalogTracks()), false); });
['catalogOnly', 'catalogSort', 'catalogLibrary'].forEach(function (id) {
  $(id).addEventListener('change', loadCatalog);
});
function detailUrl(kind, name, artist, id) {
  var p = new URLSearchParams(); p.set('kind', kind);
  if (name) p.set('name', name);
  if (artist) p.set('artist', artist);
  if (id) p.set('id', id);
  return '/api/detail?' + p.toString();
}
function openDetail(kind, name, artist, id) {
  return api(detailUrl(kind, name, artist, id)).then(function (d) {
    var tracks = d.tracks || [];
    state.detailTracks = tracks;
    tracks.forEach(function (t) { trackCache[t.id] = t; });
    var title = d.name || (d.item && d.item.title) || 'Details';
    var sub = kind === 'album' ? (d.artist || '') + (d.year ? ' · ' + d.year : '')
      : kind === 'show' ? tracks.length + ' episodes'
      : kind === 'artist' ? tracks.length + ' tracks'
      : trackSub(d.item || {});
    var listHtml = '';
    if (d.seasons) {
      listHtml = d.seasons.map(function (s) {
        return '<h3>' + (s.season ? 'Season ' + s.season : 'Episodes') + '</h3>' +
          s.episodes.map(detailRow).join('');
      }).join('');
    } else if (d.albums) {
      listHtml = d.albums.map(function (a) {
        return '<h3>' + esc(a.name) + '</h3>' + a.tracks.map(detailRow).join('');
      }).join('');
    } else {
      listHtml = tracks.map(detailRow).join('');
    }
    $('mediaDetail').innerHTML =
      '<div class="detail-head">' + posterArt(d.item || d, 'detail-img') +
      '<div><h2>' + esc(title) + '</h2><p class="muted">' + esc(sub) + '</p>' +
      '<div class="row wrap">' +
      '<button type="button" class="btn btn-primary" data-detail-playall>▶ Play all</button>' +
      '<button type="button" class="btn" data-detail-shuffle>⇄ Shuffle all</button>' +
      '<button type="button" class="btn" data-detail-queueall>+ Queue all</button>' +
      (tracks.length
        ? '<button type="button" class="btn" data-detail-cast>Play on…</button>' : '') +
      '<button type="button" class="btn btn-ghost" data-detail-close>Close</button>' +
      '</div></div></div><div class="track-list">' + listHtml + '</div>';
    $('mediaDetail').hidden = false;
    $('mediaDetail').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }).catch(function (err) { toast(err.message, true); });
}
function detailRow(t) {
  var label = t.show && t.season ? 'S' + t.season + 'E' + t.episode + ' · ' + t.title
    : (t.track_no ? t.track_no + '. ' : '') + t.title;
  return '<div class="track-row">' +
    (t.art_url ? '<img class="track-thumb" alt="" loading="lazy" src="' + esc(t.art_url) + '">' : '') +
    '<div class="track-main"><div class="track-title">' + esc(label) + '</div>' +
    '<div class="track-sub">' + esc(trackSub(t)) +
    (t.position > 5 ? ' · stopped at ' + fmtTime(t.position) : '') + '</div></div>' +
    '<div class="track-actions">' +
    '<button type="button" class="btn small-btn btn-primary" data-card-play="' + esc(t.id) +
      '" data-resume="' + (t.position || 0) + '">▶</button>' +
    '<button type="button" class="btn small-btn" data-card-queue="' + esc(t.id) + '">+ Queue</button>' +
    '<button type="button" class="btn small-btn" data-card-cast="' + esc(t.id) + '">Play on…</button>' +
    stateButtons(t) + '</div></div>';
}
function playTracks(tracks, queueOnly) {
  if (!tracks.length) { toast('Nothing to play here yet.', true); return; }
  var startAt = state.queue.length;
  tracks.forEach(function (t) { queueTrack(t, false, 0); });
  if (queueOnly) { toast(tracks.length + ' added to queue.'); return; }
  playQueueIndex(startAt, tracks[0].position > 5 ? tracks[0].position : 0);
  setArea('play');
}
function toggleTrackState(btn, field) {
  var id = btn.getAttribute(field === 'favorite' ? 'data-fav' : 'data-played');
  var track = trackCache[id];
  var next = !(track && track[field]);
  var body = {}; body[field] = next;
  api('/api/tracks/' + encodeURIComponent(id) + '/state', { method: 'POST', body: body })
    .then(function (r) {
      if (track) track[field] = r[field];
      btn.classList.toggle('is-on', r[field]);
      btn.setAttribute('aria-pressed', String(r[field]));
      toast(field === 'favorite'
        ? (r.favorite ? 'Added to favourites ♥' : 'Removed from favourites.')
        : (r.played ? 'Marked ' + (track && isVideo(track) ? 'watched ✓' : 'played ✓')
                    : 'Marked not ' + (track && isVideo(track) ? 'watched.' : 'played.')));
      if (state.mediaTab === 'home') loadHome();
    }).catch(function (err) { toast(err.message, true); });
}
function mediaClick(e) {
  var fav = e.target.closest('[data-fav]');
  var played = e.target.closest('[data-played]');
  var play = e.target.closest('[data-card-play]');
  var queue = e.target.closest('[data-card-queue]');
  var cast = e.target.closest('[data-card-cast]');
  var detail = e.target.closest('[data-card-detail]');
  var gPlay = e.target.closest('[data-group-play]');
  var gDetail = e.target.closest('[data-group-detail]');
  var homeTab = e.target.closest('[data-home-tab]');
  if (fav) return toggleTrackState(fav, 'favorite');
  if (played) return toggleTrackState(played, 'played');
  if (homeTab) return setMediaTab(homeTab.getAttribute('data-home-tab'));
  if (play || queue || cast) {
    var btn = play || queue || cast;
    var id = btn.getAttribute('data-card-play') || btn.getAttribute('data-card-queue') ||
             btn.getAttribute('data-card-cast');
    var track = trackCache[id];
    if (!track) return;
    if (play) { queueTrack(track, true, Number(play.getAttribute('data-resume')) || 0); setArea('play'); }
    else if (queue) { queueTrack(track, false, 0); toast('Added to queue: ' + track.title); }
    else openPlayOn([track.id], track.title);
    return;
  }
  if (detail) return openDetail('movie', '', '', detail.getAttribute('data-detail-id'));
  if (gDetail) return openDetail(gDetail.getAttribute('data-group-detail'),
    gDetail.getAttribute('data-group-name'), gDetail.getAttribute('data-group-artist'), '');
  if (gPlay) {
    var kind = gPlay.getAttribute('data-group-play');
    var item = state.catalogItems.filter(function (i) {
      return i.kind === kind && i.name === gPlay.getAttribute('data-group-name') &&
        (i.artist || '') === gPlay.getAttribute('data-group-artist');
    })[0];
    if (item) playTracks(item.episodes || item.tracks || [], false);
    return;
  }
  if (e.target.closest('[data-detail-close]')) { $('mediaDetail').hidden = true; return; }
  if (e.target.closest('[data-detail-playall]')) return playTracks(state.detailTracks, false);
  if (e.target.closest('[data-detail-shuffle]')) return playTracks(shuffled(state.detailTracks), false);
  if (e.target.closest('[data-detail-queueall]')) return playTracks(state.detailTracks, true);
  if (e.target.closest('[data-detail-cast]')) {
    return openPlayOn(state.detailTracks.map(function (t) { return t.id; }), 'Album');
  }
}
$('area-media').addEventListener('click', mediaClick);
var globalDebounce = null;
$('globalSearch').addEventListener('input', function () {
  clearTimeout(globalDebounce);
  globalDebounce = setTimeout(function () {
    var q = $('globalSearch').value.trim();
    if (!q) {
      $('searchResults').innerHTML = '<p class="muted">Start typing — search covers every library on this server.</p>';
      return;
    }
    api('/api/search?q=' + encodeURIComponent(q)).then(function (r) {
      r.tracks.forEach(function (t) { trackCache[t.id] = t; });
      var html = '';
      if (r.shows.length) html += '<h3>Shows</h3><div class="row wrap">' + r.shows.map(function (name) {
        return '<button type="button" class="btn" data-group-detail="show" data-group-name="' +
          esc(name) + '" data-group-artist="">' + esc(name) + '</button>';
      }).join('') + '</div>';
      if (r.albums.length) html += '<h3>Albums</h3><div class="row wrap">' + r.albums.map(function (a) {
        return '<button type="button" class="btn" data-group-detail="album" data-group-name="' +
          esc(a.name) + '" data-group-artist="' + esc(a.artist) + '">' +
          esc(a.name) + ' · ' + esc(a.artist) + '</button>';
      }).join('') + '</div>';
      if (r.artists.length) html += '<h3>Artists</h3><div class="row wrap">' + r.artists.map(function (name) {
        return '<button type="button" class="btn" data-group-detail="artist" data-group-name="' +
          esc(name) + '" data-group-artist="">' + esc(name) + '</button>';
      }).join('') + '</div>';
      html += '<h3>Tracks &amp; episodes</h3>' + (r.tracks.length
        ? '<div class="track-list">' + r.tracks.map(detailRow).join('') + '</div>'
        : '<p class="muted">No matches for “' + esc(q) + '”.</p>');
      $('searchResults').innerHTML = html;
    }).catch(function (err) {
      $('searchResults').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>';
    });
  }, 350);
});

/* ---------- KirraCast ---------- */
function startCastPolling() {
  stopCastPolling();
  state.castTimer = setInterval(function () {
    if (state.area === 'cast' && !$('appView').hidden) loadRooms(true);
  }, 3000);
}
function stopCastPolling() {
  if (state.castTimer) { clearInterval(state.castTimer); state.castTimer = null; }
}
function roomStateLabel(room) {
  if (!room.online) return 'Offline';
  return room.state || 'Idle';
}
function loadRooms(quiet) {
  return api('/api/cast/rooms', { timeout: 8000 }).then(function (data) {
    state.rooms = data.rooms || [];
    state.kirraRooms = data.kirra_rooms || [];
    renderKirraRooms();
    state.diagnostics = data.diagnostics || [];
    state.diagnosticsDetail = data.diagnostics_detail || null;
    renderDiagnostics();
    renderRooms();
    return data;
  }).catch(function (err) {
    $('castStatus').textContent = 'Could not load rooms — ' + err.message + ' Tap Discover to retry.';
    if (!quiet || /Loading rooms/.test($('roomsList').innerHTML)) {
      $('roomsList').innerHTML = '<p class="error-text">Could not load rooms: ' + esc(err.message) +
        '</p><p class="muted">Tap Discover to try again.</p>';
    }
    return null;
  });
}
function renderDiagnostics() {
  var box = $('castDiagnostics');
  if (!box) return;
  var d = state.diagnosticsDetail;
  if (!d) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = '<h2>Network check</h2>' + (d.checks || []).map(function (c) {
    return '<p>' + (c.ok ? '✅' : '⚠️') + ' <strong>' + esc(c.label) +
      ':</strong> ' + esc(c.detail) + '</p>';
  }).join('') +
    '<details><summary>Speakers or TV not showing up?</summary><ul class="checklist">' +
    (d.hints || []).map(function (h) { return '<li>' + esc(h) + '</li>'; }).join('') +
    '</ul></details>';
}
function deviceKindLabel(room) {
  return room.kind === 'tv' ? '📺 TV' : '🔊 Speaker';
}
function syncLabel(room) {
  return {
    'playing-together': '▶ Playing together in sync',
    'playing': '▶ Playing',
    'grouped': 'Grouped and ready',
    'not-grouped': 'Not grouped yet — tap Apply preset or Group & play',
    'offline': 'Members offline',
    'empty': 'No members yet'
  }[room.sync_state] || room.sync_state || '';
}
function renderRooms() {
  var rooms = state.rooms;
  $('noRooms').hidden = rooms.length > 0;
  $('diagnosticsList').innerHTML = state.diagnostics.map(function (d) {
    return '<li>' + esc(d) + '</li>';
  }).join('');
  if (!rooms.length) {
    $('roomsList').innerHTML = '';
    $('castStatus').textContent = 'No devices yet — tap Discover.';
    return;
  }
  $('castStatus').textContent = rooms.length + (rooms.length === 1 ? ' room' : ' rooms') + ' · updates every few seconds while you are here.';
  // Preserve an open queue panel / slider focus across polls where possible.
  var openQueue = document.querySelector('[data-room-queue-box]:not([hidden])');
  var openQueueId = openQueue ? openQueue.getAttribute('data-room-queue-box') : null;
  var active = document.activeElement;
  var activeKey = active && active.getAttribute ? (active.getAttribute('data-room-volume') || active.getAttribute('data-room-seek')) : null;
  var activeKind = active && active.hasAttribute && active.hasAttribute('data-room-volume') ? 'volume'
    : active && active.hasAttribute && active.hasAttribute('data-room-seek') ? 'seek' : null;

  $('roomsList').innerHTML = rooms.map(function (room) {
    var np = room.now_playing;
    var playing = /play/i.test(room.state || '');
    var dur = Number(room.duration) || 0;
    var pos = Number(room.position) || 0;
    var menuId = 'device:' + room.id;
    var roomChoices = (state.kirraRooms || []).map(function (kr) {
      var member = (kr.members || []).indexOf(room.id) !== -1;
      return '<button type="button" class="menu-item" data-device-add-room="' + esc(room.id) +
        '" data-target-room="' + kr.id + '">' + (member ? '✓ In ' : 'Add to ') + esc(kr.name) + '</button>';
    }).join('');
    return '<article class="room-card">' +
      '<div class="row space-between wrap"><h2>' + esc(room.name || 'Speaker') + '</h2>' +
      '<span class="row wrap"><span class="badge ' + (room.online ? 'ok' : 'off') + '">' + esc(roomStateLabel(room)) + '</span>' +
      '<span class="menu-wrap"><button type="button" class="icon-btn menu-btn" data-menu-toggle="' + esc(menuId) +
      '" aria-haspopup="menu" aria-expanded="' + (state.openMenu === menuId) +
      '" aria-label="More options for ' + esc(room.name || 'device') + '">⋮</button>' +
      '<span class="menu" role="menu"' + (state.openMenu === menuId ? '' : ' hidden') + '>' +
      roomChoices +
      '<button type="button" class="menu-item" data-device-create-room="' + esc(room.id) +
      '" data-room-name="' + esc(room.name || '') + '">Create room with this device</button>' +
      '<button type="button" class="menu-item" data-room-rename="' + esc(room.id) +
      '" data-room-name="' + esc(room.name || '') + '">Rename</button>' +
      '<button type="button" class="menu-item" data-device-volume="' + esc(room.id) + '">Volume</button>' +
      '<button type="button" class="menu-item" data-device-diagnostics="' + esc(room.id) + '">Diagnostics</button>' +
      '<button type="button" class="menu-item danger" data-room-forget="' + esc(room.id) +
      '" data-room-name="' + esc(room.name || '') + '">Forget</button>' +
      '</span></span></span></div>' +
      '<p class="muted small">' + deviceKindLabel(room) + ' · ' + esc(room.model || (room.kind === 'tv' ? 'TV' : 'Speaker')) +
      (room.online ? '' : ' · last seen ' + esc(fmtDate(room.last_seen))) + '</p>' +
      (room.controlled_elsewhere
        ? '<div class="banner"><strong>Controlled elsewhere.</strong> Another app or device is controlling this room right now. ' +
          '<button type="button" class="btn small-btn btn-primary" data-room-takeover="' + esc(room.id) + '">Take over</button></div>'
        : '') +
      (np ? '<div class="now-playing">' +
              (np.art_url ? '<img class="now-art" alt="" loading="lazy" src="' + esc(np.art_url) + '">' : '<div class="now-art now-art-empty">' + (room.kind === 'tv' ? '📺' : '🎵') + '</div>') +
              '<div><strong>' + esc(np.title || 'Playing') + '</strong>' +
              (np.artist ? '<br><span class="muted">' + esc(np.artist) + '</span>' : '') +
              (np.album ? '<br><span class="muted small">' + esc(np.album) + '</span>' : '') +
              (room.queue_length ? '<br><span class="muted small">Queue ' + (room.queue_index + 1) + ' of ' + room.queue_length + '</span>' : '') +
              '</div></div>'
          : '<p><span class="muted">Nothing playing here.</span></p>') +
      '<div class="seek-row"><span>' + fmtTime(pos) + '</span>' +
      '<input type="range" min="0" max="1000" value="' + (dur > 0 ? Math.round((pos / dur) * 1000) : 0) + '" data-room-seek="' + esc(room.id) + '" data-duration="' + dur + '" aria-label="Seek in ' + esc(room.name || 'room') + '"' + (room.online && dur > 0 ? '' : ' disabled') + '>' +
      '<span>' + fmtTime(dur) + '</span></div>' +
      '<div class="row wrap">' +
      (playing
        ? '<button type="button" class="btn small-btn btn-primary" data-room-pause="' + esc(room.id) + '">⏸ Pause</button>'
        : '<button type="button" class="btn small-btn btn-primary" data-room-resume="' + esc(room.id) + '">▶ Resume</button>') +
      '<button type="button" class="btn small-btn" data-room-prev="' + esc(room.id) + '">⏮ Prev</button>' +
      '<button type="button" class="btn small-btn" data-room-next="' + esc(room.id) + '">⏭ Next</button>' +
      '<button type="button" class="btn small-btn" data-room-stop="' + esc(room.id) + '">⏹ Stop</button>' +
      '<button type="button" class="btn small-btn" data-room-queue-toggle="' + esc(room.id) + '">Queue</button>' +
      '</div>' +
      '<div class="volume-row"><button type="button" class="icon-btn" data-room-mute="' + esc(room.id) + '" data-muted="' + (room.muted ? '1' : '0') + '" aria-label="Mute or unmute ' + esc(room.name || 'room') + '">' + (room.muted ? '🔇' : '🔊') + '</button>' +
      '<input type="range" min="0" max="100" value="' + esc(room.volume == null ? 50 : room.volume) + '" data-room-volume="' + esc(room.id) + '" aria-label="Volume in ' + esc(room.name || 'room') + '"></div>' +
      '<div class="queue-box" data-room-queue-box="' + esc(room.id) + '"' + (openQueueId === String(room.id) ? '' : ' hidden') + '>' +
      '<div data-room-queue-list="' + esc(room.id) + '"><p class="muted">Loading queue…</p></div>' +
      '<div class="row wrap"><button type="button" class="btn small-btn" data-room-queue-refresh="' + esc(room.id) + '">Refresh queue</button>' +
      '<button type="button" class="btn small-btn" data-room-queue-current-next="' + esc(room.id) + '">Play current track next here</button>' +
      '<button type="button" class="btn small-btn" data-room-queue-current-append="' + esc(room.id) + '">Add current track to end</button></div>' +
      '<p class="muted small">Tip: use “Play on…” on any track in KirraMedia to play it here, play it next, or add it to the end of this room’s queue.</p>' +
      '</div></article>';
  }).join('');

  if (openQueueId) loadRoomQueue(openQueueId);
  if (activeKey && activeKind) {
    var restored = document.querySelector('[data-room-' + activeKind + '="' + activeKey + '"]');
    if (restored) restored.focus();
  }
}
function toggleMenu(id) {
  state.openMenu = state.openMenu === id ? null : id;
  renderKirraRooms(); renderRooms();
}
document.addEventListener('click', function (e) {
  if (state.openMenu && !e.target.closest('.menu-wrap')) {
    state.openMenu = null; renderKirraRooms(); renderRooms();
  }
});
function castAction(roomId, action, body, successMsg) {
  state.openMenu = null;
  return api('/api/cast/rooms/' + encodeURIComponent(roomId) + '/' + action, { method: 'POST', body: body || {} })
    .then(function () { if (successMsg) toast(successMsg); return loadRooms(true); })
    .catch(function (err) { toast(err.message, true); });
}
function renderKirraRooms() {
  var box = $('kirraRoomsList');
  if (!box) return;
  var draftName = null;
  if (state.editRoomId != null) {
    var draft = box.querySelector('[data-kroom-edit-name="' + state.editRoomId + '"]');
    if (draft && document.activeElement === draft) draftName = draft.value;
  }
  var rooms = state.kirraRooms || [];
  if (!rooms.length) { box.innerHTML = '<p class="muted">No rooms of your own yet.</p>'; return; }
  box.innerHTML = rooms.map(function (room, roomIndex) {
    var members = room.members || [];
    var byId = {};
    (state.rooms || []).forEach(function (sp) { byId[sp.id] = sp; });
    var ordered = members.map(function (id) { return byId[id]; }).filter(Boolean)
      .concat((state.rooms || []).filter(function (sp) {
        return members.indexOf(sp.id) === -1;
      }));
    var checks = ordered.map(function (sp) {
      var on = members.indexOf(sp.id) !== -1;
      var pos = members.indexOf(sp.id);
      return '<div class="row wrap"><label class="check-row"><input type="checkbox" data-kroom-member="' + room.id +
        '" value="' + esc(sp.id) + '"' + (on ? ' checked' : '') + '> ' + deviceKindLabel(sp) + ' ' + esc(sp.name) +
        (sp.online ? ' <span class="badge ok">online</span>' : ' <span class="muted">(offline)</span>') +
        (pos === 0 ? ' <span class="badge">coordinator</span>' : '') + '</label>' +
        (on ? '<button type="button" class="btn small-btn" data-kroom-member-move="' + room.id +
          '" data-device-id="' + esc(sp.id) + '" data-direction="up"' + (pos === 0 ? ' disabled' : '') +
          ' aria-label="Move ' + esc(sp.name) + ' up">↑</button>' +
          '<button type="button" class="btn small-btn" data-kroom-member-move="' + room.id +
          '" data-device-id="' + esc(sp.id) + '" data-direction="down"' +
          (pos === members.length - 1 ? ' disabled' : '') +
          ' aria-label="Move ' + esc(sp.name) + ' down">↓</button>' : '') + '</div>';
    }).join('');
    var editing = state.editRoomId === room.id;
    var memberNames = members.map(function (id) {
      var sp = byId[id];
      return sp ? sp.name + (sp.online ? '' : ' (offline)') : id;
    }).join(', ');
    var kMenuId = 'room:' + room.id;
    return '<article class="room-card" data-kroom-card="' + room.id + '"><div class="row space-between wrap"><h3>' + esc(room.name) +
      (room.preset ? ' <span class="badge ok">★ Preset</span>' : '') +
      '</h3><span class="row wrap"><span class="badge ok">' + members.length + (members.length === 1 ? ' device' : ' devices') +
      (room.online_count != null ? ' · ' + room.online_count + ' online' : '') + '</span>' +
      '<span class="menu-wrap"><button type="button" class="icon-btn menu-btn" data-menu-toggle="' + kMenuId +
      '" aria-haspopup="menu" aria-expanded="' + (state.openMenu === kMenuId) +
      '" aria-label="More options for room ' + esc(room.name) + '">⋮</button>' +
      '<span class="menu" role="menu"' + (state.openMenu === kMenuId ? '' : ' hidden') + '>' +
      '<button type="button" class="menu-item" data-kroom-rename="' + room.id +
      '" data-kroom-name="' + esc(room.name) + '">Rename room</button>' +
      '<button type="button" class="menu-item" data-kroom-edit="' + room.id + '">' +
      (editing ? 'Close edit' : 'Edit group') + '</button>' +
      '<button type="button" class="menu-item" data-kroom-move="' + room.id +
      '" data-direction="up"' + (roomIndex === 0 ? ' disabled' : '') + '>Move group up</button>' +
      '<button type="button" class="menu-item" data-kroom-move="' + room.id +
      '" data-direction="down"' + (roomIndex === rooms.length - 1 ? ' disabled' : '') + '>Move group down</button>' +
      '<button type="button" class="menu-item" data-kroom-members="' + room.id + '">Members</button>' +
      '<button type="button" class="menu-item" data-kroom-preset="' + room.id +
      '" data-preset="' + (room.preset ? '1' : '0') + '">' +
      (room.preset ? '★ Preset saved — tap to remove' : '☆ Save as preset') + '</button>' +
      '<button type="button" class="menu-item danger" data-kroom-delete="' + room.id + '">Delete room</button>' +
      '</span></span></span></div>' +
      '<p class="muted small">' + esc(syncLabel(room)) +
      (room.coordinator ? ' · Coordinator: ' + esc(room.coordinator) : '') +
      (room.joined && room.joined.length ? ' · In sync: ' + esc(room.joined.join(', ')) : '') +
      (room.direct && room.direct.length ? ' · Same stream: ' + esc(room.direct.join(', ')) : '') +
      (room.now_playing && room.now_playing.title ? '<br>▶ ' + esc(room.now_playing.title) +
        (room.now_playing.artist ? ' — ' + esc(room.now_playing.artist) : '') : '') +
      (room.queue_length ? '<br>Queue ' + (room.queue_index + 1) + ' of ' + room.queue_length : '') +
      '</p>' +
      '<p class="muted small">' + (memberNames ? 'Members: ' + esc(memberNames) : 'No members yet — Edit group to add speakers or TVs.') + '</p>' +
      '<div class="row wrap"><button type="button" class="btn small-btn" data-kroom-edit="' + room.id + '">' +
      (editing ? 'Close edit' : '✎ Edit group') + '</button></div>' +
      (editing
        ? '<div class="edit-panel" data-kroom-edit-panel="' + room.id + '">' +
          '<label>Group name <input type="text" data-kroom-edit-name="' + room.id +
          '" value="' + esc(room.name) + '"></label>' +
          '<p class="muted small">Tick members (newly scanned devices included). First member is the coordinator; use ↑ ↓ to reorder.</p>' +
          (checks || '<p class="muted small">Discover speakers or TVs first, then tick them into this group.</p>') +
          '<div class="row wrap"><button type="button" class="btn small-btn btn-primary" data-kroom-edit-save="' + room.id + '">Save group</button>' +
          '<button type="button" class="btn small-btn" data-kroom-edit="' + room.id + '">Cancel</button></div></div>'
        : '') +
      '<div class="row wrap">' +
      '<button type="button" class="btn small-btn btn-primary" data-kroom-play="' + room.id + '">▶ Group &amp; play current track</button>' +
      '<button type="button" class="btn small-btn" data-kroom-apply="' + room.id + '">Apply preset (group only)</button>' +
      '<button type="button" class="btn small-btn" data-kroom-prev="' + room.id + '">⏮ Prev</button>' +
      '<button type="button" class="btn small-btn" data-kroom-pause="' + room.id + '">⏸ Pause</button>' +
      '<button type="button" class="btn small-btn" data-kroom-resume="' + room.id + '">▶ Resume</button>' +
      '<button type="button" class="btn small-btn" data-kroom-next="' + room.id + '">⏭ Next</button>' +
      '<button type="button" class="btn small-btn" data-kroom-stop="' + room.id + '">⏹ Stop</button>' +
      '<button type="button" class="btn small-btn" data-kroom-ungroup="' + room.id + '">Ungroup</button>' +
      '</div><div class="volume-row"><span aria-hidden="true">🔊</span>' +
      '<input type="range" min="0" max="100" value="40" data-kroom-volume="' + room.id +
      '" aria-label="Volume for ' + esc(room.name) + '"></div></article>';
  }).join('');
  if (draftName != null) {
    var restored = box.querySelector('[data-kroom-edit-name="' + state.editRoomId + '"]');
    if (restored) { restored.value = draftName; restored.focus(); }
  }
}
function kirraRoomAction(roomId, action, body, successMsg) {
  state.openMenu = null;
  return api('/api/cast/kirra-rooms/' + roomId + '/' + action, { method: 'POST', body: body || {} })
    .then(function (data) {
      if (data.kirra_rooms) { state.kirraRooms = data.kirra_rooms; renderKirraRooms(); }
      if (successMsg) toast(successMsg);
      return loadRooms(true);
    }).catch(function (err) { toast(err.message, true); });
}
function loadRoomQueue(roomId) {
  return api('/api/cast/rooms/' + encodeURIComponent(roomId) + '/queue').then(function (data) {
    var box = document.querySelector('[data-room-queue-list="' + roomId + '"]');
    if (!box) return;
    var tracks = data.tracks || [];
    box.innerHTML = tracks.length ? tracks.map(function (t, i) {
      return '<div class="track-row' + (i === data.index ? ' is-current' : '') + '">' +
        '<span class="badge">' + (i + 1) + '</span><div class="track-main">' +
        '<div class="track-title">' + esc(t.title || 'Untitled') + (i === data.index ? ' · playing' : '') + '</div>' +
        '<div class="track-sub">' + esc(t.artist || '') + '</div></div></div>';
    }).join('') : '<p class="muted">This room’s queue is empty.</p>';
  }).catch(function (err) {
    var box = document.querySelector('[data-room-queue-list="' + roomId + '"]');
    if (box) box.innerHTML = '<p class="error-text">' + esc(err.message) + '</p>';
  });
}
$('roomsList').addEventListener('click', function (e) {
  var menuBtn = e.target.closest('[data-menu-toggle]');
  if (menuBtn) { toggleMenu(menuBtn.getAttribute('data-menu-toggle')); return; }
  var addRoom = e.target.closest('[data-device-add-room]');
  if (addRoom) {
    state.openMenu = null;
    kirraRoomAction(addRoom.getAttribute('data-target-room'), 'members',
      { device_id: addRoom.getAttribute('data-device-add-room'), add: true },
      'Device added to the room.');
    return;
  }
  var createRoom = e.target.closest('[data-device-create-room]');
  if (createRoom) {
    state.openMenu = null;
    var devId = createRoom.getAttribute('data-device-create-room');
    kirraPrompt('New room name',
      (createRoom.getAttribute('data-room-name') || 'My') + ' room').then(function (roomName) {
    if (roomName && roomName.trim()) {
      api('/api/cast/kirra-rooms', { method: 'POST', body: { name: roomName.trim() } })
        .then(function (data) {
          return api('/api/cast/kirra-rooms/' + data.id + '/members',
            { method: 'POST', body: { device_id: devId, add: true } });
        }).then(function () {
          toast('Room “' + roomName.trim() + '” created with this device.');
          loadRooms(true);
        }).catch(function (err) { toast(err.message, true); });
    }
    });
    return;
  }
  var volBtn = e.target.closest('[data-device-volume]');
  if (volBtn) {
    state.openMenu = null; renderRooms();
    var slider = document.querySelector('[data-room-volume="' +
      volBtn.getAttribute('data-device-volume') + '"]');
    if (slider) { slider.scrollIntoView({ block: 'center' }); slider.focus(); }
    return;
  }
  var diag = e.target.closest('[data-device-diagnostics]');
  if (diag) {
    state.openMenu = null;
    var dev = (state.rooms || []).filter(function (r) {
      return String(r.id) === diag.getAttribute('data-device-diagnostics');
    })[0];
    renderRooms();
    if (dev) toast(deviceKindLabel(dev) + ' · ' + (dev.model || '') + ' · ' +
      roomStateLabel(dev) + (dev.online ? '' : ' · last seen ' + fmtDate(dev.last_seen)) +
      '. See Network check above for scan diagnostics.');
    var box = $('castDiagnostics');
    if (box && !box.hidden) box.scrollIntoView({ block: 'center' });
    return;
  }
  var map = [
    ['data-room-pause', 'pause', 'Paused.'],
    ['data-room-resume', 'resume', 'Playing.'],
    ['data-room-stop', 'stop', 'Stopped.'],
    ['data-room-next', 'next', 'Skipped to next.'],
    ['data-room-prev', 'prev', 'Back to previous.'],
    ['data-room-takeover', 'takeover', 'You are now controlling this room.']
  ];
  for (var k = 0; k < map.length; k++) {
    var btn = e.target.closest('[' + map[k][0] + ']');
    if (btn) { castAction(btn.getAttribute(map[k][0]), map[k][1], {}, map[k][2]); return; }
  }
  var forget = e.target.closest('[data-room-forget]');
  if (forget) {
    kirraConfirm('Forget “' + forget.getAttribute('data-room-name') +
        '”? It will be removed from KirraCast and your rooms. The device itself is not touched and can be discovered again.').then(function (ok) {
      if (ok) castAction(forget.getAttribute('data-room-forget'), 'forget', {}, 'Device forgotten.');
    });
    return;
  }
  var ren = e.target.closest('[data-room-rename]');
  if (ren) {
    kirraPrompt('Speaker / room name', ren.getAttribute('data-room-name') || '').then(function (newName) {
    if (newName && newName.trim()) {
      api('/api/cast/rooms/' + encodeURIComponent(ren.getAttribute('data-room-rename')) + '/rename',
        { method: 'POST', body: { name: newName.trim() } })
        .then(function (data) {
          toast(data.speaker_updated ? 'Renamed on the speaker itself.' : 'Renamed in KirraCast.');
          loadRooms(true);
        }).catch(function (err) { toast(err.message, true); });
    }
    });
    return;
  }
  var mute = e.target.closest('[data-room-mute]');
  if (mute) {
    castAction(mute.getAttribute('data-room-mute'), 'mute', { muted: mute.getAttribute('data-muted') !== '1' });
    return;
  }
  var toggle = e.target.closest('[data-room-queue-toggle]');
  if (toggle) {
    var id = toggle.getAttribute('data-room-queue-toggle');
    var box = document.querySelector('[data-room-queue-box="' + id + '"]');
    if (box) { box.hidden = !box.hidden; if (!box.hidden) loadRoomQueue(id); }
    return;
  }
  var refresh = e.target.closest('[data-room-queue-refresh]');
  if (refresh) { loadRoomQueue(refresh.getAttribute('data-room-queue-refresh')); return; }
  var qNext = e.target.closest('[data-room-queue-current-next]');
  var qAppend = e.target.closest('[data-room-queue-current-append]');
  if (qNext || qAppend) {
    var item = currentItem();
    if (!item || item.kind !== 'track') {
      toast('Queue a library track first (in KirraMedia), then it can be sent to this room. Local files and streams play in this app only.', true);
      return;
    }
    var roomId = (qNext || qAppend).getAttribute(qNext ? 'data-room-queue-current-next' : 'data-room-queue-current-append');
    api('/api/cast/rooms/' + encodeURIComponent(roomId) + '/queue', {
      method: 'POST',
      body: { track_id: item.track.id, mode: qNext ? 'next' : 'append' }
    }).then(function () {
      toast(qNext ? 'Will play next in that room.' : 'Added to the end of that room’s queue.');
      loadRoomQueue(roomId);
    }).catch(function (err) { toast(err.message, true); });
  }
});
var krForm = $('kirraRoomForm');
if (krForm) krForm.addEventListener('submit', function (e) {
  e.preventDefault();
  var name = $('kirraRoomName').value.trim();
  if (!name) { toast('Give the room a name first.', true); return; }
  api('/api/cast/kirra-rooms', { method: 'POST', body: { name: name } })
    .then(function (data) {
      state.kirraRooms = data.kirra_rooms || [];
      $('kirraRoomName').value = '';
      renderKirraRooms();
      toast('Room “' + name + '” created — tick its speakers below.');
    }).catch(function (err) { toast(err.message, true); });
});
var krList = $('kirraRoomsList');
if (krList) {
  krList.addEventListener('change', function (e) {
    var cb = e.target.closest('[data-kroom-member]');
    if (cb && state.editRoomId === Number(cb.getAttribute('data-kroom-member'))) return;
    if (cb) kirraRoomAction(cb.getAttribute('data-kroom-member'), 'members',
      { device_id: cb.value, add: cb.checked },
      cb.checked ? 'Device added to the room.' : 'Device removed from the room.');
  });
  krList.addEventListener('click', function (e) {
    var menuBtn = e.target.closest('[data-menu-toggle]');
    if (menuBtn) { toggleMenu(menuBtn.getAttribute('data-menu-toggle')); return; }
    var editBtn = e.target.closest('[data-kroom-edit]');
    if (editBtn) {
      var eid = Number(editBtn.getAttribute('data-kroom-edit'));
      state.editRoomId = state.editRoomId === eid ? null : eid;
      state.openMenu = null; renderKirraRooms();
      return;
    }
    var moveBtn = e.target.closest('[data-kroom-move]');
    if (moveBtn) {
      kirraRoomAction(moveBtn.getAttribute('data-kroom-move'), 'reorder',
        { direction: moveBtn.getAttribute('data-direction') }, 'Group moved.');
      return;
    }
    var memberMove = e.target.closest('[data-kroom-member-move]');
    if (memberMove) {
      kirraRoomAction(memberMove.getAttribute('data-kroom-member-move'), 'reorder',
        { direction: memberMove.getAttribute('data-direction'),
          device_id: memberMove.getAttribute('data-device-id') }, 'Member moved.');
      return;
    }
    var saveBtn = e.target.closest('[data-kroom-edit-save]');
    if (saveBtn) {
      var sid = saveBtn.getAttribute('data-kroom-edit-save');
      var nameInput = document.querySelector('[data-kroom-edit-name="' + sid + '"]');
      var ticked = Array.prototype.slice.call(document.querySelectorAll(
        '[data-kroom-member="' + sid + '"]:checked')).map(function (cb) { return cb.value; });
      var newName = nameInput ? nameInput.value.trim() : '';
      var chain = Promise.resolve();
      if (newName) chain = chain.then(function () {
        return api('/api/cast/kirra-rooms/' + sid + '/rename',
          { method: 'POST', body: { name: newName } });
      });
      chain.then(function () {
        return api('/api/cast/kirra-rooms/' + sid + '/members',
          { method: 'POST', body: { device_ids: ticked } });
      }).then(function () {
        state.editRoomId = null;
        toast('Group saved.');
        loadRooms(true);
      }).catch(function (err) { toast(err.message, true); });
      return;
    }
    var membersBtn = e.target.closest('[data-kroom-members]');
    if (membersBtn) {
      state.openMenu = null;
      state.editRoomId = Number(membersBtn.getAttribute('data-kroom-members'));
      renderKirraRooms();
      var card = document.querySelector('[data-kroom-card="' +
        membersBtn.getAttribute('data-kroom-members') + '"]');
      if (card) {
        card.scrollIntoView({ block: 'center' });
        var first = card.querySelector('[data-kroom-member]');
        if (first) first.focus();
        else toast('Discover speakers or TVs first, then tick them into this room.');
      }
      return;
    }
    var play = e.target.closest('[data-kroom-play]');
    if (play) {
      var item = currentItem();
      if (!item || item.kind !== 'track') {
        toast('Queue a library track first (in KirraMedia), then group & play it here.', true);
        return;
      }
      kirraRoomAction(play.getAttribute('data-kroom-play'), 'play',
        { track_id: item.track.id }, 'Playing in your room.');
      return;
    }
    var transport = [['data-kroom-prev', 'prev'], ['data-kroom-next', 'next'],
                     ['data-kroom-pause', 'pause'], ['data-kroom-resume', 'resume'],
                     ['data-kroom-stop', 'stop']];
    for (var t = 0; t < transport.length; t++) {
      var tb = e.target.closest('[' + transport[t][0] + ']');
      if (tb) { kirraRoomAction(tb.getAttribute(transport[t][0]), transport[t][1], {}); return; }
    }
    var apply = e.target.closest('[data-kroom-apply]');
    if (apply) { kirraRoomAction(apply.getAttribute('data-kroom-apply'), 'apply', {}, 'Room grouped — ready to play.'); return; }
    var preset = e.target.closest('[data-kroom-preset]');
    if (preset) {
      var on = preset.getAttribute('data-preset') !== '1';
      kirraRoomAction(preset.getAttribute('data-kroom-preset'), 'preset',
        { preset: on }, on ? 'Saved as a room preset.' : 'Preset removed.');
      return;
    }
    var ung = e.target.closest('[data-kroom-ungroup]');
    if (ung) { kirraRoomAction(ung.getAttribute('data-kroom-ungroup'), 'ungroup', {}, 'Speakers ungrouped.'); return; }
    var ren = e.target.closest('[data-kroom-rename]');
    if (ren) {
      kirraPrompt('Room name', ren.getAttribute('data-kroom-name') || '').then(function (name) {
        if (name && name.trim()) kirraRoomAction(ren.getAttribute('data-kroom-rename'), 'rename', { name: name.trim() }, 'Room renamed.');
      });
      return;
    }
    var del = e.target.closest('[data-kroom-delete]');
    if (del) kirraConfirm('Delete this room? The speakers themselves are not touched.').then(function (ok) {
      if (ok) kirraRoomAction(del.getAttribute('data-kroom-delete'), 'delete', {}, 'Room deleted.');
    });
  });
  var krVolTimers = {};
  krList.addEventListener('input', function (e) {
    var vol = e.target.closest('[data-kroom-volume]');
    if (!vol) return;
    var id = vol.getAttribute('data-kroom-volume');
    clearTimeout(krVolTimers[id]);
    krVolTimers[id] = setTimeout(function () {
      kirraRoomAction(id, 'volume', { volume: Number(vol.value) });
    }, 350);
  });
}
var volumeTimers = {};
$('roomsList').addEventListener('input', function (e) {
  var vol = e.target.closest('[data-room-volume]');
  if (vol) {
    var id = vol.getAttribute('data-room-volume');
    clearTimeout(volumeTimers[id]);
    volumeTimers[id] = setTimeout(function () {
      castAction(id, 'volume', { volume: Number(vol.value) });
    }, 350);
    return;
  }
  var seek = e.target.closest('[data-room-seek]');
  if (seek) seek.setAttribute('data-pending-seek', seek.value);
});
$('roomsList').addEventListener('change', function (e) {
  var seek = e.target.closest('[data-room-seek]');
  if (!seek) return;
  var dur = Number(seek.getAttribute('data-duration')) || 0;
  if (!dur) return;
  castAction(seek.getAttribute('data-room-seek'), 'seek', { position: (Number(seek.value) / 1000) * dur }, 'Seeked.');
});
var castScanId = null;
function scanResultText(info) {
  if (!info) return 'No scan yet this session — tap Scan for speakers & TVs.';
  var when = info.at ? ' at ' + new Date(info.at * 1000).toLocaleTimeString() : '';
  return 'Last scan' + when + ': found ' + info.found + ' device(s) — ' +
    (info.found_speakers || 0) + ' speaker(s), ' + (info.found_tvs || 0) + ' TV(s)' +
    (info.subnets ? ' (including extra subnets ' + info.subnets + ')' : ' (this network only)') + '.';
}
function showScanSettings(data) {
  $('scanSubnets').value = data.subnets || '';
  $('scanSettingsStatus').textContent = data.subnets
    ? ('Saved: ' + data.subnets + ' (' + data.hosts + ' extra addresses).')
    : 'Saved: blank — this network only.';
  if (data.last_scan !== undefined) {
    $('lastScanResult').textContent = scanResultText(data.last_scan);
  }
}
function loadScanSettings() {
  return api('/api/cast/scan-settings').then(showScanSettings)
    .catch(function () { /* older server: leave blank */ });
}
$('scanSettingsForm').addEventListener('submit', function (e) {
  e.preventDefault();
  api('/api/cast/scan-settings', { method: 'POST',
      body: { subnets: $('scanSubnets').value.trim() } })
    .then(function (data) {
      showScanSettings(data);
      toast(data.subnets ? 'Extra subnets saved — tap Scan now to use them.'
                         : 'Saved blank — scans use this network only.');
    })
    .catch(function (err) { toast(err.message, true); });
});
function pollCastScan(done) {
  if (!castScanId) { done(); return; }
  api('/api/cast/discover/' + castScanId, { timeout: 10000 }).then(function (st) {
    $('castScanProgress').hidden = false;
    $('castScanBar').style.width = (st.percent || 0) + '%';
    $('castScanText').textContent = 'Scanning ' + st.subnets + ' — ' +
      st.checked + ' of ' + st.total + ' addresses (' + (st.percent || 0) +
      '%), ' + st.found + ' found so far (' + (st.found_speakers || 0) +
      ' speaker(s), ' + (st.found_tvs || 0) + ' TV(s))…';
    if (st.status === 'running') {
      setTimeout(function () { pollCastScan(done); }, 800);
      return;
    }
    castScanId = null;
    $('castScanProgress').hidden = true;
    loadRooms().then(function () {
      if (st.last_scan) $('lastScanResult').textContent = scanResultText(st.last_scan);
      if (st.status === 'cancelled') toast('Scan cancelled — ' + st.found + ' device(s) found before cancelling.');
      else if (st.status === 'error') toast(st.error || 'The scan stopped.', true);
      else toast(scanFocusResult(st), !scanFocusCount(st));
      done();
    });
  }).catch(function (err) {
    castScanId = null; $('castScanProgress').hidden = true;
    toast(err.message, true); done();
  });
}
$('castScanCancel').addEventListener('click', function () {
  if (!castScanId) return;
  api('/api/cast/discover/' + castScanId + '/cancel', { method: 'POST', body: {} })
    .catch(function (err) { toast(err.message, true); });
});
function scanFocusCount(info) {
  if (!info) return 0;
  if (info.focus === 'tvs') return info.found_tvs || 0;
  if (info.focus === 'speakers') return info.found_speakers || 0;
  return info.found || 0;
}
function scanFocusResult(info) {
  var n = scanFocusCount(info);
  if (info.focus === 'tvs') return n ? ('Found ' + n + ' TV(s) — ' +
    (info.found_speakers || 0) + ' speaker(s) also seen.')
    : 'No TVs found. Switch the TV on, enable its network/media-sharing setting, then scan again — or add it by address below.';
  if (info.focus === 'speakers') return n ? ('Found ' + n + ' speaker(s) — ' +
    (info.found_tvs || 0) + ' TV(s) also seen.')
    : 'No speakers found. Work through the network check below, or add one by address.';
  return n ? ('Found ' + n + ' device(s): ' + (info.found_speakers || 0) +
    ' speaker(s), ' + (info.found_tvs || 0) + ' TV(s).')
    : 'No speakers or TVs found. Work through the network check below, or add one by address.';
}
function runCastScan(focus, btn, label) {
  var done = busy(btn, label);
  var subnets = $('scanSubnets').value.trim();
  var what = focus === 'tvs' ? 'TVs' : focus === 'speakers' ? 'speakers' : 'speakers and TVs';
  $('castStatus').textContent = 'Scanning for ' + what +
    (subnets ? ' on this network plus extra subnets ' + subnets + '…' : ' on this network…');
  api('/api/cast/discover', { method: 'POST', body: { subnets: subnets, focus: focus } })
    .then(function (data) {
      if (data.scan_id) { castScanId = data.scan_id; pollCastScan(done); return; }
      if (data.last_scan) $('lastScanResult').textContent = scanResultText(data.last_scan);
      return loadRooms().then(function () {
        toast(scanFocusResult(data), !scanFocusCount(data));
        done();
      });
    })
    .catch(function (err) { toast(err.message, true); $('castStatus').textContent = ''; done(); });
}
$('discoverBtn').addEventListener('click', function () {
  runCastScan('all', $('discoverBtn'), 'Scanning…');
});
$('scanSpeakersBtn').addEventListener('click', function () {
  runCastScan('speakers', $('scanSpeakersBtn'), 'Scanning…');
});
$('scanTvsBtn').addEventListener('click', function () {
  runCastScan('tvs', $('scanTvsBtn'), 'Scanning…');
});
$('scanNowBtn').addEventListener('click', function () {
  runCastScan('all', $('scanNowBtn'), 'Scanning…');
});
$('manualAddForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var address = $('manualAddress').value.trim();
  if (!address) return;
  var btn = $('manualAddForm').querySelector('button[type="submit"]');
  var done = busy(btn, 'Adding…');
  api('/api/cast/rooms/manual', { method: 'POST', body: { address: address } })
    .then(function () {
      $('manualAddress').value = '';
      toast('Device added.');
      return loadRooms();
    })
    .catch(function (err) { toast('Could not add that device: ' + err.message, true); })
    .then(done);
});

/* ---------- Play on… picker ---------- */
$('playOnBtn').addEventListener('click', function () {
  var libraryItems = state.queue.filter(function (i) { return i.kind === 'track'; });
  if (!libraryItems.length) {
    toast('Nothing to hand off yet. Queue a library track first — local files and open streams play in this app only.', true);
    return;
  }
  var start = Math.max(0, libraryItems.indexOf(currentItem()));
  openPlayOn(libraryItems.map(function (i) { return i.track.id; }),
             'Current queue (' + libraryItems.length + (libraryItems.length === 1 ? ' track' : ' tracks') + ')', start);
});
function openPlayOn(trackIds, title, startIndex) {
  if (!state.user) { showLogin('Please sign in first — your session is not active.'); return; }
  state.playOn = { trackIds: trackIds, title: title, startIndex: startIndex || 0,
                   video: trackIds.some(function (id) {
                     return trackCache[id] && isVideo(trackCache[id]); }) };
  $('playOnTitle').textContent = 'Play on…';
  $('playOnSubtitle').textContent = title;
  $('playOnModal').hidden = false;
  $('playOnList').innerHTML = '<p class="muted">Loading rooms…</p>';
  loadRooms(true).then(function (result) {
    if (result === null) {
      $('playOnList').innerHTML = '<p class="error-text">Could not load rooms. Check you are signed in and the server is running, then close this and try again.</p>';
      return;
    }
    if (!state.rooms.length && !(state.kirraRooms || []).length) {
      $('playOnList').innerHTML = '<p class="muted">No speakers or TVs found yet.</p>' +
        '<button type="button" class="btn btn-primary" id="playOnGoCast">Open KirraCast to discover devices</button>';
      $('playOnGoCast').addEventListener('click', function () {
        $('playOnModal').hidden = true;
        setArea('cast');
      });
      return;
    }
    var single = trackIds.length === 1;
    var video = state.playOn.video;
    var roomRows = (state.kirraRooms || []).filter(function (r) {
      return (r.members || []).length;
    }).map(function (room) {
      return '<div class="track-row"><div class="track-main">' +
        '<div class="track-title">🏠 ' + esc(room.name) + (room.preset ? ' ★' : '') + '</div>' +
        '<div class="track-sub">Your room · ' + esc(syncLabel(room)) + '</div></div>' +
        '<div class="track-actions">' +
        '<button type="button" class="btn small-btn btn-primary" data-playon-kroom="' + esc(room.id) + '"' +
        '>▶ ' + (state.playOn.video ? 'Play audio in room' : 'Play in room') + '</button>' +
        '</div></div>';
    }).join('');
    $('playOnList').innerHTML =
      (video ? '<p class="muted small">Video plays on a TV. On a speaker, just the audio track plays.</p>' : '') +
      roomRows + state.rooms.map(function (room) {
      var blocked = false; var audioOnly = video && !room.supports_video;
      return '<div class="track-row"><div class="track-main">' +
        '<div class="track-title">' + esc(room.name || 'Speaker') + '</div>' +
        '<div class="track-sub">' + deviceKindLabel(room) + ' · ' + esc(room.model || '') + ' · ' + esc(roomStateLabel(room)) +
        (audioOnly ? ' · audio track only' : '') + '</div></div>' +
        '<div class="track-actions">' +
        '<button type="button" class="btn small-btn btn-primary" data-playon-now="' + esc(room.id) + '"' + (blocked ? ' disabled' : '') + '>' + (audioOnly ? '▶ Play audio on speaker' : '▶ Play here') + '</button>' +
        (single ? '<button type="button" class="btn small-btn" data-playon-next="' + esc(room.id) + '"' + (blocked ? ' disabled' : '') + '>Play next</button>' +
                  '<button type="button" class="btn small-btn" data-playon-append="' + esc(room.id) + '"' + (blocked ? ' disabled' : '') + '>Add to end</button>' : '') +
        '</div></div>';
    }).join('');
  });
}
$('playOnClose').addEventListener('click', function () { $('playOnModal').hidden = true; });
$('playOnModal').addEventListener('click', function (e) { if (e.target === $('playOnModal')) $('playOnModal').hidden = true; });
$('playOnList').addEventListener('click', function (e) {
  if (!state.playOn) return;
  var kroom = e.target.closest('[data-playon-kroom]');
  if (kroom) {
    var kdone = busy(kroom, 'Sending…');
    api('/api/cast/kirra-rooms/' + kroom.getAttribute('data-playon-kroom') + '/play', {
      method: 'POST',
      body: { track_ids: state.playOn.trackIds, start_index: state.playOn.startIndex || 0 }
    }).then(function () {
      toast('Playing in your room.');
      $('playOnModal').hidden = true;
      if (state.area === 'cast') loadRooms(true);
    }).catch(function (err) { toast(err.message, true); }).then(kdone);
    return;
  }
  var now = e.target.closest('[data-playon-now]');
  var next = e.target.closest('[data-playon-next]');
  var append = e.target.closest('[data-playon-append]');
  var btn = now || next || append;
  if (!btn) return;
  var roomId = btn.getAttribute(now ? 'data-playon-now' : next ? 'data-playon-next' : 'data-playon-append');
  var done = busy(btn, 'Sending…');
  var request;
  if (now) {
    var body = state.playOn.trackIds.length === 1
      ? { track_id: state.playOn.trackIds[0] }
      : { track_ids: state.playOn.trackIds, start_index: state.playOn.startIndex || 0 };
    request = api('/api/cast/rooms/' + encodeURIComponent(roomId) + '/play', { method: 'POST', body: body });
  } else {
    request = api('/api/cast/rooms/' + encodeURIComponent(roomId) + '/queue', {
      method: 'POST',
      body: { track_id: state.playOn.trackIds[0], mode: next ? 'next' : 'append' }
    });
  }
  request.then(function () {
    toast(now ? 'Playing in that room.' : next ? 'Will play next in that room.' : 'Added to that room’s queue.');
    $('playOnModal').hidden = true;
    if (state.area === 'cast') loadRooms(true);
  }).catch(function (err) { toast(err.message, true); }).then(done);
});

/* ---------- service worker (app shell only) ---------- */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', function () {
    navigator.serviceWorker.register('sw.js').catch(function () { /* PWA is an enhancement */ });
  });
}

/* ---------- YouTube watch & download ---------- */
state.ytInfo = null;
state.ytTimer = null;
state.ytInstallTimer = null;

function ytStatus() {
  return api('/api/youtube/status').then(function (s) {
    var box = $('ytToolStatus');
    if (s.available) {
      box.innerHTML = 'Downloader ready' + (s.version ? ' (yt-dlp ' + esc(s.version) + ')' : '') + '.';
    } else {
      box.innerHTML = esc(s.guidance) +
        (state.user && state.user.is_admin
          ? ' <button id="ytInstallBtn" class="btn" type="button">Install downloader</button>'
          : ' Ask an admin to install it from here.');
      var btn = $('ytInstallBtn');
      if (btn) btn.addEventListener('click', ytInstall);
    }
    if (s.install && s.install.status === 'running') ytPollInstall();
    return s;
  }).catch(function () { /* status is best-effort */ });
}
function ytInstall() {
  $('ytInstallBox').hidden = false;
  $('ytInstallMsg').textContent = 'Installing…';
  api('/api/youtube/install', { method: 'POST', body: {} })
    .then(ytPollInstall)
    .catch(function (err) { $('ytInstallMsg').textContent = err.message; });
}
function ytPollInstall() {
  $('ytInstallBox').hidden = false;
  clearTimeout(state.ytInstallTimer);
  api('/api/youtube/status').then(function (s) {
    var i = s.install || {};
    $('ytInstallBar').style.width = (i.progress || 0) + '%';
    $('ytInstallMsg').textContent = i.message || '';
    if (i.status === 'running') {
      state.ytInstallTimer = setTimeout(ytPollInstall, 2000);
    } else {
      if (i.status === 'done') toast('Downloader installed and ready.');
      ytStatus();
      setTimeout(function () { $('ytInstallBox').hidden = true; }, 6000);
    }
  }).catch(function () {
    state.ytInstallTimer = setTimeout(ytPollInstall, 4000);
  });
}
function ytLoadLibraries() {
  return api('/api/libraries').then(function (libs) {
    state.libraries = libs || [];
    var sel = $('ytLibrary');
    var current = sel.value;
    sel.innerHTML = '<option value="">Downloads folder</option>' +
      state.libraries.map(function (l) {
        return '<option value="' + l.id + '">' + esc(l.name) + ' — ' + esc(l.path) + '</option>';
      }).join('');
    if (current) sel.value = current;
  }).catch(function () { /* library list is best-effort here */ });
}
function ytFetch(url) {
  $('ytError').textContent = '';
  var done = busy($('ytFetchBtn'), 'Fetching…');
  return api('/api/youtube/info', { method: 'POST', body: { url: url }, timeout: 90000 })
    .then(function (info) {
      state.ytInfo = info;
      $('ytInfo').hidden = false;
      $('ytTitle').textContent = info.title || 'YouTube video';
      var bits = [];
      if (info.uploader) bits.push(info.uploader);
      if (info.duration) bits.push(fmtTime(info.duration));
      if (info.entries && info.entries.length) bits.push(info.entries.length + ' videos in playlist');
      if (info.source !== 'yt-dlp') bits.push('details limited until the downloader is installed');
      $('ytMeta').textContent = bits.join(' · ');
      var thumb = $('ytThumb');
      if (info.thumbnail) { thumb.src = info.thumbnail; thumb.hidden = false; }
      else thumb.hidden = true;
      $('ytDownloadBtn').textContent = info.entries && info.entries.length
        ? '⬇ Download all ' + info.entries.length : '⬇ Download';
      ytShowEstimate();
      $('ytEntries').innerHTML = (info.entries || []).map(function (e, i) {
        return '<div class="yt-entry">' +
          (e.thumbnail ? '<img src="' + esc(e.thumbnail) + '" alt="">' : '') +
          '<div class="grow"><strong>' + esc(e.title) + '</strong>' +
          '<div class="muted small">' + esc(e.uploader || '') +
          (e.duration ? ' · ' + fmtTime(e.duration) : '') + '</div></div>' +
          '<button class="btn" type="button" data-yt-watch="' + i + '">▶ Watch</button>' +
          '<button class="btn" type="button" data-yt-dl="' + i + '">⬇</button></div>';
      }).join('');
    })
    .catch(function (err) { $('ytError').textContent = err.message; })
    .then(done);
}
state.ytStream = null;   // {url, title, mode, duration, retried}
function ytWatch(url, title, embedUrl) {
  if (!url) return;
  $('ytError').textContent = '';
  var done = busy($('ytWatchBtn'), 'Starting stream…');
  api('/api/youtube/stream', { method: 'POST', timeout: 90000,
      body: { url: url, format: $('ytFormat').value } })
    .then(function (s) {
      state.ytStream = { url: url, title: s.title || title, mode: s.mode,
                         duration: s.duration || 0, retried: false,
                         streamUrl: s.stream_url };
      ytPlayStream(s.stream_url, 0);
      $('nowTitle').textContent = s.title || title || 'YouTube';
      $('nowArtist').textContent = 'Streaming via your server' +
        (s.height ? ' · ' + s.height + 'p' : '') +
        (s.mode === 'mux' ? ' · seeking restarts at that point' : '') + '.';
      setArea('play');
      $('videoWrap').scrollIntoView({ behavior: 'smooth', block: 'center' });
    })
    .catch(function (err) {
      // Embed only as an explicit fallback, never first.
      $('ytError').textContent = err.message +
        ' Trying the embedded player instead (some owners disable it).';
      if (embedUrl) ytWatchEmbed(embedUrl, title);
    })
    .then(done);
}
function ytPlayStream(streamUrl, startAt) {
  try { audio.pause(); } catch (e) { /* nothing playing */ }
  media = video;
  $('ytWrap').hidden = true;
  $('ytFrame').removeAttribute('src');
  $('videoWrap').hidden = false;
  $('fullscreenBtn').hidden = false;
  video.src = streamUrl + (startAt > 0 ? '?start=' + startAt : '');
  video.volume = Number($('volumeBar').value) / 100;
  video.playbackRate = Number($('speedSelect').value) || 1;
  video.play().catch(function (err) {
    $('playerError').textContent = 'Playback was blocked or failed: ' +
      err.message + ' Tap ▶ to try again.';
  });
  updatePlayPauseBtn();
}
function ytWatchEmbed(embedUrl, title) {
  if (!embedUrl) return;
  try { media.pause(); } catch (e) { /* nothing playing */ }
  $('videoWrap').hidden = true;
  $('ytFrame').src = embedUrl + (embedUrl.indexOf('?') === -1 ? '?' : '&') + 'autoplay=1';
  $('ytWrap').hidden = false;
  $('nowTitle').textContent = title || 'YouTube';
  $('nowArtist').textContent = 'Playing in the embedded YouTube player (fallback).';
  setArea('play');
  $('ytWrap').scrollIntoView({ behavior: 'smooth', block: 'center' });
}
// Expired upstream link mid-play: re-resolve once, keep position.
video.addEventListener('error', function () {
  var ys = state.ytStream;
  if (!ys || ys.retried || !video.src ||
      video.src.indexOf('/yt-stream/') === -1) return;
  ys.retried = true;
  var at = video.currentTime || 0;
  api('/api/youtube/stream', { method: 'POST', timeout: 90000,
      body: { url: ys.url, format: $('ytFormat').value } })
    .then(function (s) {
      ys.streamUrl = s.stream_url; ys.mode = s.mode;
      ytPlayStream(s.stream_url, s.mode === 'mux' ? at : 0);
      if (s.mode !== 'mux' && at > 0) {
        video.addEventListener('loadedmetadata', function once() {
          video.removeEventListener('loadedmetadata', once);
          try { video.currentTime = at; } catch (e) { /* seek best-effort */ }
        });
      }
      toast('Stream link refreshed — continuing where you left off.');
    })
    .catch(function (err) { $('playerError').textContent = err.message; });
});
function fmtBytes(n) {
  if (!n) return 'unknown size';
  var units = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return '~' + (n >= 100 ? Math.round(n) : n.toFixed(1)) + ' ' + units[i];
}
function ytShowEstimate() {
  var info = state.ytInfo, el = $('ytEstimate');
  if (!info) { el.textContent = ''; return; }
  var fmt = $('ytFormat').value;
  var est = (info.estimates || {})[fmt];
  var count = (info.entries && info.entries.length) ? info.entries.length : 1;
  var text = count > 1
    ? 'Estimated size: per-video sizes vary in a playlist (' + count + ' videos).'
    : 'Estimated size at this quality: ' + fmtBytes(est) + (est ? '' : ' (YouTube did not report it)');
  var libId = Number($('ytLibrary').value) || 0;
  var lib = state.libraries.filter(function (l) { return l.id === libId; })[0];
  if (lib && lib.free_bytes != null) {
    text += ' · Free space in ' + lib.name + ': ' + fmtBytes(lib.free_bytes).replace('~', '');
    if (est && count === 1 && est > lib.free_bytes) {
      text += ' — ⚠ this download is estimated larger than the free space there. Pick a lower quality or another folder.';
    }
  }
  el.textContent = text;
}
function ytDownload(items) {
  var body = { items: items, format: $('ytFormat').value,
               library_id: Number($('ytLibrary').value) || 0,
               filename_template: $('ytFilename').value.trim() };
  return api('/api/youtube/downloads', { method: 'POST', body: body })
    .then(function (data) {
      toast(data.jobs.length + ' download' + (data.jobs.length === 1 ? '' : 's') +
            ' queued — progress below.');
      ytLoadDownloads();
    })
    .catch(function (err) { $('ytError').textContent = err.message; toast(err.message, true); });
}
function ytLoadDownloads() {
  return api('/api/youtube/downloads').then(function (jobs) {
    var box = $('ytDownloads');
    if (!jobs.length) {
      box.innerHTML = '<p class="muted">No downloads yet. Finished downloads are scanned into KirraMedia automatically.</p>';
      return;
    }
    box.innerHTML = jobs.map(function (j) {
      var active = ['queued', 'downloading', 'converting'].indexOf(j.status) !== -1;
      var status = { queued: 'Queued', downloading: 'Downloading',
                     converting: 'Converting', done: 'Done ✓',
                     error: 'Failed', cancelled: 'Cancelled' }[j.status] || j.status;
      var detail = [j.format_label, j.dest_path].filter(function (x) { return x; }).join(' · ');
      if (j.status === 'downloading' && (j.speed || j.eta)) {
        detail += ' · ' + [j.speed, j.eta ? 'ETA ' + j.eta : ''].filter(function (x) { return x; }).join(' · ');
      }
      return '<div class="yt-entry">' +
        (j.thumbnail ? '<img src="' + esc(j.thumbnail) + '" alt="">' : '') +
        '<div class="grow"><strong>' + esc(j.title || j.url) + '</strong>' +
        '<div class="muted small">' + esc(status) +
        (active && j.status !== 'queued' ? ' · ' + Math.round(j.progress) + '%' : '') +
        ' · ' + esc(detail) + '</div>' +
        (active ? '<div class="dl-progress"><div style="width:' + Math.round(j.progress) + '%"></div></div>' : '') +
        (j.error ? '<div class="error-text small yt-job-log">' + esc(j.error) + '</div>' : '') +
        (j.status === 'done' && j.file_path ? '<div class="muted small">' + esc(j.file_path) + '</div>' : '') +
        '</div>' +
        (active ? '<button class="btn btn-danger" type="button" data-yt-cancel="' + j.id + '">Cancel</button>' : '') +
        '</div>';
    }).join('');
    var anyActive = jobs.some(function (j) {
      return ['queued', 'downloading', 'converting'].indexOf(j.status) !== -1;
    });
    clearTimeout(state.ytTimer);
    if (anyActive) state.ytTimer = setTimeout(ytLoadDownloads, 2000);
  }).catch(function () { /* polling is best-effort */ });
}
$('ytForm').addEventListener('submit', function (e) {
  e.preventDefault();
  var url = $('ytUrlInput').value.trim();
  if (url) ytFetch(url);
});
$('ytFormat').addEventListener('change', ytShowEstimate);
$('ytLibrary').addEventListener('change', ytShowEstimate);
$('ytWatchBtn').addEventListener('click', function () {
  if (state.ytInfo) ytWatch(state.ytInfo.watch_url, state.ytInfo.title, state.ytInfo.embed_url);
});
$('ytDownloadBtn').addEventListener('click', function () {
  var info = state.ytInfo;
  if (!info) return;
  if (info.entries && info.entries.length) {
    ytDownload(info.entries.map(function (e) {
      return { url: e.url, title: e.title, thumbnail: e.thumbnail, duration: e.duration };
    }));
  } else {
    ytDownload([{ url: info.watch_url, title: info.title,
                  thumbnail: info.thumbnail, duration: info.duration }]);
  }
});
$('ytEntries').addEventListener('click', function (e) {
  var watch = e.target.closest('[data-yt-watch]');
  var dl = e.target.closest('[data-yt-dl]');
  if (!state.ytInfo) return;
  if (watch) {
    var entry = state.ytInfo.entries[Number(watch.getAttribute('data-yt-watch'))];
    if (entry && entry.video_id) {
      ytWatch(entry.url, entry.title,
              'https://www.youtube-nocookie.com/embed/' + entry.video_id + '?rel=0');
    }
  } else if (dl) {
    var item = state.ytInfo.entries[Number(dl.getAttribute('data-yt-dl'))];
    if (item) ytDownload([{ url: item.url, title: item.title,
                            thumbnail: item.thumbnail, duration: item.duration }]);
  }
});
$('ytDownloads').addEventListener('click', function (e) {
  var btn = e.target.closest('[data-yt-cancel]');
  if (!btn) return;
  api('/api/youtube/downloads/' + btn.getAttribute('data-yt-cancel') + '/cancel',
      { method: 'POST', body: {} })
    .then(function () { toast('Download cancelled.'); ytLoadDownloads(); })
    .catch(function (err) { toast(err.message, true); });
});
$('ytClearBtn').addEventListener('click', function () {
  api('/api/youtube/downloads', { method: 'DELETE' })
    .then(ytLoadDownloads)
    .catch(function (err) { toast(err.message, true); });
});
$('ytAddFolderBtn').addEventListener('click', function () {
  if (state.user && !state.user.is_admin) {
    toast('Only an admin can add library folders — choose an existing library.', true);
    return;
  }
  openFolderPicker('library');
  toast('Pick the folder, then come back to KirraPlay to download into it.');
});
function ytInit() { ytStatus(); ytLoadLibraries(); ytLoadDownloads(); }

renderQueue();
boot();

/* File Browser preview embed: ?embed=1&path=/abs/file.mp4 (KirraNAS portal) */
(function () {
  var q = new URLSearchParams(location.search);
  if (!q.get('embed') || !q.get('path')) return;
  document.body.classList.add('embed-mode');
  var tries = 0;
  (function openEmbed() {
    if (!state.user) { if (++tries < 40) setTimeout(openEmbed, 500); return; }
    api('/api/embed/open', { method: 'POST', body: { path: q.get('path') } })
      .then(function (d) {
        setArea('play');
        state.queue = [{ kind: 'stream', title: d.title, artist: 'File Browser preview',
                         url: d.url, media_type: d.media_type }];
        playQueueIndex(0, 0);
      }).catch(function (err) { toast(err.message, true); });
  })();
})();
