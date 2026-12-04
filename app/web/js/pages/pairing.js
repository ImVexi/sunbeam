/* Sunbeam web client — Pairing page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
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
    }
  });
})(window);
