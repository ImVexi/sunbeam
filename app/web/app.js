// WCAG 2.1 relative luminance and contrast. Filled status buttons used to hard-code white
// text: on the dark theme's pastel warn/good/bad that is 1.6-2.5:1, unreadable. Pick the
// foreground that actually contrasts with whatever the active theme supplies.
function _srgbChannel(value) {
  const c = value / 255;
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

function relativeLuminance(hex) {
  const value = String(hex || '').trim().replace('#', '');
  if (!/^[0-9a-f]{6}$/i.test(value.slice(0, 6))) return 0;
  const r = parseInt(value.slice(0, 2), 16);
  const g = parseInt(value.slice(2, 4), 16);
  const b = parseInt(value.slice(4, 6), 16);
  return 0.2126 * _srgbChannel(r) + 0.7152 * _srgbChannel(g) + 0.0722 * _srgbChannel(b);
}

function contrastRatio(a, b) {
  const first = relativeLuminance(a);
  const second = relativeLuminance(b);
  const lighter = Math.max(first, second);
  const darker = Math.min(first, second);
  return (lighter + 0.05) / (darker + 0.05);
}

// Near-black rather than pure black: it matches the theme's accentText and is still
// >7:1 on every status colour in both built-in palettes.
function readableOn(background) {
  return contrastRatio(background, '#ffffff') >= contrastRatio(background, '#0f1115')
    ? '#ffffff' : '#0f1115';
}

const app = {
  token: localStorage.getItem('ib_session') || null,
  ws: null,
  wsReconnectAttempts: 0,
  wsReconnectMaxAttempts: 10,
  wsReconnectDelay: 1000,
  state: null,
  currentPage: 'overview',
  pendingCommand: null,
  disruptiveCommands: new Set(['stream.stop', 'display.mode', 'sunshine.restart', 'revoke', 'network.hotspot_mode']),
  speedTestRunning: false,
  backendFailures: 0,

  async init() {
    this.setupEventListeners();
    await this.checkAuth();
    if (!this.token && await this.tryAutoPair()) {
      // fall through: the session now exists
    }
    if (!this.token) {
      this.showAuthWall();
    } else {
      this.showApp();
      this.activatePage(this.currentPage);
      await this.loadState();
      this.connectWebSocket();

      // Automatic updates: on resume, on load, and every few minutes while it sits open.
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
          this.checkForUpdates('resume');
          // Resume live refresh if on telemetry page
          if (this.currentPage === 'telemetry') {
            this.startLiveRefresh();
          }
          if (this.currentPage === 'network') {
            this.startNetworkLive();
          }
        } else {
          // Pause polling when the tab is hidden to save bandwidth and battery
          this.stopLiveRefresh();
          this.stopNetworkLive();
        }
      });
      window.addEventListener('focus', () => this.checkForUpdates('focus'));
      setInterval(() => this.checkForUpdates('timer'), 120000);
      this.checkForUpdates('init');
    }
  },

  setupEventListeners() {
    // Navigation
    // Only the nav links navigate. A bare [data-page] selector also matched the page
    // <section> elements, so every tap inside a page re-navigated and swallowed the
    // default action — which is why <details> refused to open on touch.
    document.querySelectorAll('.nav-link[data-page]').forEach(el => {
      el.addEventListener('click', e => {
        e.preventDefault();
        this.navigateTo(el.dataset.page);
      });
    });

    // Sidebar toggle
    document.getElementById('nav-toggle').addEventListener('click', () => {
      const sidebar = document.getElementById('sidebar');
      const isOpen = sidebar.classList.contains('open');
      sidebar.classList.toggle('open');
      document.getElementById('nav-toggle').setAttribute('aria-expanded', !isOpen);
    });

    // Backend unreachable banner
    const retryButton = document.getElementById('backend-retry');
    if (retryButton) retryButton.addEventListener('click', () => this.retryBackend());

    // Auth form
    document.getElementById('auth-form').addEventListener('submit', e => this.handleAuth(e));

    // Pairing form

    // Stream toggle
    document.getElementById('btn-stream-toggle').addEventListener('click', async () => {
      const isLive = this.state?.status?.stream_live;
      const cmd = isLive ? 'stream.stop' : 'stream.start';
      await this.sendCommand(cmd, {});
    });

    // Display mode
    document.getElementById('display-mode-segmented').addEventListener('click', e => {
      if (e.target.classList.contains('segmented-btn')) {
        const mode = e.target.dataset.value;
        this.sendCommand('display.mode', { mode });
      }
    });

    // Display target
    document.getElementById('display-target-select').addEventListener('change', e => {
      if (e.target.value) {
        this.sendCommand('display.target', { target: e.target.value });
      }
    });

    // Display resolution
    document.getElementById('display-resolution-select').addEventListener('change', e => {
      if (e.target.value) {
        this.sendCommand('display.resolution', { resolution: e.target.value });
      }
    });


    // Copy PIN
    document.getElementById('btn-copy-pin').addEventListener('click', () => {
      const code = document.getElementById('pin-code').textContent;
      if (code !== '—') {
        navigator.clipboard.writeText(code).then(() => {
          this.showToast('PIN copied to clipboard', 'success');
        });
      }
    });

    // Telemetry target
    document.getElementById('telemetry-target-segmented').addEventListener('click', e => {
      if (e.target.classList.contains('segmented-btn')) {
        const target = e.target.dataset.value;
        this.sendCommand('telemetry.target', { target });
      }
    });

    // Export telemetry
    const autoPair = document.getElementById('toggle-auto-pair');
    if (autoPair) {
      autoPair.addEventListener('click', () => {
        const want = !autoPair.classList.contains('active');
        autoPair.classList.toggle('active', want);
        this.sendCommand('pairing.auto', { enabled: want });
      });
    }
    const saveCreds = document.getElementById('btn-save-sunshine-creds');
    if (saveCreds) {
      saveCreds.addEventListener('click', async () => {
        const user = document.getElementById('sunshine-user').value.trim() || 'admin';
        const pass = document.getElementById('sunshine-pass').value;
        if (!pass) {
          this.showToast('Enter the Sunshine web password', 'error');
          return;
        }
        const result = await this.sendCommand('pairing.credentials', { username: user, password: pass });
        const probe = result?.probe;
        document.getElementById('pairing-status').textContent = probe?.ok
          ? 'Credentials work. Trusted clients will be approved automatically.'
          : `Could not authenticate: ${probe?.error || 'unknown error'}`;
        document.getElementById('sunshine-pass').value = '';
      });
    }
    const approveBanner = document.getElementById('btn-pair-request-approve');
    if (approveBanner) {
      approveBanner.addEventListener('click', async () => {
        const field = document.getElementById('pair-request-pin');
        const pin = field.value.trim();
        if (!pin) {
          field.focus();
          return;
        }
        const waiting = (this.state?.pairing?.pending || [])[0];
        const result = await this.sendCommand('pairing.pin', { pin, name: waiting?.name || '' });
        this.showToast(result?.ok ? 'Client approved' : `Not approved: ${result?.error || 'unknown'}`,
                       result?.ok ? 'success' : 'error');
        field.value = '';
      });
    }

    const clearSession = document.getElementById('btn-pair-request-clear');
    if (clearSession) {
      clearSession.addEventListener('click', async () => {
        const result = await this.sendCommand('pairing.clear', {});
        this.showToast(result?.ok ? 'Session cleared — tap Connect on the iPad again'
                                  : `Could not clear: ${result?.error || 'unknown'}`,
                       result?.ok ? 'success' : 'error');
      });
    }

    const submitPin = document.getElementById('btn-submit-pin');
    if (submitPin) {
      submitPin.addEventListener('click', async () => {
        const pin = document.getElementById('manual-pin').value.trim();
        if (!pin) return;
        const result = await this.sendCommand('pairing.pin', { pin });
        this.showToast(result?.ok ? 'Client approved' : `Not approved: ${result?.error || 'unknown'}`, result?.ok ? 'success' : 'error');
        document.getElementById('manual-pin').value = '';
      });
    }

    const touchToggle = document.getElementById('toggle-touch-profile');
    if (touchToggle) {
      touchToggle.addEventListener('click', () => {
        const want = !touchToggle.classList.contains('active');
        touchToggle.classList.toggle('active', want);
        this.sendCommand('touch.toggle', { enabled: want });
      });
    }
    const touchRestore = document.getElementById('btn-touch-restore');
    if (touchRestore) {
      touchRestore.addEventListener('click', async () => {
        touchRestore.disabled = true;
        await this.sendCommand('touch.restore', {});
        touchRestore.disabled = false;
      });
    }
    const touchKeyboard = document.getElementById('btn-touch-keyboard');
    if (touchKeyboard) {
      touchKeyboard.addEventListener('click', () => this.sendCommand('touch.keyboard', {}));
    }

    const ipadLog = document.getElementById('btn-ipad-log');
    if (ipadLog) {
      ipadLog.addEventListener('click', async () => {
        ipadLog.disabled = true;
        try {
          const res = await fetch('/api/ipad/log?lines=80', {
            headers: { 'Authorization': `Bearer ${this.token}` }
          });
          const data = await res.json();
          const pre = document.getElementById('ipad-log');
          pre.textContent = data.lines?.length
            ? data.lines.join('\n')
            : (data.error || 'No log lines came back.');
        } catch (error) {
          document.getElementById('ipad-log').textContent = 'Could not read the device log.';
        } finally {
          ipadLog.disabled = false;
        }
      });
    }

    const ipadRefresh = document.getElementById('btn-ipad-refresh');
    if (ipadRefresh) {
      ipadRefresh.addEventListener('click', async () => {
        ipadRefresh.disabled = true;
        // Re-arm when the command actually returns. A timer re-enables the button
        // while the work is still running, and the second tap sends it twice.
        try {
          await this.sendCommand('apple.refresh', {});
        } finally {
          ipadRefresh.disabled = false;
        }
      });
    }

    document.getElementById('btn-export-telemetry').addEventListener('click', () => {
      this.sendCommand('telemetry.export', {});
    });

    // Restart sunshine
    document.getElementById('btn-restart-sunshine').addEventListener('click', () => {
      this.confirmAction('Restart Sunshine?', 'This will interrupt the stream.', 'sunshine.restart', {});
    });

    // Disconnect button
    document.getElementById('btn-disconnect').addEventListener('click', () => {
      this.confirmAction('Disconnect?', 'This device will need to pair again.', 'disconnect', {});
    });

    // Restart service (from settings)
    document.getElementById('btn-restart-service').addEventListener('click', () => {
      this.confirmAction('Restart Sunshine?', 'This will interrupt the stream.', 'sunshine.restart', {});
    });

    // Speed test
    const speedTestBtn = document.getElementById('btn-speed-test');
    if (speedTestBtn) {
      speedTestBtn.addEventListener('click', () => this.startSpeedTest());
    }
    this.initSpeedCard();

    // Reload the client files without deleting the home-screen shortcut.
    const reloadBtn = document.getElementById('btn-reload-app');
    if (reloadBtn) {
      reloadBtn.addEventListener('click', () => this.reloadClient(reloadBtn));
    }

    // Network card (hotspot modes and settings)
    this.initNetworkCard();

    // Uplink manager
    this.initUplinkCard();

    const prune = document.getElementById('btn-prune-clients');
    if (prune) {
      prune.addEventListener('click', async () => {
        const res = await fetch('/api/clients/prune', {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${this.token}`, 'Content-Type': 'application/json' },
          body: JSON.stringify({ max_age: 86400 })
        });
        if (res.ok) {
          const data = await res.json();
          this.showToast(data.removed
            ? `Forgot ${data.removed} stale device${data.removed === 1 ? '' : 's'}`
            : 'No stale devices to forget', 'success');
          this.loadPairingPage(true);
        } else {
          this.showToast('Could not clear devices', 'error');
        }
      });
    }

    // Modal actions
    document.getElementById('modal-cancel').addEventListener('click', () => this.hideModal());
    document.getElementById('modal-confirm').addEventListener('click', () => this.confirmModal());
    document.getElementById('modal-overlay').addEventListener('click', () => this.hideModal());
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !document.getElementById('modal').classList.contains('hidden')) {
        this.hideModal();
      }
    });
  },

  async reloadClient(button) {
    const status = document.getElementById('reload-status');
    const say = text => { if (status) status.textContent = text; };
    if (button) button.disabled = true;

    try {
      say('Checking the server…');
      // A reload into an unreachable server leaves the tablet on an error page; check first.
      const probe = await fetch('/api/state', {
        headers: { 'Authorization': `Bearer ${this.token}` },
        cache: 'no-store'
      });
      if (probe.status === 401) {
        say('This device is no longer paired. Pair it again.');
        return;
      }
      if (!probe.ok) {
        say(`Server answered HTTP ${probe.status}. Nothing to load.`);
        return;
      }

      say('Clearing cached copies…');
      if ('caches' in window) {
        const names = await caches.keys();
        await Promise.all(names.map(name => caches.delete(name)));
      }
      if ('serviceWorker' in navigator) {
        const registrations = await navigator.serviceWorker.getRegistrations();
        await Promise.all(registrations.map(r => r.unregister()));
      }

      say('Reloading…');
      const served = (this.state?.app?.build) || '';
      try { sessionStorage.setItem('ib_reload_pending', served); } catch (e) {}
      // The query string defeats any cache that ignored our headers.
      const url = new URL(window.location.href);
      url.searchParams.set('v', Date.now().toString());
      window.location.replace(url.toString());
    } catch (err) {
      console.error('Reload failed:', err);
      say('Could not reach the server. The app was not reloaded.');
      if (button) button.disabled = false;
    }
  },

  async tryAutoPair() {
    // A cable or the app's own hotspot is possession: pair without a code.
    try {
      const res = await fetch('/api/pair/auto', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: '' })
      });
      if (!res.ok) return false;
      const data = await res.json();
      if (!data.token) return false;
      this.token = data.token;
      localStorage.setItem('ib_session', data.token);
      this.showToast(`Paired automatically over ${data.link}`, 'success');
      return true;
    } catch (err) {
      return false;
    }
  },

  async checkAuth() {
    if (!this.token) return;
    try {
      const res = await fetch('/api/state', {
        headers: { 'Authorization': `Bearer ${this.token}` }
      });
      if (res.status === 401) {
        this.token = null;
        localStorage.removeItem('ib_session');
      }
    } catch (e) {
      console.error('Auth check failed:', e);
    }
  },

  showAuthWall() {
    document.getElementById('auth-wall').classList.remove('hidden');
    document.getElementById('app').classList.add('hidden');
  },

  showApp() {
    document.getElementById('auth-wall').classList.add('hidden');
    document.getElementById('app').classList.remove('hidden');
  },

  setBackendBanner(visible) {
    const banner = document.getElementById('backend-banner');
    if (banner) banner.hidden = !visible;
  },

  noteBackendFailure(immediate = false) {
    this.backendFailures += 1;
    // A single dropped poll is normal on Wi-Fi; only two in a row (or a failed load)
    // mean the backend is actually unreachable.
    if (immediate || this.backendFailures >= 2) this.setBackendBanner(true);
  },

  noteBackendSuccess() {
    this.backendFailures = 0;
    this.setBackendBanner(false);
  },

  async retryBackend() {
    const btn = document.getElementById('backend-retry');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Retrying…';
    }
    this.wsReconnectAttempts = 0;
    await this.loadState();
    if (this.token && (!this.ws || this.ws.readyState > 1)) {
      this.connectWebSocket();
    }
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Retry';
    }
  },

  async handleAuth(e) {
    e.preventDefault();
    const code = document.getElementById('auth-code').value.trim();
    const name = document.getElementById('auth-name').value.trim();

    if (!code || !name) return;

    try {
      const res = await fetch('/api/pair', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code, name })
      });

      const data = await res.json();
      if (data.ok) {
        this.token = data.token;
        localStorage.setItem('ib_session', this.token);
        this.showApp();
        // No page carries `active` in the markup, so without this the first paint
        // after pairing is a blank content area until the user clicks the sidebar.
        this.activatePage(this.currentPage);
        await this.loadState();
        this.connectWebSocket();
      } else {
        this.showAuthError(data.error || 'Pairing failed');
      }
    } catch (err) {
      this.showAuthError('Connection error');
    }
  },

  showAuthError(msg) {
    const el = document.getElementById('auth-error');
    el.textContent = msg;
    el.classList.remove('hidden');
    setTimeout(() => el.classList.add('hidden'), 5000);
  },

  toast(message, ms = 4000) {
    let el = document.getElementById('app-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'app-toast';
      el.className = 'toast';
      document.body.appendChild(el);
    }
    el.textContent = message;
    el.classList.add('show');
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => el.classList.remove('show'), ms);
  },

  async checkForUpdates(reason) {
    if (!this.token || document.visibilityState !== 'visible') return;
    if (this.updateCheckBusy) return;
    // A failed reload must not become a reload loop; one attempt per half minute.
    if (Date.now() - (this.lastAutoReload || 0) < 30000) return;
    this.updateCheckBusy = true;
    try {
      const res = await fetch('/api/state', {
        headers: { 'Authorization': `Bearer ${this.token}` },
        cache: 'no-store'
      });
      if (!res.ok) return;
      const state = await res.json();
      const served = state.app?.build;
      const running = localStorage.getItem('ib_running');
      if (served && running && served !== running) {
        this.lastAutoReload = Date.now();
        localStorage.setItem('ib_running', served);
        this.toast(`Updating to ${served}…`);
        await this.reloadClient(null);
      }
    } catch (err) {
      // Offline or mid-reconnect: the next check will try again.
    } finally {
      this.updateCheckBusy = false;
    }
  },

  // Polling is a chain of timeouts rather than a fixed interval: a slow snapshot must not
  // stack requests, and a failing backend should be asked less often, not twice a second.
  // 2 s is the floor — the websocket already pushes state after commands, so this poll only
  // covers telemetry values that change without one.
  liveInterval: 2000,
  liveMaxBackoff: 30000,
  networkInterval: 2000,

  startLiveRefresh() {
    if (this.liveActive) {
      // Returning from hidden: resume the chain without resetting the backoff.
      if (!this.liveTimer && document.visibilityState === 'visible') {
        this.scheduleLiveRefresh(0);
      }
      return;
    }
    this.liveActive = true;
    this.liveBackoff = 0;
    if (document.visibilityState === 'visible') this.scheduleLiveRefresh(0);
  },

  stopLiveRefresh() {
    this.liveActive = false;
    if (this.liveTimer) {
      clearTimeout(this.liveTimer);
      this.liveTimer = null;
    }
  },

  scheduleLiveRefresh(delay) {
    if (!this.liveActive) return;
    if (this.liveTimer) clearTimeout(this.liveTimer);
    this.liveTimer = setTimeout(() => this.refreshLive(), delay);
  },

  async refreshLive() {
    this.liveTimer = null;
    if (!this.liveActive || this.currentPage !== 'telemetry' || !this.token
        || document.visibilityState !== 'visible') {
      return;   // paused; visibilitychange starts the chain again on return
    }
    if (this.liveBusy) {   // never queue requests behind a slow one
      this.scheduleLiveRefresh(this.liveInterval);
      return;
    }
    this.liveBusy = true;
    let ok = false;
    try {
      const res = await fetch('/api/state', {
        headers: { 'Authorization': `Bearer ${this.token}` },
        cache: 'no-store'
      });
      if (res.ok) {
        this.state = await res.json();
        ok = true;
        this.liveBackoff = 0;
        this.noteBackendSuccess();
        this.loadTelemetryPage();
      } else {
        this.noteBackendFailure();
      }
    } catch (err) {
      // Transient failures are expected on a flaky link; retry with backoff below.
      this.noteBackendFailure();
    } finally {
      this.liveBusy = false;
    }
    if (!ok) {
      this.liveBackoff = Math.min(
        (this.liveBackoff || this.liveInterval) * 2, this.liveMaxBackoff);
    }
    this.scheduleLiveRefresh(ok ? this.liveInterval : this.liveBackoff);
  },

  activatePage(page) {
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.getElementById(`page-${page}`).classList.add('active');

    document.querySelectorAll('[data-page]').forEach(el => {
      el.classList.toggle('active', el.dataset.page === page);
    });

    document.getElementById('page-title').textContent = this.capitalize(page);

    if (page === 'telemetry') {
      this.startLiveRefresh();
      this.checkForUpdates('page');
    } else {
      this.stopLiveRefresh();
    }

    if (page === 'network') {
      this.startNetworkLive();
    } else {
      this.stopNetworkLive();
    }

    if (page === 'pairing') {
      // Fetch once on entry: the PIN and the client list are not in the state push.
      this.loadPairingPage(true);
    }
  },

  navigateTo(page) {
    if (this.currentPage === page) return;

    this.activatePage(page);
    this.currentPage = page;

    // Close sidebar on mobile
    if (window.innerWidth <= 900) {
      document.getElementById('sidebar').classList.remove('open');
      document.getElementById('nav-toggle').setAttribute('aria-expanded', 'false');
    }

    // Update tab bar
    if (window.innerWidth <= 700) {
      document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.page === page);
      });
    }
  },

  async loadState() {
    try {
      const res = await fetch('/api/state', {
        headers: { 'Authorization': `Bearer ${this.token}` }
      });

      if (res.status === 401) {
        this.token = null;
        localStorage.removeItem('ib_session');
        this.showAuthWall();
        return;
      }

      this.state = await res.json();
      this.noteBackendSuccess();
      this.applyState();
      return true;
    } catch (err) {
      console.error('Failed to load state:', err);
      this.noteBackendFailure(true);
      this.showToast(`Connection error: ${err.message || 'cannot reach Sunbeam'}`, 'error');
      return false;
    }
  },

  applyState() {
    if (!this.state) return;

    // Apply theme
    const theme = this.state.theme?.active;
    if (theme) {
      Object.entries({
        '--radius': `${theme.radius}px`,
        '--bg': theme.bg,
        '--surface': theme.surface,
        '--surface-alt': theme.surfaceAlt,
        '--surface-hover': theme.surfaceHover,
        '--border': theme.border,
        '--border-strong': theme.borderStrong,
        '--text': theme.text,
        '--text-dim': theme.textDim,
        '--text-faint': theme.textFaint,
        '--accent': theme.accent,
        '--accent-text': theme.accentText,
        '--good': theme.good,
        '--warn': theme.warn,
        '--bad': theme.bad,
        '--good-text': readableOn(theme.good),
        '--warn-text': readableOn(theme.warn),
        '--bad-text': readableOn(theme.bad),
        '--shadow': theme.shadow
      }).forEach(([key, val]) => {
        document.documentElement.style.setProperty(key, val);
      });

      // Update theme-color meta tag for browser chrome
      document.getElementById('theme-color-meta').setAttribute('content', theme.accent);
    }

    // Update all pages
    this.loadOverviewPage();
    this.loadDisplayPage();
    this.loadStreamingPage();
    this.loadPairingPage();
    this.loadInputPage();
    this.renderNetworkPage();
    this.renderUplinkStatus();
    this.loadTelemetryPage();
    this.loadIpadPage();
    this.loadTouchState();
    this.loadSettingsPage();
  },

  loadOverviewPage() {
    const s = this.state;
    if (!s) return;

    document.getElementById('status-app-name').textContent = s.app?.name || '—';
    document.getElementById('status-app-version').textContent = s.app?.version || '—';
    document.getElementById('status-app-host').textContent = s.app?.host || '—';
    const sunshineEl = document.getElementById('status-sunshine');
    if (sunshineEl) sunshineEl.textContent = this.capitalize(s.status?.sunshine || 'unknown');
    document.getElementById('status-stream-live').textContent = s.status?.stream_live ? 'Live' : 'Stopped';
    document.getElementById('status-display-mode').textContent = this.modeLabel(s.display?.mode);
    document.getElementById('status-resolution').textContent = s.display?.resolution || '—';

    // Stream button
    const btn = document.getElementById('btn-stream-toggle');
    btn.dataset.command = s.status?.stream_live ? 'stream.stop' : 'stream.start';
    btn.textContent = s.status?.stream_live ? '⏹ Stop Stream' : '▶ Start Stream';
    btn.classList.toggle('btn-primary', !s.status?.stream_live);
    btn.classList.toggle('btn-warn', s.status?.stream_live);

    // Warnings
    const warnings = s.status?.warnings || [];
    const card = document.getElementById('warnings-card');
    if (warnings.length > 0) {
      card.style.display = 'block';
      const list = document.getElementById('warnings-list');
      list.innerHTML = '';
      warnings.forEach(w => {
        const li = document.createElement('li');
        li.className = 'list-item warning';
        li.textContent = w;
        list.appendChild(li);
      });
    } else {
      card.style.display = 'none';
    }

    // The path to the client is chosen automatically; the Network page reports it.
  },

  loadDisplayPage() {
    const s = this.state;
    if (!s) return;
    const display = s.display || {};

    // Mode segmented, plus what the chosen mode actually means.
    const mode = display.mode || 'idle';
    document.querySelectorAll('#display-mode-segmented .segmented-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.value === mode);
      // No stream means no virtual screen to arrange; the buttons would do nothing.
      btn.disabled = mode === 'idle';
    });
    const modeNotes = {
      only: 'The laptop panel switches off. The iPad is the only screen, and therefore the primary one.',
      extended: 'The laptop panel stays primary on the left, the iPad extends to its right.',
    };
    document.getElementById('display-mode-note').textContent = modeNotes[mode]
      || 'No stream is running, so the laptop panel is on its own.';
    // KDE pins the internal panel to the origin and refuses both a priority swap and a
    // negative position (verified against KWin 6), so "iPad primary, laptop beside it"
    // is not on offer. Say it once, plainly, instead of letting it look broken.
    document.getElementById('display-mode-limit').textContent =
      mode === 'extended'
        ? 'KWin keeps the laptop panel as the primary screen while it is on, so the iPad can only sit to its right.'
        : '';

    // What size is in force, and who asked for it.
    const presets = display.presets || display.resolutions || [];
    const size = display.resolution || '';
    const current = display.current || '';
    const presetForCurrent = presets.find(p => p.name === current || (p.size && p.size === size));
    document.getElementById('display-size').textContent = size || '—';
    this.initSessionCard();
    const outputEl = document.getElementById('session-output');
    if (outputEl) outputEl.textContent = (display.live || '').trim() || 'none';
    const modeWords = { idle: 'No stream', only: 'iPad only', extended: 'Both' };
    document.getElementById('display-mode-value').textContent =
      modeWords[mode] || (mode.charAt(0).toUpperCase() + mode.slice(1));
    document.getElementById('display-size-source').textContent =
      display.manual ? (presetForCurrent?.label || 'Fixed preset')
                     : 'The connected device';

    // Resolution select: values are preset names, never the objects themselves.
    const resSel = document.getElementById('display-resolution-select');
    resSel.innerHTML = presets.map(p => {
      const label = p.name === 'client' ? 'Match the connected device' : p.label;
      const selected = (p.name === 'client' && !display.manual) || p.name === current;
      return `<option value="${this.escapeHtml(p.name)}" ${selected ? 'selected' : ''}>${this.escapeHtml(label)}</option>`;
    }).join('');
    document.getElementById('display-resolution-note').textContent = display.manual
      ? `Pinned to ${size}. The client's own size is ignored until you pick "Match the connected device".`
      : `Following the client: it asked for ${size || 'a size'} and the virtual screen was built at that size.`;

    // Panel target: only meaningful when something else is plugged in.
    const targets = display.targets || [];
    const target = display.target || '';
    const targetSel = document.getElementById('display-target-select');
    // Targets arrive as objects (name + label); a bare string is still tolerated.
    targetSel.innerHTML = targets.map(t => {
      const name = typeof t === 'string' ? t : (t.name || '');
      const label = typeof t === 'string' ? t : (t.label || t.name || '');
      return `<option value="${this.escapeHtml(name)}" ${name === target ? 'selected' : ''}>${this.escapeHtml(label)}</option>`;
    }).join('');
    // No outputs means nothing to choose. Hiding the empty picker is cleaner than
    // disabling a box that will never have content.
    const hasTargets = targets.length > 0 && mode !== 'idle';
    targetSel.hidden = !hasTargets;
    document.getElementById('display-target-label').hidden = !hasTargets;
    targetSel.disabled = !hasTargets;
    document.getElementById('display-target-note').textContent = mode === 'idle'
      ? 'Nothing to switch off until a stream is running.'
      : (display.note || (hasTargets ? '"iPad only" switches it off; "Both" leaves it on.' : ''));

    // Profile
    document.getElementById('display-profile-current').textContent = s.profiles?.current || '—';
  },

  loadStreamingPage() {
    const s = this.state;
    if (!s || !s.sunshine?.rows) return;

    // Restart banner
    const banner = document.getElementById('restart-banner');
    banner.style.display = s.sunshine?.restart_pending ? 'block' : 'none';

    // Group fields by group
    const grouped = {};
    s.sunshine.rows.forEach(row => {
      if (!grouped[row.group]) grouped[row.group] = [];
      grouped[row.group].push(row);
    });

    const form = document.getElementById('sunshine-form');
    form.innerHTML = '';

    Object.entries(grouped).forEach(([group, rows]) => {
      const section = document.createElement('div');
      section.className = 'card';
      section.innerHTML = `<h3>${this.capitalize(group)}</h3>`;

      rows.forEach(row => {
        const field = this.renderSunshineField(row);
        section.appendChild(field);
      });

      form.appendChild(section);
    });
  },

  renderSunshineField(row) {
    const container = document.createElement('div');
    container.className = 'form-row';
    container.id = `sun-field-${row.key}`;

    let input;
    if (row.kind === 'toggle') {
      const label = document.createElement('label');
      label.className = 'toggle';
      label.innerHTML = `
        <span class="toggle-label">${row.label}</span>
        <button type="button" class="toggle-switch ${row.value ? 'active' : ''}" 
                data-key="${row.key}" aria-label="${row.label}"></button>
      `;
      label.querySelector('.toggle-switch').addEventListener('click', e => {
        e.preventDefault();
        this.saveSunshineField(row.key, !row.value);
        e.target.classList.toggle('active');
      });
      container.appendChild(label);
    } else if (row.kind === 'choice') {
      const label = document.createElement('label');
      label.textContent = row.label;
      const select = document.createElement('select');
      select.className = 'select-input';
      select.innerHTML = (row.options || []).map(opt =>
        `<option value="${opt}" ${opt === row.value ? 'selected' : ''}>${opt}</option>`
      ).join('');
      select.addEventListener('change', e => this.saveSunshineField(row.key, e.target.value));
      container.appendChild(label);
      container.appendChild(select);
    } else {
      const label = document.createElement('label');
      label.textContent = row.label;
      input = document.createElement('input');
      input.type = row.kind === 'number' ? 'number' : 'text';
      input.className = 'select-input';
      input.value = row.value || '';
      // A setting Sunshine has never written has no value to show. Saying "not set"
      // beats an empty box that looks like a broken field.
      if (!row.value && row.present === false) {
        input.placeholder = row.kind === 'number' ? 'Not set — Sunshine default' : 'Not set';
      }
      if (row.min !== undefined) input.min = row.min;
      if (row.max !== undefined) input.max = row.max;
      input.addEventListener('blur', e => this.saveSunshineField(row.key, e.target.value));
      input.addEventListener('keydown', e => {
        if (e.key === 'Enter') this.saveSunshineField(row.key, e.target.value);
      });
      container.appendChild(label);
      container.appendChild(input);
    }

    if (row.help) {
      const help = document.createElement('p');
      if (row.present === false) row = { ...row, help: `${row.help} Not set yet, so Sunshine is using its own default.` };
      help.className = 'text-faint';
      help.textContent = row.help;
      container.appendChild(help);
    }

    return container;
  },

  async saveSunshineField(key, value) {
    const feedback = document.getElementById(`sun-field-${key}`);
    this.sendCommand('sunshine.set', { key, value });
  },

  async loadPairingPage(force = false) {
    const s = this.state;
    if (!s) return;
    // applyState runs on every push (about once a second). Rebuilding the client list
    // there replaced the Revoke button under the user's finger and re-fetched twice a
    // second. Only touch this page while it is on screen, or when explicitly asked.
    if (this.currentPage !== 'pairing' && !force) return;

    // PIN code. The state snapshot already carries it, which works from any device; the
    // dedicated endpoint is loopback-only and cannot answer a remote browser.
    const address = document.getElementById('pair-address');
    if (address) {
      // A published name beats an address: it survives the interface changing.
      const port = window.location.port || 8787;
      const name = s.app?.mdns || '';
      const host = s.app?.host || window.location.hostname;
      address.textContent = name ? `${name}:${port}` : `${host}:${port}`;
    }

    const pinEl = document.getElementById('pin-code');
    if (pinEl) pinEl.textContent = s.sunshine?.pin || '—';
    try {
      const res = await fetch('/api/pair/code', {
        headers: { 'Authorization': `Bearer ${this.token}` }
      });
      if (res.ok) {
        const data = await res.json();
        // Only trust this endpoint when it actually returns a code; a refusal or an empty
        // body must not blank the PIN that came from the state snapshot.
        if (data && data.code) {
          document.getElementById('pin-code').textContent = data.code;
          if (data.expires_at) {
            const mins = Math.max(0, Math.ceil((new Date(data.expires_at * 1000) - new Date()) / 60000));
            document.getElementById('pin-expires').textContent = `Expires in ${mins} min`;
          }
        }
      }
    } catch (err) {
      console.error('Failed to load PIN:', err);
    }

    // Clients
    try {
      const res = await fetch('/api/clients', {
        headers: { 'Authorization': `Bearer ${this.token}` }
      });
      if (res.ok) {
        const raw = await res.json();
        const clients = Array.isArray(raw) ? raw : (raw.clients || []);
        const list = document.getElementById('clients-list');
        list.innerHTML = '';
        clients.forEach(c => {
          const card = document.createElement('div');
          card.className = 'client-card';
          card.innerHTML = `
            <div class="client-info">
              <div class="client-name">${this.escapeHtml(c.name)}</div>
              <div class="client-meta">${c.id} • ${c.connected ? '🟢 Connected' : '⚪ Offline'}</div>
            </div>
            <button class="btn btn-secondary btn-small" data-id="${c.id}">Revoke</button>
          `;
          card.querySelector('button').addEventListener('click', () => {
            this.confirmAction('Revoke Client?', `${c.name} will be disconnected.`, 'revoke', { id: c.id });
          });
          list.appendChild(card);
        });
      }
    } catch (err) {
      console.error('Failed to load clients:', err);
    }
  },

  loadInputPage() {
    const s = this.state;
    if (!s) return;

    // Gestures
    const list = document.getElementById('gestures-list');
    list.innerHTML = '';
    (s.gestures || []).forEach(g => {
      const card = document.createElement('div');
      card.className = 'gesture-card';
      let badges = '';
      if (g.safe) badges += ' <span class="badge badge-safe">Safe</span>';
      if (g.reserved) badges += ' <span class="badge badge-reserved">Reserved</span>';
      card.innerHTML = `
        <div class="gesture-field">
          <span class="gesture-label">Zone</span>
          <span class="gesture-value">${g.zone}${badges}</span>
        </div>
        <div class="gesture-field">
          <span class="gesture-label">Fingers</span>
          <span class="gesture-value">${g.fingers}</span>
        </div>
        <div class="gesture-field">
          <span class="gesture-label">Action</span>
          <span class="gesture-value">${g.action}</span>
        </div>
      `;
      list.appendChild(card);
    });

    // Profile toggles
    const toggles = document.getElementById('profile-toggles');
    toggles.innerHTML = '';
    Object.entries(s.profiles?.toggles || {}).forEach(([name, enabled]) => {
      const toggle = document.createElement('label');
      toggle.className = 'toggle';
      const key = name;
      toggle.innerHTML = `
        <span class="toggle-label">${this.capitalize(name)}</span>
        <button type="button" class="toggle-switch ${enabled ? 'active' : ''}" 
                data-key="${key}" aria-label="${name}"></button>
      `;
      toggle.querySelector('.toggle-switch').addEventListener('click', e => {
        e.preventDefault();
        this.sendCommand('profile.toggle', { name, enabled: !enabled });
        e.target.classList.toggle('active');
      });
      toggles.appendChild(toggle);
    });
  },

  // ---- Network page ---------------------------------------------------------

  networkCardReady: false,

  initNetworkCard() {
    if (this.networkCardReady) return;
    const modeGroup = document.getElementById('hotspot-mode-segmented');
    if (modeGroup) {
      modeGroup.addEventListener('click', event => {
        const btn = event.target.closest('.segmented-btn');
        if (!btn || btn.disabled) return;
        const mode = btn.dataset.mode;
        const hotspot = this.state?.network?.hotspot || {};
        // Already there and running: nothing to do, and nothing to disconnect.
        if (mode === hotspot.mode_in_use && mode === hotspot.config?.mode) return;
        this.sendCommand('network.hotspot_mode', { mode });
      });
    }

    const toggle = document.getElementById('btn-hotspot-toggle');
    if (toggle) {
      toggle.addEventListener('click', () => {
        const running = this.state?.network?.hotspot?.running;
        const config = this.state?.network?.hotspot?.config || {};
        if (running) this.sendCommand('network.hotspot_stop', {});
        else this.sendCommand('network.hotspot_start', config);
      });
    }

    const prefer = document.getElementById('network-prefer');
    if (prefer) {
      prefer.addEventListener('change', () => {
        this.sendCommand('network.prefer', { link: prefer.value });
      });
    }

    // Edits are a draft until Apply. Writing straight to the config on every change
    // saved the value and left the radio running the old one, so choosing a channel
    // looked like it had done nothing and the card still showed the previous width.
    const editField = (payload) => this.editHotspot(payload);
    const nameEl = document.getElementById('hotspot-name');
    if (nameEl) nameEl.addEventListener('input', () => editField({ ssid: nameEl.value }));
    const passEl = document.getElementById('hotspot-password');
    if (passEl) passEl.addEventListener('input', () => editField({ password: passEl.value }));
    ['security', 'band', 'channel', 'width'].forEach(key => {
      const el = document.getElementById(`hotspot-${key}-select`);
      if (!el) return;
      el.addEventListener('change', () => {
        const value = (key === 'channel' || key === 'width') ? parseInt(el.value, 10) || 0 : el.value;
        editField({ [key]: value });
      });
    });
    const hiddenEl = document.getElementById('hotspot-hidden');
    if (hiddenEl) hiddenEl.addEventListener('change', () => editField({ hidden: hiddenEl.checked }));
    const autoEl = document.getElementById('hotspot-autostart');
    if (autoEl) autoEl.addEventListener('change', () => editField({ autostart: autoEl.checked }));

    const applyBtn = document.getElementById('hotspot-apply');
    if (applyBtn) applyBtn.addEventListener('click', () => this.applyHotspot());
    this.networkCardReady = true;
  },

  fillSelect(select, options, current, labelName) {
    if (!select) return;
    select.innerHTML = options.map(opt => {
      const value = opt.value ?? opt;
      const label = opt.label ?? String(opt);
      const disabled = opt.enabled === false ? ' disabled' : '';
      const title = opt.reason ? ` title="${this.escapeHtml(opt.reason)}"` : '';
      return `<option value="${this.escapeHtml(String(value))}"${disabled}${title}>${this.escapeHtml(label)}</option>`;
    }).join('');
    select.value = String(current ?? '');
    if (select.selectedIndex === -1 && options.length) select.selectedIndex = 0;
  },

  renderNetworkPage() {
    this.initNetworkCard();
    const network = this.state?.network;
    if (!network) return;

    const summary = network.summary || {};
    const setText = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.textContent = value ?? '—';
    };
    setText('net-path', summary.path);
    setText('net-internet', summary.internet);
    setText('net-band', summary.band);
    setText('net-channel', summary.channel);
    setText('net-width', summary.width);
    setText('net-address', summary.address);

    const badge = document.getElementById('network-path-badge');
    if (badge) {
      const kind = network.path?.kind || '';
      const badgeLabel = { usb: 'USB-C', ethernet: 'ETHERNET', wifi: 'WI-FI',
                           hotspot: 'HOTSPOT' }[kind] || (kind ? kind.toUpperCase() : 'OFFLINE');
      badge.textContent = badgeLabel;
      badge.className = `badge ${kind ? 'badge-safe' : 'badge-reserved'}`;
    }
    const linksEl = document.getElementById('network-links');
    if (linksEl) {
      linksEl.innerHTML = '';
      (network.links || []).forEach(link => {
        const row = document.createElement('div');
        row.className = 'detail';
        const label = document.createElement('span');
        label.textContent = (this.capitalize(link.kind || 'link') || 'Link') + (link.device ? ` · ${link.device}` : '');
        const value = document.createElement('b');
        value.textContent = link.detail || '—';
        row.append(label, value);
        linksEl.appendChild(row);
      });
    }

    const reason = document.getElementById('network-path-reason');
    if (reason) reason.textContent = network.path?.reason || '';

    const sunshineForm = document.getElementById('network-sunshine-form');
    if (sunshineForm) {
      sunshineForm.innerHTML = '';
      const rows = (this.state?.sunshine?.rows || []).filter(row => row.group === 'network');
      if (!rows.length) {
        sunshineForm.innerHTML = '<p class="text-dim">Sunshine reports no network settings.</p>';
      } else {
        rows.forEach(row => sunshineForm.appendChild(this.renderSunshineField(row)));
      }
    }

    const hotspot = network.hotspot || {};
    const config = hotspot.config || {};
    const plan = hotspot.plan || {};
    const options = hotspot.options || {};
    const status = hotspot.status || {};

    document.querySelectorAll('#hotspot-mode-segmented .segmented-btn').forEach(btn => {
      const option = (options.modes || []).find(m => m.value === btn.dataset.mode);
      btn.classList.toggle('active', btn.dataset.mode === config.mode);
      btn.disabled = !!option && option.enabled === false;
      btn.title = option?.reason || '';
    });

    const modeNote = document.getElementById('hotspot-mode-note');
    if (modeNote) {
      const blocked = (options.modes || []).find(m => m.value === config.mode && m.enabled === false);
      const reasonText = blocked ? blocked.reason
        : config.mode === 'dedicated'
          ? 'Dedicated gives the whole radio to the hotspot; internet needs Ethernet or another adapter.'
          : config.mode === 'shared'
            ? 'Shared keeps Wi-Fi internet and serves the hotspot from the same radio.'
            : 'The hotspot is off.';
      modeNote.textContent = reasonText;
    }

    setText('hotspot-state', hotspot.running
      ? (status.ssid ? `Running · ${status.ssid}` : 'Running')
      : (config.mode === 'off' ? 'Off' : 'Stopped'));
    setText('hotspot-ssid', config.ssid || '—');
    // While the access point is up, print what the radio negotiated. The plan says
    // "auto" for all three when it was left to the driver, which is why a running
    // hotspot used to show a dash for channel and width.
    const live = hotspot.live || {};
    const bandValue = String(live.band || plan.band || '').replace(/ ?GHz/i, '').trim();
    const channelValue = live.channel || plan.channel;
    const widthValue = live.width || plan.width;
    setText('hotspot-band', bandValue && bandValue !== 'auto' ? `${bandValue} GHz` : '—');
    setText('hotspot-channel', channelValue ? `Channel ${channelValue}` : '—');
    // A width the driver narrowed is not a success: say what was asked for next to what
    // the radio actually did, so the dropdown showing 160 is not the last word.
    const autoPick = hotspot.auto || {};
    const capText = (hotspot.capabilities || {}).summary || '';
    setText('hotspot-capabilities', autoPick.reason
      ? `${capText}  Auto chose ${autoPick.reason}.` : capText);
    const declined = hotspot.declined || {};
    const askedWidth = declined.width && Number(declined.width.requested) !== Number(widthValue)
      ? ` (asked ${declined.width.requested})` : '';
    setText('hotspot-width', widthValue ? `${widthValue} MHz${askedWidth}` : '—');

    const health = document.getElementById('hotspot-health');
    if (health) {
      const problems = hotspot.problems || [];
      const errors = plan.errors || [];
      if (errors.length) {
        health.textContent = 'Blocked';
        health.className = 'bad';
      } else if (hotspot.running) {
        health.textContent = problems.length ? 'Running with notes' : 'Healthy';
        health.className = problems.length ? 'warn' : 'good';
      } else if (problems.length) {
        health.textContent = 'Not running';
        health.className = 'warn';
      } else {
        health.textContent = 'Idle';
        health.className = '';
      }
    }

    const list = document.getElementById('hotspot-problems');
    if (list) {
      const items = [...(plan.errors || []).map(t => ({ text: t, tone: 'bad' })),
                     ...(plan.warnings || []).map(t => ({ text: t, tone: 'warn' })),
                     ...(hotspot.problems || []).map(t => ({ text: t, tone: '' }))];
      const seen = new Set();
      list.innerHTML = items.filter(item => {
        if (seen.has(item.text)) return false;
        seen.add(item.text);
        return true;
      }).map(item => `<li class="${item.tone}">${this.escapeHtml(item.text)}</li>`).join('');
    }

    const toggle = document.getElementById('btn-hotspot-toggle');
    if (toggle) {
      toggle.textContent = hotspot.running ? 'Stop' : 'Start';
      toggle.classList.toggle('btn-cancel', !!hotspot.running);
      toggle.disabled = !hotspot.running && (plan.errors || []).length > 0;
      toggle.title = toggle.disabled ? (plan.errors || [])[0] : '';
    }

    const nameEl = document.getElementById('hotspot-name');
    if (nameEl && !this.hotspotDirty && document.activeElement !== nameEl) nameEl.value = config.ssid || '';
    const passEl = document.getElementById('hotspot-password');
    if (passEl && !this.hotspotDirty && document.activeElement !== passEl) passEl.value = config.password || '';
    // Which transport wins when several are up.
    const preferSel = document.getElementById('network-prefer');
    if (preferSel) {
      const options = network.preference_options || [];
      preferSel.innerHTML = options.map(option =>
        `<option value="${option.value}" ${option.value === (network.preferred || 'auto') ? 'selected' : ''} ${option.enabled === false ? 'disabled' : ''}>${option.label}${option.enabled === false ? ' — unavailable' : ''}</option>`
      ).join('');
      const chosen = options.find(option => option.value === (network.preferred || 'auto'));
      document.getElementById('network-prefer-note').textContent =
        chosen?.reason || 'A preferred transport is used only while it is actually connected.';
    }

    if (!this.hotspotDirty) {
      this.fillSelect(document.getElementById('hotspot-security-select'), options.security || [],
                      config.security);
      this.fillSelect(document.getElementById('hotspot-band-select'), options.bands || [], config.band);
      this.fillSelect(document.getElementById('hotspot-channel-select'), options.channels || [],
                      config.channel ?? 0);
      this.fillSelect(document.getElementById('hotspot-width-select'), options.widths || [],
                      config.width ?? 0);
      const hiddenEl = document.getElementById('hotspot-hidden');
      if (hiddenEl) hiddenEl.checked = !!config.hidden;
      const autoEl = document.getElementById('hotspot-autostart');
      if (autoEl) autoEl.checked = !!config.autostart;
    }
    this.renderHotspotApplyState();
  },

  editHotspot(payload) {
    this.hotspotDraft = { ...(this.hotspotDraft || {}), ...payload };
    this.hotspotDirty = true;
    this.hotspotError = null;
    this.renderHotspotApplyState();
  },

  renderHotspotApplyState() {
    const btn = document.getElementById('hotspot-apply');
    const note = document.getElementById('hotspot-apply-note');
    if (!btn || !note) return;
    const dirty = !!this.hotspotDirty;
    btn.disabled = !dirty || !!this.hotspotApplying;
    note.classList.toggle('rejected', false);
    if (this.hotspotApplying) {
      note.textContent = 'Applying… the access point restarts.';
    } else if (this.hotspotError) {
      // Stays on screen until the settings change. A toast is gone in three seconds, and
      // "it did not work" without the reason is the same as saying nothing.
      note.textContent = `Rejected — ${this.hotspotError}`;
      note.classList.toggle('rejected', true);
    } else if (dirty) {
      const keys = Object.keys(this.hotspotDraft || {});
      note.textContent = `Unsaved: ${keys.join(', ')}`;
    } else {
      note.textContent = 'Nothing to apply.';
    }
  },

  async applyHotspot() {
    if (!this.hotspotDirty || this.hotspotApplying) return;
    const config = this.state?.network?.hotspot?.config || {};
    const payload = { ...config, ...this.hotspotDraft };
    const wasRunning = !!this.state?.network?.hotspot?.running;
    this.hotspotApplying = true;
    this.renderHotspotApplyState();

    this.hotspotError = null;
    const saved = await this.postCommand('network.hotspot_config', payload);
    if (saved && saved.ok === false) {
      this.hotspotError = saved.error || 'the app refused these settings';
      this.hotspotApplying = false;
      this.renderHotspotApplyState();
      return;
    }
    // The config alone never reaches the radio: the connection has to be rebuilt for
    // SSID, channel or width to take effect.
    if (wasRunning) {
      const started = await this.postCommand('network.hotspot_mode', { mode: payload.mode || 'dedicated' });
      if (started && started.ok === false) {
        // The radio talks back here, not the config save: this is where a width or a
        // channel the card will not accept is rejected.
        this.hotspotError = started.error || 'the radio refused these settings';
        this.hotspotApplying = false;
        this.renderHotspotApplyState();
        return;
      }
    }
    this.hotspotDirty = false;
    this.hotspotDraft = {};
    this.hotspotApplying = false;
    this.renderHotspotApplyState();
    await this.pollNetwork();
    const declined = this.state?.network?.hotspot?.declined || {};
    if (declined.width) {
      this.showToast(
        `Radio refused ${declined.width.requested} MHz — it is running ${declined.width.actual} MHz`,
        'error');
    }
  },

  startNetworkLive() {
    if (this.networkActive) {
      if (!this.networkTimer && document.visibilityState === 'visible') {
        this.scheduleNetworkPoll(0);
      }
      return;
    }
    // Two seconds: the card is a status readout, and a channel change made anywhere
    // else (nmcli, another tab) should show up without a manual reload.
    this.networkActive = true;
    this.networkBackoff = 0;
    if (document.visibilityState === 'visible') this.scheduleNetworkPoll(0);
  },

  stopNetworkLive() {
    this.networkActive = false;
    if (this.networkTimer) {
      clearTimeout(this.networkTimer);
      this.networkTimer = null;
    }
  },

  scheduleNetworkPoll(delay) {
    if (!this.networkActive) return;
    if (this.networkTimer) clearTimeout(this.networkTimer);
    this.networkTimer = setTimeout(() => this.pollNetwork(), delay);
  },

  async pollNetwork() {
    this.networkTimer = null;
    if (document.visibilityState !== 'visible') return;   // resumed by visibilitychange
    if (!this.token) {   // token momentarily null: keep the chain alive
      this.scheduleNetworkPoll(this.networkInterval);
      return;
    }
    if (this.networkBusy) {
      this.scheduleNetworkPoll(this.networkInterval);
      return;
    }
    this.networkBusy = true;
    let ok = false;
    try {
      const res = await fetch('/api/state', {
        headers: { 'Authorization': `Bearer ${this.token}` },
        cache: 'no-store'
      });
      if (res.ok) {
        this.state = await res.json();
        ok = true;
        this.networkBackoff = 0;
        this.noteBackendSuccess();
        this.renderNetworkPage();
      } else {
        this.noteBackendFailure();
      }
    } catch (err) {
      // Transient failures are expected; retry with backoff below.
      this.noteBackendFailure();
    } finally {
      this.networkBusy = false;
    }
    if (!ok) {
      this.networkBackoff = Math.min(
        (this.networkBackoff || this.networkInterval) * 2, 30000);
    }
    this.scheduleNetworkPoll(ok ? this.networkInterval : this.networkBackoff);
  },

  initSessionCard() {
    const btn = document.getElementById('session-end');
    if (!btn || btn.dataset.wired === '1') return;
    btn.dataset.wired = '1';
    btn.addEventListener('click', async () => {
      if (btn.disabled) return;
      btn.disabled = true;
      btn.textContent = 'Ending…';
      const res = await this.postCommand('display.end_session', {});
      btn.textContent = 'End session';
      btn.disabled = false;
      const note = document.getElementById('session-end-note');
      if (note) note.textContent = (res && res.message) || 'Session ended.';
      await this.pollNetwork();
    });
  },

  initUplinkCard() {
    if (this.uplinkCardReady) return;

    // Mode buttons: Automatic vs Manual
    const modeGroup = document.getElementById('uplink-mode-buttons');
    if (modeGroup) {
      modeGroup.addEventListener('click', event => {
        const btn = event.target.closest('.segmented-btn');
        if (!btn || btn.disabled) return;
        const mode = btn.dataset.mode;
        if (mode === 'automatic') {
          this.sendCommand('uplink.resume_automatic', {});
        } else {
          // Manual mode: priority reordering starts
          this.renderUplinkPriority();
        }
      });
    }

    // Passthrough toggle
    const passthroughToggle = document.getElementById('uplink-passthrough-toggle');
    if (passthroughToggle) {
      passthroughToggle.addEventListener('click', async () => {
        const want = !passthroughToggle.classList.contains('active');
        passthroughToggle.classList.toggle('active', want);
        await this.sendCommand('uplink.set_passthrough', { enabled: want });
      });
    }

    // Force uplink selector
    const forceSelect = document.getElementById('uplink-force-select');
    if (forceSelect) {
      forceSelect.addEventListener('change', async () => {
        const iface = forceSelect.value || null;
        const fallback = document.getElementById('uplink-force-fallback').checked;
        if (iface) {
          await this.sendCommand('uplink.force', { interface: iface, allow_fallback: fallback });
        } else {
          await this.sendCommand('uplink.resume_automatic', {});
        }
      });
    }

    // Force fallback checkbox
    const fallbackCheckbox = document.getElementById('uplink-force-fallback');
    if (fallbackCheckbox) {
      fallbackCheckbox.addEventListener('change', async () => {
        const iface = document.getElementById('uplink-force-select')?.value || null;
        if (iface) {
          await this.sendCommand('uplink.force', { interface: iface, allow_fallback: fallbackCheckbox.checked });
        }
      });
    }

    this.uplinkCardReady = true;
  },

  renderUplinkStatus() {
    const uplink = this.state?.uplinks;
    if (!uplink) return;

    this.initUplinkCard();

    // Status block
    const setVal = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.textContent = value ?? 'Unavailable';
    };

    setVal('uplink-active', uplink.active || 'None');
    setVal('uplink-reason', uplink.reason || 'No reason provided');
    
    // Latency
    if (uplink.latency !== undefined && uplink.latency !== null) {
      setVal('uplink-latency', `${Math.round(uplink.latency)}ms`);
    } else {
      setVal('uplink-latency', 'Unavailable');
    }

    // Status badge
    const badge = document.getElementById('uplink-status-badge');
    if (badge) {
      if (uplink.active) {
        badge.textContent = 'Active';
        badge.className = 'badge badge-safe';
      } else {
        badge.textContent = 'Idle';
        badge.className = 'badge';
      }
    }

    // Interfaces list
    const ifaceList = document.getElementById('uplink-interfaces-list');
    if (ifaceList) {
      const interfaces = uplink.interfaces || {};
      const items = Object.entries(interfaces).map(([name, info]) => {
        const internet = info.internet !== false ? '✓ Internet' : '✗ Internet';
        const speed = info.speed ? ` · ${this.formatRate(info.speed)}` : '';
        const latency = info.latency ? ` · ${Math.round(info.latency)}ms` : '';
        return `<li>${this.escapeHtml(name)}: ${internet}${speed}${latency}</li>`;
      });
      ifaceList.innerHTML = items.length ? items.join('') : '<li>No connections detected</li>';
    }

    // Priority list
    this.renderUplinkPriority();

    // Connections toggles
    this.renderUplinkConnections();

    // Force selector
    this.renderUplinkForce();

    // Passthrough toggle
    const passthroughToggle = document.getElementById('uplink-passthrough-toggle');
    if (passthroughToggle && uplink.passthrough_enabled !== undefined) {
      passthroughToggle.classList.toggle('active', !!uplink.passthrough_enabled);
      passthroughToggle.setAttribute('aria-checked', uplink.passthrough_enabled ? 'true' : 'false');
    }
  },

  renderUplinkPriority() {
    const uplink = this.state?.uplinks;
    const list = document.getElementById('uplink-priority-list');
    if (!uplink || !list) return;

    const isAutomatic = !uplink.forced_uplink;
    const priorityOrder = uplink.priority_order || [];

    // Update mode buttons
    document.querySelectorAll('#uplink-mode-buttons .segmented-btn').forEach(btn => {
      btn.classList.toggle('active', 
        (btn.dataset.mode === 'automatic' && isAutomatic) ||
        (btn.dataset.mode === 'manual' && !isAutomatic)
      );
    });

    if (isAutomatic) {
      list.innerHTML = '<p class=\"text-dim\">Automatic: the Host selects the best connection.</p>';
    } else {
      // Build draggable list from priorityOrder
      list.innerHTML = priorityOrder.map((name, idx) => 
        `<div class=\"draggable-item\" draggable=\"true\" data-interface=\"${this.escapeHtml(name)}\">${this.escapeHtml(name)}</div>`
      ).join('');

      // Add drag event listeners
      list.querySelectorAll('[draggable="true"]').forEach(item => {
        item.addEventListener('dragstart', e => {
          e.dataTransfer.effectAllowed = 'move';
          e.target.classList.add('dragging');
        });
        item.addEventListener('dragend', e => e.target.classList.remove('dragging'));
        item.addEventListener('dragover', e => {
          e.preventDefault();
          e.dataTransfer.dropEffect = 'move';
        });
        item.addEventListener('drop', e => {
          e.preventDefault();
          const dragging = list.querySelector('.dragging');
          if (dragging && dragging !== item) {
            const allItems = Array.from(list.querySelectorAll('[draggable="true"]'));
            const dragIndex = allItems.indexOf(dragging);
            const targetIndex = allItems.indexOf(item);
            if (dragIndex < targetIndex) {
              item.parentNode.insertBefore(dragging, item.nextSibling);
            } else {
              item.parentNode.insertBefore(dragging, item);
            }
            // Send new priority order
            const newOrder = Array.from(list.querySelectorAll('[draggable="true"]'))
              .map(el => el.dataset.interface);
            this.sendCommand('uplink.set_priority', { priority_order: newOrder });
          }
        });
      });
    }
  },

  renderUplinkConnections() {
    const uplink = this.state?.uplinks;
    const list = document.getElementById('uplink-connections-list');
    if (!uplink || !list) return;

    const interfaces = uplink.interfaces || {};
    const connections = uplink.connections || {};
    
    list.innerHTML = Object.entries(interfaces).map(([name, info]) => {
      const flags = connections[name] || {};
      const internetEnabled = flags.internet !== false;
      const streamingEnabled = flags.streaming !== false;
      
      return `
        <div class=\"form-group\">
          <label>${this.escapeHtml(name)}</label>
          <div class=\"checkbox-row\">
            <label>
              <input type=\"checkbox\" class=\"uplink-connection-checkbox\" 
                     data-interface=\"${this.escapeHtml(name)}\" data-purpose=\"internet\"
                     ${internetEnabled ? 'checked' : ''}>
              Internet
            </label>
            <label>
              <input type=\"checkbox\" class=\"uplink-connection-checkbox\" 
                     data-interface=\"${this.escapeHtml(name)}\" data-purpose=\"streaming\"
                     ${streamingEnabled ? 'checked' : ''}>
              Streaming
            </label>
          </div>
        </div>
      `;
    }).join('');

    // Add event listeners to connection checkboxes
    list.querySelectorAll('.uplink-connection-checkbox').forEach(checkbox => {
      checkbox.addEventListener('change', async () => {
        const name = checkbox.dataset.interface;
        const purpose = checkbox.dataset.purpose;
        const payload = {
          name,
          [purpose]: checkbox.checked
        };
        await this.sendCommand('uplink.set_connection', payload);
      });
    });
  },

  renderUplinkForce() {
    const uplink = this.state?.uplinks;
    const select = document.getElementById('uplink-force-select');
    const fallback = document.getElementById('uplink-force-fallback');
    if (!uplink || !select) return;

    const interfaces = uplink.interfaces || {};
    const isForced = !!uplink.forced_uplink;

    // Fill the selector
    const options = [
      { value: '', label: 'Automatic' }
    ];
    Object.keys(interfaces).forEach(name => {
      options.push({ value: name, label: name });
    });
    this.fillSelect(select, options, uplink.forced_uplink || '');

    // Update fallback checkbox
    if (fallback) {
      fallback.checked = !!uplink.allow_fallback;
    }

    // Update note
    const note = document.getElementById('uplink-force-note');
    if (note) {
      if (isForced) {
        note.textContent = `Pinned to ${uplink.forced_uplink}${uplink.allow_fallback ? ' (falls back if unavailable)' : ' (no fallback)'}`;
      } else {
        note.textContent = 'Select a connection to force it.';
      }
    }
  },

  loadTouchState() {
    const touch = this.state?.touch;
    if (!touch) return;

    const banner = document.getElementById('touch-banner');
    const note = document.getElementById('touch-banner-note');
    const active = !!touch.active;
    if (banner) banner.hidden = !active;
    if (note) {
      note.textContent = active
        ? 'iPad-only mode with the touch-first KDE configuration. Your desktop settings are stored and will be put back.'
        : touch.note || '';
    }

    const toggle = document.getElementById('toggle-touch-profile');
    if (toggle) {
      toggle.classList.toggle('active', !!touch.enabled);
      toggle.setAttribute('aria-checked', touch.enabled ? 'true' : 'false');
      toggle.disabled = !touch.supported;
    }

    const settingsNote = document.getElementById('touch-settings-note');
    if (settingsNote) {
      settingsNote.textContent = touch.supported === false
        ? 'Not available: kwriteconfig6 was not found, so no KDE profile can be managed safely.'
        : touch.note || '';
    }

    const pairing = this.state?.pairing;
    if (pairing) {
      const toggle = document.getElementById('toggle-auto-pair');
      if (toggle) toggle.classList.toggle('active', !!pairing.auto);
      const status = document.getElementById('pairing-status');
      const waiting = (pairing.pending || [])[0];
      if (status) {
        const last = pairing.last || {};
        if (!pairing.has_credentials) {
          status.textContent = 'No Sunshine password stored yet.';
        } else if (waiting) {
          const link = (waiting.link || '').split(' (')[0];
          status.textContent = `${waiting.name || 'A client'} is asking to pair from ${waiting.address}`
            + `${link ? ' over ' + link : ''} — type the PIN from the iPad and press Approve.`;
        } else if (last.pin) {
          status.textContent = `${last.ok ? 'Approved' : 'Not approved'} PIN ${last.pin}${last.error ? ' — ' + last.error : ''}`;
        } else {
          status.textContent = 'Ready: waiting for a client to ask.';
        }
      }
      const card = document.getElementById('pairing-settings-card');
      if (card && waiting) card.classList.add('attention');
      if (card && !waiting) card.classList.remove('attention');

      // The request only lives for a moment, so put the field where the eyes already are.
      const banner = document.getElementById('pair-request-banner');
      if (banner) {
        banner.hidden = !waiting;
        if (waiting) {
          document.getElementById('pair-request-title').textContent =
            `${waiting.name || 'A client'} is asking to pair`;
          const link = (waiting.link || '').split(' (')[0];
          document.getElementById('pair-request-note').textContent =
            `from ${waiting.address}${link ? ' over ' + link : ''} — type the PIN shown on the iPad.`;
        }
      }
    }

    const input = touch.input || {};
    const inputRow = document.getElementById('touch-input-devices');
    if (inputRow) {
      const touchCount = (input.touch || []).length;
      const pointerCount = (input.pointer || []).length;
      inputRow.textContent = touchCount
        ? `touch: ${input.touch.join(', ')}`
        : `no virtual touchscreen; ${pointerCount} pointer device${pointerCount === 1 ? '' : 's'} only — the iPad is sending mouse movement, not touch`;
      inputRow.className = touchCount ? 'value' : 'value text-warn';
    }

    const profile = document.getElementById('touch-active-profile');
    if (profile) {
      profile.textContent = active ? 'Touch' : (touch.enabled ? 'Desktop (waiting for iPad-only)' : 'Desktop');
    }
    const backup = document.getElementById('touch-backup-path');
    if (backup) {
      backup.textContent = touch.backup || 'not needed yet';
    }
  },

  loadIpadPage() {
    const data = this.state?.apple;
    if (!data) return;

    const badge = document.getElementById('ipad-badge');
    const note = document.getElementById('ipad-note');
    const set = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
    };

    if (data.warming) {
      if (badge) { badge.textContent = 'reading'; badge.className = 'badge'; }
      if (note) note.textContent = 'Asking the device.';
      return;
    }

    if (data.present === false) {
      if (badge) { badge.textContent = 'not connected'; badge.className = 'badge badge-reserved'; }
      if (note) note.textContent = data.reason || 'No iPad on the cable.';
      ['ipad-name','ipad-model','ipad-ios','ipad-serial','ipad-lock','ipad-mac','ipad-battery-text','ipad-storage-text']
        .forEach(id => set(id, '—'));
      ['ipad-profiles','ipad-crashes'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.innerHTML = '<p class="note-line">Connect the iPad to read this.</p>';
      });
      ['ipad-battery-fill','ipad-storage-fill'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.style.width = '0%';
      });
      return;
    }

    if (badge) { badge.textContent = 'connected'; badge.className = 'badge badge-safe'; }
    if (note) note.textContent = data.stale ? 'Showing the last read; refreshing.' : '';

    const device = data.device || {};
    set('ipad-name', device.name);
    set('ipad-model', device.model);
    set('ipad-ios', [device.ios, device.build].filter(Boolean).join(' · '));
    set('ipad-serial', device.serial);
    set('ipad-lock', data.locked && data.locked !== 'unknown' ? data.locked : '—');
    set('ipad-mac', data.wireless?.mac);

    const battery = data.battery || {};
    if (battery.level !== undefined && battery.level !== null) {
      const fill = document.getElementById('ipad-battery-fill');
      if (fill) {
        fill.style.width = `${Math.max(0, Math.min(100, battery.level))}%`;
        fill.className = `meter-fill${battery.level <= 10 ? ' critical' : battery.level <= 25 ? ' low' : ''}`;
      }
      const state = battery.charging ? 'charging' : battery.external ? 'on power, not charging' : 'on battery';
      set('ipad-battery-text', `${battery.level}% · ${state}`);
    }

    const storage = data.storage || {};
    if (storage.capacity_gb) {
      const used = (storage.capacity_gb - (storage.available_gb || 0)) / storage.capacity_gb * 100;
      const fill = document.getElementById('ipad-storage-fill');
      if (fill) {
        fill.style.width = `${Math.round(used)}%`;
        fill.className = `meter-fill${used >= 90 ? ' critical' : used >= 75 ? ' low' : ''}`;
      }
      set('ipad-storage-text', `${storage.available_gb} GB free of ${storage.capacity_gb} GB`);
    }

    const profiles = document.getElementById('ipad-profiles');
    if (profiles) {
      const rows = data.profiles || [];
      profiles.innerHTML = rows.length ? rows.map(row => {
        const days = row.days_left;
        const when = days === null || days === undefined
          ? (row.expires || 'expiry unknown')
          : days < 0 ? 'expired' : `${days} day${days === 1 ? '' : 's'} left`;
        const cls = row.expiring || (days !== null && days !== undefined && days < 3) ? 'device-row warn' : 'device-row';
        return `<div class="${cls}">
          <span class="device-name">${this.escapeHtml(row.name || row.id)}</span>
          <span class="device-when">${this.escapeHtml(when)}</span>
        </div>`;
      }).join('') : '<p class="note-line">No profiles installed.</p>';
    }

    const crashes = document.getElementById('ipad-crashes');
    if (crashes) {
      const rows = data.crashes || [];
      crashes.innerHTML = rows.length ? rows.map(row => {
        const when = row.when ? new Date(row.when * 1000).toLocaleString() : '';
        return `<div class="device-row">
          <span class="device-name">${this.escapeHtml(row.process || row.file)}</span>
          <span class="device-when">${this.escapeHtml(when)}</span>
        </div>`;
      }).join('') : '<p class="note-line">No crash logs copied yet.</p>';
    }
  },

  loadTelemetryPage() {
    const s = this.state;
    if (!s) return;

    // Target
    const target = s.telemetry?.target || 'both';
    document.querySelectorAll('#telemetry-target-segmented .segmented-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.value === target);
    });

    // Metric rows
    const tbody = document.getElementById('telemetry-tbody');
    if (tbody) {
      const rows = s.telemetry?.rows || [];
      if (target === 'off') {
        tbody.innerHTML = '<tr><td colspan="2" class="text-dim">Telemetry is off — pick Laptop, iPad or Both above to start collecting.</td></tr>';
      } else if (!rows.length) {
        tbody.innerHTML = '<tr><td colspan="2" class="text-dim">No metrics reported yet</td></tr>';
      } else {
        tbody.innerHTML = rows.map(row => {
          // Collector labels carry the unit ("Ram Used Percent", "Temp Core 0"); showing
          // both the label and the unit reads like a database dump.
          const label = String(row.label || '—')
            .replace(/\b(Percent|Mb|GB|W|Dbm|DBm|C)\b/g, '')
            .replace(/\bWifi\b/g, 'Wi-Fi')
            .replace(/\s+/g, ' ')
            .trim();
          let pretty = label.replace(/\b\w/g, char => char.toUpperCase());
          // Two rows can survive the unit strip ("Ram Used MB" / "Ram Used %"); keep
          // them apart by putting the unit back in the label of the repeat.
          const twins = rows.filter(other => String(other.label || '')
            .replace(/\b(Percent|Mb|GB|W|Dbm|DBm|C)\b/g, '').trim().toLowerCase()
            === label.toLowerCase());
          if (twins.length > 1 && row.unit) {
            pretty = `${pretty} (${row.unit})`;
          }
          let shown = row.value;
          if (typeof shown === 'string' && /^-?\d+(\.\d+)?$/.test(shown.trim())) {
            shown = Number(shown);
          }
          if (typeof shown === 'number' && Number.isFinite(shown)) {
            shown = Math.abs(shown) >= 100 ? Math.round(shown) : Math.round(shown * 10) / 10;
          }
          const missing = shown === null || shown === undefined || shown === ''
            || String(shown).toLowerCase() === 'unavailable';
          const value = missing
            ? '—'
            : `${this.escapeHtml(String(shown))}${row.unit ? ' ' + this.escapeHtml(row.unit) : ''}`;
          const health = row.health || 'ok';
          return `<tr class="health-${this.escapeHtml(health)}" title="${this.escapeHtml(row.reason || '')}">
            <td>${this.escapeHtml(pretty)}</td>
            <td>${value}</td>
          </tr>`;
        }).join('');
      }
    }

    // Connection matrix
    const sharedState = document.getElementById('shared-hotspot-state');
    if (sharedState) {
      const shared = s.shared_hotspot || {};
      sharedState.textContent = shared.active
        ? shared.ssid + ' on ' + shared.band + ' ch ' + shared.channel
        : 'off';
    }

    const matrixEl = document.getElementById('connections-matrix');
    if (matrixEl) {
      matrixEl.innerHTML = '';
      const connections = s.status?.connections || [];
      if (connections.length > 0) {
        connections.forEach(conn => {
          const card = document.createElement('div');
          card.className = `connection-card ${conn.state === 'in-use' ? 'in-use' : ''}`;
          const stateBadgeClass = { 'in-use': 'state-in-use', 'connected': 'state-connected',
                                    'idle': 'state-idle' }[conn.state] || 'state-unavailable';
          const stateBadge = `<span class="state-badge ${stateBadgeClass}">${this.capitalize(conn.state || 'unknown')}</span>`;
          
          const rxTx = `<div class="connection-rates">${this.formatRate(conn.rx_bps || 0)} ⬇ / ${this.formatRate(conn.tx_bps || 0)} ⬆</div>`;
          // Values arrive from several backends and are not always numbers: a string
          // "480" used to throw here and take the whole view down with it.
          const latency = this.num(conn.latency_ms);
          const jitter = this.num(conn.jitter_ms);
          const latencyJitter = latency !== null ? `<div class="connection-metric"><span class="metric-label">Latency:</span> ${latency.toFixed(1)}ms</div>` : '';
          const jitterEl = jitter !== null ? `<div class="connection-metric"><span class="metric-label">Jitter:</span> ${jitter.toFixed(1)}ms</div>` : '';
          
          // Local link speed — only show if explicitly provided, never show 0 for null
          let localLinkSpeed = '';
          const localLink = this.num(conn.local_link_mbps);
          if (localLink !== null) {
            localLinkSpeed = `<div class="connection-metric"><span class="metric-label">Local Link Speed:</span> ${localLink.toFixed(1)} Mbps</div>`;
          } else if (conn.local_link_mbps_reason) {
            localLinkSpeed = `<div class="connection-metric"><span class="metric-label">Local Link Speed:</span> <span class="metric-unavailable">Unavailable (${this.escapeHtml(conn.local_link_mbps_reason)})</span></div>`;
          }
          
          let wifiInfo = '';
          if (conn.kind === 'wifi') {
            const details = [];
            if (conn.channel !== null && conn.channel !== undefined) details.push(`Ch ${conn.channel}`);
            if (conn.band) details.push(conn.band);
            if (conn.width_mhz) details.push(`${conn.width_mhz}MHz`);
            if (conn.signal_dbm !== null && conn.signal_dbm !== undefined) details.push(`${conn.signal_dbm}dBm`);
            if (details.length > 0) wifiInfo = `<div class="connection-wifi">${details.join(' • ')}</div>`;
          }
          
          card.innerHTML = `
            <div class="connection-header">
              <div class="connection-name">${this.escapeHtml(conn.name || conn.interface || '—')}</div>
              ${stateBadge}
            </div>
            ${conn.ip ? `<div class="connection-ip">${this.escapeHtml(conn.ip)}</div>` : ''}
            <div class="connection-kind">${this.capitalize(conn.kind || 'unknown')}</div>
            ${rxTx}
            ${latencyJitter}
            ${jitterEl}
            ${localLinkSpeed}
            ${wifiInfo}
          `;
          matrixEl.appendChild(card);
        });
      } else {
        matrixEl.innerHTML = '<p class="text-dim">No connections available</p>';
      }
    }
  },

  loadSettingsPage() {
    const s = this.state;
    if (!s) return;

    document.getElementById('settings-app-version').textContent = s.app?.version || '—';
    // Two numbers, because "did the reload actually take" was previously unanswerable:
    // the build this page was loaded from, and the build the server is offering now.
    const build = document.getElementById('settings-build');
    const served = s.app?.build || '';
    if (served) {
      const freshLoad = new URLSearchParams(window.location.search).has('v');
      let running = localStorage.getItem('ib_running');
      if (!running || freshLoad) {
        running = served;
        localStorage.setItem('ib_running', served);
      }
      if (build) {
        build.textContent = running === served ? served : `${running} (served: ${served})`;
      }
      const status = document.getElementById('reload-status');
      if (running !== served && status) {
        status.textContent = `A newer build is on the server (${served}). Tap Check for updates.`;
      } else if (status) {
        let pending = null;
        try { pending = sessionStorage.getItem('ib_reload_pending'); } catch (e) {}
        if (pending !== null) {
          try { sessionStorage.removeItem('ib_reload_pending'); } catch (e) {}
          status.textContent = pending === served
            ? `Updated. Running build ${served}.`
            : `Reloaded, but the server still reports ${served}.`;
          this.toast(pending === served ? `Updated to ${served}` : 'Reload did not change the build');
        } else {
          status.textContent = `Up to date — build ${served}.`;
        }
      }
    } else if (build) {
      build.textContent = '—';
    }
    document.getElementById('settings-config-path').textContent = s.sunshine?.config_path || '—';

    // Themes
    const themeContainer = document.getElementById('theme-selector');
    themeContainer.innerHTML = '';
    const activeTheme = s.theme?.active?.id;
    (s.theme?.available || []).forEach(theme => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `theme-btn ${theme.id === activeTheme ? 'active' : ''}`;
      btn.textContent = theme.name;
      btn.addEventListener('click', () => this.sendCommand('theme.select', { id: theme.id }));
      themeContainer.appendChild(btn);
    });

    // Profiles
    const profileContainer = document.getElementById('profile-selector');
    profileContainer.innerHTML = '';
    const profiles = s.profiles?.names || {};
    Object.entries(profiles).forEach(([id, name]) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `theme-btn ${id === s.profiles?.current ? 'active' : ''}`;
      btn.textContent = name;
      btn.addEventListener('click', () => this.sendCommand('profile.select', { id }));
      profileContainer.appendChild(btn);
    });

    // Remote clients
    const clientsContainer = document.getElementById('remote-clients');
    clientsContainer.innerHTML = '';
    (s.sunshine?.clients || []).forEach(c => {
      const card = document.createElement('div');
      card.className = 'client-card';
      card.innerHTML = `
        <div class="client-info">
          <div class="client-name">${this.escapeHtml(c.name || 'Unknown')}</div>
          <div class="client-meta">${c.connected ? '🟢 Connected' : '⚪ Offline'}</div>
        </div>
        <button class="btn btn-secondary btn-small" data-id="${c.id}">Revoke</button>
      `;
      card.querySelector('button').addEventListener('click', () => {
        this.confirmAction('Revoke Client?', 'The remote connection will be terminated.', 'revoke', { id: c.id });
      });
      clientsContainer.appendChild(card);
    });

    // Audit log
    const auditTbody = document.getElementById('audit-tbody');
    auditTbody.innerHTML = '';
    (s.audit?.slice(0, 50) || []).forEach(entry => {
      const tr = document.createElement('tr');
      const time = new Date(entry.at * 1000).toLocaleString();
      tr.innerHTML = `
        <td>${time}</td>
        <td>${entry.action}</td>
        <td>${this.escapeHtml(entry.detail || '')}</td>
      `;
      auditTbody.appendChild(tr);
    });
  },

  async sendCommand(name, payload) {
    if (this.disruptiveCommands.has(name)) {
      this.confirmAction(this.commandQuestion(name), this.commandMessage(name), name, payload);
      return;
    }
    return this.postCommand(name, payload);
  },

  commandMessage(name) {
    if (name === 'network.hotspot_mode') {
      return 'The access point restarts and any device on it disconnects for a few seconds. USB and Ethernet clients are not affected.';
    }
    return 'This action will change how the display behaves. Continue?';
  },

  commandQuestion(name) {
    const exact = {
      'network.hotspot_mode': 'Switch hotspot mode?',
    };
    if (exact[name]) return exact[name];
    const verb = name.split('.').pop();
    const questions = {
      mode: 'Change display mode?',
      resolution: 'Change resolution?',
      target: 'Switch output?',
      restart: 'Restart Sunshine?',
      stop: 'Stop the stream?',
    };
    return questions[verb] || `${this.capitalize(verb)}?`;
  },

  async postCommand(name, payload) {
    this.pendingCommand = { name, payload };
    try {
      // A command that touches the radio can take half a minute. Past 75 s something is
      // wrong, and a spinner with no end is worse than an error.
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 75000);
      let res;
      try {
        res = await fetch('/api/command', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${this.token}`
          },
          body: JSON.stringify({ name, payload }),
          signal: controller.signal
        });
      } finally {
        clearTimeout(timer);
      }

      const data = await res.json();
      if (data.ok) {
        this.showToast(data.data?.message || 'Success', 'success');
      } else {
        this.showToast(data.error || 'Command failed', 'error');
      }

      if (data.state) {
        this.state = data.state;
        this.applyState();
      }
      // Callers that need the result (pairing probe, PIN approval) get it here.
      return data.ok ? (data.data ?? data) : { ok: false, error: data.error };
    } catch (err) {
      this.showToast('Connection error', 'error');
      console.error('Command error:', err);
      const message = err?.name === 'AbortError'
        ? 'No answer after 75 s — the app may still be working. Check the hotspot card, then try again.'
        : String(err);
      if (err?.name === 'AbortError') this.showToast(message, 'error');
      return { ok: false, error: message };
    }
  },

  setHotspotBusy(busy) {
    const group = document.getElementById('hotspot-mode-segmented');
    const note = document.getElementById('hotspot-mode-note');
    if (group) group.querySelectorAll('.segmented-btn').forEach(b => { b.disabled = busy; });
    if (note && busy) note.textContent = 'Switching… the access point is restarting.';
  },

  confirmAction(title, message, commandName, payload) {
    this.pendingCommand = { name: commandName, payload };
    document.getElementById('modal-title').textContent = title;
    document.getElementById('modal-message').textContent = message;

    if (commandName === 'disconnect') {
      document.getElementById('modal-confirm').textContent = 'Disconnect';
    } else if (commandName === 'revoke') {
      document.getElementById('modal-confirm').textContent = 'Revoke';
    } else {
      document.getElementById('modal-confirm').textContent = 'Confirm';
    }

    this.showModal();
  },

  confirmModal() {
    // Read the command before closing the modal: hiding it clears the pending slot, so
    // clearing first made every confirmed action a no-op.
    const command = this.pendingCommand;
    this.hideModal(true);
    this.pendingCommand = null;
    if (!command) return;

    const { name, payload } = command;
    if (name === 'disconnect') {
      this.token = null;
      localStorage.removeItem('ib_session');
      if (this.ws) this.ws.close();
      window.location.reload();
    } else if (name === 'revoke') {
      fetch('/api/revoke', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${this.token}`
        },
        body: JSON.stringify(payload)
      }).then(res => {
        if (res.ok) {
          this.showToast('Client revoked', 'success');
          this.loadPairingPage();
        }
      });
    } else {
      const pending = this.postCommand(name, payload);
      if (name === 'network.hotspot_mode') this.setHotspotBusy(true);
      Promise.resolve(pending).finally(() => {
        if (name === 'network.hotspot_mode') this.setHotspotBusy(false);
      });
    }

    this.pendingCommand = null;
  },

  showModal() {
    document.getElementById('modal-overlay').classList.remove('hidden');
    document.getElementById('modal').classList.remove('hidden');
    document.getElementById('modal-confirm').focus();
  },

  hideModal(keepPending = false) {
    document.getElementById('modal-overlay').classList.add('hidden');
    document.getElementById('modal').classList.add('hidden');
    if (!keepPending) this.pendingCommand = null;
  },

  showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.setAttribute('role', 'status');
    toast.textContent = message;
    container.appendChild(toast);

    setTimeout(() => {
      toast.remove();
    }, 4000);
  },

  connectWebSocket() {
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const url = `${protocol}://${window.location.host}/ws?token=${this.token}`;

    this.ws = new WebSocket(url);

    this.ws.addEventListener('open', () => {
      this.wsReconnectAttempts = 0;
      this.noteBackendSuccess();
      this.updateConnectionPill('live');
    });

    this.ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.event === 'state' && msg.state) {
          this.state = msg.state;
          this.applyState();
        }
      } catch (err) {
        console.error('WebSocket message error:', err);
      }
    });

    this.ws.addEventListener('close', () => {
      this.updateConnectionPill('reconnecting');
      this.scheduleReconnect();
    });

    this.ws.addEventListener('error', err => {
      console.error('WebSocket error:', err);
      this.updateConnectionPill('reconnecting');
    });
  },

  scheduleReconnect() {
    if (this.wsReconnectAttempts >= this.wsReconnectMaxAttempts) {
      this.setBackendBanner(true);
      this.showToast('Cannot reach Sunbeam. Retry when the laptop is back.', 'error');
      return;
    }

    this.wsReconnectAttempts++;
    const delay = Math.min(this.wsReconnectDelay * Math.pow(1.5, this.wsReconnectAttempts - 1), 30000);

    setTimeout(() => {
      if (this.token) this.connectWebSocket();
    }, delay);
  },

  updateConnectionPill(status) {
    const pill = document.getElementById('connection-pill');
    if (status === 'live') {
      pill.textContent = 'Live';
      pill.classList.remove('reconnecting');
    } else {
      pill.textContent = 'Reconnecting...';
      pill.classList.add('reconnecting');
    }
  },

  modeLabel(mode) {
    if (mode === 'only') return 'iPad only';
    if (mode === 'extended') return 'Extended';
    if (mode === 'idle') return 'Idle';
    return mode || '—';
  },

  formatRate(bps) {
    if (!bps || bps === 0) return '0 bps';
    const gbps = 1000000000;
    const mbps = 1000000;
    const kbps = 1000;
    
    if (bps >= gbps) {
      return (bps / gbps).toFixed(1) + ' Gbps';
    } else if (bps >= mbps) {
      return (bps / mbps).toFixed(1) + ' Mbps';
    } else if (bps >= kbps) {
      return (bps / kbps).toFixed(0) + ' kbps';
    } else {
      return Math.round(bps) + ' bps';
    }
  },

  randomBytes(size) {
    // crypto.getRandomValues rejects any request over 64 KiB, so fill in chunks.
    const out = new Uint8Array(size);
    const chunk = 65536;
    for (let offset = 0; offset < size; offset += chunk) {
      crypto.getRandomValues(out.subarray(offset, Math.min(offset + chunk, size)));
    }
    return out;
  },

  // ---- Speed test -----------------------------------------------------------
  // Ten seconds down, ten seconds up, sampled continuously. Every element occupies its
  // space in every state, so starting or finishing a test never moves the card.

  speedTestSeconds: 10,

  speedUi: {
    phase: 'idle',          // idle | download | upload | done | error | cancelled
    down: [],               // {t, mbps} samples for the current run
    up: [],
    started: 0,
    abort: null,
    xhr: null,
    history: []
  },

  async refreshSpeedAdvice() {
    const el = document.getElementById('speed-advice');
    if (!el) return;
    try {
      const response = await fetch('/api/state');
      const state = await response.json();
      const advice = state && state.speed && state.speed.advice;
      if (!advice || !advice.bitrate_kbps) { el.hidden = true; return; }
      el.hidden = false;
      el.textContent = `Measured ${advice.measured_mbps} Mbps → Sunshine `
        + `${Math.round(advice.bitrate_kbps / 1000)} Mbps at ${advice.resolution}`
        + ` · ${advice.fps} fps (ceiling ${advice.cap_mbps} Mbps)`;
    } catch (_) {
      el.hidden = true;
    }
  },

  initSpeedCard() {
    this.refreshSpeedAdvice();
    this.loadSpeedHistory();
    // A returning user should see the last measurement, not an empty card. This is the
    // only place that restores it now: a cancelled test must not, because it would
    // look like the run that just stopped had produced those numbers.
    if (this.speedUi.history.length) {
      this.restoreLastSpeedResult();
    } else {
      this.renderSpeedIdle();
    }
    this.renderSpeedHistory();
  },

  setSpeedPhase(phase, label, remaining) {
    this.speedUi.phase = phase;
    const phaseEl = document.getElementById('speed-phase');
    const remEl = document.getElementById('speed-remaining');
    if (phaseEl) phaseEl.textContent = label;
    if (remEl) remEl.textContent = remaining || '';
  },

  setSpeedProgress(fraction) {
    const fill = document.getElementById('speed-progress-fill');
    if (fill) fill.style.width = `${Math.max(0, Math.min(1, fraction)) * 100}%`;
  },

  setSpeedValues(down, up) {
    const dEl = document.getElementById('speed-value-down');
    const uEl = document.getElementById('speed-value-up');
    const dUnit = document.getElementById('speed-unit-down');
    const uUnit = document.getElementById('speed-unit-up');
    if (dEl) dEl.textContent = down === null || down === undefined ? '—' : this.formatSpeed(down);
    if (uEl) uEl.textContent = up === null || up === undefined ? '—' : this.formatSpeed(up);
    // The unit follows the magnitude; a gigabit link must not read "11230 Mbps".
    if (dUnit) dUnit.textContent = down === null || down === undefined ? 'Mbps' : this.speedUnit(down);
    if (uUnit) uUnit.textContent = up === null || up === undefined ? 'Mbps' : this.speedUnit(up);
  },

  setSpeedNote(text, isError) {
    const note = document.getElementById('speed-note');
    if (!note) return;
    note.textContent = text || '';
    note.classList.toggle('error', !!isError);
  },

  setSpeedTile(id, text, tone) {
    const el = document.getElementById(`speed-tile-${id}`);
    if (!el) return;
    el.textContent = text;
    el.className = `speed-tile-value${tone ? ' ' + tone : ''}`;
  },

  formatSpeed(mbps) {
    if (!Number.isFinite(mbps)) return '—';
    if (mbps >= 1000) return (mbps / 1000).toFixed(2);
    if (mbps >= 100) return mbps.toFixed(0);
    if (mbps >= 10) return mbps.toFixed(1);
    return mbps.toFixed(2);
  },

  // Speed unit follows the magnitude, same as the rest of the app's rate formatting.
  speedUnit(mbps) {
    return Number.isFinite(mbps) && mbps >= 1000 ? 'Gbps' : 'Mbps';
  },

  renderSpeedIdle() {
    this.setSpeedPhase('idle', 'Idle', '');
    this.setSpeedProgress(0);
    this.setSpeedValues(null, null);
    this.setSpeedTile('latency', '—', 'faint');
    this.setSpeedTile('loaded', '—', 'faint');
    this.setSpeedTile('jitter', '—', 'faint');
    this.setSpeedTile('loss', '—', 'faint');
    this.setSpeedNote('Ten seconds each way. Run a test to measure this link.');
    this.drawSpeedGraph();
    this.drawSpeedTrend();
  },

  restoreLastSpeedResult() {
    const last = this.speedUi.history[this.speedUi.history.length - 1];
    if (!last) {
      this.setSpeedValues(null, null);
      this.setSpeedTile('latency', '—', 'faint');
      this.setSpeedTile('loaded', '—', 'faint');
      this.setSpeedTile('jitter', '—', 'faint');
      this.setSpeedTile('loss', '—', 'faint');
      return;
    }
    this.setSpeedValues(last.down, last.up);
    this.setSpeedTile('latency', Number.isFinite(last.latency) && last.latency !== null
      ? `${last.latency.toFixed(1)} ms` : 'n/a', 'faint');
    this.setSpeedTile('loaded', 'n/a', 'faint');
    this.setSpeedTile('jitter', 'n/a', 'faint');
    this.setSpeedTile('loss', 'n/a', 'faint');
  },

  resetSpeedButton() {
    const btn = document.getElementById('btn-speed-test');
    if (!btn) return;
    btn.textContent = 'Run';
    btn.classList.remove('btn-cancel');
    btn.disabled = false;
  },

  async startSpeedTest() {
    if (this.speedUi.phase === 'download' || this.speedUi.phase === 'upload') {
      this.cancelSpeedTest();
      return;
    }
    await this.runSpeedTest();
  },

  cancelSpeedTest() {
    const ui = this.speedUi;
    if (ui.abort) { try { ui.abort.abort(); } catch (e) {} }
    if (ui.xhr) { try { ui.xhr.abort(); } catch (e) {} }
    ui.cancelled = true;
    // Partial samples are thrown away, so the card must not keep showing them.
    ui.down = [];
    ui.up = [];
    this.setSpeedPhase('cancelled', 'Cancelled', '');
    this.setSpeedProgress(0);
    // A cancelled test measured nothing. Putting the previous result back reads as if
    // this run produced it; the history below still holds the old figure.
    this.setSpeedValues(null, null);
    this.setSpeedTile('latency', 'n/a', 'faint');
    this.setSpeedTile('loaded', 'n/a', 'faint');
    this.setSpeedTile('jitter', 'n/a', 'faint');
    this.setSpeedTile('loss', 'n/a', 'faint');
    this.drawSpeedGraph();
    this.setSpeedNote('Cancelled — nothing was measured.');
    this.resetSpeedButton();
  },

  async fetchLinkInfo() {
    try {
      const res = await fetch('/api/link', {
        headers: { 'Authorization': `Bearer ${this.token}` },
        cache: 'no-store'
      });
      if (res.ok) return await res.json();
    } catch (e) {
      // Link detail is decoration; the measurement does not depend on it.
    }
    return null;
  },

  pushSpeedSample(dir, mbps) {
    const ui = this.speedUi;
    const list = dir === 'down' ? ui.down : ui.up;
    list.push({ t: performance.now() - ui.started, mbps });
    if (list.length % 2 === 0) this.drawSpeedGraph();
  },

  async runSpeedTest() {
    const ui = this.speedUi;
    if (ui.phase === 'download' || ui.phase === 'upload') return;

    ui.cancelled = false;
    ui.down = [];
    ui.up = [];
    ui.started = performance.now();
    ui.abort = new AbortController();

    const btn = document.getElementById('btn-speed-test');
    if (btn) {
      btn.textContent = 'Cancel';
      btn.classList.add('btn-cancel');
    }

    this.setSpeedValues(null, null);
    this.setSpeedTile('latency', '…', 'faint');
    this.setSpeedTile('loaded', '…', 'faint');
    this.setSpeedTile('jitter', '…', 'faint');
    this.setSpeedTile('loss', '…', 'faint');
    this.setSpeedNote('Measuring…');
    const empty = document.getElementById('speed-graph-empty');
    if (empty) empty.classList.add('hidden');

    const seconds = this.speedTestSeconds;
    const startedAt = Date.now();
    // Declared here so the finally block can stop them. Cancelling aborts a streaming
    // read, which throws past every clearInterval on the success path and left both
    // timers running: one pinging the link forever, one advancing the bar.
    let progressTimer = null;
    let loadedTimer = null;

    try {
      // 1. Idle latency, before anything saturates the link.
      this.setSpeedPhase('download', 'Idle latency', '');
      this.setSpeedProgress(0);
      const idle = await this.measureLatency(5, ui.abort.signal);
      if (ui.cancelled) return;
      if (idle.samples.length) {
        this.setSpeedTile('latency', `${idle.best.toFixed(1)} ms`);
        this.setSpeedTile('jitter', `${idle.jitter.toFixed(1)} ms`);
        this.setSpeedTile('loss', `${idle.loss.toFixed(0)}%`,
          idle.loss > 0 ? 'warn' : 'good');
      }

      // 2. Download, sustained for the window, with latency pings under load.
      const link = await this.fetchLinkInfo();
      const loadedPings = [];
      let loadedTimer = null;
      let downloadBytes = 0;
      let phaseStart = performance.now();

      const loadProbe = async () => {
        if (ui.cancelled) return;
        const start = performance.now();
        try {
          await fetch('/api/speed/ping', {
            headers: { 'Authorization': `Bearer ${this.token}` },
            signal: ui.abort.signal,
            cache: 'no-store'
          });
          loadedPings.push(performance.now() - start);
        } catch (e) {
          // A failed ping is data too: it counts against the loss figure while loaded.
          loadedPings.push(null);
        }
      };

      const tickProgress = () => {
        const elapsed = (performance.now() - ui.started) / 1000;
        const total = seconds * 2;
        this.setSpeedProgress(elapsed / total);
      };
      progressTimer = setInterval(tickProgress, 200);

      let lastSampleAt = 0;
      let lastBytes = 0;
      const downloadLoop = async () => {
        let n = 0;
        for (;;) {
          const elapsed = (performance.now() - phaseStart) / 1000;
          if (elapsed >= seconds || ui.cancelled) break;
          this.setSpeedPhase('download', 'Download',
            `${Math.max(0, seconds - elapsed).toFixed(1)} s left`);
          const res = await fetch(`/api/speed/down?bytes=16000000&n=${n++}`, {
            headers: { 'Authorization': `Bearer ${this.token}` },
            signal: ui.abort.signal,
            cache: 'no-store'
          });
          if (!res.ok) throw new Error(`Download failed: HTTP ${res.status}`);
          if (!res.body || !res.body.getReader) {
            const blob = await res.blob();
            downloadBytes += blob.size;
            continue;
          }
          const reader = res.body.getReader();
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            downloadBytes += value.length;
            const now = performance.now();
            if (now - lastSampleAt >= 100) {
              const delta = (downloadBytes - lastBytes) * 8 / ((now - lastSampleAt) / 1000) / 1e6;
              this.pushSpeedSample('down', delta);
              this.setSpeedValues(downloadBytes * 8 / ((now - phaseStart) / 1000) / 1e6, null);
              lastSampleAt = now;
              lastBytes = downloadBytes;
            }
          }
        }
      };

      loadedTimer = setInterval(loadProbe, 500);
      await downloadLoop();
      clearInterval(loadedTimer);
      loadedTimer = null;
      if (ui.cancelled) { clearInterval(progressTimer); return; }

      const downSeconds = (performance.now() - phaseStart) / 1000;
      const downAvg = downloadBytes * 8 / (downSeconds * 1e6);

      // 3. Upload, same window.
      phaseStart = performance.now();
      lastSampleAt = 0;
      lastBytes = 0;
      let uploadBytes = 0;
      const chunk = this.randomBytes(4_000_000);

      while ((performance.now() - phaseStart) / 1000 < seconds && !ui.cancelled) {
        const elapsed = (performance.now() - phaseStart) / 1000;
        this.setSpeedPhase('upload', 'Upload',
          `${Math.max(0, seconds - elapsed).toFixed(1)} s left`);
        await new Promise((resolve, reject) => {
          const xhr = new XMLHttpRequest();
          ui.xhr = xhr;
          const sentBefore = uploadBytes;
          xhr.open('POST', '/api/speed/up');
          xhr.setRequestHeader('Authorization', `Bearer ${this.token}`);
          xhr.upload.onprogress = event => {
            const now = performance.now();
            if (now - lastSampleAt >= 100) {
              const delta = (sentBefore + event.loaded - lastBytes) * 8
                / ((now - lastSampleAt) / 1000) / 1e6;
              this.pushSpeedSample('up', Math.max(0, delta));
              // Keep the finished download figure in view while upload runs.
              this.setSpeedValues(downAvg,
                (sentBefore + event.loaded) * 8 / ((now - phaseStart) / 1000) / 1e6);
              lastSampleAt = now;
              lastBytes = sentBefore + event.loaded;
            }
          };
          xhr.onload = () => (xhr.status === 200 ? resolve() : reject(new Error(`Upload failed: HTTP ${xhr.status}`)));
          xhr.onerror = () => reject(new Error('Upload failed'));
          xhr.onabort = () => resolve();
          try { xhr.send(chunk); } catch (e) { reject(e); }
        });
        uploadBytes += chunk.length;
      }
      clearInterval(progressTimer);
      progressTimer = null;
      if (ui.cancelled) return;

      const upSeconds = (performance.now() - phaseStart) / 1000;
      const upAvg = uploadBytes * 8 / (upSeconds * 1e6);

      // 4. Summarise. Only measured values are shown; anything else says why.
      const downStats = this.summariseSamples(ui.down);
      const upStats = this.summariseSamples(ui.up);
      const loadedValid = loadedPings.filter(v => v !== null);
      const loadedAvg = loadedValid.length
        ? loadedValid.reduce((a, b) => a + b, 0) / loadedValid.length
        : null;
      const loadedLoss = loadedPings.length
        ? (loadedPings.length - loadedValid.length) / loadedPings.length * 100
        : 0;

      const result = {
        at: startedAt,
        down: downAvg,
        up: upAvg,
        downPeak: downStats.peak,
        upPeak: upStats.peak,
        downMin: downStats.min,
        upMin: upStats.min,
        downStability: downStats.stability,
        upStability: upStats.stability,
        latency: idle.samples.length ? idle.best : null,
        jitter: idle.samples.length ? idle.jitter : null,
        loss: idle.samples.length ? idle.loss : null,
        loaded: loadedAvg,
        loadedLoss,
        bytes: downloadBytes + uploadBytes,
        seconds: downSeconds + upSeconds,
        link: link || null
      };

      this.renderSpeedResult(result);
      this.addSpeedHistory(result);
      this.setSpeedPhase('done', 'Done', '');
      this.setSpeedProgress(1);
      this.setSpeedNote(link && link.summary
        ? `${link.summary} · measured over ${result.seconds.toFixed(1)} s`
        : `Measured over ${result.seconds.toFixed(1)} s`);

      try {
        await this.postCommand('speed.report', {
          down_mbps: parseFloat(downAvg.toFixed(2)),
          up_mbps: parseFloat(upAvg.toFixed(2)),
          latency_ms: result.latency === null ? null : parseFloat(result.latency.toFixed(2)),
          jitter_ms: result.jitter === null ? null : parseFloat(result.jitter.toFixed(2)),
          at: result.at / 1000
        });
      } catch (e) {
        console.error('Could not report results:', e);
      }
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      console.error('Speed test error:', err);
      this.setSpeedPhase('error', 'Failed', '');
      this.setSpeedProgress(0);
      this.setSpeedNote(err.message || 'Speed test failed', true);
    } finally {
      // Whatever path got us here, the timers stop here.
      if (progressTimer !== null) clearInterval(progressTimer);
      if (loadedTimer !== null) clearInterval(loadedTimer);
      if (this.speedUi.phase !== 'cancelled') this.resetSpeedButton();
      this.drawSpeedGraph();
    }
  },

  // Mean, extremes and stability from the sample series. Samples under 15 ms of transfer
  // are noise from request boundaries, not throughput, so they are excluded from the minimum.
  summariseSamples(samples) {
    const values = samples.map(s => s.mbps).filter(v => Number.isFinite(v) && v > 0);
    if (!values.length) return { peak: null, min: null, stability: null };
    const mean = values.reduce((a, b) => a + b, 0) / values.length;
    const variance = values.reduce((a, b) => a + (b - mean) ** 2, 0) / values.length;
    const sd = Math.sqrt(variance);
    const meaningful = values.filter(v => v > mean * 0.05);
    return {
      peak: Math.max(...values),
      min: meaningful.length ? Math.min(...meaningful) : Math.min(...values),
      stability: Math.max(0, Math.min(100, 100 * (1 - sd / (mean || 1))))
    };
  },

  async measureLatency(count, signal) {
    // Sequential on purpose. A concurrent burst was tried and made things worse:
    // this link moves 16 KB per USB transfer, so parallel probes queue behind
    // each other and the "fastest" sample is already saturated. Sampling one at
    // a time keeps queueing out of it; the minimum is reported as latency because
    // the mean carries the browser's fixed per-request scheduling overhead, while
    // the mean is kept for jitter.
    const samples = [];
    const serverTimes = [];
    let failed = 0;
    const attempts = Math.max(1, count);
    for (let i = 0; i < attempts; i++) {
      const start = performance.now();
      try {
        const res = await fetch('/api/speed/ping', {
          headers: { 'Authorization': `Bearer ${this.token}` },
          signal,
          cache: 'no-store'
        });
        const elapsed = performance.now() - start;
        samples.push(elapsed);
        // Server timestamps let us separate its own processing from the wire.
        const body = await res.json().catch(() => null);
        if (body && typeof body.received === 'number' && typeof body.at === 'number') {
          serverTimes.push((body.at - body.received) * 1000);
        }
      } catch (e) {
        if (signal && signal.aborted) throw e;
        failed++;
      }
    }
    const avg = samples.length ? samples.reduce((a, b) => a + b, 0) / samples.length : 0;
    const best = samples.length ? Math.min(...samples) : 0;
    const serverProc = serverTimes.length
      ? serverTimes.reduce((a, b) => a + b, 0) / serverTimes.length
      : null;
    const jitter = samples.length
      ? samples.reduce((sum, v) => sum + Math.abs(v - avg), 0) / samples.length
      : 0;
    return {
      samples,
      avg,
      best,
      jitter,
      serverProc,
      loss: (failed / attempts) * 100
    };
  },

  renderSpeedResult(result) {
    this.setSpeedValues(result.down, result.up);
    this.setSpeedTile('latency', result.latency === null ? 'n/a' : `${result.latency.toFixed(1)} ms`,
      result.latency === null ? 'faint' : undefined);
    this.setSpeedTile('loaded', result.loaded === null ? 'n/a' : `${result.loaded.toFixed(1)} ms`,
      result.loaded === null ? 'faint' : (result.loaded > (result.latency || 0) * 3 ? 'warn' : undefined));
    this.setSpeedTile('jitter', result.jitter === null ? 'n/a' : `${result.jitter.toFixed(1)} ms`,
      result.jitter === null ? 'faint' : (result.jitter > 30 ? 'warn' : undefined));
    this.setSpeedTile('loss', result.loss === null ? 'n/a' : `${result.loss.toFixed(0)}%`,
      result.loss === null ? 'faint' : (result.loss > 0 ? 'warn' : 'good'));

    const set = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    };
    set('speed-detail-peak',
      `${this.formatSpeed(result.downPeak)} ↓ / ${this.formatSpeed(result.upPeak)} ↑`);
    set('speed-detail-min',
      `${this.formatSpeed(result.downMin)} ↓ / ${this.formatSpeed(result.upMin)} ↑`);
    set('speed-detail-stability',
      `${result.downStability === null ? '—' : result.downStability.toFixed(0) + '%'} ↓ / ${result.upStability === null ? '—' : result.upStability.toFixed(0) + '%'} ↑`);
    set('speed-detail-bytes', this.formatBytes(result.bytes));
    const link = result.link || {};
    set('speed-detail-link', link.name || 'Not identified');
    set('speed-detail-iface', link.interface || '—');
    set('speed-detail-linkspeed', link.link_speed_mbps ? `${link.link_speed_mbps} Mbps` : 'Not reported by the driver');
    set('speed-detail-wifi',
      link.wifi ? `${link.wifi.band || '?'} · ch ${link.wifi.channel || '?'} · ${link.wifi.signal_dbm ? link.wifi.signal_dbm + ' dBm' : 'signal n/a'}`
        : 'Not on Wi-Fi');
    set('speed-detail-when', new Date(result.at).toLocaleString());
  },

  formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return '—';
    if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
    if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
    return `${Math.round(bytes / 1e3)} kB`;
  },

  // ---- Graph ---------------------------------------------------------------

  clearCanvas(canvas) {
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 400;
    const height = canvas.clientHeight || 80;
    // Match the bitmap to the layout box, otherwise the CSS-stretched default 300x150 blurs.
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
  },

  drawSpeedGraph() {
    const canvas = document.getElementById('speed-graph');
    if (!canvas) return;
    const ui = this.speedUi;
    const empty = document.getElementById('speed-graph-empty');
    if (!ui.down.length && !ui.up.length) {
      // Nothing measured yet: an empty grid with a "1 Mbps" axis reads as a broken chart.
      this.clearCanvas(canvas);
      if (empty) empty.classList.remove('hidden');
      return;
    }
    const totalSeconds = this.speedTestSeconds * 2;
    this.paintSeries(canvas, [
      { points: ui.down, color: 'var(--accent)' },
      { points: ui.up, color: 'var(--good)' }
    ], totalSeconds);
    if (empty) empty.classList.add('hidden');
  },

  paintSeries(canvas, seriesList, totalSeconds) {
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 400;
    const height = canvas.clientHeight || 88;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const style = getComputedStyle(document.documentElement);
    const gridColor = style.getPropertyValue('--border').trim() || '#444';
    const dimColor = style.getPropertyValue('--text-faint').trim() || '#888';

    const padTop = 6;
    const padBottom = 4;
    const plotHeight = height - padTop - padBottom;

    const all = seriesList.flatMap(s => s.points.map(p => p.mbps)).filter(v => Number.isFinite(v));
    const peak = Math.max(1, ...all);

    // Horizontal guides, same muted border colour the rest of the app uses.
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    for (let i = 1; i <= 2; i++) {
      const y = padTop + (plotHeight * i) / 3;
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(width, y + 0.5);
      ctx.stroke();
    }

    seriesList.forEach(series => {
      if (!series.points.length) return;
      if (series.points.length === 1) {
        // One run has no line to draw; a dot still shows where it sits.
        const point = series.points[0];
        const x = Math.min(width, (point.t / 1000 / totalSeconds) * width);
        const y = padTop + plotHeight - Math.min(1, point.mbps / peak) * plotHeight;
        ctx.fillStyle = series.color;
        ctx.beginPath();
        ctx.arc(Math.max(3, Math.min(width - 3, x)), y, 3, 0, Math.PI * 2);
        ctx.fill();
        return;
      }
      ctx.beginPath();
      series.points.forEach((point, index) => {
        const x = Math.min(width, (point.t / 1000 / totalSeconds) * width);
        const y = padTop + plotHeight - Math.min(1, point.mbps / peak) * plotHeight;
        if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = series.color;
      ctx.lineWidth = 2;
      ctx.lineJoin = 'round';
      ctx.stroke();
    });

    // Scale marker so the line has meaning.
    ctx.fillStyle = dimColor;
    ctx.font = '10px system-ui, sans-serif';
    ctx.fillText(`${this.formatSpeed(peak)} ${this.speedUnit(peak)}`, 2, padTop + 8);
  },

  // ---- History -------------------------------------------------------------

  loadSpeedHistory() {
    try {
      const raw = localStorage.getItem('ib_speed_history');
      const parsed = raw ? JSON.parse(raw) : [];
      this.speedUi.history = Array.isArray(parsed) ? parsed.slice(-20) : [];
    } catch (e) {
      this.speedUi.history = [];
    }
  },

  addSpeedHistory(result) {
    const entry = {
      at: result.at,
      down: result.down,
      up: result.up,
      latency: result.latency,
      link: result.link ? result.link.name : '',
      interface: result.link ? result.link.interface : ''
    };
    const history = [...this.speedUi.history, entry].slice(-20);
    this.speedUi.history = history;
    try { localStorage.setItem('ib_speed_history', JSON.stringify(history)); } catch (e) {}
    this.renderSpeedHistory();
  },

  renderSpeedHistory() {
    const list = document.getElementById('speed-history-list');
    const empty = document.getElementById('speed-trend-empty');
    const history = this.speedUi.history;
    if (empty) empty.classList.toggle('hidden', history.length > 0);

    if (list) {
      list.innerHTML = history.slice().reverse().map(item => {
        const when = new Date(item.at).toLocaleString();
        return `<li class="speed-history-item">
          <span class="speed-history-link">${this.escapeHtml(item.link || '—')}</span>
          <b>${this.formatSpeed(item.down)} ↓</b>
          <b>${this.formatSpeed(item.up)} ↑</b>
          <span>${this.escapeHtml(when)}</span>
        </li>`;
      }).join('');
    }
    this.drawSpeedTrend();
  },

  drawSpeedTrend() {
    const canvas = document.getElementById('speed-trend');
    if (!canvas) return;
    const history = this.speedUi.history.slice(-20);
    if (!history.length) {
      this.clearCanvas(canvas);
      return;
    }
    const points = history.map((item, index) => ({
      t: index,
      down: Number.isFinite(item.down) ? item.down : 0,
      up: Number.isFinite(item.up) ? item.up : 0
    }));
    const maxIndex = Math.max(1, points.length - 1);
    const style = getComputedStyle(document.documentElement);
    const down = points.map(p => ({ t: (p.t / maxIndex) * 1000, mbps: p.down }));
    const up = points.map(p => ({ t: (p.t / maxIndex) * 1000, mbps: p.up }));
    this.paintSeries(canvas, [
      { points: down, color: style.getPropertyValue('--accent').trim() || '#4da6ff' },
      { points: up, color: style.getPropertyValue('--good').trim() || '#4caf50' }
    ], 1);
  },

  capitalize(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .split(/[._-]/)
      .map(w => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase())
      .join(' ');
  },

  num(value) {
    if (value === null || value === undefined || value === '') return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  },

  escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }
};

// Initialize on load
// One unguarded element lookup used to abort the wiring pass and leave a blank page
// with nothing to go on. Name the failure instead of hiding it.
window.addEventListener('error', (event) => {
  const target = document.getElementById('toast-container');
  const message = `UI failed to start: ${event.message || 'unknown error'}`;
  console.error(message, event.error);
  if (!target) return;
  const banner = document.createElement('div');
  banner.className = 'toast error';
  banner.setAttribute('role', 'alert');
  banner.textContent = message;
  banner.style.cssText = 'position:fixed;top:8px;left:8px;z-index:9999';
  target.appendChild(banner);
}, true);

document.addEventListener('DOMContentLoaded', () => app.init());
