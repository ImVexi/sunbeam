/**
 * Functional checks for the web client, run in jsdom.
 *
 * The client is a single classic script with no imports, so it can be evaluated inside a
 * jsdom window with stubbed transport. This verifies the wiring that a browser would
 * exercise: the auth wall appears when unauthenticated, pairing stores a token, state renders
 * into the pages, and commands are posted with the right payload.
 *
 *   node tests/web/client.test.mjs
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const require = createRequire(import.meta.url);
// jsdom lives in the repo's node_modules in CI; the shared /tmp install is the local
// convention on this machine.
let JSDOM;
try {
  ({ JSDOM } = require("jsdom"));
} catch {
  ({ JSDOM } = require("/tmp/domtest/node_modules/jsdom"));
}

const here = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(here, "../../app/web");
const html = readFileSync(path.join(webRoot, "index.html"), "utf8");
// The client is split across classic scripts under js/ plus the entry app.js.
// Evaluate them in the same order index.html loads them, so the harness sees the
// same assembly the browser does.
const scriptSrcs = [...html.matchAll(/<script\s+src="([^"]+)"/g)].map((m) => m[1]);
if (!scriptSrcs.length) throw new Error("index.html loads no scripts");
const js = scriptSrcs
  .map((src) => readFileSync(path.join(webRoot, src.split("?")[0]), "utf8"))
  .join("\n;\n");
const css = readFileSync(path.join(webRoot, "styles.css"), "utf8");

let failures = 0;
function check(name, condition, detail = "") {
  if (condition) {
    console.log(`  ok   ${name}`);
  } else {
    failures += 1;
    console.log(`  FAIL ${name}${detail ? " — " + detail : ""}`);
  }
}

const STATE = {
  app: { name: "iPad Bridge", version: "1.1.0", host: "10.0.0.199", revision: 3 },
  status: {
    sunshine: "running", stream_live: false, display_mode: "only", resolution: "2360x1640",
    error: "", warnings: [], 
    connections: [
      { interface: "eth0", kind: "ethernet", name: "Ethernet", state: "in-use", ip: "192.168.1.100", rx_bps: 1000000, tx_bps: 500000, latency_ms: 2.5, jitter_ms: 0.5 },
      { interface: "wlan0", kind: "wifi", name: "Wi-Fi", state: "idle", ip: "10.0.0.231", rx_bps: 500000, tx_bps: 250000, latency_ms: 10.2, jitter_ms: 2.1, signal_dbm: -52, channel: 44, band: "5GHz", width_mhz: 80 },
    ],
  },
  display: {
    mode: "only", target: "Virtual-Monitor", targets: ["Virtual-Monitor", "eDP-1"],
    resolution: "2360x1640", resolutions: ["Match this device", "2360x1640"],
  },
  sunshine: {
    rows: [
      { key: "encoder", label: "Encoder", group: "encoder", kind: "choice", options: ["vaapi", "nvenc"], value: "vaapi", help: "", present: true },
      { key: "gamepad", label: "Virtual gamepad", group: "input", kind: "choice", options: ["auto", "x360"], value: "auto", help: "", present: true },
      { key: "port", label: "Port", group: "network", kind: "number", options: [], value: "47989", help: "", present: true },
    ],
    config_path: "/home/x/.config/sunshine/sunshine.conf", pin: "4821", clients: ["Steam Deck"], restart_pending: false,
  },
  theme: {
    active: {
      id: "graphite", name: "Graphite", radius: 12, dark: true, bg: "#14161a", surface: "#1b1e24",
      surfaceAlt: "#22262e", surfaceHover: "#282d36", border: "#2c313a", borderStrong: "#3a414d",
      text: "#e8edf5", textDim: "#98a1b0", textFaint: "#858f9e", accent: "#7aa2f7",
      accentText: "#0f1115", good: "#7ee2a8", warn: "#e0af68", bad: "#e08a9a", shadow: "#0b0d10",
    },
    available: [{ id: "graphite", name: "Graphite", builtin: true }, { id: "paper", name: "Paper", builtin: true }],
    selection: "graphite",
  },
  telemetry: { rows: [{ label: "Encoder CPU", value: 42, unit: "%", health: "good" }], target: "laptop" },
  hotspot: { health: 85, bandOptions: ["2.4 GHz", "5 GHz"], channelOptions: [1, 6, 11], note: "" },
  profiles: { current: "ipad", names: { ipad: "iPad" }, toggles: { large_targets: true, gesture_remap: false, shaded_corners: true, floating_button: true } },
  gestures: [{ zone: "left edge", fingers: 3, action: "next workspace", safe: true }],
};

function makeWindow({ authenticated, state = STATE, failing = false }) {
  const dom = new JSDOM(html, { url: "http://127.0.0.1:8787/", runScripts: "outside-only", pretendToBeVisual: true });
  const { window } = dom;
  const calls = [];

  window.localStorage.clear();
  if (authenticated) window.localStorage.setItem("ib_session", "token-abc");

  window.fetch = async (url, options = {}) => {
    calls.push({ url: String(url), options });
    if (failing) throw new Error("network down");
    const target = String(url);
    if (target.includes("/api/state")) {
      if (!authenticated) return { status: 401, ok: false, json: async () => ({ ok: false }) };
      return { status: 200, ok: true, json: async () => state };
    }
    if (target.includes("/api/command")) {
      return { status: 200, ok: true, json: async () => ({ ok: true, error: null, data: null }) };
    }
    if (target.includes("/api/speed/ping")) {
      return { status: 200, ok: true, json: async () => ({ ok: true, at: Math.floor(Date.now() / 1000) }) };
    }
    if (target.includes("/api/speed/down")) {
      const buffer = Buffer.alloc(8000000);
      const blob = new Blob([buffer]); // Blob.size should be 8000000
      return { status: 200, ok: true, blob: async () => blob };
    }
    if (target.includes("/api/speed/up")) {
      return { status: 200, ok: true, json: async () => ({ ok: true, bytes: 4000000 }) };
    }
    if (target.includes("/api/pair")) {
      return { status: 200, ok: true, json: async () => ({ ok: true, token: "new-token", client: { id: "c1", name: "iPhone" } }) };
    }
    return { status: 404, ok: false, json: async () => ({}) };
  };

  window.WebSocket = class {
    constructor() {
      this.readyState = 1;
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      this._listeners = {};
    }
    addEventListener(type, fn) { (this._listeners[type] ||= []).push(fn); }
    removeEventListener(type, fn) {
      this._listeners[type] = (this._listeners[type] || []).filter((f) => f !== fn);
    }
    send() {}
    close() {}
  };
  window.navigator.clipboard = { writeText: async () => {} };
  if (!window.performance) window.performance = {};
  if (!window.performance.now) window.performance.now = () => Date.now();
  if (!window.crypto) window.crypto = {};
  if (!window.crypto.getRandomValues) {
    window.crypto.getRandomValues = (arr) => {
      for (let i = 0; i < arr.length; i++) {
        arr[i] = Math.floor(Math.random() * 256);
      }
      return arr;
    };
  }

  // jsdom has no canvas backend, so getContext() returns null and the speed graph's
  // first draw throws. These tests are about client wiring, not pixels: give the
  // canvas a no-op 2D context so setup can complete.
  window.HTMLCanvasElement.prototype.getContext = function () {
    const noop = () => {};
    return new Proxy({
      canvas: this, globalAlpha: 1, lineWidth: 1, strokeStyle: "#000", fillStyle: "#000",
      font: "10px sans-serif", textAlign: "left", textBaseline: "alphabetic"
    }, {
      get(target, prop) { return prop in target ? target[prop] : noop; },
      set(target, prop, value) { target[prop] = value; return true; }
    });
  };

  window.eval(js + "\n;window.__app = app;");
  window.document.dispatchEvent(new window.Event("DOMContentLoaded"));
  return { window, calls, dom };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function run() {
  console.log("web client");

  // 1. Unauthenticated: the pairing wall must be shown, the app hidden.
  {
    const { window } = makeWindow({ authenticated: false });
    await sleep(30);
    const wall = window.document.getElementById("auth-wall");
    const app = window.document.getElementById("app");
    check("auth wall visible when unpaired", !wall.classList.contains("hidden"));
    check("main app hidden when unpaired", app.classList.contains("hidden"));
    check("pairing form has a code field", window.document.getElementById("auth-code") !== null);
  }

  // 2. Authenticated: state renders.
  {
    const { window } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    check("app visible when paired", !doc.getElementById("app").classList.contains("hidden"));
    check("auth wall hidden when paired", doc.getElementById("auth-wall").classList.contains("hidden"));

    const body = doc.body.textContent;
    check("host address rendered", body.includes("10.0.0.199"), "state.app.host missing from DOM");
    check("sunshine state rendered", /running/i.test(body), "no sunshine state in DOM");
    check("display mode rendered", body.toLowerCase().includes("ipad only"));
    check("resolution rendered", body.includes("2360x1640"));

    // Theme applied as CSS variables.
    const style = doc.documentElement.getAttribute("style") || "";
    const rootBg = window.getComputedStyle(doc.documentElement).getPropertyValue("--bg").trim();
    check("theme variables applied", rootBg === "#14161a", `--bg was "${rootBg}"`);
    check("theme-color meta follows accent", doc.getElementById("theme-color-meta")?.getAttribute("content") === "#7aa2f7");
    const goodText = doc.documentElement.style.getPropertyValue("--good-text").trim();
    check("filled status colour gets a readable foreground", goodText === "#0f1115",
      `--good-text was "${goodText}"`);

    // Streaming page shows Sunshine settings.
    const sunSelects = doc.querySelectorAll("select");
    check("sunshine settings rendered", sunSelects.length >= 2, `${sunSelects.length} selects`);

    // The PIN is rendered when the Pairing page is on screen, not on every state push.
    const pairingLink = Array.from(doc.querySelectorAll("[data-page]")).find(n => n.dataset.page === "pairing");
    if (pairingLink) {
      pairingLink.dispatchEvent(new window.Event("click", { bubbles: true }));
      await sleep(30);
    }
    check("pairing PIN rendered", doc.body.textContent.includes("4821"));
  }

  // 3. Navigating pages reveals each one.
  {
    const { window } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    const navs = Array.from(doc.querySelectorAll("[data-page]"));
    check("navigation has entries", navs.length >= 8, `${navs.length} nav items`);
    for (const label of ["display", "streaming", "pairing", "input", "network", "telemetry", "settings"]) {
      const link = navs.find((n) => n.dataset.page === label);
      check(`nav target exists: ${label}`, Boolean(link));
      if (link) {
        link.dispatchEvent(new window.Event("click", { bubbles: true }));
        await sleep(10);
        const section = doc.getElementById(`page-${label}`) || doc.querySelector(`[data-page-section="${label}"]`);
        check(`page section present: ${label}`, Boolean(section));
      }
    }
  }

  // 4. A command posts the documented payload.
  {
    const { window, calls } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    const app = window.app || window.__app;
    const modeBtn = doc.querySelector('#display-mode-segmented [data-value="extended"]');
    check("display mode control exists", Boolean(modeBtn));
    if (modeBtn) {
      modeBtn.dispatchEvent(new window.Event("click", { bubbles: true }));
      await sleep(20);
      // display.mode is disruptive, so the client must ask first.
      const modal = doc.getElementById("modal");
      check("confirmation shown for disruptive command", !modal.classList.contains("hidden"));
      doc.getElementById("modal-confirm").dispatchEvent(new window.Event("click", { bubbles: true }));
      await sleep(60);
      const command = calls.find((c) => c.url.includes("/api/command"));
      check("command posted", Boolean(command));
      if (command) {
        const payload = JSON.parse(command.options.body);
        check("command name is display.mode", payload.name === "display.mode", JSON.stringify(payload));
        check("command payload carries the mode", payload.payload?.mode === "extended", JSON.stringify(payload));
        check("request carries the bearer token", (command.options.headers?.Authorization || "").includes("token-abc"));
      }
    }
  }

  // 5. Connection matrix on Telemetry page.
  {
    const { window } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    
    const telemetryLink = Array.from(doc.querySelectorAll("[data-page]")).find(n => n.dataset.page === "telemetry");
    if (telemetryLink) {
      telemetryLink.dispatchEvent(new window.Event("click", { bubbles: true }));
      await sleep(20);
    }
    
    const matrix = doc.getElementById("connections-matrix");
    check("connection matrix element exists", Boolean(matrix));
    
    const cards = matrix ? matrix.querySelectorAll(".connection-card") : [];
    check("connection matrix renders cards", cards.length >= 1, `${cards.length} cards`);
  }

  // 6. Speed test card exists on Network page.
  {
    const { window } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    
    const networkLink = Array.from(doc.querySelectorAll("[data-page]")).find(n => n.dataset.page === "network");
    if (networkLink) {
      networkLink.dispatchEvent(new window.Event("click", { bubbles: true }));
      await sleep(20);
    }
    
    const btn = doc.getElementById("btn-speed-test");
    check("speed test button exists", Boolean(btn));
  }

  // 7. Speed test UI elements all exist and are structured correctly.
  {
    const { window } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    
    const networkLink = Array.from(doc.querySelectorAll("[data-page]")).find(n => n.dataset.page === "network");
    if (networkLink) {
      networkLink.dispatchEvent(new window.Event("click", { bubbles: true }));
      await sleep(20);
    }
    
    check("speed-result-down element exists", Boolean(doc.getElementById("speed-value-down")));
    check("speed-result-up element exists", Boolean(doc.getElementById("speed-value-up")));
    check("speed-result-latency element exists", Boolean(doc.getElementById("speed-tile-latency")));
    check("speed-result-jitter element exists", Boolean(doc.getElementById("speed-tile-jitter")));
    check("speed-test-status element exists", Boolean(doc.getElementById("speed-phase")));
    check("speed-test-error-message element exists", Boolean(doc.getElementById("speed-note")));
  }

  // 8. Missing dependencies from the environment probe reach the warnings card.
  {
    const warning = "sunshine is required for streaming but was not found. Install it with: sudo pacman -S sunshine";
    const warned = { ...STATE, status: { ...STATE.status, warnings: [warning] } };
    const { window } = makeWindow({ authenticated: true, state: warned });
    await sleep(60);
    const doc = window.document;
    const card = doc.getElementById("warnings-card");
    check("warnings card is visible when the backend reports one",
      card && card.style.display !== "none");
    const list = doc.getElementById("warnings-list");
    check("warning carries the install hint",
      Boolean(list) && list.textContent.includes("sudo pacman -S sunshine"),
      list ? list.textContent : "no list");
    check("warnings region is announced", card?.getAttribute("aria-live") === "polite");
  }

  // 9. Polling: 2 s floor, pauses when hidden, never overlaps, backs off on errors.
  {
    const { window, calls } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    const app = window.__app;
    const stateCalls = () => calls.filter((c) => c.url.includes("/api/state")).length;

    check("telemetry poll interval is at least 2 s", app.liveInterval >= 2000,
      `liveInterval=${app.liveInterval}`);
    check("network poll interval is at least 2 s", app.networkInterval === undefined || app.networkInterval >= 2000);

    app.currentPage = "telemetry";
    const before = stateCalls();
    app.startLiveRefresh();
    await sleep(80);
    const afterFirst = stateCalls();
    check("live refresh fetches once on activation", afterFirst > before);

    // A hidden document must not poll: stop the chain and advance past two intervals.
    Object.defineProperty(doc, "visibilityState", { configurable: true, get: () => "hidden" });
    doc.dispatchEvent(new window.Event("visibilitychange"));
    app.startLiveRefresh();
    await sleep(2200);
    check("hidden document pauses telemetry polling", stateCalls() === afterFirst,
      `${stateCalls() - afterFirst} request(s) while hidden`);

    // Overlap guard: while a request is in flight, refreshLive queues nothing.
    Object.defineProperty(doc, "visibilityState", { configurable: true, get: () => "visible" });
    app.liveActive = true;
    app.currentPage = "telemetry";
    app.liveBusy = true;
    const beforeBusy = stateCalls();
    await app.refreshLive();
    check("in-flight request is not overlapped", stateCalls() === beforeBusy);
    app.liveBusy = false;
    app.stopLiveRefresh();

    // Errors back off beyond the 2 s floor and never exceed the cap.
    const realFetch = window.fetch;
    window.fetch = async () => { throw new Error("offline"); };
    app.liveActive = true;
    app.currentPage = "telemetry";
    app.liveBusy = false;
    app.liveBackoff = 0;
    await app.refreshLive();
    check("failed poll backs off past the 2 s floor",
      app.liveBackoff > app.liveInterval && app.liveBackoff <= app.liveMaxBackoff,
      `backoff=${app.liveBackoff}`);
    // Backoff keeps doubling to the cap: 4000, 8000, 16000, 30000.
    const seq = [];
    app.liveBackoff = 0;
    for (let i = 0; i < 5; i++) {
      app.liveBusy = false;
      await app.refreshLive();
      seq.push(app.liveBackoff);
    }
    check("live backoff doubles up to the cap",
      JSON.stringify(seq) === JSON.stringify([4000, 8000, 16000, 30000, 30000]), seq.join(","));
    app.stopLiveRefresh();

    app.networkActive = true;
    app.networkBackoff = 0;
    app.networkBusy = false;
    const nseq = [];
    for (let i = 0; i < 5; i++) {
      app.networkBusy = false;
      await app.pollNetwork();
      nseq.push(app.networkBackoff);
    }
    check("network backoff doubles up to the cap",
      JSON.stringify(nseq) === JSON.stringify([4000, 8000, 16000, 30000, 30000]), nseq.join(","));

    // A momentarily missing token must not end the polling chain.
    const savedToken = app.token;
    app.token = null;
    app.networkTimer = null;
    await app.pollNetwork();
    check("network poll reschedules when the token is briefly null", Boolean(app.networkTimer));
    app.token = savedToken;
    app.networkActive = false;
    if (app.networkTimer) { clearTimeout(app.networkTimer); app.networkTimer = null; }
    window.fetch = realFetch;
  }

  // 10. A dead backend gets a banner, a retry path, and 44 px/aria coverage.
  {
    const { window } = makeWindow({ authenticated: true, failing: true });
    await sleep(80);
    const doc = window.document;
    const banner = doc.getElementById("backend-banner");
    check("backend banner exists", Boolean(banner));
    check("backend banner is shown when the backend is unreachable",
      Boolean(banner) && !banner.hidden);
    check("banner says Sunbeam cannot be reached",
      Boolean(banner) && /cannot reach sunbeam/i.test(banner.textContent));

    // Retry with the transport restored: the banner clears.
    window.fetch = async (url) => {
      if (String(url).includes("/api/state")) {
        return { status: 200, ok: true, json: async () => STATE };
      }
      return { status: 200, ok: true, json: async () => ({ ok: true }) };
    };
    doc.getElementById("backend-retry").dispatchEvent(new window.Event("click", { bubbles: true }));
    await sleep(80);
    check("retry clears the backend banner", Boolean(banner) && banner.hidden);
  }

  {
    const { window } = makeWindow({ authenticated: true });
    await sleep(60);
    const doc = window.document;
    const iconOnly = Array.from(doc.querySelectorAll("button")).filter(
      (btn) => btn.textContent.trim() === "" && btn.getAttribute("aria-label"));
    check("icon-only buttons exist and are labelled", iconOnly.length >= 1);
    const unlabelled = Array.from(doc.querySelectorAll("button")).filter(
      (btn) => btn.textContent.trim() === "" && !btn.getAttribute("aria-label"));
    check("no icon-only button is missing an aria-label", unlabelled.length === 0,
      `${unlabelled.length} unlabelled`);
    const pill = doc.getElementById("connection-pill");
    check("connection status is announced", pill?.getAttribute("aria-live") === "polite");
  }

  {
    const touchBlock = css.slice(css.indexOf("@media (max-width: 900px)", css.lastIndexOf("@media (max-width: 900px)")));
    check("compact buttons grow to 44 px on iPad widths",
      touchBlock.includes(".btn-compact") && touchBlock.includes("min-height: 44px"));
    check("toggle switch has a 44 px hit area", /\.toggle-switch::after\s*{[^}]*inset:\s*-8px/.test(css));
    check("narrow nav links are 44 px tall", !/\.nav-link\s*{[^}]*min-height:\s*40px/.test(css));
    check("unreachable banner styles exist", css.includes(".backend-banner[hidden]"));
  }

  // 11. Pairing requests: ids, four-digit PINs, cancel, errors, live re-render.
  {
    const request = { id: "req-42", name: "iPad", address: "10.0.0.5", link: "usb (cable)" };
    const pairingState = {
      ...STATE,
      pairing: { has_credentials: true, last: {}, pending: [request], error: null },
    };
    const { window, calls } = makeWindow({ authenticated: true, state: pairingState });
    await sleep(60);
    const doc = window.document;
    const app = window.__app;

    const pairingLink = Array.from(doc.querySelectorAll("[data-page]")).find(n => n.dataset.page === "pairing");
    pairingLink.dispatchEvent(new window.Event("click", { bubbles: true }));
    await sleep(40);

    const rows = () => Array.from(doc.querySelectorAll(".pairing-request"));
    check("pending request rendered on the pairing page", rows().length === 1, `${rows().length} rows`);
    check("request row is keyed by id", rows()[0]?.dataset.id === "req-42");
    check("request shows the client name", rows()[0]?.textContent.includes("iPad"));

    const pinField = rows()[0]?.querySelector("[data-pin-input]");
    const approve = rows()[0]?.querySelector("[data-pin-approve]");
    check("pin field takes four digits", pinField?.maxLength === 4 && pinField?.getAttribute("pattern") === "[0-9]{4}");
    check("approve starts disabled", approve?.disabled === true);
    pinField.value = "12";
    pinField.dispatchEvent(new window.Event("input", { bubbles: true }));
    check("approve stays disabled for a short PIN", approve.disabled === true);
    pinField.value = "4821";
    pinField.dispatchEvent(new window.Event("input", { bubbles: true }));
    check("approve enables for four digits", approve.disabled === false);

    approve.dispatchEvent(new window.Event("click", { bubbles: true }));
    await sleep(40);
    const pinCall = calls.filter(c => c.url.includes("/api/command")).pop();
    const pinBody = pinCall ? JSON.parse(pinCall.options.body) : {};
    check("approval sends the request id", pinBody.name === "pairing.pin" && pinBody.payload?.id === "req-42",
      JSON.stringify(pinBody));
    check("approval sends the typed PIN", pinBody.payload?.pin === "4821", JSON.stringify(pinBody));
    check("approval sends the client name", pinBody.payload?.name === "iPad");

    const cancel = rows()[0]?.querySelector('[data-action="cancel"]');
    cancel.dispatchEvent(new window.Event("click", { bubbles: true }));
    await sleep(40);
    const clearCall = calls.filter(c => c.url.includes("/api/command")).pop();
    const clearBody = clearCall ? JSON.parse(clearCall.options.body) : {};
    check("cancel sends pairing.clear with the id",
      clearBody.name === "pairing.clear" && clearBody.payload?.id === "req-42", JSON.stringify(clearBody));

    // A vanished request must not leave a stale row behind.
    app.state.pairing = { ...app.state.pairing, pending: [] };
    app.applyState();
    await sleep(10);
    check("rows disappear when the request is gone", rows().length === 0, `${rows().length} rows`);
    const manual = doc.getElementById("manual-pin");
    check("manual PIN is disabled with no request", manual?.disabled === true);
    check("manual PIN says no device is asking", doc.getElementById("manual-pin-note")?.textContent.includes("No device is asking to pair"));

    // A new request id clears whatever was typed for the previous one.
    manual.value = "1111";
    app.state.pairing = { ...app.state.pairing, pending: [{ ...request, id: "req-43" }] };
    app.applyState();
    await sleep(10);
    check("input clears when the request id changes", manual.value === "" && rows()[0]?.dataset.id === "req-43");
  }

  // 12. pairing.error is shown instead of the cheerful waiting line.
  {
    const error = "Sunshine did not answer: wrong password";
    const pairingState = {
      ...STATE,
      pairing: { has_credentials: true, last: {}, pending: [], error },
    };
    const { window } = makeWindow({ authenticated: true, state: pairingState });
    await sleep(60);
    const doc = window.document;
    const pairingLink = Array.from(doc.querySelectorAll("[data-page]")).find(n => n.dataset.page === "pairing");
    pairingLink.dispatchEvent(new window.Event("click", { bubbles: true }));
    await sleep(30);
    const shown = doc.getElementById("pairing-error");
    check("pairing error is visible", Boolean(shown) && !shown.hidden && shown.textContent.includes("wrong password"));
    const status = doc.getElementById("pairing-status");
    check("settings status shows the refusal", status?.textContent.includes("wrong password"),
      status?.textContent);
    check("settings status is flagged as a refusal", status?.classList.contains("rejected"));
  }

  console.log(failures === 0 ? "\nall checks passed" : `\n${failures} check(s) failed`);
  process.exit(failures === 0 ? 0 : 1);
}

run().catch((err) => {
  console.error("harness error:", err);
  process.exit(2);
});
