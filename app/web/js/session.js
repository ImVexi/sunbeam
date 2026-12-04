/* Sunbeam web client — pairing, session and state transport.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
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
    }
  });
})(window);
