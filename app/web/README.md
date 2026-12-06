# Sunbeam Web Client

A responsive, touch-first single-page web application for controlling the Sunbeam desktop application. No build tools, no frameworks — vanilla JavaScript ES2020 with CSS custom properties for theming.

## Files

- **index.html** (16.3 KB) — Semantic HTML structure with all pages and components
- **styles.css** (18.6 KB) — Responsive design system with theme variables and accessibility
- **app.js** (31.0 KB) — Application logic, API integration, and WebSocket handler
- **README.md** — This file

**Total: 1,059 lines of code** (excluding this README)

## Architecture

### Single-Page App Flow

1. **Auth Check** (`app.checkAuth()`)
   - If no token in localStorage, show auth wall
   - If token exists, attempt API call to verify it
   - Redirect to pairing on 401

2. **API State Fetch** (`app.loadState()`)
   - GET /api/state to populate initial UI
   - Apply theme from state.theme.active
   - Render all page components

3. **WebSocket Connection** (`app.connectWebSocket()`)
   - Opens /ws with token as query parameter
   - Receives 'state' events on every server change
   - Auto-reconnects with exponential backoff (up to 10 attempts)

4. **User Actions** → Command → Update
   - Buttons and form inputs trigger `app.sendCommand(name, payload)`
   - Disruptive commands (stream.stop, sunshine.restart, etc.) show confirmation modal
   - Command result received via next WebSocket 'state' event
   - UI re-renders via `app.applyState()`

### Authentication Flow

**New Device Pairing:**
```
1. User enters 6-digit code from desktop app + device name
2. POST /api/pair → receives token + client metadata
3. Token stored in localStorage as 'ib_session'
4. Set as Authorization: Bearer header on all subsequent requests
5. Cookie 'ib_session' also set by backend for fallback
```

**Disconnecting:**
- Clear localStorage, close WebSocket, reload (or navigate to auth wall)
- Revoke button in Settings disconnects only the token, requires re-pairing

**401 Response:**
- Any API call returning 401 clears token and shows auth wall
- Prevents stale sessions from persisting

## Adding a New Page

### 1. Add HTML Section

In `index.html`, add a new `<section>` to the `#pages` div:

```html
<section id="page-mynewpage" class="page" data-page="mynewpage">
  <div class="page-content">
    <h2>My New Page</h2>
    <div class="card">
      <h3>Section Title</h3>
      <!-- content here -->
    </div>
  </div>
</section>
```

### 2. Add Navigation Link

Add link to sidebar in `<nav>` section:

```html
<li><a href="#" data-page="mynewpage" class="nav-link">My New Page</a></li>
```

Also add to tab bar if it's a commonly-used page (bottom 4 on mobile):

```html
<a href="#" data-page="mynewpage" role="tab" class="tab-btn">My New Page</a>
```

### 3. Add Load Function

In `app.js`, add a function to populate the page:

```javascript
loadMyNewPage() {
  const s = this.state;
  if (!s) return;

  // Update DOM elements
  document.getElementById('element-id').textContent = s.some.value;
  
  // Add event listeners if needed
  document.getElementById('some-btn').addEventListener('click', () => {
    this.sendCommand('command.name', { payload: 'value' });
  });
}
```

### 4. Call from applyState()

Add call to your load function in the `applyState()` method:

```javascript
applyState() {
  if (!this.state) return;
  // ... theme application ...
  this.loadOverviewPage();
  this.loadMyNewPage();  // ← Add this
  // ... other pages ...
}
```

## Component Patterns

### Status Grid
```html
<div class="status-grid">
  <div class="status-item">
    <span class="label">Label</span>
    <span id="status-id" class="value">—</span>
  </div>
</div>
```
Updates via: `document.getElementById('status-id').textContent = value`

### Form with Select
```html
<div class="form-row">
  <label for="my-select">Select Something</label>
  <select id="my-select" class="select-input">
    <option value="">—</option>
  </select>
</div>
```
Populate via:
```javascript
const select = document.getElementById('my-select');
select.innerHTML = items.map(item =>
  `<option value="${item.id}" ${item.id === current ? 'selected' : ''}>
    ${this.escapeHtml(item.name)}
  </option>`
).join('');
```

### Toggle Switch
```html
<label class="toggle">
  <span class="toggle-label">Setting Name</span>
  <button type="button" class="toggle-switch active" aria-label="Setting Name"></button>
</label>
```
Update via:
```javascript
document.querySelector('.toggle-switch').classList.toggle('active', isEnabled);
document.querySelector('.toggle-switch').addEventListener('click', e => {
  e.preventDefault();
  this.sendCommand('command.toggle', { name, enabled: !isEnabled });
});
```

### Segmented Control
```html
<div class="segmented-group" role="group" aria-label="Label">
  <button class="segmented-btn active" data-value="option1">Option 1</button>
  <button class="segmented-btn" data-value="option2">Option 2</button>
</div>
```
Update via:
```javascript
document.querySelectorAll('.segmented-btn').forEach(btn => {
  btn.classList.toggle('active', btn.dataset.value === currentValue);
});
```

### Card Container
```html
<div class="card">
  <h3>Title</h3>
  <!-- content -->
</div>
```
Reusable container for grouped content. Automatic spacing and styling.

### Toast Notification
```javascript
this.showToast('Message text', 'success'); // success, error, info
```
Auto-dismisses after 4 seconds. Stacks vertically on screen.

### Confirmation Modal
```javascript
this.confirmAction(
  'Title?',
  'Explanation of what will happen.',
  'command.name',
  { payload: 'value' }
);
```
Shows modal, calls `sendCommand()` on confirm, can be dismissed with Escape or Cancel button.

## Responsive Breakpoints

- **≥900px (desktop)**: Fixed 232px sidebar, full-width content
- **600–900px (tablet landscape)**: Drawer sidebar (hamburger toggle), top header
- **<700px (tablet portrait, phone)**: Drawer sidebar + bottom tab bar (4 quick tabs)
- **<480px (small phone)**: Reduced padding, stacked forms

All touch targets are minimum 44px tall. No hover-only affordances. Bottom tab bar ensures critical functions are always reachable on small screens.

## Theming

All colors driven by CSS custom properties set from `state.theme.active`:

```css
--bg, --surface, --surface-alt, --surface-hover
--border, --border-strong
--text, --text-dim, --text-faint
--accent, --accent-text
--good, --warn, --bad
--shadow, --radius
```

Theme changes are applied on every WebSocket state event, so switching themes is instant across all UI.

Respects `prefers-color-scheme: dark` before first state arrives, then overrides with server theme.

## Performance

- **1,059 lines total** — fits entire app in memory
- **No re-renders** — only target DOM nodes that changed
- **Text node updates** — where practical, update text content directly instead of innerHTML
- **Layout thrashing avoided** — batch DOM reads/writes
- **WebSocket batching** — state applied once per message, not per control

## Security

- **Token in localStorage** — vulnerable to XSS; mitigation is Content-Security-Policy and no inline scripts
- **Authorization header** — `Bearer <token>` on every API call
- **CSRF protection** — backend validates token; no GET requests with side effects
- **Input validation** — form inputs validated before sending; `escapeHtml()` on display
- **WebSocket authentication** — token passed as query parameter (or cookie)

## Accessibility

- **Semantic HTML** — proper landmarks (header, main, nav, section)
- **ARIA labels** — form inputs, buttons, and dynamic content labeled
- **Keyboard navigation** — focus rings on all interactive elements, Escape closes modals
- **Touch targets** — 44px minimum for all buttons and inputs
- **Color contrast** — theme system ensures sufficient contrast in both light and dark modes
- **Motion** — respects `prefers-reduced-motion` to disable animations

## Live data, not refresh buttons

The panel has no refresh, rescan or "check again" control. Every page renders from one
snapshot delivered over `/ws`:

- The server sends a full snapshot on connect and pushes a new one at most once a second,
  only when a hash of the serialized state changed.
- The client reconnects with exponential backoff capped at 10 s (with jitter), and
  immediately on `online` or when the page becomes visible again. Every connect calls
  `/api/state` so nothing changed while the socket was down stays on screen.
- The header pill reports **Connected**, **Reconnecting…** or **Disconnected**. It starts
  as "Connecting…" and never claims to be live before a socket exists.
- The only reload control is **Update app** in Settings, shown only when the backend
  version differs from the version this page loaded. It clears caches and navigates with
  a cache-busting query string.

Static files are served `Cache-Control: no-cache, must-revalidate`, and `index.html`
rewrites local script and stylesheet URLs with the bundle fingerprint, so an installed
home-screen panel picks up a new build on the next load.

## Offline Capability

The app is static (HTML/CSS/JS plus a web manifest) and registers no service worker, so
it needs the host to be reachable. Everything is local:

- All assets are inline or locally referenced
- No external CDN dependencies or web fonts

## Browser Support

- **Modern browsers** (Chrome, Firefox, Safari, Edge)
- **ES2020 features** — arrow functions, fetch, promises, WeakSet, Array methods
- **CSS Grid and Flexbox** — required
- **CSS custom properties** — required
- **Touch events** — built-in browser handling

No transpilation or polyfills provided. For older browsers, use a build tool to target ES5.

## Development

### Testing Pages Locally

Serve with any static server:

```bash
cd app/web
python -m http.server 8000
# Navigate to http://localhost:8000
```

Backend server should be on same host (or proxy configured). WebSocket and API calls use relative URLs.

### Adding Debug Logging

In `app.js`:

```javascript
console.log('state:', this.state);
console.log('command sent:', name, payload);
```

No logger library — keep it simple.

### Common Pitfalls

1. **Forgetting to call `loadXxxPage()` from `applyState()`** — page won't update on state changes
2. **Accessing `this.state` before it's loaded** — check `if (!s) return` in load functions
3. **Hardcoding API URLs** — use relative paths so proxy/CORS work
4. **Not escaping user input** — always use `this.escapeHtml()` for display
5. **Not handling WebSocket reconnect** — users expect graceful degradation

## Deployment

The web client is served by the Python backend (`app/api/main.py`). Static files should be:

```
app/web/
  index.html
  styles.css
  app.js
```

Backend serves them with appropriate cache headers. MIME types: `.html` → text/html, `.css` → text/css, `.js` → application/javascript.

## Notes

- No external dependencies — everything is vanilla JS
- No build step — changes take effect on reload
- Single entry point — `index.html` loads, determines auth state, connects to backend
- Error handling — network errors show toast notifications, 401 redirects to auth wall
- State-driven UI — all updates come from `/api/state` or WebSocket events, not form state

The app prioritizes responsiveness, touch-first UX, and simplicity over advanced features. It's designed to work on iPad, phone, and desktop equally well.
