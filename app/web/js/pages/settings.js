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
      // Two numbers, because "did the reload actually take" was previously unanswerable:
      // the build this page was loaded from, and the build the server is offering now.
      const build = document.getElementById('settings-build');
      const served = s.app?.build || '';
      if (served) {
        const freshLoad = new URLSearchParams(window.location.search).has('v');
        let running = localStorage.getItem('ib_running');
        if (!running || freshLoad) {
          running = served;
          localStorage.setItem('ib_running', served);
        }
        if (build) {
          build.textContent = running === served ? served : `${running} (served: ${served})`;
        }
        const status = document.getElementById('reload-status');
        if (running !== served && status) {
          status.textContent = `A newer build is on the server (${served}). Tap Check for updates.`;
        } else if (status) {
          let pending = null;
          try { pending = sessionStorage.getItem('ib_reload_pending'); } catch (e) {}
          if (pending !== null) {
            try { sessionStorage.removeItem('ib_reload_pending'); } catch (e) {}
            status.textContent = pending === served
              ? `Updated. Running build ${served}.`
              : `Reloaded, but the server still reports ${served}.`;
            this.toast(pending === served ? `Updated to ${served}` : 'Reload did not change the build');
          } else {
            status.textContent = `Up to date — build ${served}.`;
          }
        }
      } else if (build) {
        build.textContent = '—';
      }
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
