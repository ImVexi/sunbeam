/* Sunbeam web client — Uplink and session cards.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    initSessionCard() {
      const btn = document.getElementById('session-end');
      if (!btn || btn.dataset.wired === '1') return;
      btn.dataset.wired = '1';
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        btn.disabled = true;
        btn.textContent = 'Ending…';
        const res = await this.postCommand('display.end_session', {});
        btn.textContent = 'End session';
        btn.disabled = false;
        const note = document.getElementById('session-end-note');
        if (note) note.textContent = (res && res.message) || 'Session ended.';
        // The command's state push redraws the page; no poll needed.
      });
    },

    initUplinkCard() {
      if (this.uplinkCardReady) return;

      // Mode button: Automatic is the only real control. The old "Manual" button
      // changed nothing (the list is always visible); priority is set by reordering
      // below, and pinning by the Force connection control.
      const modeGroup = document.getElementById('uplink-mode-buttons');
      if (modeGroup) {
        modeGroup.addEventListener('click', event => {
          const btn = event.target.closest('.segmented-btn');
          if (!btn || btn.disabled) return;
          this.sendCommand('uplink.resume_automatic', {});
        });
      }

      // Passthrough toggle
      const passthroughToggle = document.getElementById('uplink-passthrough-toggle');
      if (passthroughToggle) {
        passthroughToggle.addEventListener('click', async () => {
          const want = !passthroughToggle.classList.contains('active');
          passthroughToggle.classList.toggle('active', want);
          await this.sendCommand('uplink.set_passthrough', { enabled: want });
        });
      }

      // Force uplink selector
      const forceSelect = document.getElementById('uplink-force-select');
      if (forceSelect) {
        forceSelect.addEventListener('change', async () => {
          const iface = forceSelect.value || null;
          const fallback = document.getElementById('uplink-force-fallback').checked;
          if (iface) {
            await this.sendCommand('uplink.force', { interface: iface, allow_fallback: fallback });
          } else {
            await this.sendCommand('uplink.resume_automatic', {});
          }
        });
      }

      // Force fallback checkbox
      const fallbackCheckbox = document.getElementById('uplink-force-fallback');
      if (fallbackCheckbox) {
        fallbackCheckbox.addEventListener('change', async () => {
          const iface = document.getElementById('uplink-force-select')?.value || null;
          if (iface) {
            await this.sendCommand('uplink.force', { interface: iface, allow_fallback: fallbackCheckbox.checked });
          }
        });
      }

      this.uplinkCardReady = true;
    },

    renderUplinkStatus() {
      const uplink = this.state?.uplinks;
      if (!uplink) return;

      this.initUplinkCard();

      // Status block
      const setVal = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.textContent = value ?? 'Unavailable';
      };

      setVal('uplink-active', uplink.active || 'None');
      setVal('uplink-reason', uplink.reason || 'No reason provided');
    
      // Latency
      if (uplink.latency !== undefined && uplink.latency !== null) {
        setVal('uplink-latency', `${Math.round(uplink.latency)}ms`);
      } else {
        setVal('uplink-latency', 'Unavailable');
      }

      // Status badge
      const badge = document.getElementById('uplink-status-badge');
      if (badge) {
        if (uplink.active) {
          badge.textContent = 'Active';
          badge.className = 'badge badge-safe';
        } else {
          badge.textContent = 'Idle';
          badge.className = 'badge';
        }
      }

      // Interfaces list
      const ifaceList = document.getElementById('uplink-interfaces-list');
      if (ifaceList) {
        const interfaces = uplink.interfaces || {};
        const items = Object.entries(interfaces).map(([name, info]) => {
          const internet = info.internet !== false ? '✓ Internet' : '✗ Internet';
          const speed = info.speed ? ` · ${this.formatRate(info.speed)}` : '';
          const latency = info.latency ? ` · ${Math.round(info.latency)}ms` : '';
          return `<li>${this.escapeHtml(name)}: ${internet}${speed}${latency}</li>`;
        });
        ifaceList.innerHTML = items.length ? items.join('') : '<li>No connections detected</li>';
      }

      // Priority list
      this.renderUplinkPriority();

      // Connections toggles
      this.renderUplinkConnections();

      // Force selector
      this.renderUplinkForce();

      // Passthrough toggle
      const passthroughToggle = document.getElementById('uplink-passthrough-toggle');
      if (passthroughToggle && uplink.passthrough_enabled !== undefined) {
        passthroughToggle.classList.toggle('active', !!uplink.passthrough_enabled);
        passthroughToggle.setAttribute('aria-checked', uplink.passthrough_enabled ? 'true' : 'false');
      }
    },

    renderUplinkPriority() {
      const uplink = this.state?.uplinks;
      const list = document.getElementById('uplink-priority-list');
      if (!uplink || !list) return;

      const isAutomatic = !uplink.forced_uplink;
      const priorityOrder = uplink.priority_order || [];

      // Update mode button and say, in words, which mode is in force.
      const automaticBtn = document.querySelector('#uplink-mode-buttons .segmented-btn[data-mode="automatic"]');
      if (automaticBtn) {
        automaticBtn.classList.toggle('active', isAutomatic);
        automaticBtn.disabled = isAutomatic;
        automaticBtn.title = isAutomatic
          ? 'Already automatic: the Host chooses the best connected uplink.'
          : 'Let the Host choose the best connected uplink again.';
      }
      const modeNote = document.getElementById('uplink-mode-note');
      if (modeNote) {
        modeNote.textContent = isAutomatic
          ? 'Automatic: the Host chooses the best connected uplink.'
          : `Pinned to ${uplink.forced_uplink}${uplink.allow_fallback ? ' (falls back if unavailable)' : ' (no fallback)'}.`;
      }

      if (isAutomatic) {
        list.innerHTML = '<p class=\"text-dim\">Automatic: the Host selects the best connection.</p>';
      } else {
        // Build draggable list from priorityOrder
        list.innerHTML = priorityOrder.map((name, idx) => 
          `<div class=\"draggable-item\" draggable=\"true\" data-interface=\"${this.escapeHtml(name)}\">${this.escapeHtml(name)}</div>`
        ).join('');

        // Add drag event listeners
        list.querySelectorAll('[draggable="true"]').forEach(item => {
          item.addEventListener('dragstart', e => {
            e.dataTransfer.effectAllowed = 'move';
            e.target.classList.add('dragging');
          });
          item.addEventListener('dragend', e => e.target.classList.remove('dragging'));
          item.addEventListener('dragover', e => {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
          });
          item.addEventListener('drop', e => {
            e.preventDefault();
            const dragging = list.querySelector('.dragging');
            if (dragging && dragging !== item) {
              const allItems = Array.from(list.querySelectorAll('[draggable="true"]'));
              const dragIndex = allItems.indexOf(dragging);
              const targetIndex = allItems.indexOf(item);
              if (dragIndex < targetIndex) {
                item.parentNode.insertBefore(dragging, item.nextSibling);
              } else {
                item.parentNode.insertBefore(dragging, item);
              }
              // Send new priority order
              const newOrder = Array.from(list.querySelectorAll('[draggable="true"]'))
                .map(el => el.dataset.interface);
              this.sendCommand('uplink.set_priority', { priority_order: newOrder });
            }
          });
        });
      }
    },

    renderUplinkConnections() {
      const uplink = this.state?.uplinks;
      const list = document.getElementById('uplink-connections-list');
      if (!uplink || !list) return;

      const interfaces = uplink.interfaces || {};
      const connections = uplink.connections || {};
    
      list.innerHTML = Object.entries(interfaces).map(([name, info]) => {
        const flags = connections[name] || {};
        const internetEnabled = flags.internet !== false;
        const streamingEnabled = flags.streaming !== false;
      
        return `
          <div class=\"form-group\">
            <label>${this.escapeHtml(name)}</label>
            <div class=\"checkbox-row\">
              <label>
                <input type=\"checkbox\" role=\"switch\" class=\"uplink-connection-checkbox\" 
                       data-interface=\"${this.escapeHtml(name)}\" data-purpose=\"internet\"
                       ${internetEnabled ? 'checked' : ''}>
                Internet
              </label>
              <label>
                <input type=\"checkbox\" role=\"switch\" class=\"uplink-connection-checkbox\" 
                       data-interface=\"${this.escapeHtml(name)}\" data-purpose=\"streaming\"
                       ${streamingEnabled ? 'checked' : ''}>
                Streaming
              </label>
            </div>
          </div>
        `;
      }).join('');

      // Add event listeners to connection checkboxes
      list.querySelectorAll('.uplink-connection-checkbox').forEach(checkbox => {
        checkbox.addEventListener('change', async () => {
          const name = checkbox.dataset.interface;
          const purpose = checkbox.dataset.purpose;
          const payload = {
            name,
            [purpose]: checkbox.checked
          };
          await this.sendCommand('uplink.set_connection', payload);
        });
      });
    },

    renderUplinkForce() {
      const uplink = this.state?.uplinks;
      const select = document.getElementById('uplink-force-select');
      const fallback = document.getElementById('uplink-force-fallback');
      if (!uplink || !select) return;

      const interfaces = uplink.interfaces || {};
      const isForced = !!uplink.forced_uplink;

      // Fill the selector
      const options = [
        { value: '', label: 'Automatic' }
      ];
      Object.keys(interfaces).forEach(name => {
        options.push({ value: name, label: name });
      });
      this.fillSelect(select, options, uplink.forced_uplink || '');

      // Update fallback checkbox
      if (fallback) {
        fallback.checked = !!uplink.allow_fallback;
      }

      // Update note
      const note = document.getElementById('uplink-force-note');
      if (note) {
        if (isForced) {
          note.textContent = `Pinned to ${uplink.forced_uplink}${uplink.allow_fallback ? ' (falls back if unavailable)' : ' (no fallback)'}`;
        } else {
          note.textContent = 'Select a connection to force it.';
        }
      }
    }
  });
})(window);
