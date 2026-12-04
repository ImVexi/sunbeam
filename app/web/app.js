/* Sunbeam web client — entry point.
 * The area modules in this directory register themselves on window.Sunbeam.parts.
 * This file assembles that object into the `app` singleton and boots it once the
 * document is parsed. index.html loads the modules in dependency-free order; they
 * only attach methods, so the order is not significant.
 */
if (!window.Sunbeam || !window.Sunbeam.parts) {
  throw new Error('Sunbeam client modules failed to load');
}

const app = window.Sunbeam.parts;

Object.assign(app, {
  async init() {
    this.setupEventListeners();
    await this.checkAuth();
    if (!this.token && await this.tryAutoPair()) {
      // fall through: the session now exists
    }
    if (!this.token) {
      this.showAuthWall();
    } else {
      this.showApp();
      this.activatePage(this.currentPage);
      await this.loadState();
      this.connectWebSocket();

      // Automatic updates: on resume, on load, and every few minutes while it sits open.
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
          this.checkForUpdates('resume');
          // Resume live refresh if on telemetry page
          if (this.currentPage === 'telemetry') {
            this.startLiveRefresh();
          }
          if (this.currentPage === 'network') {
            this.startNetworkLive();
          }
        } else {
          // Pause polling when the tab is hidden to save bandwidth and battery
          this.stopLiveRefresh();
          this.stopNetworkLive();
        }
      });
      window.addEventListener('focus', () => this.checkForUpdates('focus'));
      setInterval(() => this.checkForUpdates('timer'), 120000);
      this.checkForUpdates('init');
    }
  }
});

// Initialize on load
// One unguarded element lookup used to abort the wiring pass and leave a blank page
// with nothing to go on. Name the failure instead of hiding it.
window.addEventListener('error', (event) => {
  const target = document.getElementById('toast-container');
  const message = `UI failed to start: ${event.message || 'unknown error'}`;
  console.error(message, event.error);
  if (!target) return;
  const banner = document.createElement('div');
  banner.className = 'toast error';
  banner.setAttribute('role', 'alert');
  banner.textContent = message;
  banner.style.cssText = 'position:fixed;top:8px;left:8px;z-index:9999';
  target.appendChild(banner);
}, true);

document.addEventListener('DOMContentLoaded', () => app.init());
