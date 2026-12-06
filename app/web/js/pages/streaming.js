/* Sunbeam web client — Streaming page and Sunshine settings.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    loadStreamingPage() {
      const s = this.state;
      if (!s || !s.sunshine?.rows) return;

      // Restart banner
      const banner = document.getElementById('restart-banner');
      banner.style.display = s.sunshine?.restart_pending ? 'block' : 'none';

      // Group fields by group
      const grouped = {};
      s.sunshine.rows.forEach(row => {
        if (!grouped[row.group]) grouped[row.group] = [];
        grouped[row.group].push(row);
      });

      const form = document.getElementById('sunshine-form');
      // A push must not rebuild the form: the old code replaced every node on each
      // snapshot, so the field being typed in lost its text and focus. Rebuild only
      // when the shape of the form changes (a field, its label, options or help
      // text), and otherwise write the new values into the existing controls.
      const signature = JSON.stringify(s.sunshine.rows.map(row => [
        row.key, row.kind, row.group, row.label, row.options || null,
        row.help || null, row.present === false,
      ]));
      if (signature === this.sunFormSignature && form.childElementCount) {
        this.syncSunshineFields(s.sunshine.rows);
        return;
      }
      this.sunFormSignature = signature;
      form.innerHTML = '';

      Object.entries(grouped).forEach(([group, rows]) => {
        const section = document.createElement('div');
        section.className = 'card';
        section.innerHTML = `<h3>${this.capitalize(group)}</h3>`;

        rows.forEach(row => {
          const field = this.renderSunshineField(row);
          section.appendChild(field);
        });

        form.appendChild(section);
      });
    },

    /** Update values in place after a push, without touching focus or drafts. */
    syncSunshineFields(rows) {
      rows.forEach(row => {
        const container = document.getElementById(`sun-field-${row.key}`);
        if (!container) return;
        if (row.kind === 'toggle') {
          const button = container.querySelector('.toggle-switch');
          if (button) button.classList.toggle('active', Boolean(row.value));
          return;
        }
        if (row.kind === 'choice') {
          const select = container.querySelector('select');
          if (select && select.value !== String(row.value ?? '')) {
            select.value = String(row.value ?? '');
          }
          return;
        }
        const input = container.querySelector('input');
        // What the user is typing wins over what the host last reported; the value
        // is written on blur or Enter, and the following push confirms it.
        if (input && document.activeElement !== input) {
          input.value = row.value ?? '';
        }
      });
    },

    renderSunshineField(row) {
      const container = document.createElement('div');
      container.className = 'form-row';
      container.id = `sun-field-${row.key}`;

      let input;
      if (row.kind === 'toggle') {
        const label = document.createElement('label');
        label.className = 'toggle';
        label.innerHTML = `
          <span class="toggle-label">${row.label}</span>
          <button type="button" class="toggle-switch ${row.value ? 'active' : ''}" 
                  data-key="${row.key}" aria-label="${row.label}"></button>
        `;
        label.querySelector('.toggle-switch').addEventListener('click', e => {
          e.preventDefault();
          // Read the current snapshot at tap time: the closure's row.value goes
          // stale between pushes, so two taps used to send the same value twice.
          const current = (this.state?.sunshine?.rows || [])
            .find(item => item.key === row.key);
          this.saveSunshineField(row.key, !(current ? current.value : row.value));
        });
        container.appendChild(label);
      } else if (row.kind === 'choice') {
        const label = document.createElement('label');
        label.textContent = row.label;
        const select = document.createElement('select');
        select.className = 'select-input';
        select.innerHTML = (row.options || []).map(opt =>
          `<option value="${opt}" ${opt === row.value ? 'selected' : ''}>${opt}</option>`
        ).join('');
        select.addEventListener('change', e => this.saveSunshineField(row.key, e.target.value));
        container.appendChild(label);
        container.appendChild(select);
      } else {
        const label = document.createElement('label');
        label.textContent = row.label;
        input = document.createElement('input');
        input.type = row.kind === 'number' ? 'number' : 'text';
        input.className = 'select-input';
        input.value = row.value || '';
        // A setting Sunshine has never written has no value to show. Saying "not set"
        // beats an empty box that looks like a broken field.
        if (!row.value && row.present === false) {
          input.placeholder = row.kind === 'number' ? 'Not set — Sunshine default' : 'Not set';
        }
        if (row.min !== undefined) input.min = row.min;
        if (row.max !== undefined) input.max = row.max;
        input.addEventListener('blur', e => this.saveSunshineField(row.key, e.target.value));
        input.addEventListener('keydown', e => {
          if (e.key === 'Enter') this.saveSunshineField(row.key, e.target.value);
        });
        container.appendChild(label);
        container.appendChild(input);
      }

      if (row.help) {
        const help = document.createElement('p');
        if (row.present === false) row = { ...row, help: `${row.help} Not set yet, so Sunshine is using its own default.` };
        help.className = 'text-faint';
        help.textContent = row.help;
        container.appendChild(help);
      }

      return container;
    },

    async saveSunshineField(key, value) {
      const feedback = document.getElementById(`sun-field-${key}`);
      this.sendCommand('sunshine.set', { key, value });
    }
  });
})(window);
