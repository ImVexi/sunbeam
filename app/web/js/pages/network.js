/* Sunbeam web client — Network and hotspot page.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    // ---- Network page ---------------------------------------------------------

    networkCardReady: false,

    initNetworkCard() {
      if (this.networkCardReady) return;
      const modeGroup = document.getElementById('hotspot-mode-segmented');
      if (modeGroup) {
        modeGroup.addEventListener('click', event => {
          const btn = event.target.closest('.segmented-btn');
          if (!btn || btn.disabled) return;
          const mode = btn.dataset.mode;
          const hotspot = this.state?.network?.hotspot || {};
          // Already there and running: nothing to do, and nothing to disconnect.
          if (mode === hotspot.mode_in_use && mode === hotspot.config?.mode) return;
          this.sendCommand('network.hotspot_mode', { mode });
        });
      }

      const toggle = document.getElementById('btn-hotspot-toggle');
      if (toggle) {
        toggle.addEventListener('click', () => {
          const running = this.state?.network?.hotspot?.running;
          const config = this.state?.network?.hotspot?.config || {};
          if (running) this.sendCommand('network.hotspot_stop', {});
          else this.sendCommand('network.hotspot_start', config);
        });
      }

      const prefer = document.getElementById('network-prefer');
      if (prefer) {
        prefer.addEventListener('change', () => {
          this.sendCommand('network.prefer', { link: prefer.value });
        });
      }

      // Edits are a draft until Apply. Writing straight to the config on every change
      // saved the value and left the radio running the old one, so choosing a channel
      // looked like it had done nothing and the card still showed the previous width.
      const editField = (payload) => this.editHotspot(payload);
      const nameEl = document.getElementById('hotspot-name');
      if (nameEl) nameEl.addEventListener('input', () => editField({ ssid: nameEl.value }));
      const passEl = document.getElementById('hotspot-password');
      if (passEl) passEl.addEventListener('input', () => editField({ password: passEl.value }));
      ['security', 'band', 'channel', 'width'].forEach(key => {
        const el = document.getElementById(`hotspot-${key}-select`);
        if (!el) return;
        el.addEventListener('change', () => {
          const value = (key === 'channel' || key === 'width') ? parseInt(el.value, 10) || 0 : el.value;
          editField({ [key]: value });
        });
      });
      const hiddenEl = document.getElementById('hotspot-hidden');
      if (hiddenEl) hiddenEl.addEventListener('change', () => editField({ hidden: hiddenEl.checked }));
      const autoEl = document.getElementById('hotspot-autostart');
      if (autoEl) autoEl.addEventListener('change', () => editField({ autostart: autoEl.checked }));

      const applyBtn = document.getElementById('hotspot-apply');
      if (applyBtn) applyBtn.addEventListener('click', () => this.applyHotspot());
      this.networkCardReady = true;
    },

    fillSelect(select, options, current, labelName) {
      if (!select) return;
      select.innerHTML = options.map(opt => {
        const value = opt.value ?? opt;
        const label = opt.label ?? String(opt);
        const disabled = opt.enabled === false ? ' disabled' : '';
        const title = opt.reason ? ` title="${this.escapeHtml(opt.reason)}"` : '';
        return `<option value="${this.escapeHtml(String(value))}"${disabled}${title}>${this.escapeHtml(label)}</option>`;
      }).join('');
      select.value = String(current ?? '');
      if (select.selectedIndex === -1 && options.length) select.selectedIndex = 0;
    },

    renderNetworkPage() {
      this.initNetworkCard();
      const network = this.state?.network;
      if (!network) return;

      const summary = network.summary || {};
      const setText = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.textContent = value ?? '—';
      };
      setText('net-path', summary.path);
      setText('net-internet', summary.internet);
      setText('net-band', summary.band);
      setText('net-channel', summary.channel);
      setText('net-width', summary.width);
      setText('net-address', summary.address);

      const badge = document.getElementById('network-path-badge');
      if (badge) {
        const kind = network.path?.kind || '';
        const badgeLabel = { usb: 'USB-C', ethernet: 'ETHERNET', wifi: 'WI-FI',
                             hotspot: 'HOTSPOT' }[kind] || (kind ? kind.toUpperCase() : 'OFFLINE');
        badge.textContent = badgeLabel;
        badge.className = `badge ${kind ? 'badge-safe' : 'badge-reserved'}`;
      }
      const linksEl = document.getElementById('network-links');
      if (linksEl) {
        linksEl.innerHTML = '';
        (network.links || []).forEach(link => {
          const row = document.createElement('div');
          row.className = 'detail';
          const label = document.createElement('span');
          label.textContent = (this.capitalize(link.kind || 'link') || 'Link') + (link.device ? ` · ${link.device}` : '');
          const value = document.createElement('b');
          value.textContent = link.detail || '—';
          row.append(label, value);
          linksEl.appendChild(row);
        });
      }

      const reason = document.getElementById('network-path-reason');
      if (reason) reason.textContent = network.path?.reason || '';

      const sunshineForm = document.getElementById('network-sunshine-form');
      if (sunshineForm) {
        sunshineForm.innerHTML = '';
        const rows = (this.state?.sunshine?.rows || []).filter(row => row.group === 'network');
        if (!rows.length) {
          sunshineForm.innerHTML = '<p class="text-dim">Sunshine reports no network settings.</p>';
        } else {
          rows.forEach(row => sunshineForm.appendChild(this.renderSunshineField(row)));
        }
      }

      const hotspot = network.hotspot || {};
      const config = hotspot.config || {};
      const plan = hotspot.plan || {};
      const options = hotspot.options || {};
      const status = hotspot.status || {};

      document.querySelectorAll('#hotspot-mode-segmented .segmented-btn').forEach(btn => {
        const option = (options.modes || []).find(m => m.value === btn.dataset.mode);
        btn.classList.toggle('active', btn.dataset.mode === config.mode);
        btn.disabled = !!option && option.enabled === false;
        btn.title = option?.reason || '';
      });

      const modeNote = document.getElementById('hotspot-mode-note');
      if (modeNote) {
        const blocked = (options.modes || []).find(m => m.value === config.mode && m.enabled === false);
        const reasonText = blocked ? blocked.reason
          : config.mode === 'dedicated'
            ? 'Dedicated gives the whole radio to the hotspot; internet needs Ethernet or another adapter.'
            : config.mode === 'shared'
              ? 'Shared keeps Wi-Fi internet and serves the hotspot from the same radio.'
              : 'The hotspot is off.';
        modeNote.textContent = reasonText;
      }

      setText('hotspot-state', hotspot.running
        ? (status.ssid ? `Running · ${status.ssid}` : 'Running')
        : (config.mode === 'off' ? 'Off' : 'Stopped'));
      setText('hotspot-ssid', config.ssid || '—');
      // While the access point is up, print what the radio negotiated. The plan says
      // "auto" for all three when it was left to the driver, which is why a running
      // hotspot used to show a dash for channel and width.
      const live = hotspot.live || {};
      const bandValue = String(live.band || plan.band || '').replace(/ ?GHz/i, '').trim();
      const channelValue = live.channel || plan.channel;
      const widthValue = live.width || plan.width;
      setText('hotspot-band', bandValue && bandValue !== 'auto' ? `${bandValue} GHz` : '—');
      setText('hotspot-channel', channelValue ? `Channel ${channelValue}` : '—');
      // A width the driver narrowed is not a success: say what was asked for next to what
      // the radio actually did, so the dropdown showing 160 is not the last word.
      const autoPick = hotspot.auto || {};
      const capText = (hotspot.capabilities || {}).summary || '';
      setText('hotspot-capabilities', autoPick.reason
        ? `${capText}  Auto chose ${autoPick.reason}.` : capText);
      const declined = hotspot.declined || {};
      const askedWidth = declined.width && Number(declined.width.requested) !== Number(widthValue)
        ? ` (asked ${declined.width.requested})` : '';
      setText('hotspot-width', widthValue ? `${widthValue} MHz${askedWidth}` : '—');

      const health = document.getElementById('hotspot-health');
      if (health) {
        const problems = hotspot.problems || [];
        const errors = plan.errors || [];
        if (errors.length) {
          health.textContent = 'Blocked';
          health.className = 'bad';
        } else if (hotspot.running) {
          health.textContent = problems.length ? 'Running with notes' : 'Healthy';
          health.className = problems.length ? 'warn' : 'good';
        } else if (problems.length) {
          health.textContent = 'Not running';
          health.className = 'warn';
        } else {
          health.textContent = 'Idle';
          health.className = '';
        }
      }

      const list = document.getElementById('hotspot-problems');
      if (list) {
        const items = [...(plan.errors || []).map(t => ({ text: t, tone: 'bad' })),
                       ...(plan.warnings || []).map(t => ({ text: t, tone: 'warn' })),
                       ...(hotspot.problems || []).map(t => ({ text: t, tone: '' }))];
        const seen = new Set();
        list.innerHTML = items.filter(item => {
          if (seen.has(item.text)) return false;
          seen.add(item.text);
          return true;
        }).map(item => `<li class="${item.tone}">${this.escapeHtml(item.text)}</li>`).join('');
      }

      const toggle = document.getElementById('btn-hotspot-toggle');
      if (toggle) {
        toggle.textContent = hotspot.running ? 'Stop' : 'Start';
        toggle.classList.toggle('btn-cancel', !!hotspot.running);
        toggle.disabled = !hotspot.running && (plan.errors || []).length > 0;
        toggle.title = toggle.disabled ? (plan.errors || [])[0] : '';
      }

      const nameEl = document.getElementById('hotspot-name');
      if (nameEl && !this.hotspotDirty && document.activeElement !== nameEl) nameEl.value = config.ssid || '';
      const passEl = document.getElementById('hotspot-password');
      if (passEl && !this.hotspotDirty && document.activeElement !== passEl) passEl.value = config.password || '';
      // Which transport wins when several are up.
      const preferSel = document.getElementById('network-prefer');
      if (preferSel) {
        const options = network.preference_options || [];
        preferSel.innerHTML = options.map(option =>
          `<option value="${option.value}" ${option.value === (network.preferred || 'auto') ? 'selected' : ''} ${option.enabled === false ? 'disabled' : ''}>${option.label}${option.enabled === false ? ' — unavailable' : ''}</option>`
        ).join('');
        const chosen = options.find(option => option.value === (network.preferred || 'auto'));
        document.getElementById('network-prefer-note').textContent =
          chosen?.reason || 'A preferred transport is used only while it is actually connected.';
      }

      if (!this.hotspotDirty) {
        this.fillSelect(document.getElementById('hotspot-security-select'), options.security || [],
                        config.security);
        this.fillSelect(document.getElementById('hotspot-band-select'), options.bands || [], config.band);
        this.fillSelect(document.getElementById('hotspot-channel-select'), options.channels || [],
                        config.channel ?? 0);
        this.fillSelect(document.getElementById('hotspot-width-select'), options.widths || [],
                        config.width ?? 0);
        const hiddenEl = document.getElementById('hotspot-hidden');
        if (hiddenEl) hiddenEl.checked = !!config.hidden;
        const autoEl = document.getElementById('hotspot-autostart');
        if (autoEl) autoEl.checked = !!config.autostart;
      }
      this.renderHotspotApplyState();
    },

    editHotspot(payload) {
      this.hotspotDraft = { ...(this.hotspotDraft || {}), ...payload };
      this.hotspotDirty = true;
      this.hotspotError = null;
      this.renderHotspotApplyState();
    },

    renderHotspotApplyState() {
      const btn = document.getElementById('hotspot-apply');
      const note = document.getElementById('hotspot-apply-note');
      if (!btn || !note) return;
      const dirty = !!this.hotspotDirty;
      btn.disabled = !dirty || !!this.hotspotApplying;
      note.classList.toggle('rejected', false);
      if (this.hotspotApplying) {
        note.textContent = 'Applying… the access point restarts.';
      } else if (this.hotspotError) {
        // Stays on screen until the settings change. A toast is gone in three seconds, and
        // "it did not work" without the reason is the same as saying nothing.
        note.textContent = `Rejected — ${this.hotspotError}`;
        note.classList.toggle('rejected', true);
      } else if (dirty) {
        const keys = Object.keys(this.hotspotDraft || {});
        note.textContent = `Unsaved: ${keys.join(', ')}`;
      } else {
        note.textContent = 'Nothing to apply.';
      }
    },

    async applyHotspot() {
      if (!this.hotspotDirty || this.hotspotApplying) return;
      const config = this.state?.network?.hotspot?.config || {};
      const payload = { ...config, ...this.hotspotDraft };
      const wasRunning = !!this.state?.network?.hotspot?.running;
      this.hotspotApplying = true;
      this.renderHotspotApplyState();

      this.hotspotError = null;
      const saved = await this.postCommand('network.hotspot_config', payload);
      if (saved && saved.ok === false) {
        this.hotspotError = saved.error || 'the app refused these settings';
        this.hotspotApplying = false;
        this.renderHotspotApplyState();
        return;
      }
      // The config alone never reaches the radio: the connection has to be rebuilt for
      // SSID, channel or width to take effect.
      if (wasRunning) {
        const started = await this.postCommand('network.hotspot_mode', { mode: payload.mode || 'dedicated' });
        if (started && started.ok === false) {
          // The radio talks back here, not the config save: this is where a width or a
          // channel the card will not accept is rejected.
          this.hotspotError = started.error || 'the radio refused these settings';
          this.hotspotApplying = false;
          this.renderHotspotApplyState();
          return;
        }
      }
      this.hotspotDirty = false;
      this.hotspotDraft = {};
      this.hotspotApplying = false;
      this.renderHotspotApplyState();
      await this.pollNetwork();
      const declined = this.state?.network?.hotspot?.declined || {};
      if (declined.width) {
        this.showToast(
          `Radio refused ${declined.width.requested} MHz — it is running ${declined.width.actual} MHz`,
          'error');
      }
    },

    setHotspotBusy(busy) {
      const group = document.getElementById('hotspot-mode-segmented');
      const note = document.getElementById('hotspot-mode-note');
      if (group) group.querySelectorAll('.segmented-btn').forEach(b => { b.disabled = busy; });
      if (note && busy) note.textContent = 'Switching… the access point is restarting.';
    }
  });
})(window);
