/* Sunbeam web client — Telemetry page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    loadTelemetryPage() {
      const s = this.state;
      if (!s) return;

      // Target
      const target = s.telemetry?.target || 'both';
      document.querySelectorAll('#telemetry-target-segmented .segmented-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === target);
      });

      // Metric rows. Temperatures (there can be twenty of them) are grouped by what they
      // measure, with a one-line summary each; the full rows sit behind the group.
      const tbody = document.getElementById('telemetry-tbody');
      const rows = s.telemetry?.rows || [];
      const isTemp = row => /\btemp/i.test(String(row.label || '')) || /^°?\s*C$/i.test(String(row.unit || ''));
      const temps = target === 'off' ? [] : rows.filter(isTemp);
      const others = target === 'off' ? rows : rows.filter(row => !isTemp(row));
      this.renderTemperatureGroups(temps);
      if (tbody) {
        if (target === 'off') {
          tbody.innerHTML = '<tr><td colspan="2" class="text-dim">Telemetry is off — pick Laptop, iPad or Both above to start collecting.</td></tr>';
        } else if (!rows.length) {
          tbody.innerHTML = '<tr><td colspan="2" class="text-dim">No metrics reported yet</td></tr>';
        } else if (!others.length) {
          tbody.innerHTML = '<tr><td colspan="2" class="text-dim">Temperatures are listed above.</td></tr>';
        } else {
          tbody.innerHTML = others.map(row => this.telemetryRowHtml(row, rows)).join('');
        }
      }

      // Connection matrix
      const sharedState = document.getElementById('shared-hotspot-state');
      if (sharedState) {
        const shared = s.shared_hotspot || {};
        sharedState.textContent = shared.active
          ? shared.ssid + ' on ' + shared.band + ' ch ' + shared.channel
          : 'off';
      }

      const matrixEl = document.getElementById('connections-matrix');
      if (matrixEl) {
        matrixEl.innerHTML = '';
        const connections = s.status?.connections || [];
        if (connections.length > 0) {
          connections.forEach(conn => {
            const card = document.createElement('div');
            card.className = `connection-card ${conn.state === 'in-use' ? 'in-use' : ''}`;
            const stateBadgeClass = { 'in-use': 'state-in-use', 'connected': 'state-connected',
                                      'idle': 'state-idle' }[conn.state] || 'state-unavailable';
            const stateBadge = `<span class="state-badge ${stateBadgeClass}">${this.capitalize(conn.state || 'unknown')}</span>`;
          
            const rxTx = `<div class="connection-rates">${this.formatRate(conn.rx_bps || 0)} ⬇ / ${this.formatRate(conn.tx_bps || 0)} ⬆</div>`;
            // Values arrive from several backends and are not always numbers: a string
            // "480" used to throw here and take the whole view down with it.
            const latency = this.num(conn.latency_ms);
            const jitter = this.num(conn.jitter_ms);
            const latencyJitter = latency !== null ? `<div class="connection-metric"><span class="metric-label">Latency:</span> ${latency.toFixed(1)}ms</div>` : '';
            const jitterEl = jitter !== null ? `<div class="connection-metric"><span class="metric-label">Jitter:</span> ${jitter.toFixed(1)}ms</div>` : '';
          
            // Local link speed — only show if explicitly provided, never show 0 for null
            let localLinkSpeed = '';
            const localLink = this.num(conn.local_link_mbps);
            if (localLink !== null) {
              localLinkSpeed = `<div class="connection-metric"><span class="metric-label">Local Link Speed:</span> ${localLink.toFixed(1)} Mbps</div>`;
            } else if (conn.local_link_mbps_reason) {
              localLinkSpeed = `<div class="connection-metric"><span class="metric-label">Local Link Speed:</span> <span class="metric-unavailable">Unavailable (${this.escapeHtml(conn.local_link_mbps_reason)})</span></div>`;
            }
          
            let wifiInfo = '';
            if (conn.kind === 'wifi') {
              const details = [];
              if (conn.channel !== null && conn.channel !== undefined) details.push(`Ch ${conn.channel}`);
              if (conn.band) details.push(conn.band);
              if (conn.width_mhz) details.push(`${conn.width_mhz}MHz`);
              if (conn.signal_dbm !== null && conn.signal_dbm !== undefined) details.push(`${conn.signal_dbm}dBm`);
              if (details.length > 0) wifiInfo = `<div class="connection-wifi">${details.join(' • ')}</div>`;
            }
          
            card.innerHTML = `
              <div class="connection-header">
                <div class="connection-name">${this.escapeHtml(conn.name || conn.interface || '—')}</div>
                ${stateBadge}
              </div>
              ${conn.ip ? `<div class="connection-ip">${this.escapeHtml(conn.ip)}</div>` : ''}
              <div class="connection-kind">${this.capitalize(conn.kind || 'unknown')}</div>
              ${rxTx}
              ${latencyJitter}
              ${jitterEl}
              ${localLinkSpeed}
              ${wifiInfo}
            `;
            matrixEl.appendChild(card);
          });
        } else {
          matrixEl.innerHTML = '<p class="text-dim">No connections available</p>';
        }
      }
    },

    /** One <tr> for a metric row. `all` is every row, used to keep twin labels apart. */
    telemetryRowHtml(row, all) {
      // Collector labels carry the unit ("Ram Used Percent", "Temp Core 0"); showing
      // both the label and the unit reads like a database dump.
      const strip = text => String(text || '')
        .replace(/\b(Percent|Mb|GB|W|Dbm|DBm|C)\b/g, '');
      const label = String(row.label || '—')
        .replace(/\b(Percent|Mb|GB|W|Dbm|DBm|C)\b/g, '')
        .replace(/\bWifi\b/g, 'Wi-Fi')
        .replace(/\s+/g, ' ')
        .trim();
      let pretty = label.replace(/\b\w/g, char => char.toUpperCase());
      // Two rows can survive the unit strip ("Ram Used MB" / "Ram Used %"); keep
      // them apart by putting the unit back in the label of the repeat.
      const twins = all.filter(other => strip(other.label).trim().toLowerCase() === label.toLowerCase());
      if (twins.length > 1 && row.unit) {
        pretty = `${pretty} (${row.unit})`;
      }
      const shown = this.telemetryShown(row);
      const missing = shown === null || shown === undefined || shown === ''
        || String(shown).toLowerCase() === 'unavailable';
      const value = missing
        ? '—'
        : `${this.escapeHtml(String(shown))}${row.unit ? ' ' + this.escapeHtml(row.unit) : ''}`;
      const health = row.health || 'ok';
      return `<tr class="health-${this.escapeHtml(health)}" title="${this.escapeHtml(row.reason || '')}">
              <td>${this.escapeHtml(pretty)}</td>
              <td>${value}</td>
            </tr>`;
    },

    telemetryShown(row) {
      let shown = row.value;
      if (typeof shown === 'string' && /^-?\d+(\.\d+)?$/.test(shown.trim())) {
        shown = Number(shown);
      }
      if (typeof shown === 'number' && Number.isFinite(shown)) {
        shown = Math.abs(shown) >= 100 ? Math.round(shown) : Math.round(shown * 10) / 10;
      }
      return shown;
    },

    /** Which group a temperature sensor belongs to, from its name. */
    temperatureGroup(label) {
      const name = String(label || '').toLowerCase();
      if (/iwlwifi|wifi|wi-fi|wlan|r8169|(^|[^a-z])(eth|net|phy)|mt79|ath\d/.test(name)) return 'Network';
      if (/nvme|drivetemp|composite|ssd|hdd|disk|(^|[^a-z])(ata|sd[a-z]?)([^a-z]|$)|sensor \d|sensor_\d/.test(name)) return 'Storage';
      if (/coretemp|k10temp|cpu|package|core|tctl|tdie|tccd/.test(name)) return 'CPU';
      return 'Other';
    },

    renderTemperatureGroups(temps) {
      const host = document.getElementById('telemetry-groups');
      if (!host) return;
      if (!this._tempOpen) {
        this._tempOpen = new Set();
        // 'toggle' does not bubble, so listen in the capture phase once.
        host.addEventListener('toggle', event => {
          const group = event.target && event.target.dataset && event.target.dataset.group;
          if (!group) return;
          if (event.target.open) this._tempOpen.add(group);
          else this._tempOpen.delete(group);
        }, true);
      }
      const groups = { CPU: [], Storage: [], Network: [], Other: [] };
      temps.forEach(row => groups[this.temperatureGroup(row.label)].push(row));
      const html = Object.entries(groups).filter(([, list]) => list.length).map(([name, list]) => {
        const values = list.map(row => this.num(typeof row.value === 'string' ? row.value.trim() : row.value))
          .filter(value => value !== null);
        const max = values.length ? Math.max(...values) : null;
        const unit = (list.find(row => row.unit) || {}).unit;
        const shownUnit = !unit || /^°?\s*C$/i.test(unit) ? '°C' : unit;
        const hot = list.some(row => row.health && row.health !== 'ok');
        const summary = (max === null ? 'No reading' : `Max ${Math.round(max * 10) / 10} ${shownUnit}`)
          + ` · ${list.length} ${list.length === 1 ? 'sensor' : 'sensors'}`;
        const open = `@@open:${name}@@`;
        return `<details class="temp-group${hot ? ' is-warm' : ''}" data-group="${name}"${open}>
          <summary><span class="temp-group-name">${name}</span><span class="temp-group-sum">${this.escapeHtml(summary)}</span></summary>
          <table class="telemetry-table"><tbody>${list.map(row => this.telemetryRowHtml(row, temps)).join('')}</tbody></table>
        </details>`;
      }).join('');
      const card = document.getElementById('temperature-card');
      if (card) card.hidden = !html;
      host.hidden = !html;
      // Whether a group is open is the user's, not the data's: it must not count as a
      // change, or every push would rebuild the group under their finger.
      const signature = html.replace(/@@open:\w+@@/g, '');
      if (host.dataset.sig === signature) return;
      host.dataset.sig = signature;
      host.innerHTML = html.replace(/@@open:(\w+)@@/g, (_, name) => this._tempOpen.has(name) ? ' open' : '');
    }
  });
})(window);
