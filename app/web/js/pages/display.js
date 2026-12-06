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
      document.querySelectorAll('#display-mode-segmented .segmented-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === mode);
        // With no session there is no virtual screen to arrange. The buttons say why
        // through `title` and the note, and a Start session button takes their place.
        btn.disabled = mode === 'idle';
        btn.title = mode === 'idle'
          ? 'Start a session first: there is no virtual screen to arrange yet.'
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
    }
  });
})(window);
