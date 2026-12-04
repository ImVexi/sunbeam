/* Sunbeam web client — telemetry and network polling chains.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    // Polling is a chain of timeouts rather than a fixed interval: a slow snapshot must not
    // stack requests, and a failing backend should be asked less often, not twice a second.
    // 2 s is the floor — the websocket already pushes state after commands, so this poll only
    // covers telemetry values that change without one.
    liveInterval: 2000,

    liveMaxBackoff: 30000,

    networkInterval: 2000,

    startLiveRefresh() {
      if (this.liveActive) {
        // Returning from hidden: resume the chain without resetting the backoff.
        if (!this.liveTimer && document.visibilityState === 'visible') {
          this.scheduleLiveRefresh(0);
        }
        return;
      }
      this.liveActive = true;
      this.liveBackoff = 0;
      if (document.visibilityState === 'visible') this.scheduleLiveRefresh(0);
    },

    stopLiveRefresh() {
      this.liveActive = false;
      if (this.liveTimer) {
        clearTimeout(this.liveTimer);
        this.liveTimer = null;
      }
    },

    scheduleLiveRefresh(delay) {
      if (!this.liveActive) return;
      if (this.liveTimer) clearTimeout(this.liveTimer);
      this.liveTimer = setTimeout(() => this.refreshLive(), delay);
    },

    async refreshLive() {
      this.liveTimer = null;
      if (!this.liveActive || this.currentPage !== 'telemetry' || !this.token
          || document.visibilityState !== 'visible') {
        return;   // paused; visibilitychange starts the chain again on return
      }
      if (this.liveBusy) {   // never queue requests behind a slow one
        this.scheduleLiveRefresh(this.liveInterval);
        return;
      }
      this.liveBusy = true;
      let ok = false;
      try {
        const res = await fetch('/api/state', {
          headers: { 'Authorization': `Bearer ${this.token}` },
          cache: 'no-store'
        });
        if (res.ok) {
          this.state = await res.json();
          ok = true;
          this.liveBackoff = 0;
          this.noteBackendSuccess();
          this.loadTelemetryPage();
        } else {
          this.noteBackendFailure();
        }
      } catch (err) {
        // Transient failures are expected on a flaky link; retry with backoff below.
        this.noteBackendFailure();
      } finally {
        this.liveBusy = false;
      }
      if (!ok) {
        this.liveBackoff = Math.min(
          (this.liveBackoff || this.liveInterval) * 2, this.liveMaxBackoff);
      }
      this.scheduleLiveRefresh(ok ? this.liveInterval : this.liveBackoff);
    },

    startNetworkLive() {
      if (this.networkActive) {
        if (!this.networkTimer && document.visibilityState === 'visible') {
          this.scheduleNetworkPoll(0);
        }
        return;
      }
      // Two seconds: the card is a status readout, and a channel change made anywhere
      // else (nmcli, another tab) should show up without a manual reload.
      this.networkActive = true;
      this.networkBackoff = 0;
      if (document.visibilityState === 'visible') this.scheduleNetworkPoll(0);
    },

    stopNetworkLive() {
      this.networkActive = false;
      if (this.networkTimer) {
        clearTimeout(this.networkTimer);
        this.networkTimer = null;
      }
    },

    scheduleNetworkPoll(delay) {
      if (!this.networkActive) return;
      if (this.networkTimer) clearTimeout(this.networkTimer);
      this.networkTimer = setTimeout(() => this.pollNetwork(), delay);
    },

    async pollNetwork() {
      this.networkTimer = null;
      if (document.visibilityState !== 'visible') return;   // resumed by visibilitychange
      if (!this.token) {   // token momentarily null: keep the chain alive
        this.scheduleNetworkPoll(this.networkInterval);
        return;
      }
      if (this.networkBusy) {
        this.scheduleNetworkPoll(this.networkInterval);
        return;
      }
      this.networkBusy = true;
      let ok = false;
      try {
        const res = await fetch('/api/state', {
          headers: { 'Authorization': `Bearer ${this.token}` },
          cache: 'no-store'
        });
        if (res.ok) {
          this.state = await res.json();
          ok = true;
          this.networkBackoff = 0;
          this.noteBackendSuccess();
          this.renderNetworkPage();
        } else {
          this.noteBackendFailure();
        }
      } catch (err) {
        // Transient failures are expected; retry with backoff below.
        this.noteBackendFailure();
      } finally {
        this.networkBusy = false;
      }
      if (!ok) {
        this.networkBackoff = Math.min(
          (this.networkBackoff || this.networkInterval) * 2, 30000);
      }
      this.scheduleNetworkPoll(ok ? this.networkInterval : this.networkBackoff);
    }
  });
})(window);
