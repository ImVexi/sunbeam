/* Sunbeam web client — Input page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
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

      // Profile toggles. Three stored keys in older profiles (large_targets,
      // shaded_corners, floating_button) are read by nothing, so they are not offered:
      // a switch that changes no pixel is the exact failure this panel avoids.
      const inert = new Set(['large_targets', 'shaded_corners', 'floating_button']);
      const toggles = document.getElementById('profile-toggles');
      toggles.innerHTML = '';
      const entries = Object.entries(s.profiles?.toggles || {})
        .filter(([name]) => !inert.has(name));
      if (!entries.length) {
        toggles.innerHTML = '<p class="text-dim">No profile options are available for this profile.</p>';
      }
      entries.forEach(([name, enabled]) => {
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
          // Read the state at tap time; the closure value goes stale between pushes,
          // and two taps used to send the same value twice.
          const want = !(this.state?.profiles?.toggles?.[key]);
          this.sendCommand('profile.toggle', { name, enabled: want });
        });
        toggles.appendChild(toggle);
      });
    }
  });
})(window);
