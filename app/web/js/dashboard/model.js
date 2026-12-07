/* Sunbeam dashboard — pure data layer.
 *
 * Everything here is a function of the snapshot and its previous value: no DOM,
 * no timers, no network. That keeps the topology, throughput and timeline logic
 * testable with `node --test` and keeps the renderer honest about what it knows.
 *
 * Loaded as a classic script in the browser (window.SunbeamDashboard) and as a
 * CommonJS module in tests.
 */
(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.SunbeamDashboard = factory();
  }
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const MAX_PARTICLES_PER_SECOND = 60;
  const PARTICLES_PER_MBPS = 4;
  const MAX_EDGES = 15;
  const MAX_TIMELINE = 40;

  const LINK_LABELS = { usb: 'USB cable', wifi: 'Wi-Fi', ethernet: 'Ethernet', hotspot: 'Hotspot' };

  function num(value) {
    if (value === null || value === undefined || value === '') return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function text(value) {
    return value === null || value === undefined ? '' : String(value);
  }

  function formatBps(bps) {
    const value = num(bps);
    if (value === null || value <= 0) return '0 bps';
    if (value >= 1e9) return (value / 1e9).toFixed(1) + ' Gbps';
    if (value >= 1e6) return (value / 1e6).toFixed(1) + ' Mbps';
    if (value >= 1e3) return Math.round(value / 1e3) + ' kbps';
    return Math.round(value) + ' bps';
  }

  function formatMbps(mbps) {
    const value = num(mbps);
    if (value === null || value <= 0) return 'not available';
    if (value >= 1000) return (value / 1000).toFixed(1) + ' Gb/s';
    return Math.round(value) + ' Mb/s';
  }

  function formatCount(value) {
    const n = num(value);
    if (n === null) return 'not available';
    if (n >= 1e9) return (n / 1e9).toFixed(1) + ' B';
    if (n >= 1e6) return (n / 1e6).toFixed(1) + ' M';
    if (n >= 1e3) return (n / 1e3).toFixed(1) + ' k';
    return String(Math.round(n));
  }

  /* Particles per second for a real bit rate. Proportional, capped, and exactly
   * zero for zero traffic — an idle link must not look busy. */
  function particleRate(bps) {
    const value = num(bps);
    if (value === null || value <= 0) return 0;
    const rate = (value / 1e6) * PARTICLES_PER_MBPS;
    return Math.min(MAX_PARTICLES_PER_SECOND, Math.max(0.5, rate));
  }

  function throughputBucket(bps) {
    const value = num(bps) || 0;
    if (value <= 0) return 0;
    if (value < 1e6) return 1;
    if (value < 1e7) return 2;
    if (value < 5e7) return 3;
    if (value < 1e8) return 4;
    return 5;
  }

  function connectionFor(state, iface) {
    const rows = state && state.connections;
    if (!Array.isArray(rows) || !iface) return null;
    return rows.find(row => row && row.interface === iface) || null;
  }

  function throughputFor(state, iface) {
    const row = connectionFor(state, iface);
    const rx = row ? num(row.rx_bps) : null;
    const tx = row ? num(row.tx_bps) : null;
    const rxv = rx === null ? 0 : Math.max(0, rx);
    const txv = tx === null ? 0 : Math.max(0, tx);
    return {
      rx_bps: rxv,
      tx_bps: txv,
      total_bps: rxv + txv,
      measured: row !== null && (rx !== null || tx !== null),
    };
  }

  function clientKey(client, index) {
    return text(client && (client.id || client.name)) || ('client-' + index);
  }

  /* Build nodes and edges from the shipped snapshot only.
   *
   * Every unknown becomes an explicit "not reported" reason rather than a zero.
   * A missing client is not a node; a link with no identifiable client terminates
   * at a node that says so.
   */
  function deriveTopology(state) {
    const s = state || {};
    const app = s.app || {};
    const network = s.network || {};
    const uplinks = s.uplinks || {};
    const apple = s.apple || {};
    const remote = s.remote || {};
    const sunshine = s.sunshine || {};

    const nodes = [{
      id: 'host',
      group: 'host',
      kind: 'host',
      label: text(app.name) || 'Sunbeam host',
      sublabel: text(app.host) || 'address not reported',
      status: s.status && s.status.sunshine ? text(s.status.sunshine) : 'unknown',
      detail: {
        'Address': text(app.host) || 'not reported',
        'mDNS': text(app.mdns) || 'not reported',
        'Backend': text(app.backend_version || app.version) || 'not reported',
        'Sunshine': text(s.status && s.status.sunshine) || 'unknown',
        'Display mode': text(s.status && s.status.display_mode) || 'unknown',
        'Stream': text(s.status && s.status.stream_live) || 'not reported',
      },
    }];

    const clients = [];
    const seen = new Set();
    const remoteClients = Array.isArray(remote.clients) ? remote.clients : [];

    remoteClients.forEach((client, index) => {
      if (!client || client.connected === false) return;
      const id = 'client:' + clientKey(client, index);
      if (seen.has(id)) return;
      seen.add(id);
      const link = client.link && typeof client.link === 'object' ? client.link : null;
      // Names like "Device on USB (usb0)" record how the device first paired. Once the
      // live link is known, that history is noise, and wrong when it moved to Wi-Fi.
      const rawName = text(client.name);
      const name = link && /^Device on /i.test(rawName) ? 'Panel device' : (rawName || 'Unnamed panel client');
      const how = link ? text(link.label) : '';
      clients.push({
        id,
        group: 'client',
        kind: 'client',
        label: name,
        sublabel: how ? 'panel open · ' + how : 'panel open',
        status: 'connected',
        iface: link ? text(link.interface) : '',
        detail: {
          'Kind': 'Panel client',
          'Name': rawName || 'not reported',
          'Connected over': how ? how + (link.interface ? ' (' + link.interface + ')' : '') : 'not reported',
          'Address': text(client.address) || 'not reported',
          'Paired': text(client.created_at) || 'not reported',
        },
      });
    });

    const sunshineClients = Array.isArray(sunshine.clients) ? sunshine.clients : [];
    sunshineClients.forEach((name, index) => {
      const label = text(name);
      const id = 'client:moonlight:' + (label || index);
      if (!label || seen.has(id)) return;
      const match = clients.find(client =>
        client.label.toLowerCase() === label.toLowerCase());
      if (match) {
        match.sublabel = 'panel client · Moonlight';
        match.detail['Moonlight'] = 'paired';
        seen.add(id);
        return;
      }
      seen.add(id);
      clients.push({
        id,
        group: 'client',
        kind: 'client',
        label,
        sublabel: 'Moonlight client',
        status: 'paired',
        detail: {
          'Kind': 'Moonlight client',
          'Name': label,
          'Link': 'not reported per client',
        },
      });
    });

    if (apple.present === true) {
      const device = apple.device || {};
      const battery = apple.battery || {};
      const label = text(device.name) || 'iPad';
      const batteryLabel = battery.level === undefined || battery.level === null
        ? 'not reported'
        : text(battery.level) + '%' + (battery.charging ? ' (charging)' : '');
      // The same iPad can appear both as a Moonlight client and on the cable.
      // Keep one node and add what the cable knows to it.
      const existing = clients.find(client =>
        client.label.toLowerCase() === label.toLowerCase());
      if (existing) {
        if (num(battery.level) !== null) existing.battery = num(battery.level);
        existing.detail['Battery'] = batteryLabel;
        existing.detail['Attached'] = 'yes (USB)';
        existing.sublabel = existing.sublabel + ' · USB attached';
      } else {
        const id = 'ipad';
        if (!seen.has(id)) {
          seen.add(id);
          clients.push({
            id,
            group: 'client',
            kind: 'client',
            label,
            sublabel: [text(device.model), text(device.ios)].filter(Boolean).join(' · ') ||
              'iPad',
            status: 'attached',
            battery: num(battery.level),
            detail: {
              'Kind': 'iPad (USB)',
              'Model': text(device.model) || 'not reported',
              'iOS': text(device.ios) || 'not reported',
              'Battery': batteryLabel,
              'Attached': 'yes',
            },
          });
        }
      }
    }

    const links = Array.isArray(network.links) ? network.links : [];
    nodes.push(...clients);

    // Attach each client to the real display that is driving it. The usage comes
    // from state.displays, which the service builds from kscreen-doctor plus the
    // slot instances; a client with no reported display keeps no link to one.
    const displayRows = Array.isArray((s.displays || {}).outputs)
      ? s.displays.outputs.filter(row => row && row.name) : [];
    const usageByLabel = {};
    displayRows.forEach(row => {
      const usage = row.usage || {};
      const label = text(usage.label).toLowerCase();
      if (label) usageByLabel[label] = row;
    });
    clients.forEach(node => {
      const row = usageByLabel[text(node.label).toLowerCase()];
      if (!row) return;
      node.display = row.name;
      node.displayMode = text(row.mode);
      const session = (row.usage || {}).session || null;
      if (session) {
        node.stream = session;
        node.detail['Codec'] = text(session.codec) || 'not reported';
        node.detail['Stream mode'] = session.width && session.height
          ? session.width + '×' + session.height +
            (session.fps ? ' · ' + session.fps + ' fps' : '')
          : 'not reported';
        if (session.started_at) {
          node.detail['Session started'] = new Date(session.started_at * 1000)
            .toLocaleTimeString();
        }
      }
      node.detail['Display'] = row.name + (row.mode ? ' · ' + row.mode : '');
      node.detail['Display side'] = text((row.usage || {}).position) || 'as placed in KWin';
    });
    // A radio running as an access point serves clients; it cannot also reach the
    // internet, so it is never offered as a failover uplink.
    const apStatus = s.hotspot_status || {};
    const apIface = apStatus.active ? text(apStatus.interface) : '';
    const uplinkMap = {};
    Object.entries(uplinks.interfaces && typeof uplinks.interfaces === 'object'
      ? uplinks.interfaces : {}).forEach(([name, row]) => {
      if (name !== apIface) uplinkMap[name] = row;
    });
    const activeUplink = text(uplinks.active);
    const internetIface = text((network.internet || {}).interface);
    const uplinkNames = Object.keys(uplinkMap);

    // Route-carrying and explicitly selected interfaces belong on the uplink side.
    // Mere presence in the uplink table is not enough: the same table can list the
    // Wi-Fi client radio or the USB gadget, and those links end at a client.
    const isUplinkLink = link => {
      const iface = text(link.interface);
      if (!iface) return false;
      if (iface === activeUplink || iface === internetIface) return true;
      if (link.has_route) return true;
      return Object.prototype.hasOwnProperty.call(uplinkMap, iface) &&
        text(link.kind) === 'ethernet';
    };

    // With live session data the links speak for themselves ("Nothing connected" on an
    // idle link); the anonymous endpoint is only for snapshots without that data.
    const hasUnidentified = !Array.isArray(s.sessions) &&
      links.some(link => !isUplinkLink(link)) && clients.length === 0;
    const clientIds = clients.map(client => client.id);
    if (hasUnidentified) {
      nodes.push({
        id: 'client:unidentified',
        group: 'client',
        kind: 'client',
        label: 'Client endpoint',
        sublabel: 'not identified',
        status: 'unknown',
        detail: {
          'Kind': 'Client link',
          'Device': 'The snapshot does not identify the device on this link.',
        },
      });
      clientIds.push('client:unidentified');
    }

    const uplinkNodes = [];
    const uplinkCandidates = uplinkNames.filter(name => name !== activeUplink);
    const candidatesSeen = new Set();
    const addUplink = (iface, active, health) => {
      const ifaceText = text(iface);
      let id;
      if (ifaceText) {
        id = 'uplink:' + ifaceText;
      } else if (active) {
        id = 'uplink:active';
      } else {
        id = 'uplink:none';
      }
      if (nodes.some(node => node.id === id)) return id;
      const h = health || {};
      let label = ifaceText || (active ? 'Uplink' : 'Uplink');
      let status = 'unknown';
      let reason = '';
      if (active) {
        status = 'up';
      } else if (ifaceText && !uplinks.active) {
        status = 'down';
        reason = text(uplinks.reason) || 'No active uplink reported.';
      } else if (ifaceText) {
        status = 'standby';
        reason = text(h.reason) || (h.has_internet === false
          ? 'This interface has no internet route.'
          : 'Failover candidate, not carrying traffic.');
      } else {
        status = 'unknown';
        reason = 'The snapshot does not report an uplink.';
      }
      const node = {
        id,
        group: 'uplink',
        kind: 'uplink',
        label,
        sublabel: active ? 'active uplink' : (ifaceText ? 'failover candidate' : 'not available'),
        status,
        reason,
        detail: {
          'Interface': ifaceText || 'not reported',
          'Role': active ? 'Active uplink' : (ifaceText ? 'Failover candidate' : 'Not available'),
          'Link up': h.link_up === undefined ? 'not reported' : String(h.link_up),
          'Internet': h.has_internet === undefined ? 'not reported' : String(h.has_internet),
          'Reason': text(h.reason) || text(uplinks.reason) || 'not reported',
        },
      };
      nodes.push(node);
      uplinkNodes.push(id);
      return id;
    };

    if (activeUplink) addUplink(activeUplink, true, uplinkMap[activeUplink]);
    if (!activeUplink && internetIface) addUplink(internetIface, true, uplinkMap[internetIface]);
    uplinkCandidates.forEach(name => {
      if (name === activeUplink || name === internetIface) return;
      if (candidatesSeen.has(name)) return;
      candidatesSeen.add(name);
      addUplink(name, false, uplinkMap[name]);
    });
    // An interface can be a real link without appearing in the uplink table.
    links.forEach(link => {
      const iface = text(link.interface);
      if (iface && link.has_route && !nodes.some(node => node.id === 'uplink:' + iface)) {
        addUplink(iface, iface === internetIface || iface === activeUplink, uplinkMap[iface]);
      }
    });
    if (!uplinkNodes.length) {
      const id = addUplink('', false, null);
      const node = nodes.find(item => item.id === id);
      if (node) node.sublabel = 'not available';
    }

    // When the backend reports live sessions with the interface each one is routed over,
    // that is the only thing allowed to attach a client to a link. Guessing from "one
    // client is paired" drew a cable to an iPad that was not plugged in.
    const sessions = Array.isArray(s.sessions) ? s.sessions : null;
    const idleTarget = (iface, kind) => {
      const id = 'idle:' + iface;
      if (!nodes.some(node => node.id === id)) {
        nodes.push({
          id,
          group: 'client',
          kind: 'client',
          label: 'Nothing connected',
          sublabel: (LINK_LABELS[kind] || kind || 'link') + ' · ' + iface,
          status: 'idle',
          detail: {
            'Kind': 'Client link',
            'Interface': iface,
            'Device': 'No device is streaming over this link.',
          },
        });
        clientIds.push(id);
      }
      return id;
    };
    const sessionTarget = (session) => {
      const name = text(session.client) || 'Moonlight client';
      const how = text(session.label) || 'link not reported';
      let node = clients.find(client => client.label.toLowerCase() === name.toLowerCase());
      if (!node) {
        node = {
          id: 'client:moonlight:' + name,
          group: 'client',
          kind: 'client',
          label: name,
          sublabel: 'Moonlight client',
          detail: { 'Kind': 'Moonlight client', 'Name': name },
        };
        clients.push(node);
        nodes.push(node);
        clientIds.push(node.id);
      }
      node.status = 'streaming';
      node.sublabel = 'streaming over ' + how;
      node.detail['Link'] = how + (session.interface ? ' (' + session.interface + ')' : '');
      node.detail['Address'] = text(session.address) || 'not reported';
      if (session.slot) node.detail['Host'] = 'second screen ' + session.slot;
      return node.id;
    };
    if (sessions) {
      const streaming = new Set(sessions.map(item => text(item.client).toLowerCase()));
      clients.forEach(node => {
        if (node.status === 'paired' && !streaming.has(node.label.toLowerCase())) {
          node.sublabel = 'paired · not streaming';
        }
      });
    }

    const edges = [];
    const linkNodes = links.slice(0, MAX_EDGES);
    const clientOnly = clientIds.filter(id => id !== 'client:unidentified');
    linkNodes.forEach((link, index) => {
      const iface = text(link.interface);
      if (!iface) return;
      const uplink = isUplinkLink(link);
      let target;
      let association = 'reported';
      const onLink = sessions ? sessions.filter(item => text(item.interface) === iface) : [];
      if (uplink) {
        target = nodes.some(node => node.id === 'uplink:' + iface)
          ? 'uplink:' + iface : uplinkNodes[0];
      } else if (sessions) {
        if (onLink.length) {
          target = sessionTarget(onLink[0]);
          association = onLink.length > 1
            ? onLink.length + ' streams on this link' : 'stream routed over this link';
        } else if (clients.some(client => client.iface === iface)) {
          target = clients.find(client => client.iface === iface).id;
          association = 'panel open over this link';
        } else if (text(link.kind) === 'usb' && apple.present === true) {
          target = clients.find(client => client.detail && client.detail['Attached'])
            ? clients.find(client => client.detail['Attached']).id : 'ipad';
          association = 'device on the cable';
        } else {
          target = idleTarget(iface, text(link.kind));
          association = 'nothing streaming';
        }
      } else if (clientOnly.length === 1) {
        target = clientOnly[0];
      } else if (clientOnly.length > 1) {
        // One link, several clients: the snapshot does not say which device is on
        // it, so the edge ends on the first client and the drawer says so.
        target = clientOnly[0];
        association = 'not reported per client';
      } else {
        target = 'client:unidentified';
      }
      if (!target) return;
      const idle = association === 'nothing streaming';
      const health = link.is_candidate || idle
        ? { state: 'standby', reason: idle ? 'Nothing is streaming over this link.' : '' }
        : linkHealth(link, uplinkMap[iface]);
      const candidate = Boolean(link.is_candidate) ||
        (uplink && iface !== activeUplink && iface !== internetIface);
      const candidateReason = candidate
        ? (text((uplinkMap[iface] || {}).reason) || 'Failover candidate, not carrying traffic.')
        : health.reason;
      const traffic = throughputFor(s, iface);
      edges.push({
        id: 'link:' + iface + ':' + index,
        source: 'host',
        target,
        iface,
        kind: text(link.kind) || 'unknown',
        state: text(link.state) || 'unknown',
        health: candidate ? 'standby' : health.state,
        healthReason: candidateReason,
        speed_mbps: num(link.speed_mbps),
        speedLabel: formatMbps(link.speed_mbps),
        rx_bps: traffic.rx_bps,
        tx_bps: traffic.tx_bps,
        total_bps: traffic.total_bps,
        throughputMeasured: traffic.measured,
        throughputBucket: throughputBucket(traffic.total_bps),
        candidate,
        association,
        detail: {
          'Interface': iface,
          'Type': text(link.kind) || 'unknown',
          'State': text(link.state) || 'unknown',
          'Negotiated speed': formatMbps(link.speed_mbps),
          'Address': text(link.address) || 'not reported',
          'Band': text(link.band) || 'not reported',
          'Channel': text(link.channel) || 'not reported',
          'Detail': text(link.detail) || 'not reported',
          'Health': health.state + (health.reason ? ' — ' + health.reason : ''),
          'Throughput': traffic.measured
            ? formatBps(traffic.rx_bps) + ' in / ' + formatBps(traffic.tx_bps) + ' out'
            : 'not available',
          'Client association': association,
        },
      });
    });

    // A stream over the home network shares its interface with the uplink. Draw the
    // client its own edge on that interface so the map shows how it is connected.
    if (sessions) {
      sessions.forEach((session, index) => {
        const iface = text(session.interface);
        const link = linkNodes.find(item => text(item.interface) === iface);
        if (!link || !isUplinkLink(link)) return;
        const target = sessionTarget(session);
        const traffic = throughputFor(s, iface);
        edges.push({
          id: 'session:' + iface + ':' + index,
          source: 'host',
          target,
          iface,
          kind: text(link.kind) || 'unknown',
          state: text(link.state) || 'unknown',
          health: 'up',
          healthReason: 'Stream routed over this link.',
          speed_mbps: num(link.speed_mbps),
          speedLabel: formatMbps(link.speed_mbps),
          rx_bps: traffic.rx_bps,
          tx_bps: traffic.tx_bps,
          total_bps: traffic.total_bps,
          throughputMeasured: traffic.measured,
          throughputBucket: throughputBucket(traffic.total_bps),
          candidate: false,
          association: 'stream routed over this link',
          detail: {
            'Interface': iface,
            'Type': text(session.label) || text(link.kind) || 'unknown',
            'Client address': text(session.address) || 'not reported',
            'Throughput': traffic.measured
              ? formatBps(traffic.rx_bps) + ' in / ' + formatBps(traffic.tx_bps) + ' out'
              : 'not available',
            'Client association': 'stream routed over this link',
          },
        });
      });
    }

    // Uplink candidates known to the uplink table but absent from the interface
    // list still get an edge, because the interface is real even though its
    // negotiated speed is not reported. They are drawn dimmed with the reason.
    uplinkNames.forEach(name => {
      if (linkNodes.some(link => text(link.interface) === name)) return;
      const health = uplinkMap[name] || {};
      const traffic = throughputFor(s, name);
      edges.push({
        id: 'candidate:' + name,
        source: 'host',
        target: 'uplink:' + name,
        iface: name,
        kind: 'uplink',
        state: health.link_up === false ? 'unavailable' : 'unknown',
        health: health.link_up === false ? 'down' : 'standby',
        healthReason: text(health.reason) || 'Failover candidate, not carrying traffic.',
        speed_mbps: null,
        speedLabel: 'not available',
        rx_bps: traffic.rx_bps,
        tx_bps: traffic.tx_bps,
        total_bps: traffic.total_bps,
        throughputMeasured: traffic.measured,
        throughputBucket: throughputBucket(traffic.total_bps),
        candidate: true,
        association: 'uplink',
        detail: {
          'Interface': name,
          'Type': 'uplink candidate',
          'State': health.link_up === false ? 'down' : 'unknown',
          'Negotiated speed': 'not available',
          'Health': text(health.reason) || 'Failover candidate, not carrying traffic.',
          'Throughput': traffic.measured
            ? formatBps(traffic.rx_bps) + ' in / ' + formatBps(traffic.tx_bps) + ' out'
            : 'not available',
          'Client association': 'uplink',
        },
      });
    });

    // Any real uplink candidate without a link row still exists as a node; it has
    // no edge because there is no measured link to draw.
    edges.forEach(edge => {
      const node = nodes.find(item => item.id === edge.target);
      if (node && node.display) edge.display = node.display;
    });
    const parallel = {};
    edges.forEach(edge => {
      const key = edge.source + '|' + edge.target;
      const group = parallel[key] || (parallel[key] = []);
      edge.parallel = { index: group.length, count: 0 };
      group.push(edge);
    });
    Object.values(parallel).forEach(group => {
      group.forEach(edge => { edge.parallel.count = group.length; });
    });

    return {
      nodes,
      edges,
      hostId: 'host',
      clientIds,
      uplinkIds: uplinkNodes,
      truncatedLinks: Math.max(0, links.length - linkNodes.length),
    };
  }

  function linkHealth(link, uplinkHealth) {
    if (!link) return { state: 'unknown', reason: 'No link data in the snapshot.' };
    if (uplinkHealth && uplinkHealth.link_up === false) {
      return { state: 'down', reason: text(uplinkHealth.reason) || 'Interface is down.' };
    }
    const state = text(link.state).toLowerCase();
    if (state === 'unavailable') {
      return { state: 'down', reason: 'The interface reports no carrier.' };
    }
    if (state === 'idle' && link.reachable === false) {
      return { state: 'degraded', reason: 'No route and no traffic measured.' };
    }
    if (link.reachable === false) {
      return { state: 'degraded', reason: 'The snapshot marks this link unreachable.' };
    }
    if (uplinkHealth && uplinkHealth.has_internet === false) {
      return { state: 'degraded', reason: text(uplinkHealth.reason) ||
        'Link is up but has no internet route.' };
    }
    return { state: 'up', reason: text(link.detail) || '' };
  }

  /* Deterministic layout: host in the centre, clients on the left, uplinks on
   * the right. Ids are stable, so particles keep their lane across pushes. */
  function layoutGraph(topology, width, height) {
    const w = Math.max(320, num(width) || 960);
    const h = Math.max(260, num(height) || 520);
    const marginX = Math.min(170, Math.max(100, w * 0.18));
    const marginY = 70;
    const positions = {};
    const nodes = (topology && topology.nodes) || [];

    positions.host = { x: w / 2, y: h / 2 };
    const clients = nodes.filter(node => node.group === 'client');
    const uplinks = nodes.filter(node => node.group === 'uplink');

    const spread = (items, x, y0, y1) => {
      const usable = Math.max(0, y1 - y0);
      items.forEach((node, index) => {
        const step = items.length === 1 ? 0.5 : index / (items.length - 1);
        positions[node.id] = { x, y: y0 + usable * step };
      });
    };

    // A tall left column for clients, centred vertically.
    const clientTop = Math.min(marginY, h * 0.12);
    spread(clients, marginX, clientTop, h - clientTop);
    const uplinkTop = Math.max(marginY, h * 0.2);
    spread(uplinks, w - marginX, uplinkTop, h - uplinkTop);

    (topology && topology.edges || []).forEach(edge => {
      if (!positions[edge.source]) positions[edge.source] = { x: w / 2, y: h / 2 };
      if (!positions[edge.target]) positions[edge.target] = { x: w - marginX, y: h / 2 };
    });
    return { width: w, height: h, positions };
  }

  function edgeGeometry(a, b, offset) {
    const mx = b.x - a.x;
    const my = b.y - a.y;
    const length = Math.hypot(mx, my) || 1;
    const shift = num(offset) || 0;
    const nx = (-my / length) * shift;
    const ny = (mx / length) * shift;
    return {
      p0: a,
      p1: { x: a.x + mx * 0.5 + nx, y: a.y + my * 0.5 + ny },
      p2: { x: b.x - mx * 0.5 + nx, y: b.y - my * 0.5 + ny },
      p3: b,
    };
  }

  function bezierAt(a, b, t, offset) {
    const g = edgeGeometry(a, b, offset);
    const u = 1 - t;
    return {
      x: u * u * u * g.p0.x + 3 * u * u * t * g.p1.x +
        3 * u * t * t * g.p2.x + t * t * t * g.p3.x,
      y: u * u * u * g.p0.y + 3 * u * u * t * g.p1.y +
        3 * u * t * t * g.p2.y + t * t * t * g.p3.y,
    };
  }

  function edgePath(a, b, offset) {
    if (!a || !b) return '';
    const g = edgeGeometry(a, b, offset);
    return `M ${g.p0.x} ${g.p0.y} C ${g.p1.x} ${g.p1.y}, ${g.p2.x} ${g.p2.y}, ${g.p3.x} ${g.p3.y}`;
  }

  /* ---- displays: real KWin geometry, fitted to a drawing region ---------- */

  function displayScene(state) {
    const raw = (state && state.displays) || {};
    const rows = Array.isArray(raw.outputs) ? raw.outputs : [];
    const outputs = rows.filter(row => row && row.name && num(row.width) > 0 &&
      num(row.height) > 0).map(row => ({
      name: text(row.name),
      kind: text(row.kind) || 'external',
      enabled: row.enabled !== false,
      connected: row.connected !== false,
      x: num(row.x) || 0,
      y: num(row.y) || 0,
      width: num(row.width) || 0,
      height: num(row.height) || 0,
      scale: num(row.scale) || 1,
      mode: text(row.mode) || 'mode not reported',
      mode_width: num(row.mode_width) || 0,
      mode_height: num(row.mode_height) || 0,
      refresh_hz: num(row.refresh_hz),
      usage: row.usage || null,
      preview: row.preview === true,
    }));
    const live = outputs.filter(row => row.enabled);
    const basis = live.length ? live : outputs;
    let bounds = { x: 0, y: 0, width: 1920, height: 1080 };
    if (basis.length) {
      const left = Math.min.apply(null, basis.map(row => row.x));
      const top = Math.min.apply(null, basis.map(row => row.y));
      const right = Math.max.apply(null, basis.map(row => row.x + row.width));
      const bottom = Math.max.apply(null, basis.map(row => row.y + row.height));
      bounds = { x: left, y: top, width: Math.max(1, right - left),
        height: Math.max(1, bottom - top) };
    }
    return {
      available: raw.available !== false && outputs.length > 0,
      reason: text(raw.reason),
      source: text(raw.source),
      capturedAt: num(raw.captured_at),
      panel: text(raw.panel) || (outputs.find(row => row.kind === 'panel') || {}).name || '',
      panelEnabled: raw.panel_enabled === true,
      outputs,
      bounds,
    };
  }

  /* Mirror of app/core/layout.plan_with_panel: build around the panel, then shift
   * the whole layout so nothing is negative. KWin refuses negative positions, so a
   * display left of or above the panel moves the panel instead. */
  function planDisplayLayout(panel, virtuals, sides) {
    if (!panel) return { panel: null, placements: {}, bounds: null, ok: false,
      reason: 'no laptop panel is reported' };
    if (panel.enabled === false) {
      return { panel: null, placements: {}, bounds: null, ok: false,
        reason: 'the laptop panel is off in this display mode' };
    }
    const panelRect = { name: panel.name, x: 0, y: 0, width: panel.width, height: panel.height };
    let right = panel.width;
    let left = 0;
    let above = 0;
    const placed = [];
    const list = (virtuals || []).filter(row => row && row.enabled !== false);
    list.forEach(row => {
      const width = num(row.width) || 0;
      const height = num(row.height) || 0;
      if (!width || !height) return;
      let side = sides && sides[row.name];
      if (!side) side = sideForGeometry(panel, row);
      if (side === 'left') {
        left -= width;
        placed.push({ name: row.name, x: left, y: 0, width, height, side });
      } else if (side === 'above') {
        above -= height;
        placed.push({ name: row.name, x: 0, y: above, width, height, side });
      } else {
        placed.push({ name: row.name, x: right, y: 0, width, height, side: 'right' });
        right += width;
      }
    });
    const all = [panelRect].concat(placed);
    const dx = -Math.min.apply(null, all.map(box => box.x));
    const dy = -Math.min.apply(null, all.map(box => box.y));
    const shift = box => ({ ...box, x: box.x + dx, y: box.y + dy });
    const shiftedPanel = shift(panelRect);
    const placements = {};
    const shifted = placed.map(box => {
      const next = shift(box);
      placements[box.name] = next;
      return next;
    });
    const boxes = [shiftedPanel].concat(shifted);
    return {
      ok: true,
      panel: shiftedPanel,
      placements,
      boxes,
      bounds: {
        x: 0, y: 0,
        width: Math.max.apply(null, boxes.map(box => box.x + box.width)),
        height: Math.max.apply(null, boxes.map(box => box.y + box.height)),
      },
    };
  }

  function sideForGeometry(panel, row) {
    const px = num(panel.x) || 0;
    const py = num(panel.y) || 0;
    const pw = num(panel.width) || 0;
    const ph = num(panel.height) || 0;
    const x = num(row.x) || 0;
    const y = num(row.y) || 0;
    const w = num(row.width) || 0;
    const h = num(row.height) || 0;
    if (x >= px + pw) return 'right';
    if (x + w <= px) return 'left';
    if (y + h <= py) return 'above';
    return 'right';
  }

  /* Largest scale that fits the real layout into the region, centred. */
  function fitDisplayScene(bounds, region) {
    const b = bounds && bounds.width > 0 && bounds.height > 0
      ? bounds : { x: 0, y: 0, width: 1920, height: 1080 };
    const r = region || { x: 0, y: 0, width: 800, height: 400 };
    const scale = Math.min(r.width / b.width, r.height / b.height, 0.9);
    const ox = r.x + (r.width - b.width * scale) / 2 - b.x * scale;
    const oy = r.y + (r.height - b.height * scale) / 2 - b.y * scale;
    return {
      scale,
      ox,
      oy,
      rect(box) {
        return {
          x: ox + (num(box.x) || 0) * scale,
          y: oy + (num(box.y) || 0) * scale,
          width: Math.max(2, (num(box.width) || 0) * scale),
          height: Math.max(2, (num(box.height) || 0) * scale),
        };
      },
      point(x, y) {
        return { x: ox + (num(x) || 0) * scale, y: oy + (num(y) || 0) * scale };
      },
    };
  }

  function rectContains(rect, x, y) {
    return rect && x >= rect.x && x <= rect.x + rect.width &&
      y >= rect.y && y <= rect.y + rect.height;
  }

  function rectOverlap(a, b, gap) {
    const g = num(gap) || 0;
    return a.x - g < b.x + b.width && b.x - g < a.x + a.width &&
      a.y - g < b.y + b.height && b.y - g < a.y + a.height;
  }

  /* Push a box out of every occupied box, preferring `dir` and then vertical
   * travel. Deterministic, so a push does not make the map jitter. */
  function settleBox(box, occupied, dir, bounds) {
    const step = 12;
    const dx = dir && dir.x ? Math.sign(dir.x) : 0;
    const dy = dir && dir.y && Math.abs(dir.y) > Math.abs(dir.x || 0)
      ? Math.sign(dir.y) : 0;
    const clamp = candidate => {
      if (!bounds) return candidate;
      return {
        ...candidate,
        x: Math.max(bounds.x, Math.min(bounds.x + bounds.width - candidate.width, candidate.x)),
        y: Math.max(bounds.y, Math.min(bounds.y + bounds.height - candidate.height, candidate.y)),
      };
    };
    // Prefer moving outward along the primary direction, then slide vertically.
    // A fixed scan is deterministic, so repeated pushes do not make the map jump.
    for (let ring = 0; ring < 16; ring += 1) {
      const attempts = [{ dx: dx * step * ring, dy: dy * step * ring }];
      if (ring) {
        attempts.push({ dx: 0, dy: step * ring }, { dx: 0, dy: -step * ring });
      }
      for (const move of attempts) {
        const candidate = clamp({ ...box, x: box.x + move.dx, y: box.y + move.dy });
        if (!occupied.some(other => rectOverlap(candidate, other, 10))) return candidate;
      }
    }
    return clamp(box);
  }

  function sparklinePath(values, width, height) {
    const list = (Array.isArray(values) ? values : [])
      .map(value => num(value))
      .filter(value => value !== null);
    const w = Math.max(20, num(width) || 120);
    const h = Math.max(10, num(height) || 32);
    if (list.length < 2) return '';
    const min = Math.min.apply(null, list);
    const max = Math.max.apply(null, list);
    const span = max - min || 1;
    return list.map((value, index) => {
      const x = (index / (list.length - 1)) * w;
      const y = h - ((value - min) / span) * h;
      return (index === 0 ? 'M' : 'L') + ' ' + x.toFixed(1) + ' ' + y.toFixed(1);
    }).join(' ');
  }

  function pingPongOffset(progress) {
    // Particles travel host -> endpoint and fade; a triangle wave keeps the
    // direction away from the host for the first half of the cycle.
    const p = Math.min(1, Math.max(0, num(progress) || 0));
    return p <= 0.5 ? p * 2 : 2 - p * 2;
  }

  function snapshotEvents(previous, next, now) {
    const ts = num(now) || Date.now();
    const events = [];
    const push = (kind, severity, message) => events.push({ ts, kind, severity, message });
    if (!previous || !next) return events;

    const prevStream = Boolean((previous.stream || {}).active);
    const nextStream = Boolean((next.stream || {}).active);
    if (prevStream !== nextStream) {
      const session = (next.stream || {}).session || {};
      const who = text(session.client);
      push('stream', nextStream ? 'info' : 'warning',
        nextStream ? 'Stream started' + (who ? ' for ' + who : '')
          : 'Stream ended');
    }

    const prevLinks = linksByIface(previous);
    const nextLinks = linksByIface(next);
    Object.keys(nextLinks).forEach(iface => {
      const before = prevLinks[iface];
      const after = nextLinks[iface];
      if (!before) {
        push('link', 'info', 'Link ' + iface + ' appeared (' + (after.kind || 'unknown') + ')');
      } else if (before.state !== after.state) {
        push('link', after.state === 'unavailable' ? 'warning' : 'info',
          'Link ' + iface + ': ' + (before.state || 'unknown') + ' → ' +
          (after.state || 'unknown'));
      }
    });
    Object.keys(prevLinks).forEach(iface => {
      if (!nextLinks[iface]) push('link', 'warning', 'Link ' + iface + ' disappeared');
    });

    const prevUp = text((previous.uplinks || {}).active);
    const nextUp = text((next.uplinks || {}).active);
    if (prevUp !== nextUp) {
      push('uplink', 'info', nextUp
        ? 'Uplink moved to ' + nextUp
        : 'No active uplink');
    }

    const connected = state => new Set(
      ((state.remote || {}).clients || [])
        .filter(client => client && client.connected)
        .map(client => text(client.id || client.name))
        .filter(Boolean));
    const beforeClients = connected(previous);
    const afterClients = connected(next);
    afterClients.forEach(id => {
      if (!beforeClients.has(id)) push('client', 'info', 'Panel client connected: ' + id);
    });
    beforeClients.forEach(id => {
      if (!afterClients.has(id)) push('client', 'warning', 'Panel client disconnected: ' + id);
    });

    const prevIpad = Boolean((previous.apple || {}).present);
    const nextIpad = Boolean((next.apple || {}).present);
    if (prevIpad !== nextIpad) {
      push('device', 'info', nextIpad ? 'iPad attached' : 'iPad detached');
    }

    return events;
  }

  function linksByIface(state) {
    const map = {};
    ((state && state.network && state.network.links) || []).forEach(link => {
      if (link && link.interface) map[link.interface] = link;
    });
    return map;
  }

  function appendTimeline(history, events, limit) {
    const cap = num(limit) || MAX_TIMELINE;
    const list = (Array.isArray(history) ? history : []).concat(events || []);
    return list.slice(Math.max(0, list.length - cap));
  }

  function healthTone(health) {
    return health === 'down' ? 'bad' : (health === 'degraded' ? 'warn' :
      (health === 'standby' ? 'dim' : 'good'));
  }

  return {
    MAX_PARTICLES_PER_SECOND,
    PARTICLES_PER_MBPS,
    MAX_EDGES,
    MAX_TIMELINE,
    num,
    formatBps,
    formatMbps,
    formatCount,
    particleRate,
    throughputBucket,
    throughputFor,
    deriveTopology,
    linkHealth,
    layoutGraph,
    edgePath,
    bezierAt,
    sparklinePath,
    pingPongOffset,
    snapshotEvents,
    appendTimeline,
    healthTone,
    displayScene,
    planDisplayLayout,
    sideForGeometry,
    fitDisplayScene,
    rectContains,
    rectOverlap,
    settleBox,
  };
});
