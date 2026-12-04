/* Sunbeam web client — Overview page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    loadOverviewPage() {
      const s = this.state;
      if (!s) return;

      document.getElementById('status-app-name').textContent = s.app?.name || '—';
      document.getElementById('status-app-version').textContent = s.app?.version || '—';
      document.getElementById('status-app-host').textContent = s.app?.host || '—';
      const sunshineEl = document.getElementById('status-sunshine');
      if (sunshineEl) sunshineEl.textContent = this.capitalize(s.status?.sunshine || 'unknown');
      document.getElementById('status-stream-live').textContent = s.status?.stream_live ? 'Live' : 'Stopped';
      document.getElementById('status-display-mode').textContent = this.modeLabel(s.display?.mode);
      document.getElementById('status-resolution').textContent = s.display?.resolution || '—';

      // Stream button
      const btn = document.getElementById('btn-stream-toggle');
      btn.dataset.command = s.status?.stream_live ? 'stream.stop' : 'stream.start';
      btn.textContent = s.status?.stream_live ? '⏹ Stop Stream' : '▶ Start Stream';
      btn.classList.toggle('btn-primary', !s.status?.stream_live);
      btn.classList.toggle('btn-warn', s.status?.stream_live);

      // Warnings
      const warnings = s.status?.warnings || [];
      const card = document.getElementById('warnings-card');
      if (warnings.length > 0) {
        card.style.display = 'block';
        const list = document.getElementById('warnings-list');
        list.innerHTML = '';
        warnings.forEach(w => {
          const li = document.createElement('li');
          li.className = 'list-item warning';
          li.textContent = w;
          list.appendChild(li);
        });
      } else {
        card.style.display = 'none';
      }

      // The path to the client is chosen automatically; the Network page reports it.
    }
  });
})(window);
