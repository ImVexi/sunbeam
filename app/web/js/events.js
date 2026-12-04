/* Sunbeam web client — DOM event wiring.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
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
    }
  });
})(window);
