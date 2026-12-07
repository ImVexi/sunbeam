/* Sunbeam web client — Display page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    loadDisplayPage() {
      const s = this.state;
      if (!s) return;
      const display = s.display || {};

      // Mode segmented, plus what the chosen mode actually means.
      const mode = display.mode || 'idle';
      // The buttons show the saved choice (vdisplay.conf) even with no session, and are
      // never disabled: a tap while idle is saved and applies when the stream starts. A
      // disabled button swallowed the tap whenever the state briefly read idle.
      const chosen = mode === 'idle' ? (display.saved_mode || '') : mode;
      document.querySelectorAll('#display-mode-segmented .segmented-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === chosen);
        btn.disabled = false;
        btn.title = mode === 'idle'
          ? 'No session yet: the choice is saved and applies when the stream starts.'
          : '';
      });
      const startBtn = document.getElementById('display-start-session');
      if (startBtn) {
        startBtn.hidden = mode !== 'idle';
        startBtn.disabled = mode !== 'idle';
      }
      const modeNotes = {
        only: 'The laptop panel switches off. The iPad is the only screen, and therefore the primary one.',
        extended: 'The laptop panel stays primary on the left, the iPad extends to its right.',
      };
      document.getElementById('display-mode-note').textContent = modeNotes[mode]
        || 'No session is running, so there is no virtual screen to arrange. Start one here.';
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
      this.renderSecondDevice();
    },

    /* ---- Second device (extra Sunshine instance, slot 1) -------------------------- */
    secondDeviceModel() {
      const s = this.state || {};
      const row = (s.instances || []).find(r => Number(r.slot) === 1) || null;
      const pairing = ((s.pairing || {}).slots || []).find(r => Number(r.slot) === 1) || null;
      const busy = this._secondBusy || null;           // 'adding' | 'removing' | null
      let state = 'off';
      let reason = this._secondError || '';
      if (row) {
        state = row.state || (row.active ? 'waiting' : 'error');
        if (state === 'error') reason = row.reason || reason || 'the service is not running';
      }
      if (busy === 'adding' && !row) state = 'starting';
      if (busy === 'removing' && row) state = 'stopping';
      if (!row && !busy && reason) state = 'error-off';
      return { row, pairing, state, reason };
    },

    renderSecondDevice() {
      const card = document.getElementById('second-device-card');
      if (!card) return;
      this.bindSecondDevice();
      const { row, pairing, state, reason } = this.secondDeviceModel();
      const on = Boolean(row) || state === 'starting';
      const toggle = document.getElementById('second-device-toggle');
      toggle.classList.toggle('active', on);
      toggle.setAttribute('aria-checked', on ? 'true' : 'false');
      toggle.setAttribute('aria-busy', state === 'starting' || state === 'stopping' ? 'true' : 'false');
      toggle.disabled = state === 'starting' || state === 'stopping';

      const words = {
        off: 'Off: every device sees the same screen.',
        'error-off': `Could not turn it on: ${reason}`,
        starting: 'Starting the second screen…',
        stopping: 'Turning it off…',
        waiting: 'On: waiting for the second device to connect.',
        connected: `On: ${row?.client || 'a device'} is connected${row?.mode ? ' (' + row.mode + ')' : ''}.`,
        error: `Problem: ${reason}`,
      };
      const status = document.getElementById('second-device-status');
      status.dataset.state = state === 'error-off' ? 'error' : (state === 'stopping' ? 'starting' : state);
      document.getElementById('second-device-status-text').textContent = words[state] || words.off;

      const details = document.getElementById('second-device-details');
      details.hidden = !row;
      document.getElementById('second-device-note').hidden = Boolean(row);
      if (!row) return;

      document.getElementById('second-device-name').textContent = row.name || '—';
      document.getElementById('second-device-short').textContent = (row.name || '').replace(/-\d+$/, '');
      const addrs = (row.addresses || []);
      const addrBox = document.getElementById('second-device-addresses');
      addrBox.textContent = addrs.length
        ? addrs.map(a => `${a.text}${a.label ? ' (' + a.label + ')' : ''}`).join('\n')
        : `port ${row.ports?.http || 48089} on this laptop`;
      addrBox.style.whiteSpace = 'pre-line';
      document.getElementById('second-device-client').textContent =
        row.client ? `${row.client}${row.mode ? ' · ' + row.mode : ''}` : 'none yet';
      const pos = document.getElementById('second-device-position');
      if (document.activeElement !== pos) pos.value = row.position || 'right';
      const displays = (this.state?.display || {}).mode;
      document.getElementById('second-device-position-note').textContent =
        displays === 'only' ? 'Left and above need the laptop panel on; switch to Both first.' : '';

      const errBox = document.getElementById('second-device-error');
      errBox.hidden = state !== 'error';
      errBox.textContent = state === 'error' ? reason : '';

      // A device is asking to pair with the second host.
      const pendingRows = pairing?.pending || [];
      const waiting = pendingRows[0];
      const pairBox = document.getElementById('second-device-pair');
      pairBox.hidden = !waiting;
      if (waiting) {
        const link = (waiting.link || '').split(' (')[0];
        const known = Boolean(pairing?.pin_known);
        document.getElementById('second-device-pair-note').textContent =
          `${waiting.name || 'A device'} (${waiting.address || 'unknown address'}${link ? ', ' + link : ''}) ` +
          (known ? 'is asking to pair.' : 'is asking to pair. Type the digits it is showing.');
        document.getElementById('second-device-pin').hidden = known;
      }
    },

    bindSecondDevice() {
      if (this._secondBound) return;
      this._secondBound = true;
      const sleep = ms => new Promise(r => setTimeout(r, ms));
      document.getElementById('second-device-toggle').addEventListener('click', async () => {
        const { row } = this.secondDeviceModel();
        this._secondError = '';
        if (!row) {
          this._secondBusy = 'adding';
          this.renderSecondDevice();
          const result = await this.postCommand('instances.add',
            { slot: 1, position: 'right', copy_pairing: true });
          if (result && result.ok === false) this._secondError = result.error || 'it did not start';
          this._secondBusy = null;
        } else {
          this._secondBusy = 'removing';
          this.renderSecondDevice();
          const result = await this.postCommand('instances.remove', { slot: 1 });
          if (result && result.ok === false) this._secondError = result.error || 'it did not stop';
          this._secondBusy = null;
        }
        this.renderSecondDevice();
      });
      document.getElementById('second-device-position').addEventListener('change', async e => {
        const side = e.target.value;
        const result = await this.postCommand('instances.layout.set',
          { positions: { 1: side }, apply: true });
        const note = document.getElementById('second-device-position-note');
        if (result && result.ok === false) {
          note.textContent = result.error || 'could not move it';
        } else if (result && result.applied === false && result.reason) {
          note.textContent = result.reason;
        } else {
          note.textContent = '';
        }
      });
      document.getElementById('second-device-approve').addEventListener('click', async () => {
        const field = document.getElementById('second-device-pin');
        const pin = field.value.trim();
        const slotRow = ((this.state?.pairing || {}).slots || []).find(r => Number(r.slot) === 1);
        const waiting = (slotRow?.pending || [])[0];
        if (!pin && !slotRow?.pin_known) { field.focus(); return; }
        const result = await this.postCommand('pairing.pin',
          { slot: 1, pin, name: waiting?.name || '' });
        if (result && result.ok === false) {
          document.getElementById('second-device-pair-note').textContent =
            `Not approved: ${result.error || 'unknown'}`;
        }
        field.value = '';
      });
    }
  });
})(window);
