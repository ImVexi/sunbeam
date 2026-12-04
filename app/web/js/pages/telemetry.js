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

      // Metric rows
      const tbody = document.getElementById('telemetry-tbody');
      if (tbody) {
        const rows = s.telemetry?.rows || [];
        if (target === 'off') {
          tbody.innerHTML = '<tr><td colspan="2" class="text-dim">Telemetry is off — pick Laptop, iPad or Both above to start collecting.</td></tr>';
        } else if (!rows.length) {
          tbody.innerHTML = '<tr><td colspan="2" class="text-dim">No metrics reported yet</td></tr>';
        } else {
          tbody.innerHTML = rows.map(row => {
            // Collector labels carry the unit ("Ram Used Percent", "Temp Core 0"); showing
            // both the label and the unit reads like a database dump.
            const label = String(row.label || '—')
              .replace(/\b(Percent|Mb|GB|W|Dbm|DBm|C)\b/g, '')
              .replace(/\bWifi\b/g, 'Wi-Fi')
              .replace(/\s+/g, ' ')
              .trim();
            let pretty = label.replace(/\b\w/g, char => char.toUpperCase());
            // Two rows can survive the unit strip ("Ram Used MB" / "Ram Used %"); keep
            // them apart by putting the unit back in the label of the repeat.
            const twins = rows.filter(other => String(other.label || '')
              .replace(/\b(Percent|Mb|GB|W|Dbm|DBm|C)\b/g, '').trim().toLowerCase()
              === label.toLowerCase());
            if (twins.length > 1 && row.unit) {
              pretty = `${pretty} (${row.unit})`;
            }
            let shown = row.value;
            if (typeof shown === 'string' && /^-?\d+(\.\d+)?$/.test(shown.trim())) {
              shown = Number(shown);
            }
            if (typeof shown === 'number' && Number.isFinite(shown)) {
              shown = Math.abs(shown) >= 100 ? Math.round(shown) : Math.round(shown * 10) / 10;
            }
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
          }).join('');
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
    }
  });
})(window);
