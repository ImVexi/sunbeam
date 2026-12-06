/* Sunbeam web client — iPad and touch page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    // Pairing status is updated independently of the touch card: applyState calls it on
    // every push even when the snapshot carries no touch section.
    loadPairingStatus() {
      const pairing = this.state?.pairing;
      if (!pairing) return;

      const pending = Array.isArray(pairing.pending) ? pairing.pending : [];
      const waiting = pending[0];
      const error = typeof pairing.error === 'string' ? pairing.error.trim() : '';

      // A different request means the PIN in the field belongs to the previous one.
      const requestId = waiting ? String(waiting.id === null || waiting.id === undefined ? '' : waiting.id) : '';
      if (this._pairRequestId !== requestId) {
        this._pairRequestId = requestId;
        ['pair-request-pin', 'manual-pin'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.value = '';
        });
      }

      const status = document.getElementById('pairing-status');
      if (status) {
        const last = pairing.last || {};
        status.classList.toggle('rejected', Boolean(error));
        if (error) {
          // Sunshine refused or did not answer. That reason is the useful part, so it
          // replaces the cheerful "waiting" line instead of hiding behind it.
          status.textContent = error;
        } else if (!pairing.has_credentials) {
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
      if (card) card.classList.toggle('attention', Boolean(waiting));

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

      // Without a request there is nothing a typed PIN could be matched to.
      const manual = document.getElementById('manual-pin');
      const manualNote = document.getElementById('manual-pin-note');
      if (manual) {
        manual.disabled = !waiting;
        manual.placeholder = waiting ? '1234' : 'No device is asking to pair';
      }
      if (manualNote) {
        manualNote.hidden = Boolean(waiting);
        manualNote.textContent = waiting ? '' : 'No device is asking to pair';
      }

      this.syncPinButtons();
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
    }
  });
})(window);
