/* Sunbeam web client — websocket connection and reconnect.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    connectWebSocket() {
      const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const url = `${protocol}://${window.location.host}/ws?token=${this.token}`;

      this.ws = new WebSocket(url);

      this.ws.addEventListener('open', () => {
        this.wsReconnectAttempts = 0;
        this.noteBackendSuccess();
        this.updateConnectionPill('live');
      });

      this.ws.addEventListener('message', e => {
        try {
          const msg = JSON.parse(e.data);
          if (msg.event === 'state' && msg.state) {
            this.state = msg.state;
            this.applyState();
          }
        } catch (err) {
          console.error('WebSocket message error:', err);
        }
      });

      this.ws.addEventListener('close', () => {
        this.updateConnectionPill('reconnecting');
        this.scheduleReconnect();
      });

      this.ws.addEventListener('error', err => {
        console.error('WebSocket error:', err);
        this.updateConnectionPill('reconnecting');
      });
    },

    scheduleReconnect() {
      if (this.wsReconnectAttempts >= this.wsReconnectMaxAttempts) {
        this.setBackendBanner(true);
        this.showToast('Cannot reach Sunbeam. Retry when the laptop is back.', 'error');
        return;
      }

      this.wsReconnectAttempts++;
      const delay = Math.min(this.wsReconnectDelay * Math.pow(1.5, this.wsReconnectAttempts - 1), 30000);

      setTimeout(() => {
        if (this.token) this.connectWebSocket();
      }, delay);
    },

    updateConnectionPill(status) {
      const pill = document.getElementById('connection-pill');
      if (status === 'live') {
        pill.textContent = 'Live';
        pill.classList.remove('reconnecting');
      } else {
        pill.textContent = 'Reconnecting...';
        pill.classList.add('reconnecting');
      }
    }
  });
})(window);
