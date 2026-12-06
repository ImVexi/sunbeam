/* Sunbeam web client — Mission control dashboard.
 *
 * Renders the topology from the pushed snapshot only. SVG for nodes and edges,
 * Canvas for the traffic particles, and a real table for screen readers. There
 * are no refresh buttons: the websocket push is the only transport.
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

  function edgeOffset(edge) {
    if (!edge.parallel || edge.parallel.count < 2) return 0;
    const spread = 18;
    return (edge.parallel.index - (edge.parallel.count - 1) / 2) * spread;
  }

  function clipLabel(value, max) {
    const text = value === null || value === undefined ? '' : String(value);
    return text.length > max ? text.slice(0, max - 1) + '…' : text;
  }

  Object.assign(ns.parts, {
    dashboardReady: false,
    dashMotion: true,
    dashTopology: null,
    dashPrev: null,
    dashTimeline: [],
    dashHistory: { edges: {}, nodes: {} },
    dashSelection: null,
    dashParticles: {},
    dashRaf: 0,
    dashLastFrame: 0,
    dashResizeTimer: 0,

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
        const activate = event => {
          const target = event.target.closest('[data-entity]');
          if (!target) return;
          if (event.type === 'keydown' &&
              event.key !== 'Enter' && event.key !== ' ') return;
          event.preventDefault();
          this.openDashboardDrawer(target.getAttribute('data-entity'));
        };
        svg.addEventListener('click', activate);
        svg.addEventListener('keydown', activate);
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

        this.renderDashboardSummary(topology, state);
        this.renderDashboardMap(topology);
        this.renderDashboardTable(topology);
        this.renderDashboardDiagnosis(state);
        this.renderDashboardPreview(state);
        if (this.dashSelection) this.renderDashboardDrawer();
      } catch (err) {
        // One bad snapshot must not take the other pages down with it.
        console.error('Dashboard render failed:', err);
      }
    },

    renderDashboardSummary(topology, state) {
      const el = document.getElementById('dash-summary');
      if (!el) return;
      const clientCount = topology.clientIds.filter(id => id !== 'client:unidentified').length;
      const linkCount = topology.edges.length;
      const stream = state.stream || {};
      const session = stream.session || {};
      const streaming = stream.active === true;
      const parts = [];
      parts.push(clientCount === 1 ? '1 client' : clientCount + ' clients');
      parts.push(linkCount === 1 ? '1 link' : linkCount + ' links');
      if (streaming) {
        const detail = [session.codec, session.width && session.height
          ? session.width + '×' + session.height : '', session.fps ? session.fps + ' fps' : '']
          .filter(Boolean).join(' · ');
        parts.push('streaming' + (detail ? ' (' + detail + ')' : ''));
      } else if (stream.active === false) {
        parts.push('no stream');
      } else {
        parts.push('stream state not reported');
      }
      el.textContent = parts.join(' · ') + '. Updated ' + clock(Date.now()) + '.';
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
        ["total", "rx", "tx"].forEach(key => {
          if (entry[key].length > HISTORY_LIMIT) entry[key].shift();
        });
        history.nodes[node.id] = entry;
      });
    },

    renderDashboardMap(topology) {
      const svg = document.getElementById('dash-svg');
      const edgeLayer = document.getElementById('dash-edges');
      const nodeLayer = document.getElementById('dash-nodes');
      if (!svg || !edgeLayer || !nodeLayer) return;

      const size = this.dashboardMapSize();
      const layout = D.layoutGraph(topology, size.width, size.height);
      svg.setAttribute('viewBox', `0 0 ${layout.width} ${layout.height}`);
      clear(edgeLayer);
      clear(nodeLayer);

      const active = [];
      topology.edges.forEach(edge => {
        const a = layout.positions[edge.source];
        const b = layout.positions[edge.target];
        if (!a || !b) return;
        const offset = edgeOffset(edge);
        const pathD = D.edgePath(a, b, offset);
        const group = svgEl('g', {
          class: 'dash-edge dash-edge-' + edge.health +
            (edge.candidate ? ' dash-edge-candidate' : ''),
          'data-entity': edge.id,
          tabindex: '0',
          role: 'button',
          'aria-label': this.describeEdge(edge),
        });
        const hit = svgEl('path', {
          d: pathD, class: 'dash-edge-hit', fill: 'none',
        });
        const width = 1.6 + Math.min(5, edge.throughputBucket) * 0.7;
        const path = svgEl('path', {
          d: pathD,
          class: 'dash-edge-line',
          fill: 'none',
          'stroke-width': width,
        });
        if (edge.health === 'down') path.setAttribute('stroke-dasharray', '7 6');
        if (edge.health === 'degraded') path.setAttribute('stroke-dasharray', '2 5');
        if (edge.candidate) path.setAttribute('stroke-dasharray', '1 6');
        group.appendChild(hit);
        group.appendChild(path);

        if (layout.width >= 700) {
          const mid = D.bezierAt(a, b, 0.5, offset);
          const label = svgEl('text', {
            x: mid.x, y: mid.y - 8, class: 'dash-edge-label',
            'text-anchor': 'middle',
          }, edge.iface + ' · ' + (edge.speedLabel === 'not available'
            ? 'speed not reported' : edge.speedLabel));
          group.appendChild(label);
          if (edge.candidate || edge.health === 'down' || edge.health === 'degraded') {
            group.appendChild(svgEl('text', {
              x: mid.x, y: mid.y + 14, class: 'dash-edge-reason',
              'text-anchor': 'middle',
            }, clipLabel(edge.healthReason ||
              (edge.candidate ? 'failover candidate' : edge.health), 48)));
          } else if (edge.throughputMeasured) {
            group.appendChild(svgEl('text', {
              x: mid.x, y: mid.y + 14, class: 'dash-edge-bps',
              'text-anchor': 'middle',
            }, D.formatBps(edge.total_bps)));
          }
        }
        edgeLayer.appendChild(group);
        active.push({ edge, a, b, offset,
          rateTx: D.particleRate(edge.tx_bps),
          rateRx: D.particleRate(edge.rx_bps) });
      });

      topology.nodes.forEach(node => {
        const pos = layout.positions[node.id];
        if (!pos) return;
        const host = node.group === 'host';
        const width = host ? 180 : 156;
        const height = host ? 86 : 62;
        const group = svgEl('g', {
          class: 'dash-node dash-node-' + node.group +
            (node.status === 'standby' ? ' dash-node-candidate' : ''),
          transform: `translate(${pos.x - width / 2}, ${pos.y - height / 2})`,
          'data-entity': node.id,
          tabindex: '0',
          role: 'button',
          'aria-label': this.describeNode(node),
        });
        group.appendChild(svgEl('rect', {
          width, height, rx: host ? 18 : 14, class: 'dash-node-box',
        }));
        group.appendChild(svgEl('text', {
          x: width / 2, y: host ? 32 : 25, class: 'dash-node-title',
          'text-anchor': 'middle',
        }, clipLabel(node.label, host ? 22 : 20)));
        group.appendChild(svgEl('text', {
          x: width / 2, y: host ? 52 : 43, class: 'dash-node-sub',
          'text-anchor': 'middle',
        }, clipLabel(node.sublabel, host ? 26 : 28)));
        if (node.group !== 'host') {
          group.appendChild(svgEl('text', {
            x: width / 2, y: host ? 70 : 57, class: 'dash-node-status',
            'text-anchor': 'middle',
          }, this.nodeStatusLabel(node)));
        }
        if (node.battery !== undefined && node.battery !== null) {
          group.appendChild(svgEl('text', {
            x: width - 10, y: 16, class: 'dash-node-badge', 'text-anchor': 'end',
          }, node.battery + '%'));
        }
        nodeLayer.appendChild(group);
      });

      this._dashAnimationEdges = active;
      this.startDashboardAnimation();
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

    renderDashboardTable(topology) {
      const body = document.getElementById('dash-table-body');
      if (!body) return;
      clear(body);
      const labels = ['Entity', 'Kind', 'Status', 'Throughput', 'Reason'];
      const addRow = (entity, kind, status, rate, reason) => {
        const row = document.createElement('tr');
        row.setAttribute('data-entity', entity.id);
        row.tabIndex = 0;
        if (entity.candidate) row.className = 'dash-row-candidate';
        [entity.label || entity.iface, kind, status, rate, reason].forEach((value, index) => {
          const cell = document.createElement('td');
          cell.dataset.label = labels[index];
          cell.textContent = value || '—';
          row.appendChild(cell);
        });
        body.appendChild(row);
      };
      topology.nodes.forEach(node => {
        addRow(node, node.group, this.nodeStatusLabel(node),
          node.group === 'host' ? '—' : 'not reported',
          (node.detail && (node.detail.Reason || node.detail.Link)) || '');
      });
      topology.edges.forEach(edge => {
        addRow(edge, edge.kind + ' link', edge.health +
          (edge.candidate ? ' (candidate)' : ''),
          edge.throughputMeasured ? D.formatBps(edge.total_bps) : 'not available',
          edge.healthReason || edge.association || '');
      });
    },

    renderDashboardTimeline() {
      const list = document.getElementById('dash-timeline');
      if (!list) return;
      clear(list);
      if (!this.dashTimeline.length) {
        const empty = document.createElement('li');
        empty.className = 'dash-timeline-empty';
        empty.textContent = 'Watching the snapshot for changes…';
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
        note.textContent = 'Diagnosis is not enabled in this snapshot.';
        box.appendChild(note);
        return;
      }
      if (!findings.length) {
        const note = document.createElement('p');
        note.className = 'dash-muted';
        note.textContent = 'No findings for the newest telemetry sample.';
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
    // host's own cable/hotspot link; the dashboard just asks for a frame per
    // second while it is visible, and stops the moment it is not.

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
      box.addEventListener('change', () => {
        this.dashPreviewWanted = box.checked;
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
        box.disabled = !enabled;
        box.title = enabled ? '' : 'Previews are off on this host.';
      }
      // Server-side truth: shown while any dashboard is actually receiving frames.
      if (badge) badge.hidden = !watching;
      if (flag) flag.hidden = !(active || watching);
      if (card) card.hidden = !active;
      if (note) {
        if (!enabled) {
          note.textContent = 'Off on this host. Set previews_enabled=true in remote.json '
            + 'to allow a private 1 fps thumbnail.';
        } else if (!this.dashPreviewWanted) {
          note.textContent = 'Off. Nothing is captured until you turn this on.';
        } else if (this.dashPreviewError) {
          note.textContent = this.dashPreviewError;
        } else {
          note.textContent = 'One frame per second, at most 320 px wide. Only a paired '
            + 'session on the host or its cable/hotspot link can request it.';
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
      if (this.dashPreviewObjectUrl) {
        try { URL.revokeObjectURL(this.dashPreviewObjectUrl); } catch (err) { /* ignore */ }
        this.dashPreviewObjectUrl = null;
      }
      const image = document.getElementById('dash-preview-image');
      if (image) image.removeAttribute('src');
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
      if (!topo || !this.dashSelection) return;
      const node = topo.nodes.find(item => item.id === this.dashSelection);
      const edge = topo.edges.find(item => item.id === this.dashSelection);
      const entity = node || edge;
      if (!entity) return;

      const title = document.getElementById('dash-drawer-title');
      const subtitle = document.getElementById('dash-drawer-subtitle');
      const body = document.getElementById('dash-drawer-body');
      if (title) title.textContent = node ? node.label : edge.iface;
      if (subtitle) {
        subtitle.textContent = node
          ? this.nodeStatusLabel(node)
          : edge.kind + ' link · ' + edge.health +
            (edge.candidate ? ' · failover candidate' : '');
      }
      if (!body) return;
      clear(body);

      const dl = document.createElement('dl');
      dl.className = 'dash-detail-list';
      Object.entries(entity.detail || {}).forEach(([key, value]) => {
        const dt = document.createElement('dt');
        dt.textContent = key;
        const dd = document.createElement('dd');
        dd.textContent = value;
        dl.appendChild(dt);
        dl.appendChild(dd);
      });
      body.appendChild(dl);

      if (edge) {
        const history = this.dashHistory.edges[edge.id] || { rx: [], tx: [] };
        body.appendChild(this.sparklineBlock('Download', history.rx));
        body.appendChild(this.sparklineBlock('Upload', history.tx));
      } else {
        const history = this.dashHistory.nodes[node.id];
        if (history) body.appendChild(this.sparklineBlock('Traffic through this node',
          history.total));
      }
    },

    sparklineBlock(label, values) {
      const wrap = document.createElement('div');
      wrap.className = 'dash-spark';
      const heading = document.createElement('p');
      heading.textContent = label + ' · last ' + (values ? values.length : 0) + ' samples';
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
        none.textContent = 'not enough samples yet';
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
