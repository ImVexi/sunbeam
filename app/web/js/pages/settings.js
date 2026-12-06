/* Sunbeam web client — Settings page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    loadSettingsPage() {
      const s = this.state;
      if (!s) return;

      document.getElementById('settings-app-version').textContent = s.app?.version || '—';
      // Two versions, both live: what this page actually loaded, and what the host is
      // running now. The Update button in core.js appears only when they differ.
      document.getElementById('settings-frontend-version').textContent = this.frontendVersion || '—';
      document.getElementById('settings-backend-version').textContent = s.app?.backend_version || '—';
      const status = document.getElementById('reload-status');
      if (status) {
        status.textContent = this.updateAvailable()
          ? `A newer build is running on the host (${s.app.backend_version}). Update to load it.`
          : 'Up to date. This page is running the version the host is serving.';
      }
      this.applyUpdateState();
      document.getElementById('settings-config-path').textContent = s.sunshine?.config_path || '—';

      // Themes
      const themeContainer = document.getElementById('theme-selector');
      themeContainer.innerHTML = '';
      const activeTheme = s.theme?.active?.id;
      (s.theme?.available || []).forEach(theme => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `theme-btn ${theme.id === activeTheme ? 'active' : ''}`;
        btn.textContent = theme.name;
        btn.addEventListener('click', () => this.sendCommand('theme.select', { id: theme.id }));
        themeContainer.appendChild(btn);
      });

      // Profiles
      const profileContainer = document.getElementById('profile-selector');
      profileContainer.innerHTML = '';
      const profiles = s.profiles?.names || {};
      Object.entries(profiles).forEach(([id, name]) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `theme-btn ${id === s.profiles?.current ? 'active' : ''}`;
        btn.textContent = name;
        btn.addEventListener('click', () => this.sendCommand('profile.select', { id }));
        profileContainer.appendChild(btn);
      });

      // Remote clients
      const clientsContainer = document.getElementById('remote-clients');
      clientsContainer.innerHTML = '';
      (s.sunshine?.clients || []).forEach(c => {
        const card = document.createElement('div');
        card.className = 'client-card';
        card.innerHTML = `
          <div class="client-info">
            <div class="client-name">${this.escapeHtml(c.name || 'Unknown')}</div>
            <div class="client-meta">${c.connected ? '🟢 Connected' : '⚪ Offline'}</div>
          </div>
          <button class="btn btn-secondary btn-small" data-id="${c.id}">Revoke</button>
        `;
        card.querySelector('button').addEventListener('click', () => {
          this.confirmAction('Revoke Client?', 'The remote connection will be terminated.', 'revoke', { id: c.id });
        });
        clientsContainer.appendChild(card);
      });

      // Audit log
      const auditTbody = document.getElementById('audit-tbody');
      auditTbody.innerHTML = '';
      (s.audit?.slice(0, 50) || []).forEach(entry => {
        const tr = document.createElement('tr');
        const time = new Date(entry.at * 1000).toLocaleString();
        tr.innerHTML = `
          <td>${time}</td>
          <td>${entry.action}</td>
          <td>${this.escapeHtml(entry.detail || '')}</td>
        `;
        auditTbody.appendChild(tr);
      });
    }
  });
})(window);
