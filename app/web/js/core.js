/* Sunbeam web client — core state, page switching and shared helpers.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    token: localStorage.getItem('ib_session') || null,

    ws: null,

    wsReconnectAttempts: 0,

    wsReconnectBase: 1000,

    wsReconnectCap: 10000,

    wsReconnectTimer: null,

    resyncing: false,

    state: null,

    currentPage: 'live',

    pendingCommand: null,

    disruptiveCommands: new Set(['stream.stop', 'display.mode', 'sunshine.restart', 'revoke', 'network.hotspot_mode']),

    speedTestRunning: false,

    backendFailures: 0,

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

    /* The panel has five views. Every older page name still resolves to one of them
     * (deep links, scripts and tests call navigateTo('pairing') and friends), and the
     * page's own block is scrolled into view inside it. */
    pageViews: {
      live: 'live', dashboard: 'live', overview: 'live',
      display: 'display',
      network: 'network',
      devices: 'devices', ipad: 'devices', pairing: 'devices', input: 'devices',
      more: 'more', streaming: 'more', telemetry: 'more', settings: 'more'
    },

    viewLabels: { live: 'Live', display: 'Display', network: 'Network', devices: 'Devices', more: 'More' },

    viewOf(page) {
      return this.pageViews[page] || null;
    },

    /** True while `page` (or any alias that shares its view) is the one on screen. */
    isPageActive(page) {
      const view = this.viewOf(page);
      return Boolean(view) && this.viewOf(this.currentPage) === view;
    },

    activatePage(page) {
      const view = this.viewOf(page) || 'live';
      document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.dataset.view === view));

      document.querySelectorAll('#tab-bar [data-page]').forEach(el => {
        const on = el.dataset.page === view;
        el.classList.toggle('active', on);
        if (on) el.setAttribute('aria-current', 'page');
        else el.removeAttribute('aria-current');
      });

      document.getElementById('page-title').textContent = this.viewLabels[view];

      // Every view is rendered from the pushed snapshot. There is no per-page polling
      // and no "refresh on entry": the socket is the only transport.
      if (view === 'devices') {
        this.loadPairingPage(true);
      }
      if (view === 'live' && this.dashboardReady) {
        this.startDashboardAnimation();
      }
      // A preview is only captured while the live view is visible: leaving it
      // or hiding the tab stops the requests, and the server stops with them.
      if (view === 'live') {
        if (this.renderDashboardPreview) this.renderDashboardPreview(this.state);
      } else if (this.stopDashboardPreview) {
        this.stopDashboardPreview();
      }

      // An alias such as 'pairing' lands on its own block inside the view.
      const scroller = document.getElementById('pages');
      const block = page !== view ? document.getElementById(`page-${page}`) : null;
      if (block && block.dataset.block && scroller) {
        scroller.scrollTop = Math.max(0, block.offsetTop - 8);
      } else if (scroller) {
        scroller.scrollTop = 0;
      }
    },

    navigateTo(page) {
      if (!this.viewOf(page)) return;
      const view = this.viewOf(page);
      const sameView = this.viewOf(this.currentPage) === view;
      // Tapping the dock item you are already on does nothing; asking for a block
      // inside the current view (an alias) still scrolls to it.
      if (this.currentPage === page || (sameView && page === view)) {
        this.currentPage = page;
        return;
      }

      this.activatePage(page);
      this.currentPage = page;
    },

    applyState() {
      if (!this.state) return;

      this.applyUpdateState();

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

        // A glass theme needs the page to know: the blur itself is CSS, applied to every
        // surface at once, and there is no per-colour way to ask for it.
        const glass = theme.glass === true;
        document.body.classList.toggle('is-glass', glass);
        document.body.classList.toggle('is-dark', theme.dark !== false);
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
      this.renderSpeedAdvice();
      this.renderDashboard();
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
    },

    frontendVersion: '',

    updateAvailable() {
      // The version this tab actually loaded, against the version the host is running.
      // Equal means there is nothing to update; the button stays out of the way.
      const backend = String(this.state?.app?.backend_version || '');
      const loaded = String(this.frontendVersion || '');
      return Boolean(backend && loaded && backend !== loaded);
    },

    applyUpdateState() {
      const btn = document.getElementById('btn-reload-app');
      if (!btn) return;
      const available = this.updateAvailable();
      btn.style.display = available ? '' : 'none';
      const card = document.getElementById('app-update-card');
      if (card) card.classList.toggle('update-available', available);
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
    }
  });
})(window);
