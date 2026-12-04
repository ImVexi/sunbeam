/* Sunbeam web client — command dispatch.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    async sendCommand(name, payload) {
      if (this.disruptiveCommands.has(name)) {
        this.confirmAction(this.commandQuestion(name), this.commandMessage(name), name, payload);
        return;
      }
      return this.postCommand(name, payload);
    },

    commandMessage(name) {
      if (name === 'network.hotspot_mode') {
        return 'The access point restarts and any device on it disconnects for a few seconds. USB and Ethernet clients are not affected.';
      }
      return 'This action will change how the display behaves. Continue?';
    },

    commandQuestion(name) {
      const exact = {
        'network.hotspot_mode': 'Switch hotspot mode?',
      };
      if (exact[name]) return exact[name];
      const verb = name.split('.').pop();
      const questions = {
        mode: 'Change display mode?',
        resolution: 'Change resolution?',
        target: 'Switch output?',
        restart: 'Restart Sunshine?',
        stop: 'Stop the stream?',
      };
      return questions[verb] || `${this.capitalize(verb)}?`;
    },

    async postCommand(name, payload) {
      this.pendingCommand = { name, payload };
      try {
        // A command that touches the radio can take half a minute. Past 75 s something is
        // wrong, and a spinner with no end is worse than an error.
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 75000);
        let res;
        try {
          res = await fetch('/api/command', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${this.token}`
            },
            body: JSON.stringify({ name, payload }),
            signal: controller.signal
          });
        } finally {
          clearTimeout(timer);
        }

        const data = await res.json();
        if (data.ok) {
          this.showToast(data.data?.message || 'Success', 'success');
        } else {
          this.showToast(data.error || 'Command failed', 'error');
        }

        if (data.state) {
          this.state = data.state;
          this.applyState();
        }
        // Callers that need the result (pairing probe, PIN approval) get it here.
        return data.ok ? (data.data ?? data) : { ok: false, error: data.error };
      } catch (err) {
        this.showToast('Connection error', 'error');
        console.error('Command error:', err);
        const message = err?.name === 'AbortError'
          ? 'No answer after 75 s — the app may still be working. Check the hotspot card, then try again.'
          : String(err);
        if (err?.name === 'AbortError') this.showToast(message, 'error');
        return { ok: false, error: message };
      }
    }
  });
})(window);
