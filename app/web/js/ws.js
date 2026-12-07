/* Sunbeam web client — websocket connection, live state and reconnect.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    connectWebSocket() {
      if (!this.token) return;
      // One socket at a time. A socket stuck in CONNECTING after the network changed is
      // not worth waiting for: close it and open a fresh one.
      if (this.ws && this.ws.readyState === WebSocket.OPEN) return;
      if (this.ws && this.ws.readyState === WebSocket.CONNECTING) {
        const stale = this.ws;
        this.ws = null;
        try { stale.close(); } catch (err) { /* already gone */ }
      }
      clearTimeout(this.wsReconnectTimer);
      this.wsReconnectTimer = null;

      const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const url = `${protocol}://${window.location.host}/ws?token=${encodeURIComponent(this.token)}`;

      let socket;
      try {
        socket = new WebSocket(url);
      } catch (err) {
        console.error('WebSocket could not be created:', err);
        this.setConnectionState('disconnected');
        this.scheduleReconnect();
        return;
      }
      this.ws = socket;

      socket.addEventListener('open', () => {
        if (this.ws !== socket) return;
        this.wsReconnectAttempts = 0;
        this.noteBackendSuccess();
        this.setConnectionState('connected');
        // A full snapshot is the only way to be sure nothing changed while the socket
        // was down. The server also sends one as `hello`; this covers the gap between
        // the page being backgrounded and the socket being considered open again.
        this.resyncState();
      });

      socket.addEventListener('message', e => {
        if (this.ws !== socket) return;
        try {
          const msg = JSON.parse(e.data);
          // `hello` is the snapshot sent on connect; `state` is every later push.
          if ((msg.event === 'state' || msg.event === 'hello') && msg.state) {
            this.state = msg.state;
            this.noteBackendSuccess();
            this.applyState();
          }
        } catch (err) {
          console.error('WebSocket message error:', err);
        }
      });

      socket.addEventListener('close', () => {
        if (this.ws !== socket) return;
        this.ws = null;
        this.setConnectionState(this.wsReconnectAttempts >= 3 ? 'disconnected' : 'reconnecting');
        this.scheduleReconnect();
      });

      socket.addEventListener('error', err => {
        if (this.ws !== socket) return;
        // `close` follows; log it so a proxy refusal is visible in the console.
        console.error('WebSocket error:', err);
      });
    },

    async resyncState() {
      // Coalesce: an open event storm must not launch a state request each time.
      if (this.resyncing) return false;
      this.resyncing = true;
      try {
        return await this.loadState();
      } finally {
        this.resyncing = false;
      }
    },

    scheduleReconnect() {
      if (!this.token) return;
      clearTimeout(this.wsReconnectTimer);
      this.wsReconnectAttempts += 1;
      // Exponential, capped at ~10 s, with jitter: several tablets must not reconnect
      // in lockstep after the host reboots. There is no attempt limit — a panel left
      // open overnight recovers by itself instead of staying dead until reloaded.
      const base = Math.min(
        this.wsReconnectBase * Math.pow(2, this.wsReconnectAttempts - 1),
        this.wsReconnectCap
      );
      const delay = Math.round(base * (0.75 + Math.random() * 0.5));
      this.wsReconnectTimer = setTimeout(() => {
        this.wsReconnectTimer = null;
        this.connectWebSocket();
      }, delay);
    },

    reconnectNow() {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.resyncState();
        return;
      }
      // The network just came back: start the ladder from the bottom again, and do not
      // sit out a backoff that was earned while the radio was off.
      this.wsReconnectAttempts = 0;
      clearTimeout(this.wsReconnectTimer);
      this.wsReconnectTimer = null;
      this.wsReconnectTimer = setTimeout(() => {
        this.wsReconnectTimer = null;
        this.connectWebSocket();
      }, 0);
    },

    watchConnectivity() {
      if (this.connectivityWatched) return;
      this.connectivityWatched = true;

      document.addEventListener('visibilitychange', async () => {
        if (document.visibilityState !== 'visible') return;
        // A socket can be dead long before the browser admits it. A returning panel
        // reconnects at once instead of waiting out the backoff.
        if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
          this.reconnectNow();
        } else if (await this.resyncState()) {
          this.setConnectionState('connected');
        }
      });

      window.addEventListener('online', async () => {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
          // The browser can keep a socket "open" while the network was gone. Only a
          // successful request proves the feed is alive again.
          if (await this.resyncState()) this.setConnectionState('connected');
          return;
        }
        this.reconnectNow();
      });
      window.addEventListener('offline', () => {
        this.setConnectionState('disconnected');
        // Close it now rather than waiting for the 30 s heartbeat: a socket the browser
        // still calls OPEN would otherwise keep the panel looking half-connected.
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
          try { this.ws.close(); } catch (err) { /* already gone */ }
        }
      });
    },

    setConnectionState(status) {
      const pill = document.getElementById('connection-pill');
      if (!pill) return;
      const labels = {
        connected: 'Connected',
        connecting: 'Connecting…',
        reconnecting: 'Reconnecting…',
        disconnected: 'Disconnected'
      };
      pill.textContent = labels[status] || status;
      // With the feed down, everything on screen is a snapshot of the past. Say so on the
      // map itself, so a cable drawn there is not read as still plugged in.
      document.body.classList.toggle('is-stale', status !== 'connected');
      pill.classList.remove('live', 'reconnecting', 'down', 'connecting');
      pill.classList.add(status === 'connected' ? 'live' : status);
      pill.setAttribute('data-state', status);
      pill.setAttribute('aria-label', `Live data: ${labels[status] || status}`);
      const detail = status === 'connected'
        ? 'Live data is flowing from the host.'
        : 'Changes made elsewhere may not be shown until the connection returns.';
      pill.title = detail;
    }
  });
})(window);
