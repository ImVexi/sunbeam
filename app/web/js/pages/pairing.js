/* Sunbeam web client — Pairing page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    // A Sunshine pairing PIN is exactly four digits. Anything else is a typo, and
    // sending it spends a Sunshine attempt for nothing.
    isValidPin(value) {
      return /^[0-9]{4}$/.test(String(value === null || value === undefined ? '' : value).trim());
    },

    // Approve stays disabled until its own field holds four digits. Re-run after every
    // render: the manual box also disables when no request is waiting.
    syncPinButtons(root = document) {
      root.querySelectorAll('[data-pin-approve]').forEach(btn => {
        const holder = btn.closest('.pair-banner-actions, .inline-field, .pairing-request-actions');
        const input = holder ? holder.querySelector('[data-pin-input]') : null;
        btn.disabled = !input || input.disabled || !this.isValidPin(input.value);
      });
    },

    // The pending list is rebuilt from state on every push. Rows are keyed by request
    // id and reconciled in place: a full rebuild once a second would wipe the PIN the
    // user is halfway through typing, while a cached row would show a request that is
    // already gone.
    renderPairingRequests() {
      const pairing = this.state?.pairing || {};
      const pending = Array.isArray(pairing.pending) ? pairing.pending : [];

      const errorMessage = typeof pairing.error === 'string' ? pairing.error.trim() : '';
      const errorEl = document.getElementById('pairing-error');
      if (errorEl) {
        errorEl.textContent = errorMessage;
        errorEl.hidden = !errorMessage;
      }

      const list = document.getElementById('pairing-requests');
      if (!list) return;

      // A refusal is the useful message; "no device is asking" would bury it.
      const empty = document.getElementById('pairing-requests-empty');
      if (empty) empty.hidden = pending.length > 0 || Boolean(errorMessage);

      const seen = new Set();
      pending.forEach(req => {
        const id = String(req.id === null || req.id === undefined ? '' : req.id);
        if (!id) return;
        seen.add(id);

        let row = Array.from(list.querySelectorAll('.pairing-request'))
          .find(el => el.dataset.id === id);
        if (!row) {
          row = document.createElement('div');
          row.className = 'client-card pairing-request';
          row.dataset.id = id;
          row.innerHTML = `
            <div class="client-info">
              <div class="client-name request-name"></div>
              <div class="client-meta request-meta"></div>
            </div>
            <div class="pairing-request-actions">
              <input type="text" class="text-input pin-input" data-pin-input
                     inputmode="numeric" pattern="[0-9]{4}" maxlength="4"
                     autocomplete="one-time-code" placeholder="PIN">
              <button type="button" class="btn btn-primary btn-compact" data-pin-approve>Approve</button>
              <button type="button" class="btn btn-secondary btn-compact" data-action="cancel">Cancel request</button>
            </div>`;
          list.appendChild(row);
        }

        const name = req.name || 'A client';
        const link = (req.link || '').split(' (')[0];
        row.querySelector('.request-name').textContent = name;
        row.querySelector('.request-meta').textContent =
          `${req.address || 'address unknown'}${link ? ' over ' + link : ''}`;
        row.querySelector('[data-pin-input]').setAttribute('aria-label', `Pairing PIN for ${name}`);
        // Append in state order; appendChild on an existing row moves it, not copies it.
        list.appendChild(row);
      });

      Array.from(list.querySelectorAll('.pairing-request')).forEach(el => {
        if (!seen.has(el.dataset.id)) el.remove();
      });

      this.syncPinButtons(list);
    },

    async loadPairingPage(force = false) {
      const s = this.state;
      if (!s) return;
      // applyState runs on every push (about once a second). Rebuilding the client list
      // there replaced the Revoke button under the user's finger and re-fetched twice a
      // second. Only touch this page while it is on screen, or when explicitly asked.
      if (this.currentPage !== 'pairing' && !force) return;

      // Pending requests and failures come from the live state snapshot; applyState
      // calls this on every push, so the list never shows a request that has gone.
      this.renderPairingRequests();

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
    }
  });
})(window);
