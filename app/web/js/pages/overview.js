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
      btn.textContent = s.status?.stream_live ? 'Stop stream' : 'Start stream';
      btn.classList.toggle('btn-primary', !s.status?.stream_live);
      btn.classList.toggle('btn-warn', s.status?.stream_live);

      // The dock's green dot stands in for the old "Connected" pill while a stream is live.
      const live = Boolean(s.status?.stream_live);
      const dot = document.getElementById('dock-live-dot');
      if (dot) dot.hidden = !live;
      const dockLive = document.getElementById('dock-live');
      if (dockLive) dockLive.setAttribute('aria-label', live ? 'Live, streaming now' : 'Live');

      // Warnings: a count on a button; the list opens in a bottom sheet.
      const warnings = s.status?.warnings || [];
      const badge = document.getElementById('warnings-badge');
      if (badge) {
        badge.hidden = warnings.length === 0;
        const text = document.getElementById('warnings-badge-text');
        if (text) text.textContent = `${warnings.length} ${warnings.length === 1 ? 'warning' : 'warnings'}`;
      }
      const list = document.getElementById('warnings-list');
      if (list) {
        list.innerHTML = '';
        warnings.forEach(w => {
          const li = document.createElement('li');
          li.className = 'list-item warning';
          li.textContent = w;
          list.appendChild(li);
        });
      }
      const sub = document.getElementById('warnings-sheet-subtitle');
      if (sub) sub.textContent = warnings.length ? `${warnings.length} to look at` : 'Nothing to report.';
      if (!warnings.length) this.closeWarningsSheet();

      this.loadGlances(s);

      // The path to the client is chosen automatically; the Network page reports it.
    },

    /** Big, glanceable numbers at the top of each view. Every value is optional. */
    loadGlances(s) {
      const set = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
      };
      const session = s.stream?.session || {};
      const conns = s.status?.connections || [];
      const inUse = conns.find(c => c.state === 'in-use') || conns[0] || {};
      const latency = this.num(inUse.latency_ms);

      // Live
      set('live-device', session.client || (s.status?.stream_live ? 'Unknown' : 'None'));
      set('live-fps', session.fps ? `${session.fps} fps` : '—');
      set('live-latency', latency !== null ? `${Math.round(latency * 10) / 10} ms` : '—');

      // Display
      set('display-glance-mode', this.modeLabel(s.display?.mode));
      set('display-glance-size', s.display?.resolution || 'No size in force');

      // Network
      const net = s.network || {};
      set('network-glance-path', net.summary?.path || '—');
      set('network-glance-note', net.path?.reason || '');
      set('network-glance-latency', latency !== null ? `${Math.round(latency * 10) / 10} ms` : '—');
      set('network-glance-internet', net.summary?.internet || '—');

      // Devices
      const apple = s.apple || {};
      const present = apple.present !== false && !apple.warming && apple.device;
      set('devices-glance-name', present ? (apple.device.name || 'iPad') : 'No iPad on the cable');
      set('devices-glance-note', present ? [apple.device.model, apple.device.ios].filter(Boolean).join(' · ')
        : (apple.warming ? 'Asking the device.' : (apple.reason || '')));
      const level = this.num(apple.battery?.level);
      set('devices-glance-battery', present && level !== null ? `${Math.round(level)}%` : '—');
      set('devices-glance-clients', (s.remote?.clients || []).length);
    },

    openWarningsSheet() {
      const sheet = document.getElementById('warnings-sheet');
      const scrim = document.getElementById('warnings-scrim');
      if (!sheet) return;
      this.openSheet(sheet, scrim);
      const close = document.getElementById('warnings-sheet-close');
      if (close && close.focus) close.focus();
    },

    closeWarningsSheet() {
      this.closeSheet(document.getElementById('warnings-sheet'), document.getElementById('warnings-scrim'));
    }
  });
})(window);

