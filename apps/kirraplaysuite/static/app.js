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
  diagnostics: [],
  castTimer: null,
  folder: { path: '', parent: null, mode: 'library', selected: '' },
  pendingPlaylistTrack: null,
  playOn: null,       // {trackIds:[], title, startIndex}
  lastProgressSent: 0,
  triedTranscodeFor: null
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
        if (res.status === 401 && state.user) { showLogin(); }
        throw new Error(msg);
      }
      return data;
    });
  });
}
function busy(btn, label) {
  if (!btn) return function () {};
  var old = btn.textContent;
  btn.disabled = true;
  if (label) btn.textContent = label;
  return function () { btn.disabled = false; btn.textContent = old; };
}
function trackSub(t) {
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
  state.area = area;
  ['play', 'media', 'cast', 'help'].forEach(function (a) {
    $('area-' + a).hidden = a !== area;
  });
  document.querySelectorAll('[data-area]').forEach(function (btn) {
    btn.classList.toggle('is-active', btn.getAttribute('data-area') === area);
  });
  closeSideNav();
  if (area === 'cast') { loadRooms(); startCastPolling(); } else { stopCastPolling(); }
  if (area === 'media') { loadLibraries(); loadFacets(); loadTracks(true); loadPlaylists(); loadRecent(); }
  if (area === 'play') { loadRecent(); }
  window.scrollTo(0, 0);
}
document.querySelectorAll('[data-area]').forEach(function (btn) {
  btn.addEventListener('click', function () { setArea(btn.getAttribute('data-area')); });
});
$('brandLink').addEventListener('click', function (e) { e.preventDefault(); if (state.user) setArea('play'); });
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
function showLogin() {
  state.user = null;
  $('userChip').hidden = true;
  $('logoutBtn').hidden = true;
  stopCastPolling();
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
}
function enterApp() {
  var u = state.user;
  $('userChip').hidden = false;
  $('userChip').textContent = u.username + (u.is_admin ? ' · admin' : '');
  $('logoutBtn').hidden = false;
  showOnly('appView');
  updateHelpStatus();
  setArea('play');
}
function updateHelpStatus() {
  var s = state.status || {};
  $('ffmpegStatus').textContent = s.ffmpeg
    ? 'Audio conversion (FFmpeg) is available on this server, so formats a speaker cannot play can be converted for it.'
    : 'Audio conversion (FFmpeg) was not found on this server, so a speaker that cannot play a file format may refuse it. Installing FFmpeg on the server enables conversion.';
  $('versionStatus').textContent = s.version ? ('KirraPlay Suite version ' + s.version + '.') : '';
}
function boot() {
  api('/api/status').then(function (status) {
    state.status = status;
    state.user = status.user || null;
    updateHelpStatus();
    if (!state.user) { showLogin(); }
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
function openFolderPicker(mode) {
  state.folder.mode = mode;
  $('folderNameInput').value = mode === 'wizard' ? 'Music' : '';
  $('folderModal').hidden = false;
  browseFolder('');
}
function closeFolderPicker() { $('folderModal').hidden = true; }
$('folderCloseBtn').addEventListener('click', closeFolderPicker);
$('folderModal').addEventListener('click', function (e) { if (e.target === $('folderModal')) closeFolderPicker(); });

function browseFolder(path) {
  $('folderList').innerHTML = '<p class="muted">Loading folders…</p>';
  api('/api/browse?path=' + encodeURIComponent(path || ''))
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
function chooseFolder(path, suggestedName) {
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
    api('/api/libraries', { method: 'POST', body: { name: name, path: path } })
      .then(function (lib) {
        toast('Folder “' + name + '” added. Scanning…');
        return loadLibraries().then(function () { return scanLibrary(lib.id); });
      })
      .catch(function (err) { toast(err.message, true); })
      .then(done);
  }
}

/* ---------- KirraPlay: in-app player ---------- */
var audio = $('audioEl');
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
      '<button type="button" class="btn small-btn" data-queue-remove="' + i + '" aria-label="Remove from queue">✕ Remove</button>' +
      '</div></div>';
  }).join('');
}
$('queueList').addEventListener('click', function (e) {
  var play = e.target.closest('[data-queue-play]');
  var remove = e.target.closest('[data-queue-remove]');
  if (play) playQueueIndex(Number(play.getAttribute('data-queue-play')), 0);
  if (remove) {
    var i = Number(remove.getAttribute('data-queue-remove'));
    var wasCurrent = i === state.queueIndex;
    state.queue.splice(i, 1);
    if (i < state.queueIndex) state.queueIndex -= 1;
    if (wasCurrent) { audio.pause(); audio.removeAttribute('src'); state.queueIndex = -1; setNowPlaying(null); }
    renderQueue();
  }
});
$('clearQueueBtn').addEventListener('click', function () {
  audio.pause(); audio.removeAttribute('src');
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
  updatePlayPauseBtn();
}
function updatePlayPauseBtn() {
  $('playPauseBtn').textContent = (!audio.paused && !audio.ended) ? '⏸' : '▶';
}
function queueTrack(track, playNow, resumeAt) {
  var item = { kind: 'track', title: track.title || 'Untitled', artist: track.artist || '', track: track, resumeAt: resumeAt || 0 };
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
  $('playerError').textContent = '';
  setNowPlaying(item);
  renderQueue();
  var seekTo = startAt || item.resumeAt || 0;
  var start = function (url) {
    audio.src = url;
    var onMeta = function () {
      audio.removeEventListener('loadedmetadata', onMeta);
      if (seekTo > 0 && isFinite(audio.duration) && seekTo < audio.duration - 2) audio.currentTime = seekTo;
    };
    audio.addEventListener('loadedmetadata', onMeta);
    audio.play().catch(function (err) {
      $('playerError').textContent = 'Playback was blocked or failed: ' + err.message + ' Tap ▶ to try again.';
      updatePlayPauseBtn();
    });
  };
  if (item.kind === 'track') {
    api('/api/tracks/' + encodeURIComponent(item.track.id) + '/stream-url', { method: 'POST', body: {} })
      .then(function (data) { start(data.url); })
      .catch(function (err) { $('playerError').textContent = err.message; toast(err.message, true); });
  } else {
    start(item.url);
  }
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
  if (audio.currentTime > 4) { audio.currentTime = 0; return; }
  var i = state.queueIndex - 1;
  if (i < 0) i = state.queue.length - 1;
  playQueueIndex(i, 0);
}
$('playPauseBtn').addEventListener('click', togglePlay);
function togglePlay() {
  if (!audio.src) {
    if (state.queue.length) playQueueIndex(state.queueIndex >= 0 ? state.queueIndex : 0, 0);
    else toast('Nothing to play yet — add a track from KirraMedia or open a file.');
    return;
  }
  if (audio.paused) audio.play().catch(function (err) { $('playerError').textContent = err.message; });
  else audio.pause();
}
$('nextBtn').addEventListener('click', function () { playNext(false); });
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
  if (isFinite(audio.duration) && audio.duration > 0) {
    audio.currentTime = (Number($('seekBar').value) / 1000) * audio.duration;
  }
});
$('volumeBar').addEventListener('input', function () {
  audio.volume = Number($('volumeBar').value) / 100;
  audio.muted = false;
  $('muteBtn').textContent = audio.volume === 0 ? '🔇' : '🔊';
});
$('muteBtn').addEventListener('click', toggleMute);
function toggleMute() {
  audio.muted = !audio.muted;
  $('muteBtn').textContent = audio.muted ? '🔇' : '🔊';
}
audio.volume = 0.9;
audio.addEventListener('play', updatePlayPauseBtn);
audio.addEventListener('pause', function () { updatePlayPauseBtn(); saveProgress(true); });
audio.addEventListener('timeupdate', function () {
  $('curTime').textContent = fmtTime(audio.currentTime);
  $('durTime').textContent = fmtTime(audio.duration);
  if (isFinite(audio.duration) && audio.duration > 0) {
    $('seekBar').value = String(Math.round((audio.currentTime / audio.duration) * 1000));
  }
  saveProgress(false);
});
audio.addEventListener('loadedmetadata', function () {
  $('durTime').textContent = fmtTime(audio.duration);
});
audio.addEventListener('ended', function () {
  saveProgress(true);
  if (state.repeat === 'one') { audio.currentTime = 0; audio.play(); return; }
  playNext(true);
  loadRecent();
});
audio.addEventListener('error', function () {
  if (!audio.src) return;
  var item = currentItem();
  // One honest retry: ask the server for a converted stream if available.
  if (item && item.kind === 'track' && state.triedTranscodeFor !== item.track.id) {
    state.triedTranscodeFor = item.track.id;
    api('/api/tracks/' + encodeURIComponent(item.track.id) + '/stream-url?transcode=1')
      .then(function (data) { audio.src = data.url; return audio.play(); })
      .catch(function () {
        $('playerError').textContent = 'This track could not be played in the browser' +
          (state.status && !state.status.ffmpeg ? ' and audio conversion (FFmpeg) is not available on the server.' : '.');
      });
  } else {
    $('playerError').textContent = 'Playback failed. The file or stream may be unavailable or in a format this browser cannot play.';
  }
  updatePlayPauseBtn();
});
function saveProgress(force) {
  var item = currentItem();
  if (!item || item.kind !== 'track' || !audio.src) return;
  var now = Date.now();
  if (!force && now - state.lastProgressSent < 10000) return;
  state.lastProgressSent = now;
  api('/api/progress', {
    method: 'POST',
    body: { track_id: item.track.id, position: audio.currentTime || 0, duration: isFinite(audio.duration) ? audio.duration : (item.track.duration || 0) }
  }).catch(function () { /* progress is best-effort; never interrupt playback */ });
}

/* local files + drag & drop + stream URL */
function addLocalFiles(files) {
  var added = 0;
  Array.prototype.forEach.call(files || [], function (file) {
    if (file.type && file.type.indexOf('audio') !== 0 && !/\.(mp3|flac|m4a|aac|ogg|opus|wav)$/i.test(file.name)) return;
    state.queue.push({
      kind: 'local',
      title: file.name.replace(/\.[^.]+$/, ''),
      artist: 'File on this device',
      url: URL.createObjectURL(file)
    });
    added += 1;
  });
  if (!added) { toast('No audio files found in that selection.', true); return; }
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
  else if (e.key === 'ArrowRight') { audio.currentTime = Math.min((audio.duration || 0), audio.currentTime + 10); }
  else if (e.key === 'ArrowLeft') { audio.currentTime = Math.max(0, audio.currentTime - 10); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); audio.volume = Math.min(1, audio.volume + 0.1); $('volumeBar').value = String(Math.round(audio.volume * 100)); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); audio.volume = Math.max(0, audio.volume - 0.1); $('volumeBar').value = String(Math.round(audio.volume * 100)); }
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
$('addLibraryBtn').addEventListener('click', function () {
  if (state.user && !state.user.is_admin) { toast('Only an admin can add music folders.', true); return; }
  openFolderPicker('library');
});
function loadLibraries() {
  return api('/api/libraries').then(function (libs) {
    state.libraries = Array.isArray(libs) ? libs : (libs.libraries || []);
    if (!state.libraries.length) {
      $('librariesList').innerHTML = '<p class="muted">No music folders yet. Tap “Add music folder…” and browse to where your music lives.</p>';
      return;
    }
    $('librariesList').innerHTML = state.libraries.map(function (lib) {
      return '<div class="library-row">' +
        '<div class="row space-between wrap"><strong>' + esc(lib.name) + '</strong>' +
        '<span class="badge">' + esc(lib.track_count == null ? 0 : lib.track_count) + ' tracks</span></div>' +
        '<div class="path">' + esc(lib.path) + '</div>' +
        '<div class="muted small">Last scan: ' + esc(fmtDate(lib.last_scan)) + '</div>' +
        '<div class="row wrap" style="margin-top:.5rem">' +
        '<button type="button" class="btn small-btn btn-primary" data-lib-scan="' + esc(lib.id) + '">Scan now</button>' +
        '<button type="button" class="btn small-btn btn-danger" data-lib-delete="' + esc(lib.id) + '" data-lib-name="' + esc(lib.name) + '">Remove folder</button></div>' +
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
  var del = e.target.closest('[data-lib-delete]');
  if (scan) scanLibrary(scan.getAttribute('data-lib-scan'));
  if (del) {
    var name = del.getAttribute('data-lib-name');
    if (!window.confirm('Remove folder “' + name + '” from KirraMedia? Your music files are not deleted.')) return;
    var done = busy(del, 'Removing…');
    api('/api/libraries/' + encodeURIComponent(del.getAttribute('data-lib-delete')), { method: 'DELETE' })
      .then(function () { toast('Folder removed. Your files were not deleted.'); loadLibraries(); loadTracks(true); loadFacets(); })
      .catch(function (err) { toast(err.message, true); })
      .then(done);
  }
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
    loadLibraries(); loadTracks(true); loadFacets();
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
  return '<div class="track-row"><div class="track-main">' +
    '<div class="track-title">' + esc(t.title || 'Untitled') + '</div>' +
    '<div class="track-sub">' + esc(trackSub(t)) + '</div></div>' +
    '<div class="track-actions">' +
    '<button type="button" class="btn small-btn btn-primary" data-track-play="' + esc(t.id) + '">▶ Play</button>' +
    '<button type="button" class="btn small-btn" data-track-queue="' + esc(t.id) + '">+ Queue</button>' +
    '<button type="button" class="btn small-btn" data-track-playlist="' + esc(t.id) + '">+ Playlist</button>' +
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
  params.set('sort', $('sortSelect').value);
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
$('refreshTracksBtn').addEventListener('click', function () { loadFacets(); loadTracks(true); loadLibraries(); });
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
$('castPlaylistBtn').addEventListener('click', function () {
  var p = state.openPlaylist;
  if (!p || !(p.tracks || []).length) { toast('This playlist has no tracks yet.', true); return; }
  openPlayOn(p.tracks.map(function (t) { return t.id; }), p.name);
});
$('deletePlaylistBtn').addEventListener('click', function () {
  var p = state.openPlaylist;
  if (!p || !window.confirm('Delete playlist “' + p.name + '”? Your music files are not deleted.')) return;
  api('/api/playlists/' + encodeURIComponent(p.id), { method: 'DELETE' })
    .then(function () { state.openPlaylist = null; renderPlaylistDetail(); loadPlaylists(); toast('Playlist deleted.'); })
    .catch(function (err) { toast(err.message, true); });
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
    renderRooms();
    return data;
  }).catch(function (err) {
    $('castStatus').textContent = 'Could not load rooms — ' + err.message + ' Tap Discover speakers to retry.';
    if (!quiet) $('roomsList').innerHTML = '<p class="error-text">' + esc(err.message) + '</p>';
  });
}
function renderRooms() {
  var rooms = state.rooms;
  $('noRooms').hidden = rooms.length > 0;
  $('diagnosticsList').innerHTML = state.diagnostics.map(function (d) {
    return '<li>' + esc(d) + '</li>';
  }).join('');
  if (!rooms.length) {
    $('roomsList').innerHTML = '';
    $('castStatus').textContent = 'No rooms yet — tap Discover speakers.';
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
    return '<article class="room-card">' +
      '<div class="row space-between wrap"><h2>' + esc(room.name || 'Speaker') + '</h2>' +
      '<span class="badge ' + (room.online ? 'ok' : 'off') + '">' + esc(roomStateLabel(room)) + '</span></div>' +
      '<p class="muted small">' + esc(room.model || 'Speaker') +
      (room.online ? '' : ' · last seen ' + esc(fmtDate(room.last_seen))) + '</p>' +
      (room.controlled_elsewhere
        ? '<div class="banner"><strong>Controlled elsewhere.</strong> Another app or device is controlling this room right now. ' +
          '<button type="button" class="btn small-btn btn-primary" data-room-takeover="' + esc(room.id) + '">Take over</button></div>'
        : '') +
      '<p>' + (np ? '<strong>' + esc(np.title || 'Playing') + '</strong>' + (np.artist ? '<br><span class="muted">' + esc(np.artist) + '</span>' : '')
                  : '<span class="muted">Nothing playing in this room.</span>') + '</p>' +
      '<div class="seek-row"><span>' + fmtTime(pos) + '</span>' +
      '<input type="range" min="0" max="1000" value="' + (dur > 0 ? Math.round((pos / dur) * 1000) : 0) + '" data-room-seek="' + esc(room.id) + '" data-duration="' + dur + '" aria-label="Seek in ' + esc(room.name || 'room') + '"' + (room.online && dur > 0 ? '' : ' disabled') + '>' +
      '<span>' + fmtTime(dur) + '</span></div>' +
      '<div class="row wrap">' +
      (playing
        ? '<button type="button" class="btn small-btn btn-primary" data-room-pause="' + esc(room.id) + '">⏸ Pause</button>'
        : '<button type="button" class="btn small-btn btn-primary" data-room-resume="' + esc(room.id) + '">▶ Resume</button>') +
      '<button type="button" class="btn small-btn" data-room-next="' + esc(room.id) + '">⏭ Next</button>' +
      '<button type="button" class="btn small-btn" data-room-stop="' + esc(room.id) + '">⏹ Stop</button>' +
      '<button type="button" class="btn small-btn" data-room-queue-toggle="' + esc(room.id) + '">Queue</button>' +
      '<button type="button" class="btn small-btn" data-room-rename="' + esc(room.id) + '" data-room-name="' + esc(room.name || '') + '">Rename</button>' +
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
function castAction(roomId, action, body, successMsg) {
  return api('/api/cast/rooms/' + encodeURIComponent(roomId) + '/' + action, { method: 'POST', body: body || {} })
    .then(function () { if (successMsg) toast(successMsg); return loadRooms(true); })
    .catch(function (err) { toast(err.message, true); });
}
function renderKirraRooms() {
  var box = $('kirraRoomsList');
  if (!box) return;
  var rooms = state.kirraRooms || [];
  if (!rooms.length) { box.innerHTML = '<p class="muted">No rooms of your own yet.</p>'; return; }
  box.innerHTML = rooms.map(function (room) {
    var members = room.members || [];
    var checks = (state.rooms || []).map(function (sp) {
      var on = members.indexOf(sp.id) !== -1;
      return '<label class="check-row"><input type="checkbox" data-kroom-member="' + room.id +
        '" value="' + esc(sp.id) + '"' + (on ? ' checked' : '') + '> ' + esc(sp.name) +
        (sp.online ? '' : ' <span class="muted">(offline)</span>') + '</label>';
    }).join('');
    return '<article class="room-card"><div class="row space-between wrap"><h3>' + esc(room.name) +
      '</h3><span class="badge ok">' + members.length + (members.length === 1 ? ' speaker' : ' speakers') + '</span></div>' +
      (checks || '<p class="muted small">Discover speakers first, then tick them into this room.</p>') +
      '<div class="row wrap">' +
      '<button type="button" class="btn small-btn btn-primary" data-kroom-play="' + room.id + '">▶ Group &amp; play current track</button>' +
      '<button type="button" class="btn small-btn" data-kroom-ungroup="' + room.id + '">Ungroup</button>' +
      '<button type="button" class="btn small-btn" data-kroom-rename="' + room.id + '" data-kroom-name="' + esc(room.name) + '">Rename room</button>' +
      '<button type="button" class="btn small-btn" data-kroom-delete="' + room.id + '">Delete room</button>' +
      '</div><div class="volume-row"><span aria-hidden="true">🔊</span>' +
      '<input type="range" min="0" max="100" value="40" data-kroom-volume="' + room.id +
      '" aria-label="Volume for ' + esc(room.name) + '"></div></article>';
  }).join('');
}
function kirraRoomAction(roomId, action, body, successMsg) {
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
  var map = [
    ['data-room-pause', 'pause', 'Paused.'],
    ['data-room-resume', 'resume', 'Playing.'],
    ['data-room-stop', 'stop', 'Stopped.'],
    ['data-room-next', 'next', 'Skipped to next track.'],
    ['data-room-takeover', 'takeover', 'You are now controlling this room.']
  ];
  for (var k = 0; k < map.length; k++) {
    var btn = e.target.closest('[' + map[k][0] + ']');
    if (btn) { castAction(btn.getAttribute(map[k][0]), map[k][1], {}, map[k][2]); return; }
  }
  var ren = e.target.closest('[data-room-rename]');
  if (ren) {
    var newName = window.prompt('Speaker / room name', ren.getAttribute('data-room-name') || '');
    if (newName && newName.trim()) {
      api('/api/cast/rooms/' + encodeURIComponent(ren.getAttribute('data-room-rename')) + '/rename',
        { method: 'POST', body: { name: newName.trim() } })
        .then(function (data) {
          toast(data.speaker_updated ? 'Renamed on the speaker itself.' : 'Renamed in KirraCast.');
          loadRooms(true);
        }).catch(function (err) { toast(err.message, true); });
    }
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
    if (cb) kirraRoomAction(cb.getAttribute('data-kroom-member'), 'members',
      { device_id: cb.value, add: cb.checked },
      cb.checked ? 'Speaker added to the room.' : 'Speaker removed from the room.');
  });
  krList.addEventListener('click', function (e) {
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
    var ung = e.target.closest('[data-kroom-ungroup]');
    if (ung) { kirraRoomAction(ung.getAttribute('data-kroom-ungroup'), 'ungroup', {}, 'Speakers ungrouped.'); return; }
    var ren = e.target.closest('[data-kroom-rename]');
    if (ren) {
      var name = window.prompt('Room name', ren.getAttribute('data-kroom-name') || '');
      if (name && name.trim()) kirraRoomAction(ren.getAttribute('data-kroom-rename'), 'rename', { name: name.trim() }, 'Room renamed.');
      return;
    }
    var del = e.target.closest('[data-kroom-delete]');
    if (del && window.confirm('Delete this room? The speakers themselves are not touched.')) {
      kirraRoomAction(del.getAttribute('data-kroom-delete'), 'delete', {}, 'Room deleted.');
    }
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
$('discoverBtn').addEventListener('click', function () {
  var done = busy($('discoverBtn'), 'Discovering…');
  $('castStatus').textContent = 'Looking for speakers on your network… this can take a few seconds.';
  api('/api/cast/discover', { method: 'POST', body: {} })
    .then(function (data) {
      return loadRooms().then(function () {
        var found = data && data.found != null ? data.found : state.rooms.length;
        toast(found ? ('Found ' + found + (found === 1 ? ' speaker.' : ' speakers.'))
                    : 'No speakers found. Work through the checklist below, or add one by address.', !found);
      });
    })
    .catch(function (err) { toast(err.message, true); $('castStatus').textContent = ''; })
    .then(done);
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
      toast('Speaker added.');
      return loadRooms();
    })
    .catch(function (err) { toast('Could not add that speaker: ' + err.message + ' Check the address and that it is on the same network.', true); })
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
  state.playOn = { trackIds: trackIds, title: title, startIndex: startIndex || 0 };
  $('playOnTitle').textContent = 'Play on…';
  $('playOnSubtitle').textContent = title;
  $('playOnModal').hidden = false;
  $('playOnList').innerHTML = '<p class="muted">Loading rooms…</p>';
  loadRooms(true).then(function () {
    if (!state.rooms.length) {
      $('playOnList').innerHTML = '<p class="muted">No speakers found yet.</p>' +
        '<button type="button" class="btn btn-primary" id="playOnGoCast">Open KirraCast to discover speakers</button>';
      $('playOnGoCast').addEventListener('click', function () {
        $('playOnModal').hidden = true;
        setArea('cast');
      });
      return;
    }
    var single = trackIds.length === 1;
    $('playOnList').innerHTML = state.rooms.map(function (room) {
      return '<div class="track-row"><div class="track-main">' +
        '<div class="track-title">' + esc(room.name || 'Speaker') + '</div>' +
        '<div class="track-sub">' + esc(room.model || '') + ' · ' + esc(roomStateLabel(room)) + '</div></div>' +
        '<div class="track-actions">' +
        '<button type="button" class="btn small-btn btn-primary" data-playon-now="' + esc(room.id) + '">▶ Play here</button>' +
        (single ? '<button type="button" class="btn small-btn" data-playon-next="' + esc(room.id) + '">Play next</button>' +
                  '<button type="button" class="btn small-btn" data-playon-append="' + esc(room.id) + '">Add to end</button>' : '') +
        '</div></div>';
    }).join('');
  });
}
$('playOnClose').addEventListener('click', function () { $('playOnModal').hidden = true; });
$('playOnModal').addEventListener('click', function (e) { if (e.target === $('playOnModal')) $('playOnModal').hidden = true; });
$('playOnList').addEventListener('click', function (e) {
  if (!state.playOn) return;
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

renderQueue();
boot();
