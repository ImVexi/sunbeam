/* Sunbeam web client — Pairing page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    /** Approve a pairing request aimed at the second host, from the Pairing page. */
    bindSecondPair() {
      if (this._secondPairBound) return;
      const button = document.getElementById('pair-second-approve');
      const field = document.getElementById('pair-second-pin');
      if (!button || !field) return;
      this._secondPairBound = true;
      button.addEventListener('click', async () => {
        const slotRow = ((this.state?.pairing || {}).slots || []).find(r => (r.pending || []).length);
        const waiting = (slotRow?.pending || [])[0];
        const pin = field.value.trim();
        if (!waiting) { field.focus(); return; }
        if (!pin && !slotRow?.pin_known) { field.focus(); return; }
        const result = await this.postCommand('pairing.pin', { slot: Number(slotRow.slot), pin, name: waiting.name || '' });
        document.getElementById('pair-second-note').textContent = result && result.ok === false
          ? `Not approved: ${result.error || 'unknown'}`
          : 'Approved. The device connects in a moment.';
        field.value = '';
      });
    },

    async loadPairingPage(force = false) {
      const s = this.state;
      if (!s) return;
      // applyState runs on every push. Only redraw the client list while this page is
      // on screen, so a Revoke button is not rebuilt under the user's finger elsewhere.
      if (this.currentPage !== 'pairing' && !force) return;

      const remote = s.remote || {};

      // A device asking to pair with the second (extra) host shows up here as well.
      const slotRows = ((s.pairing || {}).slots || []).filter(r => (r.pending || []).length);
      const secondCard = document.getElementById('pair-second-card');
      if (secondCard) {
        secondCard.hidden = !slotRows.length;
        if (slotRows.length) {
          const w = slotRows[0].pending[0];
          document.getElementById('pair-second-note').textContent =
            `${w.name || 'A device'} (${w.address || 'unknown address'}) is asking to pair with ${slotRows[0].name}. ` +
            'Type the digits it is showing, then approve.';
        }
      }

      this.bindSecondPair();

      const address = document.getElementById('pair-address');
      if (address) {
        // A published name beats an address: it survives the interface changing.
        const port = remote.port || window.location.port || 8787;
        const name = s.app?.mdns || '';
        const host = s.app?.host || window.location.hostname;
        address.textContent = name ? `${name}:${port}` : `${host}:${port}`;
      }

      // The pairing code and its expiry are in the snapshot, so they work from every
      // paired device. The old `/api/pair/code` fetch was loopback-only and left
      // "Expires in —" on every remote browser.
      const code = remote.pairing_code || s.sunshine?.pin || '';
      const pinEl = document.getElementById('pin-code');
      if (pinEl) pinEl.textContent = code || '—';
      const expiryEl = document.getElementById('pin-expires');
      if (expiryEl) {
        const expiresAt = Number(remote.pairing_code_expires_at || 0);
        if (!expiresAt) {
          expiryEl.textContent = 'No code is active right now.';
        } else {
          const leftMs = expiresAt * 1000 - Date.now();
          if (leftMs <= 0) {
            expiryEl.textContent = 'Expired. A new code is issued when the host is asked for one.';
          } else {
            const mins = Math.ceil(leftMs / 60000);
            expiryEl.textContent = `Expires in ${mins} min`;
          }
        }
      }

      // Clients come from the same snapshot, so the list, the connection dot and a
      // revoke all update by push.
      const list = document.getElementById('clients-list');
      if (!list) return;
      const clients = remote.clients || [];
      list.innerHTML = '';
      if (!clients.length) {
        list.innerHTML = '<p class="text-dim">No devices are paired yet.</p>';
        return;
      }
      clients.forEach(c => {
        const card = document.createElement('div');
        card.className = 'client-card';
        card.innerHTML = `
          <div class="client-info">
            <div class="client-name">${this.escapeHtml(c.name || 'Unnamed device')}</div>
            <div class="client-meta">${this.escapeHtml(c.id || '')} • ${c.connected ? '🟢 Connected' : '⚪ Offline'}</div>
          </div>
          <button class="btn btn-secondary btn-small" data-id="${this.escapeHtml(c.id || '')}">Revoke</button>
        `;
        card.querySelector('button').addEventListener('click', () => {
          this.confirmAction('Revoke device?', `${c.name || 'This device'} will be disconnected.`, 'revoke', { id: c.id });
        });
        list.appendChild(card);
      });
    }
  });
})(window);
