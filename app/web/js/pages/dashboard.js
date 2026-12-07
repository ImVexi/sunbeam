/* Sunbeam web client — Mission control: display topology and network graph.
 *
 * The map is built from the pushed snapshot only. Displays are drawn at their real
 * KWin logical geometry (state.displays), devices hang off the display that drives
 * them, and uplinks leave the cluster's outer edge. SVG for the map, Canvas for the
 * traffic particles, a real table for screen readers. No refresh buttons: the
 * websocket push is the only transport.
 *
 * Loaded as a classic script after dashboard/model.js.
 */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  const D = global.SunbeamDashboard;
  if (!D) {
    console.error('Dashboard data layer failed to load; dashboard disabled.');
    return;
  }

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const HISTORY_LIMIT = 60;
  const NODE_W = 184;
  const NODE_H = 60;
  const UPLINK_W = 176;
  const UPLINK_H = 56;

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      if (value !== null && value !== undefined) node.setAttribute(key, String(value));
    });
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function clock(ts) {
    const date = new Date(ts);
    try {
      return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit',
        second: '2-digit' });
    } catch (err) {
      return date.toISOString().slice(11, 19);
    }
  }

  function duration(seconds) {
    const value = Number(seconds);
    if (!Number.isFinite(value) || value <= 0) return '';
    const total = Math.floor(value);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    return h ? `${h}h ${m}m` : (m ? `${m}m ${s}s` : `${s}s`);
  }

  function edgeOffset(edge) {
    if (!edge.parallel || edge.parallel.count < 2) return 0;
    const spread = 18;
    return (edge.parallel.index - (edge.parallel.count - 1) / 2) * spread;
  }

  function clipLabel(value, max) {
    const text = value === null || value === undefined ? '' : String(value);
    return text.length > max ? text.slice(0, max - 1) + '…' : text;
  }

  function healthClass(state) {
    if (state === 'down') return 'is-bad';
    if (state === 'degraded') return 'is-warn';
    // A healthy spare is not a warning: grey, not amber.
    if (state === 'standby' || state === 'idle') return 'is-idle';
    return 'is-live';
  }

  function displayState(row) {
    const usage = row.usage || {};
    if (!row.enabled) return { label: 'off', tone: 'is-bad', detail: 'not enabled in KWin' };
    if (usage.kind === 'stream' || usage.kind === 'instance') {
      return { label: 'streaming', tone: 'is-live',
        detail: usage.label || 'streaming client' };
    }
    if (row.preview) return { label: 'preview', tone: 'is-warn', detail: 'thumbnail only' };
    return { label: 'idle', tone: '', detail: 'no stream into this output' };
  }

  Object.assign(ns.parts, {
    dashboardReady: false,
    dashMotion: true,
    dashTopology: null,
    dashScene: null,
    dashPrev: null,
    dashTimeline: [],
    dashHistory: { edges: {}, nodes: {} },
    dashSelection: null,
    dashParticles: {},
    dashRaf: 0,
    dashLastFrame: 0,
    dashResizeTimer: 0,
    dashDrag: null,
    dashOverride: null,
    dashNoticeTimer: 0,
    _dashSeenNodes: null,
    _dashSeenEdges: null,
    _dashEdgeTargets: {},

    initDashboard() {
      if (this.dashboardReady) return;
      const page = document.getElementById('page-dashboard');
      if (!page) return;

      let stored = null;
      try { stored = global.localStorage.getItem('sunbeam_dash_motion'); } catch (err) { /* private mode */ }
      let reduced = false;
      try {
        reduced = Boolean(global.matchMedia &&
          global.matchMedia('(prefers-reduced-motion: reduce)').matches);
      } catch (err) { reduced = false; }
      this.dashMotion = stored === null ? !reduced : stored === '1';

      const toggle = document.getElementById('dash-motion');
      if (toggle) {
        toggle.checked = this.dashMotion;
        toggle.addEventListener('change', () => {
          this.dashMotion = toggle.checked;
          try { global.localStorage.setItem('sunbeam_dash_motion',
            this.dashMotion ? '1' : '0'); } catch (err) { /* ignore */ }
          this.startDashboardAnimation();
          this.renderDashboardCanvas();
        });
      }

      this.initDashboardPreview();

      const close = document.getElementById('dash-drawer-close');
      if (close) close.addEventListener('click', () => this.closeDashboardDrawer());
      const scrim = document.getElementById('dash-drawer-scrim');
      if (scrim) scrim.addEventListener('click', () => this.closeDashboardDrawer());
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && this.dashSelection) this.closeDashboardDrawer();
      });

      const svg = document.getElementById('dash-svg');
      if (svg) {
        svg.addEventListener('click', event => {
          if (this._dashSuppressClick) {
            this._dashSuppressClick = false;
            return;
          }
          const target = event.target.closest('[data-entity]');
          if (!target) return;
          this.openDashboardDrawer(target.getAttribute('data-entity'));
        });
        svg.addEventListener('keydown', event => this.onDashboardKey(event));
        svg.addEventListener('pointerdown', event => this.onDashboardPointerDown(event));
        // iPad Safari decides to scroll the page on touchstart, then cancels the pointer
        // stream, so a drag never got past its first few pixels. A non-passive
        // touchstart that claims the touch on a draggable screen keeps it a drag; any
        // other spot on the map still scrolls normally.
        svg.addEventListener('touchstart', event => {
          if (event.target.closest && event.target.closest('.dash-display.is-draggable')) {
            event.preventDefault();
          }
        }, { passive: false });
        svg.addEventListener('focusin', event => {
          const target = event.target.closest && event.target.closest('[data-entity]');
          this.dashFocusEntity = target ? target.getAttribute('data-entity') : null;
        });
        document.addEventListener('focusin', event => {
          if (!svg.contains(event.target)) this.dashFocusEntity = null;
        });
      }

      const table = document.getElementById('dash-table-body');
      if (table) {
        table.addEventListener('click', event => {
          const row = event.target.closest('[data-entity]');
          if (row) this.openDashboardDrawer(row.getAttribute('data-entity'));
        });
        table.addEventListener('keydown', event => {
          const row = event.target.closest('[data-entity]');
          if (!row || (event.key !== 'Enter' && event.key !== ' ')) return;
          event.preventDefault();
          this.openDashboardDrawer(row.getAttribute('data-entity'));
        });
      }

      const list = document.getElementById('dash-display-list');
      if (list) {
        list.addEventListener('click', event => {
          const button = event.target.closest('button[data-side]');
          if (button && !button.disabled) {
            this.applyDisplaySide(button.getAttribute('data-output'),
              button.getAttribute('data-side'));
          }
        });
      }

      const relayout = () => {
        clearTimeout(this.dashResizeTimer);
        this.dashResizeTimer = setTimeout(() => this.renderDashboard(), 80);
      };
      if (global.ResizeObserver) {
        const observer = new global.ResizeObserver(relayout);
        observer.observe(page);
        this._dashObserver = observer;
      } else {
        global.addEventListener('resize', relayout);
      }
      document.addEventListener('visibilitychange', () => {
        this.startDashboardAnimation();
      });

      this.dashboardReady = true;
    },

    dashboardMapSize() {
      const map = document.getElementById('dash-map');
      const width = map && map.clientWidth ? map.clientWidth : 960;
      const height = map && map.clientHeight ? map.clientHeight : 520;
      return { width, height };
    },

    showNotice(message, kind) {
      const el = document.getElementById('dash-notice');
      if (!el) return;
      clearTimeout(this.dashNoticeTimer);
      if (!message) {
        el.hidden = true;
        el.textContent = '';
        return;
      }
      el.textContent = message;
      el.classList.toggle('is-ok', kind === 'ok');
      el.classList.toggle('is-error', kind === 'error');
      el.hidden = false;
      this.dashNoticeTimer = setTimeout(() => { el.hidden = true; },
        kind === 'error' ? 12000 : 7000);
    },

    /* ---- render ---------------------------------------------------------- */

    renderDashboard() {
      if (!this.state) return;
      try {
        this.initDashboard();
        const page = document.getElementById('page-dashboard');
        if (!page) return;

        const state = this.state;
        const topology = D.deriveTopology(state);
        this.dashTopology = topology;
        this.recordDashboardHistory(topology);

        if (this.dashPrev && this.dashPrev !== state) {
          const events = D.snapshotEvents(this.dashPrev, state, Date.now());
          if (events.length) {
            this.dashTimeline = D.appendTimeline(this.dashTimeline, events,
              D.MAX_TIMELINE);
            this.renderDashboardTimeline();
          }
        }
        this.dashPrev = state;

        let scene = D.displayScene(state);
        scene = this.applyDisplayOverride(scene);
        this.dashScene = scene;

        this.renderDashboardSummary(topology, state, scene);
        this.renderDashboardMap(topology, scene);
        this.renderDashboardSession(topology, state, scene);
        this.renderDashboardDisplayList(scene);
        this.renderDashboardTable(topology, scene);
        this.renderDashboardDiagnosis(state);
        this.renderDashboardPreview(state);
        if (this.dashSelection) this.renderDashboardDrawer();
      } catch (err) {
        // One bad snapshot must not take the other pages down with it.
        console.error('Dashboard render failed:', err);
      }
    },

    /* Keep the optimistic layout until KWin reports the side we asked for, then
     * hand the drawing back to the real snapshot. */
    applyDisplayOverride(scene) {
      const override = this.dashOverride;
      if (!override) return scene;
      const panel = scene.outputs.find(row => row.kind === 'panel');
      if (!panel) { this.dashOverride = null; return scene; }
      const actual = scene.outputs.find(row => row.name === override.name);
      if (actual && actual.enabled &&
          D.sideForGeometry(panel, actual) === override.side) {
        this.dashOverride = null;
        return scene;
      }
      const virtuals = scene.outputs.filter(row => row.kind === 'virtual');
      const sides = {};
      virtuals.forEach(row => { sides[row.name] = D.sideForGeometry(panel, row); });
      sides[override.name] = override.side;
      const plan = D.planDisplayLayout(panel, virtuals, sides);
      if (!plan.ok) { this.dashOverride = null; return scene; }
      const outputs = scene.outputs.map(row => {
        if (row.name === panel.name) return { ...row, ...plan.panel };
        if (plan.placements[row.name]) return { ...row, ...plan.placements[row.name] };
        return row;
      });
      return { ...scene, outputs, bounds: plan.bounds, plannedSide: override.side };
    },

    renderDashboardSummary(topology, state, scene) {
      const el = document.getElementById('dash-summary');
      if (!el) return;
      const clientCount = topology.clientIds.filter(id => id !== 'client:unidentified').length;
      const linkCount = topology.edges.length;
      const stream = state.stream || {};
      const session = stream.session || {};
      const streaming = stream.active === true;
      const chip = (value, label, tone) => {
        const span = document.createElement('span');
        span.className = 'dash-chip' + (tone ? ' is-' + tone : '');
        if (value !== '') {
          const strong = document.createElement('b');
          strong.textContent = value;
          span.appendChild(strong);
        }
        span.appendChild(document.createTextNode(label + ' '));
        return span;
      };
      clear(el);
      el.appendChild(chip(String(clientCount), clientCount === 1 ? ' client' : ' clients'));
      el.appendChild(chip(String(linkCount), linkCount === 1 ? ' link' : ' links'));
      if (scene.available) {
        const enabled = scene.outputs.filter(row => row.enabled).length;
        el.appendChild(chip(String(enabled), enabled === 1 ? ' display' : ' displays'));
      }
      if (streaming) {
        el.appendChild(chip('', 'Streaming', 'live'));
        if (session.fps) el.appendChild(chip(String(session.fps), ' fps'));
        if (session.width && session.height) el.appendChild(chip('', session.width + '×' + session.height));
        if (session.codec) el.appendChild(chip('', session.codec));
      } else if (stream.active === false) {
        el.appendChild(chip('', 'Not streaming'));
      } else {
        el.appendChild(chip('', 'Stream state unknown'));
      }
      el.title = 'Updated ' + clock(Date.now());

      const summary = document.getElementById('dash-displays-summary');
      if (summary) {
        if (!scene.available) {
          summary.textContent = scene.reason || 'The compositor did not report any outputs.';
          summary.title = '';
        } else {
          const states = scene.outputs.map(row => {
            const status = displayState(row);
            return row.name + ' ' + status.label +
              (status.detail && status.label === 'streaming' ? ' for ' + status.detail : '');
          });
          summary.textContent = states.join('. ') + '.';
          // The data source is debugging detail, not content: tooltip only.
          summary.title = scene.source ? 'Read from ' + scene.source : '';
        }
      }

      const note = document.getElementById('dash-arrange-note');
      if (note) {
        const panel = scene.outputs.find(row => row.kind === 'panel');
        const virtuals = scene.outputs.filter(row => row.kind === 'virtual');
        if (!scene.available) {
          note.textContent = 'Can\u2019t arrange: ' + (scene.reason || 'no outputs reported.');
        } else if (!panel) {
          note.textContent = 'Arranging needs a laptop panel.';
        } else if (!panel.enabled) {
          note.textContent = 'Can\u2019t arrange: the laptop panel is off in this display mode.';
        } else if (!virtuals.some(row => row.enabled)) {
          note.textContent = 'No virtual display running.';
        } else {
          note.textContent = 'Drag a virtual display beside the panel, or use the arrow keys.';
        }
      }
    },

    recordDashboardHistory(topology) {
      const history = this.dashHistory;
      topology.edges.forEach(edge => {
        const entry = history.edges[edge.id] || { rx: [], tx: [] };
        entry.rx.push(edge.rx_bps);
        entry.tx.push(edge.tx_bps);
        if (entry.rx.length > HISTORY_LIMIT) entry.rx.shift();
        if (entry.tx.length > HISTORY_LIMIT) entry.tx.shift();
        history.edges[edge.id] = entry;
      });
      topology.nodes.forEach(node => {
        const related = topology.edges.filter(edge =>
          edge.source === node.id || edge.target === node.id);
        const entry = history.nodes[node.id] || { total: [], rx: [], tx: [] };
        entry.total.push(related.reduce((sum, edge) => sum + edge.total_bps, 0));
        entry.rx.push(related.reduce((sum, edge) => sum + edge.rx_bps, 0));
        entry.tx.push(related.reduce((sum, edge) => sum + edge.tx_bps, 0));
        ['total', 'rx', 'tx'].forEach(key => {
          if (entry[key].length > HISTORY_LIMIT) entry[key].shift();
        });
        history.nodes[node.id] = entry;
      });
    },

    /* Screen geometry for the display canvas, applying the optimistic override. */
    computeSceneFrame(scene, width, height, topology) {
      const hasUplinks = topology.nodes.some(node => node.group === 'uplink');
      const rightGutter = hasUplinks && width >= 760 ? 206 : 24;
      const region = {
        x: 26,
        y: 42,
        width: Math.max(220, width - 26 - rightGutter - 26),
        height: Math.max(180, height - 196),
      };
      const fit = D.fitDisplayScene(scene.bounds, region);
      const rects = {};
      scene.outputs.forEach(row => { rects[row.name] = fit.rect(row); });
      return { fit, rects, region };
    },

    renderDashboardMap(topology, scene) {
      const svg = document.getElementById('dash-svg');
      const displayLayer = document.getElementById('dash-displays');
      const edgeLayer = document.getElementById('dash-edges');
      const nodeLayer = document.getElementById('dash-nodes');
      const snapLayer = document.getElementById('dash-snap');
      if (!svg || !edgeLayer || !nodeLayer || !displayLayer) return;

      const size = this.dashboardMapSize();
      const width = size.width;
      const height = size.height;
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      clear(displayLayer);
      clear(edgeLayer);
      clear(nodeLayer);
      if (snapLayer) clear(snapLayer);

      const frame = this.computeSceneFrame(scene, width, height, topology);
      const rects = frame.rects;
      const firstRender = !this._dashSeenNodes;
      const svgHadFocus = svg.contains(document.activeElement);
      const focusedEntity = this.dashFocusEntity ||
        (svgHadFocus && document.activeElement.getAttribute
          ? document.activeElement.getAttribute('data-entity') : null);
      const seenNodes = this._dashSeenNodes || new Set();
      const seenEdges = this._dashSeenEdges || new Set();
      const nextNodes = new Set();
      const nextEdges = new Set();

      // ---- display rectangles -------------------------------------------------
      const defs = svgEl('defs', {});
      this._dashRendering = true;
      displayLayer.appendChild(defs);
      scene.outputs.forEach((row, index) => {
        const rect = rects[row.name];
        if (!rect) return;
        const status = displayState(row);
        const panel = row.kind === 'panel';
        const draggable = row.kind === 'virtual' && row.enabled && scene.panelEnabled;
        const classes = ['dash-display', panel ? 'dash-display-panel' : 'dash-display-virtual'];
        if (status.label === 'streaming') classes.push('dash-display-streaming');
        if (!row.enabled) classes.push('dash-display-off');
        if (draggable) classes.push('is-draggable');
        if (rect.width < 150) classes.push('is-compact');
        const group = svgEl('g', {
          class: classes.join(' '),
          transform: `translate(${rect.x}, ${rect.y})`,
          'data-entity': 'display:' + row.name,
          'data-output': row.name,
          tabindex: '0',
          role: 'button',
          'aria-label': this.describeDisplay(row, status, scene),
          style: draggable ? 'cursor: grab;' : '',
        });
        group.appendChild(svgEl('rect', {
          x: 0, y: 0, width: rect.width, height: rect.height, rx: 9,
          class: 'dash-display-frame',
        }));
        if (scene.plannedSide) {
          group.appendChild(svgEl('rect', {
            x: 3, y: 3, width: rect.width - 6, height: rect.height - 6, rx: 7,
            class: 'dash-snap-ghost', opacity: 0.35,
          }));
        }

        if (row.preview && this.dashPreviewObjectUrl) {
          const clipId = 'dash-preview-clip-' + index;
          const clip = svgEl('clipPath', { id: clipId });
          clip.appendChild(svgEl('rect', {
            x: 6, y: 6, width: Math.max(2, rect.width - 12),
            height: Math.max(2, rect.height - 12), rx: 4,
          }));
          defs.appendChild(clip);
          group.appendChild(svgEl('image', {
            x: 6, y: 6, width: Math.max(2, rect.width - 12),
            height: Math.max(2, rect.height - 12),
            href: this.dashPreviewObjectUrl,
            preserveAspectRatio: 'xMidYMid slice',
            'clip-path': `url(#${clipId})`,
            opacity: 0.9,
            class: 'dash-display-screen',
          }));
        }

        const inner = rect.width - 20;
        group.appendChild(svgEl('text', {
          x: 10, y: 19, class: 'dash-display-title',
        }, clipLabel(row.name, Math.max(6, Math.floor(inner / 6.4)))));
        group.appendChild(svgEl('text', {
          x: 10, y: 34, class: 'dash-display-meta',
        }, clipLabel(row.mode + (row.scale !== 1 ? ' · ' + row.scale + '×' : ''),
          Math.max(8, Math.floor(inner / 5.3)))));
        const usageText = status.label === 'streaming'
          ? status.detail + ' · live'
          : (row.enabled ? status.label : 'off');
        group.appendChild(svgEl('text', {
          x: 10, y: 51, class: 'dash-display-state ' + status.tone,
        }, clipLabel(usageText, Math.max(8, Math.floor(inner / 5.3)))));
        if (rect.width > 120 && rect.height > 48) {
          group.appendChild(svgEl('text', {
            x: 10, y: 66, class: 'dash-display-meta',
          }, clipLabel(row.width + '×' + row.height + ' logical · ' +
            (panel ? 'laptop panel' : row.kind), Math.max(8, Math.floor(inner / 5.3)))));
        }

        const dotY = 14;
        const dotX = rect.width - 14;
        group.appendChild(svgEl('circle', {
          cx: dotX, cy: dotY, r: 4.5,
          class: 'dash-display-live' + (status.label === 'streaming' ? ' pulse' : ''),
          opacity: status.label === 'streaming' ? 1 : 0.35,
        }));
        if (draggable) {
          group.appendChild(svgEl('rect', {
            x: rect.width - 34, y: rect.height - 16, width: 24, height: 5,
            rx: 2.5, class: 'dash-display-grip',
          }));
        }
        displayLayer.appendChild(group);
        nextNodes.add('display:' + row.name);
      });

      // ---- node positions -----------------------------------------------------
      const positions = {};
      const boxes = {};
      const occupied = Object.values(rects)
        .filter(rect => rect.width > 1)
        .map(rect => ({ x: rect.x - 4, y: rect.y - 4, width: rect.width + 8,
          height: rect.height + 8 }));
      const mapBounds = { x: 8, y: 36, width: width - 16, height: height - 48 };
      const panelRow = scene.outputs.find(row => row.kind === 'panel');
      const panelRect = panelRow ? rects[panelRow.name] : null;
      const cluster = this.clusterRect(rects, scene.outputs);
      const clientNodes = topology.nodes.filter(node => node.group === 'client');
      const clientY = Math.max(48, Math.min(height - NODE_H - 14,
        (cluster ? cluster.y + cluster.height : height * 0.6) + 62));

      clientNodes.forEach((node, index) => {
        const anchorRow = node.display
          ? scene.outputs.find(row => row.name === node.display) : null;
        const anchor = anchorRow ? rects[anchorRow.name] : (panelRect || cluster);
        const centerX = anchor ? anchor.x + anchor.width / 2 : width / 2;
        const desired = {
          x: centerX - NODE_W / 2,
          y: clientY,
          width: NODE_W,
          height: NODE_H,
        };
        const box = D.settleBox(desired, occupied, { x: 0, y: 1 }, mapBounds);
        occupied.push(box);
        boxes[node.id] = box;
        positions[node.id] = { x: box.x + NODE_W / 2, y: box.y + NODE_H / 2 };
      });

      const uplinkNodes = topology.nodes.filter(node => node.group === 'uplink');
      if (uplinkNodes.length) {
        const columnX = width - UPLINK_W - 12;
        const top = 56;
        const usable = Math.max(60, height - top - UPLINK_H - 18);
        uplinkNodes.forEach((node, index) => {
          const step = uplinkNodes.length === 1 ? 0 : usable / (uplinkNodes.length - 1);
          const desired = {
            x: columnX,
            y: top + step * index,
            width: UPLINK_W,
            height: UPLINK_H,
          };
          const box = D.settleBox(desired, occupied, { x: 0, y: 1 }, mapBounds);
          occupied.push(box);
          boxes[node.id] = box;
          positions[node.id] = { x: box.x + UPLINK_W / 2, y: box.y + UPLINK_H / 2 };
        });
      }

      // ---- edges ---------------------------------------------------------------
      const active = [];
      const labels = [];
      const labelBoxes = [];
      const hostAnchor = panelRect
        ? { x: panelRect.x + panelRect.width / 2, y: panelRect.y + panelRect.height / 2 }
        : { x: width / 2, y: height / 2 };
      const uplinkOrigin = cluster
        ? { x: cluster.x + cluster.width, y: cluster.y + cluster.height * 0.45 }
        : hostAnchor;

      topology.edges.forEach(edge => {
        const box = boxes[edge.target];
        if (!box) return;
        const isUplink = String(edge.target).startsWith('uplink:');
        let a;
        const b = { x: box.x + box.width / 2, y: box.y + (isUplink ? box.height / 2 : 0) };
        if (isUplink) {
          a = { x: uplinkOrigin.x, y: b.y };
        } else {
          const dispRow = edge.display
            ? scene.outputs.find(row => row.name === edge.display) : null;
          const dispRect = dispRow ? rects[dispRow.name] : null;
          const sourceRect = dispRect || panelRect;
          a = sourceRect
            ? { x: Math.min(sourceRect.x + sourceRect.width - 18,
              Math.max(sourceRect.x + 18, b.x)), y: sourceRect.y + sourceRect.height }
            : hostAnchor;
        }
        const offset = isUplink ? 0 : edgeOffset(edge) * 0.8;
        const pathD = isUplink
          ? `M ${a.x} ${a.y} C ${a.x + 40} ${a.y}, ${b.x - 40} ${b.y}, ${b.x} ${b.y}`
          : D.edgePath(a, b, offset || 22);
        const group = svgEl('g', {
          class: 'dash-edge dash-edge-' + edge.health +
            (edge.candidate ? ' dash-edge-candidate' : '') +
            (!seenEdges.has(edge.id) ? ' dash-edge-enter' : '') +
            (this._dashEdgeTargets[edge.id] &&
              this._dashEdgeTargets[edge.id] !== (edge.display || edge.target)
              ? ' dash-edge-reroute' : ''),
          'data-entity': edge.id,
          tabindex: '0',
          role: 'button',
          'aria-label': this.describeEdge(edge),
        });
        // Hover/long-press text for links whose on-map label did not fit beside the line.
        group.appendChild(svgEl('title', {}, edge.iface + ' · ' + (edge.speedLabel === 'not available'
          ? 'no link speed reported' : edge.speedLabel) +
          (edge.throughputMeasured ? ' · ' + D.formatBps(edge.total_bps) : '')));
        group.appendChild(svgEl('path', {
          d: pathD, class: 'dash-edge-hit', fill: 'none',
        }));
        const strokeWidth = 1.6 + Math.min(5, edge.throughputBucket) * 0.7;
        const path = svgEl('path', {
          d: pathD,
          class: 'dash-edge-line',
          fill: 'none',
          'stroke-width': strokeWidth,
        });
        if (edge.health === 'down') path.setAttribute('stroke-dasharray', '7 6');
        if (edge.health === 'degraded') path.setAttribute('stroke-dasharray', '2 5');
        if (edge.candidate) path.setAttribute('stroke-dasharray', '1 6');
        group.appendChild(path);

        if (width >= 760) {
          // Say what the link is, not that a number is missing: a hotspot or a cable
          // reports no negotiated speed, and "speed not reported" read as a fault.
          const kindName = { usb: 'USB cable', wifi: 'Wi-Fi', ethernet: 'Ethernet' }[edge.kind] || edge.kind;
          const labelText = edge.iface + ' · ' + (edge.speedLabel === 'not available'
            ? (edge.association === 'panel open over this link' || edge.association === 'stream routed over this link'
              ? (edge.detail && edge.detail['Type']) || kindName : kindName)
            : edge.speedLabel);
          const secondText = edge.candidate || edge.health === 'down' || edge.health === 'degraded'
            ? clipLabel(edge.healthReason || (edge.candidate ? 'failover candidate' : edge.health), 44)
            : (edge.throughputMeasured ? D.formatBps(edge.total_bps) : '');
          const spot = this.findLabelSpot(a, b, offset, labelText, secondText,
            labelBoxes, occupied, width, height);
          if (spot) {
            group.appendChild(svgEl('text', {
              x: spot.x, y: spot.y, class: 'dash-edge-label', 'text-anchor': 'middle',
            }, labelText));
            if (secondText) {
              group.appendChild(svgEl('text', {
                x: spot.x, y: spot.y + 14,
                class: edge.candidate || edge.health !== 'up'
                  ? 'dash-edge-reason' : 'dash-edge-bps',
                'text-anchor': 'middle',
              }, secondText));
            }
            labelBoxes.push(spot.box);
          }
        }
        edgeLayer.appendChild(group);
        nextEdges.add(edge.id);
        this._dashEdgeTargets[edge.id] = edge.display || edge.target;
        active.push({ edge, a, b, offset: offset || 22,
          rateTx: D.particleRate(edge.tx_bps),
          rateRx: D.particleRate(edge.rx_bps) });
      });

      // ---- node chips ----------------------------------------------------------
      clientNodes.forEach(node => {
        const box = boxes[node.id];
        if (!box) return;
        const streaming = Boolean(node.stream);
        const classes = ['dash-node', 'dash-node-client'];
        if (node.status === 'standby') classes.push('dash-node-candidate');
        if (streaming) classes.push('dash-node-streaming');
        if (!seenNodes.has(node.id)) classes.push('dash-node-enter');
        const group = svgEl('g', {
          class: classes.join(' '),
          transform: `translate(${box.x}, ${box.y})`,
          'data-entity': node.id,
          tabindex: '0',
          role: 'button',
          'aria-label': this.describeNode(node),
        });
        group.appendChild(svgEl('rect', {
          width: box.width, height: box.height, rx: 10, class: 'dash-node-box',
        }));
        group.appendChild(svgEl('path', {
          d: 'M 14 18 h 10 a 2 2 0 0 1 2 2 v 18 a 2 2 0 0 1 -2 2 h -10 a 2 2 0 0 1 -2 -2 v -18 a 2 2 0 0 1 2 -2 M 17 40 h 4',
          class: 'dash-node-icon',
        }));
        group.appendChild(svgEl('text', {
          x: 36, y: 24, class: 'dash-node-title',
        }, clipLabel(node.label, 21)));
        group.appendChild(svgEl('text', {
          x: 36, y: 39, class: 'dash-node-sub',
        }, clipLabel(node.display ? 'on ' + node.display : node.sublabel, 26)));
        const statusText = streaming
          ? 'streaming' + (node.stream.fps ? ' · ' + node.stream.fps + ' fps' : '')
          : this.nodeStatusLabel(node);
        group.appendChild(svgEl('text', {
          x: 36, y: 52, class: 'dash-node-status ' + (streaming ? 'is-live' : ''),
        }, clipLabel(statusText, 26)));
        if (node.battery !== undefined && node.battery !== null) {
          group.appendChild(svgEl('text', {
            x: box.width - 10, y: 18, class: 'dash-node-badge', 'text-anchor': 'end',
          }, node.battery + '%'));
        }
        nextNodes.add(node.id);
        nodeLayer.appendChild(group);
      });

      uplinkNodes.forEach(node => {
        const box = boxes[node.id];
        if (!box) return;
        const classes = ['dash-node', 'dash-node-uplink'];
        if (node.status === 'standby') classes.push('dash-node-candidate');
        if (node.status === 'down') classes.push('dash-node-down');
        if (!seenNodes.has(node.id)) classes.push('dash-node-enter');
        const group = svgEl('g', {
          class: classes.join(' '),
          transform: `translate(${box.x}, ${box.y})`,
          'data-entity': node.id,
          tabindex: '0',
          role: 'button',
          'aria-label': this.describeNode(node),
        });
        group.appendChild(svgEl('rect', {
          width: box.width, height: box.height, rx: 10, class: 'dash-node-box',
        }));
        group.appendChild(svgEl('path', {
          d: 'M 12 28 h 6 M 15 25 a 5 5 0 1 1 0 6 M 21 17 a 11 11 0 1 1 0 22 M 24 28 h 4',
          class: 'dash-node-icon',
        }));
        group.appendChild(svgEl('text', {
          x: 36, y: 23, class: 'dash-node-title',
        }, clipLabel(node.label, 19)));
        group.appendChild(svgEl('text', {
          x: 36, y: 38, class: 'dash-node-sub',
        }, clipLabel(node.sublabel, 24)));
        group.appendChild(svgEl('text', {
          x: 36, y: 50, class: 'dash-node-status ' + healthClass(node.status),
        }, clipLabel(node.status === 'standby'
          ? (node.reason || 'failover candidate')
          : (this.nodeStatusLabel(node) + (node.reason ? ' · ' + node.reason : '')), 24)));
        nextNodes.add(node.id);
        nodeLayer.appendChild(group);
      });

      this._dashSeenNodes = nextNodes;
      this._dashSeenEdges = nextEdges;
      this._dashAnimationEdges = active;
      this._dashRects = rects;
      this._dashBoxes = boxes;
      this._dashCluster = cluster;
      if (focusedEntity) {
        // The map is rebuilt from scratch on every push; keep keyboard focus on the
        // same entity so arrow keys can be pressed repeatedly.
        const again = Array.from(svg.querySelectorAll('[data-entity]'))
          .find(node => node.getAttribute('data-entity') === focusedEntity);
        if (again && again.focus) again.focus({ preventScroll: true });
      }
      this._dashRendering = false;
      this.startDashboardAnimation();
      if (firstRender) this.clearDashboardCanvas();
    },

    clusterRect(rects, outputs) {
      const list = outputs.map(row => rects[row.name]).filter(Boolean);
      if (!list.length) return null;
      const left = Math.min.apply(null, list.map(rect => rect.x));
      const top = Math.min.apply(null, list.map(rect => rect.y));
      const right = Math.max.apply(null, list.map(rect => rect.x + rect.width));
      const bottom = Math.max.apply(null, list.map(rect => rect.y + rect.height));
      return { x: left, y: top, width: right - left, height: bottom - top };
    },

    /* Place an edge's label beside its own link, never on it: the box must clear the
     * curve itself (sampled), every node/display and every earlier label. Each sample
     * along the curve tries right, left, above, then below the line. No label beats an
     * overlap, and the full text is still in the edge's aria-label and the table. */
    findLabelSpot(a, b, offset, primary, secondary, used, occupied, width, height) {
      const chars = Math.max(String(primary || '').length, String(secondary || '').length);
      const boxW = Math.min(240, Math.max(70, chars * 6.6));
      const boxH = secondary ? 30 : 16;
      const gap = 8;
      const curve = [];
      for (let i = 0; i <= 40; i += 1) curve.push(D.bezierAt(a, b, i / 40, offset));
      const hitsCurve = box => curve.some(p => p.x > box.x - 3 && p.x < box.x + box.width + 3 &&
        p.y > box.y - 3 && p.y < box.y + box.height + 3);
      const samples = [0.5, 0.42, 0.58, 0.36, 0.64, 0.3, 0.7, 0.24, 0.76, 0.18, 0.82, 0.12, 0.88];
      for (let i = 0; i < samples.length; i += 1) {
        const point = D.bezierAt(a, b, samples[i], offset);
        const spots = [
          { x: point.x + gap, y: point.y - boxH / 2 },
          { x: point.x - gap - boxW, y: point.y - boxH / 2 },
          { x: point.x - boxW / 2, y: point.y - gap - boxH },
          { x: point.x - boxW / 2, y: point.y + gap },
        ];
        for (let j = 0; j < spots.length; j += 1) {
          const box = { x: spots[j].x, y: spots[j].y, width: boxW, height: boxH };
          if (box.x < 4 || box.x + box.width > width - 4) continue;
          if (box.y < 24 || box.y + box.height > height - 8) continue;
          if (hitsCurve(box)) continue;
          if (occupied.some(other => D.rectOverlap(box, other, 2))) continue;
          if (used.some(other => D.rectOverlap(box, other, 2))) continue;
          return { x: box.x + box.width / 2, y: box.y + 11, box };
        }
      }
      return null;
    },

    nodeStatusLabel(node) {
      if (node.status === 'standby') return 'failover candidate';
      if (node.status === 'unknown') return 'not available';
      return node.status;
    },

    describeNode(node) {
      const details = Object.entries(node.detail || {})
        .map(([key, value]) => key + ': ' + value).join('. ');
      return node.label + ', ' + this.nodeStatusLabel(node) + '. ' + details;
    },

    describeEdge(edge) {
      return edge.iface + ', ' + edge.kind + ', ' + edge.health +
        (edge.candidate ? ', failover candidate' : '') + '. ' +
        (edge.healthReason || '') + ' ' + (edge.detail ? edge.detail.Throughput : '');
    },

    describeDisplay(row, status, scene) {
      const parts = [row.name, row.kind === 'panel' ? 'laptop panel' : row.kind,
        row.mode, row.width + ' by ' + row.height + ' logical pixels at scale ' + row.scale,
        status.label + (status.label === 'streaming' ? ' for ' + status.detail : ''),
        row.enabled ? 'enabled' : 'disabled in KWin',
        scene.panelEnabled ? '' : 'the laptop panel is off'];
      return parts.filter(Boolean).join(', ');
    },

    /* ---- drag to arrange --------------------------------------------------- */

    onDashboardPointerDown(event) {
      const group = event.target.closest('.dash-display.is-draggable');
      if (!group || event.button !== 0) return;
      const scene = this.dashScene;
      if (!scene || !scene.available) return;
      const name = group.getAttribute('data-output');
      const row = scene.outputs.find(item => item.name === name);
      if (!row) return;
      event.preventDefault();
      this.dashDrag = {
        name,
        startX: event.clientX,
        startY: event.clientY,
        moved: false,
        side: null,
        group,
      };
      this._dashSuppressClick = false;
      this._dashDragMove = move => this.onDashboardPointerMove(move);
      this._dashDragUp = up => this.onDashboardPointerUp(up);
      document.addEventListener('pointermove', this._dashDragMove);
      document.addEventListener('pointerup', this._dashDragUp);
      document.addEventListener('pointercancel', this._dashDragUp);
    },

    eventToSvg(event) {
      const svg = document.getElementById('dash-svg');
      if (!svg || !svg.createSVGPoint) return { x: event.clientX, y: event.clientY };
      const point = svg.createSVGPoint();
      point.x = event.clientX;
      point.y = event.clientY;
      const matrix = svg.getScreenCTM();
      if (!matrix) return { x: event.clientX, y: event.clientY };
      return point.matrixTransform(matrix.inverse());
    },

    onDashboardPointerMove(event) {
      const drag = this.dashDrag;
      if (!drag) return;
      const dx = event.clientX - drag.startX;
      const dy = event.clientY - drag.startY;
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      drag.moved = true;
      this._dashSuppressClick = true;
      const point = this.eventToSvg(event);
      const side = this.snapSideFor(point);
      drag.side = side;
      this.renderSnapGhost(drag.name, side);
    },

    snapSideFor(point) {
      const panelRow = (this.dashScene.outputs || []).find(row => row.kind === 'panel');
      const rect = panelRow ? this._dashRects[panelRow.name] : null;
      if (!rect) return null;
      const cx = rect.x + rect.width / 2;
      const cy = rect.y + rect.height / 2;
      const dx = point.x - cx;
      const dy = point.y - cy;
      if (Math.abs(dy) > Math.abs(dx) * 1.15 && dy < 0) return 'above';
      return dx < 0 ? 'left' : 'right';
    },

    renderSnapGhost(name, side) {
      const layer = document.getElementById('dash-snap');
      if (!layer) return;
      clear(layer);
      const scene = this.dashScene;
      if (!scene || !side) return;
      const panel = scene.outputs.find(row => row.kind === 'panel');
      const row = scene.outputs.find(item => item.name === name);
      if (!panel || !row) return;
      const virtuals = scene.outputs.filter(item => item.kind === 'virtual');
      const sides = {};
      virtuals.forEach(item => { sides[item.name] = D.sideForGeometry(panel, item); });
      sides[name] = side;
      const plan = D.planDisplayLayout(panel, virtuals, sides);
      if (!plan.ok) return;
      const width = this.dashboardMapSize().width;
      const height = this.dashboardMapSize().height;
      // Ghosts are drawn in the map's own coordinate system, not the plan's bounds: a
      // plan that grows to the left shifts that box's origin, and the preview then draws
      // the dragged display on top of the one it is being placed beside.
      const frame = this.computeSceneFrame(scene, width, height, this.dashTopology || { nodes: [] });
      plan.boxes.forEach(box => {
        const rect = frame.fit.rect(box);
        layer.appendChild(svgEl('rect', {
          x: rect.x, y: rect.y, width: rect.width, height: rect.height, rx: 9,
          class: 'dash-snap-ghost',
        }));
      });
      const target = plan.placements[name];
      if (target) {
        const rect = frame.fit.rect(target);
        layer.appendChild(svgEl('text', {
          x: rect.x + rect.width / 2, y: rect.y - 8,
          class: 'dash-snap-label', 'text-anchor': 'middle',
        }, (side === 'right'
              ? 'Drop right of the laptop screen'
              : 'Not supported here: this desktop keeps the laptop screen at 0,0, so it will go right')));
      }
    },

    onDashboardPointerUp(event) {
      const drag = this.dashDrag;
      if (!drag) return;
      document.removeEventListener('pointermove', this._dashDragMove);
      document.removeEventListener('pointerup', this._dashDragUp);
      document.removeEventListener('pointercancel', this._dashDragUp);
      this.dashDrag = null;
      const layer = document.getElementById('dash-snap');
      if (layer) clear(layer);
      // The browser took the touch away (scroll, system gesture): drop the drag, no move.
      if (event.type === 'pointercancel') return;
      if (!drag.moved) {
        this.openDashboardDrawer('display:' + drag.name);
        return;
      }
      if (drag.side) this.applyDisplaySide(drag.name, drag.side);
    },

    onDashboardKey(event) {
      const target = event.target.closest('[data-entity]');
      if (!target) return;
      const id = target.getAttribute('data-entity');
      if (id.startsWith('display:')) {
        const name = id.slice('display:'.length);
        const row = this.dashScene && this.dashScene.outputs.find(item => item.name === name);
        const map = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'above' };
        if (map[event.key] && row && row.kind === 'virtual') {
          event.preventDefault();
          this.applyDisplaySide(name, map[event.key]);
          return;
        }
      }
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        this.openDashboardDrawer(id);
      }
    },

    async applyDisplaySide(name, side) {
      const scene = this.dashScene;
      if (!scene || !scene.available) return;
      const panel = scene.outputs.find(row => row.kind === 'panel');
      const row = scene.outputs.find(item => item.name === name);
      if (!panel || !row || row.kind !== 'virtual') return;
      if (!panel.enabled) {
        this.showNotice('Not moved: the laptop panel is off in this display mode, so there '
          + 'is nothing to place the display beside. Switch to Extended and try again.', 'error');
        return;
      }
      if (!row.enabled) {
        this.showNotice('Not moved: ' + name + ' is off. Start the stream that creates it first.',
          'error');
        return;
      }
      if (D.sideForGeometry(panel, row) === side) {
        this.showNotice(name + ' is already on the ' + side + ' of the panel.');
        return;
      }
      if (this._dashApplying) return;
      this._dashApplying = true;
      const usage = row.usage || {};
      const slot = usage.kind === 'instance' ? usage.slot : null;
      this.dashOverride = { name, side };
      this.showNotice('Moving ' + name + ' to the ' + side + ' of the panel…');
      this.renderDashboard();
      let result = null;
      try {
        if (slot !== null && slot !== undefined) {
          result = await this.sendCommand('instances.layout.set',
            { positions: { [slot]: side }, apply: true });
        } else {
          result = await this.sendCommand('displays.layout.set',
            { positions: { [name]: side }, apply: true });
        }
      } catch (err) {
        result = { applied: false, reason: String(err) };
      } finally {
        this._dashApplying = false;
      }
      const applied = result && result.applied === true;
      const refused = result && result.applied === false;
      if (refused) {
        this.dashOverride = null;
        const reason = result.reason || 'the display server refused the change';
        this.showNotice('Not moved: ' + reason, 'error');
        this.renderDashboard();
        if (this.state) {
          this.dashPrev = null;
        }
        return;
      }
      if (applied) {
        this.showNotice('Moved ' + name + ' to the ' + side + ' of the panel. KWin accepted '
          + 'the layout.', 'ok');
        if (this.state) this.state = { ...this.state };
        this.renderDashboard();
        return;
      }
      // No verdict from the backend: keep the optimistic drawing only until the next
      // snapshot, and say plainly that we are waiting for the compositor.
      this.dashOverride = null;
      this.showNotice('Layout command sent; waiting for KWin to report the new position.');
      this.renderDashboard();
    },

    /* ---- session / live path ---------------------------------------------- */

    renderDashboardSession(topology, state, scene) {
      const body = document.getElementById('dash-session-body');
      if (!body) return;
      clear(body);
      const stream = state.stream || {};
      const session = stream.session || {};
      const activeEdge = topology.edges.find(edge => !edge.candidate &&
        edge.health === 'up' && edge.total_bps > 0) || null;
      const streamRow = (scene.outputs || []).find(row => row.usage &&
        (row.usage.kind === 'stream' || row.usage.kind === 'instance'));
      const connection = edge => {
        const rows = Array.isArray(state.connections) ? state.connections : [];
        return edge ? rows.find(row => row.interface === edge.iface) || null : null;
      };
      const conn = connection(activeEdge);
      const uplinks = state.uplinks || {};
      const path = document.createElement('p');
      path.className = 'dash-session-path';
      if (stream.active === true) {
        const bits = [];
        if (session.client) bits.push('<strong>' + this.escapeHtml(session.client) + '</strong>');
        if (activeEdge) bits.push(this.escapeHtml(activeEdge.iface));
        if (streamRow) bits.push(this.escapeHtml(streamRow.name));
        path.innerHTML = bits.length ? bits.join(' → ') : 'Streaming. Client and path unknown.';
      } else if (stream.active === false) {
        path.textContent = 'No stream right now.';
      } else {
        path.textContent = 'Stream state unknown.';
      }
      body.appendChild(path);

      const unknown = '—';
      const rx = activeEdge && activeEdge.throughputMeasured ? D.formatBps(activeEdge.rx_bps) : '';
      const tx = activeEdge && activeEdge.throughputMeasured ? D.formatBps(activeEdge.tx_bps) : '';
      // [label, value, is a headline number]. Headline numbers are the ones read at a glance.
      const facts = [
        ['Frame rate', session.fps ? session.fps + ' fps' : unknown, true],
        ['Latency', conn && conn.latency_ms !== null && conn.latency_ms !== undefined
          ? conn.latency_ms + ' ms' : unknown, true],
        ['Receiving', rx || unknown, true],
        ['Sending', tx || unknown, true],
        ['Codec', session.codec || unknown, false],
        ['Mode', session.width && session.height
          ? session.width + '×' + session.height : unknown, false],
        ['Session', session.started_at
          ? duration((Date.now() / 1000) - session.started_at) || 'just started'
          : unknown, false],
      ];
      const dl = document.createElement('dl');
      dl.className = 'dash-session-facts';
      facts.forEach(([label, value, headline]) => {
        const wrap = document.createElement('div');
        wrap.className = 'dash-session-fact' + (headline ? ' is-headline' : '');
        const dt = document.createElement('dt');
        dt.textContent = label;
        const dd = document.createElement('dd');
        const match = headline ? /^([\d.,]+)\s*(.*)$/.exec(value) : null;
        if (match) {
          dd.textContent = match[1];
          if (match[2]) {
            const unit = document.createElement('span');
            unit.className = 'dash-unit';
            unit.textContent = ' ' + match[2];
            dd.appendChild(unit);
          }
        } else {
          dd.textContent = value;
        }
        wrap.appendChild(dt);
        wrap.appendChild(dd);
        dl.appendChild(wrap);
      });
      body.appendChild(dl);
      const up = document.createElement('p');
      up.className = 'dash-session-path';
      up.style.marginTop = '10px';
      const active = uplinks.active;
      const internet = (state.network || {}).internet || {};
      up.textContent = [
        'Uplink: ' + (active || 'unknown') + '.',
        uplinks.passthrough_enabled === true ? 'Passthrough is on.' : '',
        internet.online === false ? 'Internet is offline.' : '',
      ].filter(Boolean).join(' ');
      body.appendChild(up);
    },

    /* ---- phone / narrow display cards ------------------------------------ */

    renderDashboardDisplayList(scene) {
      const list = document.getElementById('dash-display-list');
      if (!list) return;
      clear(list);
      if (!scene.available) {
        const p = document.createElement('p');
        p.className = 'dash-muted';
        p.textContent = scene.reason || 'No display layout reported.';
        list.appendChild(p);
        return;
      }
      scene.outputs.forEach(row => {
        const status = displayState(row);
        const card = document.createElement('section');
        card.className = 'dash-display-card';
        const title = document.createElement('h3');
        title.textContent = row.name;
        const stateLabel = document.createElement('span');
        stateLabel.className = 'dash-card-state ' + status.tone;
        stateLabel.textContent = status.label;
        title.appendChild(stateLabel);
        card.appendChild(title);
        const meta = document.createElement('p');
        meta.textContent = [row.kind === 'panel' ? 'laptop panel' : row.kind,
          row.mode, row.width + '×' + row.height + ' logical', 'scale ' + row.scale,
          status.detail].filter(Boolean).join(' · ');
        card.appendChild(meta);
        const actions = this.arrangeActions(row, scene);
        if (actions) card.appendChild(actions);
        list.appendChild(card);
      });
    },

    arrangeActions(row, scene) {
      const side = row.kind === 'virtual' && scene.panelEnabled
        ? D.sideForGeometry(scene.outputs.find(item => item.kind === 'panel') || {}, row)
        : '';
      let reason = '';
      if (row.kind !== 'virtual') reason = 'Only a virtual display can be arranged.';
      else if (!scene.panelEnabled) {
        reason = 'The laptop panel is off in this display mode; switch to Extended to '
          + 'place a display beside it.';
      } else if (!row.enabled) {
        reason = 'This display is off; start the stream that creates it first.';
      }
      const wrap = document.createElement('div');
      wrap.className = 'dash-arrange-buttons';
      wrap.setAttribute('role', 'group');
      wrap.setAttribute('aria-label', 'Arrange ' + row.name);
      [['left', 'Left'], ['right', 'Right'], ['above', 'Above']].forEach(([value, label]) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.dataset.output = row.name;
        button.dataset.side = value;
        button.disabled = Boolean(reason);
        if (side === value) button.setAttribute('aria-pressed', 'true');
        button.setAttribute('aria-label', 'Move ' + row.name + ' to the ' + value
          + ' of the laptop panel');
        wrap.appendChild(button);
      });
      if (!reason) return wrap;
      const box = document.createElement('div');
      box.appendChild(wrap);
      const note = document.createElement('p');
      note.className = 'dash-arrange-reason';
      note.textContent = reason;
      box.appendChild(note);
      return box;
    },

    /* ---- particles ------------------------------------------------------- */

    startDashboardAnimation() {
      if (this.dashRaf) {
        if (global.cancelAnimationFrame) global.cancelAnimationFrame(this.dashRaf);
        else clearTimeout(this.dashRaf);
        this.dashRaf = 0;
      }
      const canvas = document.getElementById('dash-canvas');
      if (!canvas) return;
      this.sizeDashboardCanvas(canvas);
      if (!this.dashMotion || !this._dashAnimationEdges) {
        this.clearDashboardCanvas();
        return;
      }
      const reduced = global.matchMedia &&
        global.matchMedia('(prefers-reduced-motion: reduce)').matches;
      // `dashMotion` starts false when the OS asks for reduced motion; an explicit
      // toggle is the user's override, so it is not vetoed again here.
      if (reduced && this.dashMotion === false) {
        this.clearDashboardCanvas();
        return;
      }
      const schedule = callback => (global.requestAnimationFrame
        ? global.requestAnimationFrame(callback)
        : global.setTimeout(() => callback(Date.now()), 16));
      this.dashLastFrame = 0;
      const loop = ts => {
        this.dashRaf = 0;
        const page = document.getElementById('page-dashboard');
        const map = document.getElementById('dash-map');
        const hidden = document.hidden || !page || !page.classList.contains('active') ||
          !map || map.clientWidth === 0;
        // Stop scheduling while nothing can be seen; activatePage/applyState starts
        // the loop again when the dashboard returns.
        if (hidden) return;
        this.dashRaf = schedule(loop);
        const dt = this.dashLastFrame ? Math.min(0.05, (ts - this.dashLastFrame) / 1000) : 0;
        this.dashLastFrame = ts;
        this.drawDashboardParticles(dt);
      };
      this.dashRaf = schedule(loop);
    },

    sizeDashboardCanvas(canvas) {
      const size = this.dashboardMapSize();
      const dpr = global.devicePixelRatio || 1;
      canvas.width = Math.round(size.width * dpr);
      canvas.height = Math.round(size.height * dpr);
      let ctx = null;
      try { ctx = canvas.getContext && canvas.getContext('2d'); } catch (err) { ctx = null; }
      if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return ctx;
    },

    dashboardContext(canvas) {
      try {
        return (canvas.getContext && canvas.getContext('2d')) || null;
      } catch (err) {
        return null;
      }
    },

    clearDashboardCanvas() {
      const canvas = document.getElementById('dash-canvas');
      if (!canvas) return;
      const ctx = this.dashboardContext(canvas);
      if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
      this.dashParticles = {};
    },

    drawDashboardParticles(dt) {
      const canvas = document.getElementById('dash-canvas');
      if (!canvas) return;
      const ctx = this.dashboardContext(canvas);
      if (!ctx) return;
      const size = this.dashboardMapSize();
      ctx.clearRect(0, 0, size.width, size.height);
      const edges = this._dashAnimationEdges || [];
      const styles = global.getComputedStyle
        ? global.getComputedStyle(document.documentElement) : null;
      const accent = (styles && styles.getPropertyValue('--accent').trim()) || '#4da6ff';
      const good = (styles && styles.getPropertyValue('--good').trim()) || '#7ee2a8';

      edges.forEach(item => {
        const key = item.edge.id;
        let state = this.dashParticles[key];
        if (!state) {
          state = { tx: [], rx: [], accTx: 0, accRx: 0 };
          this.dashParticles[key] = state;
        }
        if (item.rateTx <= 0) state.tx = [];
        else state.accTx += dt * item.rateTx;
        if (item.rateRx <= 0) state.rx = [];
        else state.accRx += dt * item.rateRx;

        while (state.accTx >= 1) {
          state.accTx -= 1;
          state.tx.push({ t: 0 });
        }
        while (state.accRx >= 1) {
          state.accRx -= 1;
          state.rx.push({ t: 0 });
        }

        const advance = list => {
          for (let i = list.length - 1; i >= 0; i -= 1) {
            list[i].t += dt * 0.55;
            if (list[i].t > 1) list.splice(i, 1);
          }
        };
        advance(state.tx);
        advance(state.rx);

        state.tx.forEach(particle => {
          const point = D.bezierAt(item.a, item.b, particle.t, item.offset);
          ctx.beginPath();
          ctx.fillStyle = accent;
          ctx.globalAlpha = 0.85 * (1 - Math.abs(particle.t - 0.5));
          ctx.arc(point.x, point.y - 3, 2.6, 0, Math.PI * 2);
          ctx.fill();
        });
        state.rx.forEach(particle => {
          const point = D.bezierAt(item.b, item.a, particle.t, item.offset);
          ctx.beginPath();
          ctx.fillStyle = good;
          ctx.globalAlpha = 0.8 * (1 - Math.abs(particle.t - 0.5));
          ctx.arc(point.x, point.y + 3, 2.3, 0, Math.PI * 2);
          ctx.fill();
        });
      });
      ctx.globalAlpha = 1;
    },

    renderDashboardCanvas() {
      if (!this.dashMotion) {
        this.clearDashboardCanvas();
        return;
      }
      this.startDashboardAnimation();
    },

    /* ---- table, timeline, diagnosis -------------------------------------- */

    renderDashboardTable(topology, scene) {
      const body = document.getElementById('dash-table-body');
      if (!body) return;
      clear(body);
      const labels = ['Entity', 'Kind', 'Status', 'Throughput', 'Reason'];
      const addRow = (id, label, kind, status, rate, reason, candidate, display) => {
        const row = document.createElement('tr');
        row.setAttribute('data-entity', id);
        row.tabIndex = 0;
        if (candidate) row.className = 'dash-row-candidate';
        if (display) row.classList.add('dash-row-display');
        [label, kind, status, rate, reason].forEach((value, index) => {
          const cell = document.createElement('td');
          cell.dataset.label = labels[index];
          cell.textContent = value || '—';
          row.appendChild(cell);
        });
        body.appendChild(row);
      };
      if (scene && scene.outputs.length) {
        scene.outputs.forEach(row => {
          const status = displayState(row);
          addRow('display:' + row.name, row.name,
            row.kind === 'panel' ? 'display · panel' : 'display · ' + row.kind,
            status.label + (status.label === 'streaming' ? ' (' + status.detail + ')' : ''),
            '—',
            row.mode + ' · ' + row.width + '×' + row.height + ' logical at scale ' + row.scale +
              (row.enabled ? '' : ' · disabled in KWin'),
            false, true);
        });
      }
      topology.nodes.forEach(node => {
        if (node.group === 'host') return;
        addRow(node.id, node.label, node.group, this.nodeStatusLabel(node),
          node.group === 'host' ? '—' : 'not reported',
          (node.detail && (node.detail.Reason || node.detail.Link || node.detail.Display)) || '',
          node.status === 'standby');
      });
      topology.edges.forEach(edge => {
        addRow(edge.id, edge.iface, edge.kind + ' link', edge.health +
          (edge.candidate ? ' (candidate)' : ''),
          edge.throughputMeasured ? D.formatBps(edge.total_bps) : 'not available',
          edge.healthReason || edge.association || '',
          edge.candidate);
      });
      const note = document.getElementById('dash-table-note');
      if (note) {
        note.textContent = scene && !scene.available
          ? 'Display geometry unavailable: ' + (scene.reason || 'not reported')
          : '';
      }
    },

    renderDashboardTimeline() {
      const list = document.getElementById('dash-timeline');
      if (!list) return;
      clear(list);
      if (!this.dashTimeline.length) {
        const empty = document.createElement('li');
        empty.className = 'dash-timeline-empty';
        empty.textContent = 'No changes yet.';
        list.appendChild(empty);
        return;
      }
      this.dashTimeline.slice().reverse().forEach(event => {
        const item = document.createElement('li');
        item.className = 'dash-event dash-event-' + (event.severity || 'info');
        const time = document.createElement('time');
        time.dateTime = new Date(event.ts).toISOString();
        time.textContent = clock(event.ts);
        const message = document.createElement('span');
        message.textContent = event.message;
        item.appendChild(time);
        item.appendChild(message);
        list.appendChild(item);
      });
    },

    renderDashboardDiagnosis(state) {
      const box = document.getElementById('dash-diagnosis');
      if (!box) return;
      clear(box);
      const diag = state.diagnosis;
      const findings = Array.isArray(diag) ? diag
        : (diag && Array.isArray(diag.findings) ? diag.findings : null);
      const title = document.createElement('h3');
      title.textContent = 'Diagnosis';
      box.appendChild(title);
      if (!findings) {
        const note = document.createElement('p');
        note.className = 'dash-muted';
        note.textContent = 'Diagnosis is off.';
        box.appendChild(note);
        return;
      }
      if (!findings.length) {
        const note = document.createElement('p');
        note.className = 'dash-muted';
        note.textContent = 'Nothing wrong.';
        box.appendChild(note);
        return;
      }
      const list = document.createElement('ul');
      list.className = 'dash-findings';
      findings.forEach(finding => {
        const item = document.createElement('li');
        item.className = 'dash-finding dash-finding-' + (finding.severity || 'info');
        const label = document.createElement('strong');
        label.textContent = (finding.severity || 'info') + ': ';
        const message = document.createElement('span');
        message.textContent = finding.message || finding.code || 'Finding';
        const suggestion = document.createElement('p');
        suggestion.textContent = finding.suggestion || '';
        item.appendChild(label);
        item.appendChild(message);
        if (finding.suggestion) item.appendChild(suggestion);
        list.appendChild(item);
      });
      box.appendChild(list);
    },

    /* ---- opt-in screen preview ------------------------------------------- */
    // The preview is private and off by default. The server decides whether this
    // host allows it, and only serves a paired session on loopback or on the
    // host's own cable/hotspot link; the dashboard asks for a frame per second
    // while it is visible, and stops the moment it is not.

    dashPreviewWanted: false,
    dashPreviewTimer: 0,
    dashPreviewObjectUrl: null,
    dashPreviewError: '',

    initDashboardPreview() {
      const box = document.getElementById('dash-preview');
      if (!box) return;
      let stored = null;
      try { stored = global.localStorage.getItem('sunbeam_dash_preview'); } catch (err) { /* private mode */ }
      this.dashPreviewWanted = stored === '1';
      box.checked = this.dashPreviewWanted;
      box.addEventListener('change', async () => {
        this.dashPreviewWanted = box.checked;
        // The switch is the whole control: when the host has previews off, turning it
        // on here switches them on there (host or its own link only; the server checks).
        const hostOn = !!(this.state && this.state.preview && this.state.preview.enabled);
        if (box.checked !== hostOn) {
          try {
            const response = await fetch('/api/preview/allow', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json',
                         'Authorization': `Bearer ${this.token}` },
              body: JSON.stringify({ enabled: box.checked }),
            });
            const body = await response.json().catch(() => ({}));
            if (!response.ok || !body.ok) {
              this.dashPreviewError = body.error || `Could not change previews (HTTP ${response.status}).`;
            } else if (this.state && this.state.preview) {
              this.state.preview.enabled = body.enabled === true;
            }
          } catch (err) {
            this.dashPreviewError = 'Could not reach the host to change previews.';
          }
        }
        try {
          global.localStorage.setItem('sunbeam_dash_preview', box.checked ? '1' : '0');
        } catch (err) { /* private mode */ }
        this.dashPreviewError = '';
        this.renderDashboardPreview(this.state);
      });
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') this.stopDashboardPreview();
        else this.renderDashboardPreview(this.state);
      });
    },

    renderDashboardPreview(state) {
      const preview = (state && state.preview) || {};
      const enabled = preview.enabled === true;
      const box = document.getElementById('dash-preview');
      const card = document.getElementById('dash-preview-card');
      const note = document.getElementById('dash-preview-note');
      const badge = document.getElementById('dash-preview-on');
      const flag = document.getElementById('dash-preview-flag');
      const watching = Number(preview.watching || 0) > 0;
      const onPage = this.currentPage === 'dashboard' && !document.hidden;
      const active = enabled && this.dashPreviewWanted && onPage && !this.dashPreviewError;

      if (box) {
        box.disabled = false;
        box.checked = this.dashPreviewWanted && enabled;
        box.title = '';
      }
      // Server-side truth: shown while any dashboard is actually receiving frames.
      if (badge) badge.hidden = !watching;
      if (flag) flag.hidden = !(active || watching);
      if (card) card.hidden = !active;
      if (note) {
        if (!enabled) {
          note.textContent = this.dashPreviewError
            || 'Off.';
          note.title = 'Screen preview shows a private 1 fps thumbnail.';
        } else if (!this.dashPreviewWanted) {
          note.textContent = 'Off. Nothing is captured until you turn it on.';
        } else if (this.dashPreviewError) {
          note.textContent = this.dashPreviewError;
        } else {
          note.textContent = 'Live, one frame per second.';
          note.title = 'At most 320 px wide. Only a paired session on the host or its '
            + 'cable/hotspot link can request it.';
        }
      }
      if (active) this.startDashboardPreview();
      else this.stopDashboardPreview();
    },

    startDashboardPreview() {
      if (this.dashPreviewTimer) return;
      const tick = async () => {
        this.dashPreviewTimer = 0;
        if (!this.dashPreviewWanted || this.currentPage !== 'dashboard' || document.hidden) return;
        await this.fetchDashboardPreview();
        if (this.dashPreviewWanted && this.currentPage === 'dashboard' && !document.hidden) {
          this.dashPreviewTimer = setTimeout(tick, 1000);
        }
      };
      this.dashPreviewTimer = setTimeout(tick, 0);
    },

    stopDashboardPreview() {
      clearTimeout(this.dashPreviewTimer);
      this.dashPreviewTimer = 0;
      if (!this.dashPreviewObjectUrl) return;
      try { URL.revokeObjectURL(this.dashPreviewObjectUrl); } catch (err) { /* ignore */ }
      this.dashPreviewObjectUrl = null;
      const image = document.getElementById('dash-preview-image');
      if (image) image.removeAttribute('src');
      if (this.dashScene) this.renderDashboardMap(this.dashTopology || { edges: [], nodes: [] },
        this.dashScene);
    },

    async fetchDashboardPreview() {
      const output = (this.state && this.state.preview && this.state.preview.output) || '';
      try {
        const response = await fetch(
          `/api/preview?output=${encodeURIComponent(output)}&t=${Date.now()}`,
          { headers: { 'Authorization': `Bearer ${this.token}` }, cache: 'no-store' });
        if (!response.ok) {
          let detail = '';
          try { detail = (await response.json()).error || ''; } catch (err) { /* not JSON */ }
          this.dashPreviewError = detail || `The preview is unavailable (HTTP ${response.status}).`;
          this.stopDashboardPreview();
          this.renderDashboardPreview(this.state);
          return;
        }
        const blob = await response.blob();
        const image = document.getElementById('dash-preview-image');
        if (!image) return;
        const url = URL.createObjectURL(blob);
        if (this.dashPreviewObjectUrl) URL.revokeObjectURL(this.dashPreviewObjectUrl);
        this.dashPreviewObjectUrl = url;
        image.src = url;
        this.dashPreviewError = '';
        if (this.dashScene) {
          this.renderDashboardMap(this.dashTopology || { edges: [], nodes: [] }, this.dashScene);
        }
      } catch (err) {
        this.dashPreviewError = 'The preview could not be fetched.';
        this.stopDashboardPreview();
        this.renderDashboardPreview(this.state);
      }
    },

    /* ---- drawer ---------------------------------------------------------- */

    openDashboardDrawer(id) {
      this.dashSelection = id;
      this.renderDashboardDrawer();
      const drawer = document.getElementById('dash-drawer');
      const scrim = document.getElementById('dash-drawer-scrim');
      if (drawer) {
        drawer.hidden = false;
        drawer.classList.add('open');
      }
      if (scrim) scrim.hidden = false;
      const close = document.getElementById('dash-drawer-close');
      if (close && close.focus) close.focus();
    },

    closeDashboardDrawer() {
      this.dashSelection = null;
      const drawer = document.getElementById('dash-drawer');
      const scrim = document.getElementById('dash-drawer-scrim');
      if (drawer) {
        drawer.hidden = true;
        drawer.classList.remove('open');
      }
      if (scrim) scrim.hidden = true;
    },

    renderDashboardDrawer() {
      const topo = this.dashTopology;
      const scene = this.dashScene;
      if (!topo || !this.dashSelection) return;
      const node = topo.nodes.find(item => item.id === this.dashSelection);
      const edge = topo.edges.find(item => item.id === this.dashSelection);
      let displayRow = null;
      let display = null;
      if (String(this.dashSelection).startsWith('display:') && scene) {
        displayRow = scene.outputs.find(item =>
          'display:' + item.name === this.dashSelection) || null;
        if (displayRow) display = displayState(displayRow);
      }
      const entity = displayRow || node || edge;
      if (!entity) return;

      const title = document.getElementById('dash-drawer-title');
      const subtitle = document.getElementById('dash-drawer-subtitle');
      const body = document.getElementById('dash-drawer-body');
      if (title) title.textContent = displayRow ? displayRow.name : (node ? node.label : edge.iface);
      if (subtitle) {
        if (displayRow) {
          subtitle.textContent = (displayRow.kind === 'panel' ? 'laptop panel' : displayRow.kind)
            + ' · ' + display.label + ' · ' + displayRow.mode;
        } else if (node) {
          subtitle.textContent = this.nodeStatusLabel(node);
        } else {
          subtitle.textContent = edge.kind + ' link · ' + edge.health +
            (edge.candidate ? ' · failover candidate' : '');
        }
      }
      if (!body) return;
      clear(body);

      const dl = document.createElement('dl');
      dl.className = 'dash-detail-list';
      const detail = displayRow ? this.displayDetail(displayRow, display, scene)
        : (entity.detail || {});
      Object.entries(detail).forEach(([key, value]) => {
        const dt = document.createElement('dt');
        dt.textContent = key;
        const dd = document.createElement('dd');
        dd.textContent = value;
        dl.appendChild(dt);
        dl.appendChild(dd);
      });
      body.appendChild(dl);

      if (displayRow) {
        if (displayRow.kind === 'virtual') {
          const heading = document.createElement('h4');
          heading.textContent = 'Arrange';
          body.appendChild(heading);
          const note = document.createElement('p');
          note.className = 'dash-action-note';
          note.textContent = 'Applies immediately.';
          note.title = 'Runs kscreen-doctor; the panel moves so no output goes negative.';
          body.appendChild(note);
          const actions = this.arrangeActions(displayRow, scene);
          if (actions) body.appendChild(actions);
        } else {
          const note = document.createElement('p');
          note.className = 'dash-action-note';
          note.textContent = 'The laptop panel stays put; other displays move around it.';
          body.appendChild(note);
        }
      } else if (node && node.display && scene) {
        const row = scene.outputs.find(item => item.name === node.display);
        if (row && row.kind === 'virtual') {
          const heading = document.createElement('h4');
          heading.textContent = 'Move this client\u2019s display';
          body.appendChild(heading);
          const actions = this.arrangeActions(row, scene);
          if (actions) body.appendChild(actions);
        }
      }

      if (edge) {
        const history = this.dashHistory.edges[edge.id] || { rx: [], tx: [] };
        body.appendChild(this.sparklineBlock('Download', history.rx));
        body.appendChild(this.sparklineBlock('Upload', history.tx));
      } else if (node) {
        const history = this.dashHistory.nodes[node.id];
        if (history) body.appendChild(this.sparklineBlock('Traffic through this node',
          history.total));
      }
    },

    displayDetail(row, status, scene) {
      const usage = row.usage || {};
      const session = usage.session || {};
      const detail = {
        'Connector': row.name,
        'Role': row.kind === 'panel' ? 'Laptop panel (coordinate origin)' :
          (row.kind === 'virtual' ? 'Virtual output' : 'External output'),
        'Geometry': row.x + ',' + row.y + ' ' + row.width + '×' + row.height + ' logical px',
        'Mode': row.mode,
        'Scale': String(row.scale),
        'State': row.enabled ? 'enabled' : 'disabled in KWin',
        'Streaming': status.label === 'streaming' ? status.detail : 'no',
        'Client': usage.label || 'not attributed',
      };
      if (session.codec) detail['Codec'] = session.codec;
      if (session.width && session.height) {
        detail['Stream mode'] = session.width + '×' + session.height +
          (session.fps ? ' · ' + session.fps + ' fps' : '');
      }
      if (session.started_at) {
        detail['Session'] = duration((Date.now() / 1000) - session.started_at) || 'just started';
      }
      if (!row.enabled) {
        detail['Reason'] = 'This output is disabled in the compositor.';
      } else if (!scene.panelEnabled && row.kind === 'virtual') {
        detail['Reason'] = 'The laptop panel is off, so this display cannot be placed beside it.';
      }
      return detail;
    },

    sparklineBlock(label, values) {
      const wrap = document.createElement('div');
      wrap.className = 'dash-spark';
      const heading = document.createElement('p');
      heading.textContent = label;
      heading.title = 'Last ' + (values ? values.length : 0) + ' samples';
      wrap.appendChild(heading);
      const svg = document.createElementNS(SVG_NS, 'svg');
      svg.setAttribute('viewBox', '0 0 160 36');
      svg.setAttribute('role', 'img');
      svg.setAttribute('aria-label', label + ' history');
      const path = D.sparklinePath(values, 160, 36);
      if (!path) {
        const none = document.createElementNS(SVG_NS, 'text');
        none.setAttribute('x', '0');
        none.setAttribute('y', '20');
        none.setAttribute('class', 'dash-spark-empty');
        none.textContent = 'Not enough samples yet';
        svg.appendChild(none);
      } else {
        const line = document.createElementNS(SVG_NS, 'path');
        line.setAttribute('d', path);
        line.setAttribute('class', 'dash-spark-line');
        svg.appendChild(line);
      }
      wrap.appendChild(svg);
      return wrap;
    },
  });
})(typeof window !== 'undefined' ? window : this);
