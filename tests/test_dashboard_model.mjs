/* Unit tests for the dashboard data layer. Run with:
 *   node --test tests/test_dashboard_model.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const D = require('../app/web/js/dashboard/model.js');

const SNAPSHOT = {
  app: { name: 'Sunbeam', host: '192.168.1.10', version: '1.5.0', backend_version: '1.5.0' },
  status: { sunshine: 'running', display_mode: 'extended', stream_live: true },
  network: {
    links: [
      { interface: 'usb0', kind: 'usb', state: 'in-use', address: '10.42.0.2',
        speed_mbps: 480, generation: 'USB 2.0', detail: 'usb0: USB 2.0 at 480 Mb/s',
        has_route: false, reachable: true, band: '', channel: 0 },
      { interface: 'eth0', kind: 'ethernet', state: 'in-use', address: '192.168.1.10',
        speed_mbps: 1000, detail: 'eth0: Ethernet at 1000 Mb/s',
        has_route: true, reachable: true, band: '', channel: 0 },
    ],
    internet: { kind: 'ethernet', interface: 'eth0', reason: 'Internet over ethernet.' },
  },
  connections: [
    { interface: 'usb0', state: 'connected', rx_bps: 8_000_000, tx_bps: 2_000_000 },
    { interface: 'eth0', state: 'in-use', rx_bps: 120_000_000, tx_bps: 4_000_000 },
  ],
  uplinks: {
    active: 'eth0',
    reason: 'Selected eth0',
    interfaces: {
      eth0: { link_up: true, has_internet: true, reason: 'Internet reachable' },
      wlan1: { link_up: true, has_internet: false, reason: 'No internet route' },
      wwan0: { link_up: false, has_internet: false, reason: 'Carrier down' },
    },
  },
  remote: { clients: [{ id: 'panel-1', name: 'Tablet', connected: true }] },
  sunshine: { clients: ['iPad Pro'] },
  apple: {
    present: true,
    device: { name: 'iPad', model: 'iPad14,3', ios: '18.1' },
    battery: { level: 80, charging: true },
  },
  stream: {
    active: true,
    source: 'events',
    session: { client: 'iPad Pro', width: 1920, height: 1080, fps: 60, codec: 'h264' },
  },
};

test('formatBps and formatMbps never invent a value', () => {
  assert.equal(D.formatBps(0), '0 bps');
  assert.equal(D.formatBps(null), '0 bps');
  assert.equal(D.formatBps(1_500_000), '1.5 Mbps');
  assert.equal(D.formatMbps(null), 'not available');
  assert.equal(D.formatMbps(1000), '1.0 Gb/s');
});

test('particleRate is zero for zero traffic and proportional above it', () => {
  assert.equal(D.particleRate(0), 0);
  assert.equal(D.particleRate(null), 0);
  assert.equal(D.particleRate(-5), 0);
  assert.ok(D.particleRate(2_000_000) > 0);
  assert.ok(D.particleRate(10_000_000) > D.particleRate(2_000_000));
  assert.equal(D.particleRate(1e12), D.MAX_PARTICLES_PER_SECOND);
});

test('throughput comes from per-interface counters, not from the link row', () => {
  const traffic = D.throughputFor(SNAPSHOT, 'usb0');
  assert.equal(traffic.rx_bps, 8_000_000);
  assert.equal(traffic.tx_bps, 2_000_000);
  assert.equal(traffic.total_bps, 10_000_000);
  assert.equal(traffic.measured, true);
  assert.deepEqual(D.throughputFor(SNAPSHOT, 'missing'),
    { rx_bps: 0, tx_bps: 0, total_bps: 0, measured: false });
});

test('topology has host, clients, uplink and one edge per real link', () => {
  const topo = D.deriveTopology(SNAPSHOT);
  const ids = topo.nodes.map(node => node.id);
  assert.ok(ids.includes('host'));
  assert.ok(ids.includes('client:panel-1'));
  assert.ok(ids.includes('client:moonlight:iPad Pro'));
  const clientNodes = topo.nodes.filter(node => node.group === 'client');
  assert.equal(clientNodes.length, 3);
  assert.ok(ids.includes('uplink:eth0'));
  assert.ok(ids.includes('uplink:wlan1'));

  const usb = topo.edges.find(edge => edge.iface === 'usb0');
  assert.ok(usb);
  assert.equal(usb.kind, 'usb');
  assert.equal(usb.speed_mbps, 480);
  assert.equal(usb.total_bps, 10_000_000);
  assert.equal(usb.health, 'up');

  const eth = topo.edges.find(edge => edge.iface === 'eth0');
  assert.equal(eth.target, 'uplink:eth0');
  assert.equal(eth.candidate, false);
});

test('the same device named by two sources is drawn once', () => {
  const topo = D.deriveTopology({
    remote: { clients: [{ id: 'p1', name: 'iPad', connected: true }] },
    sunshine: { clients: ['iPad'] },
    apple: { present: true, device: { name: 'iPad' }, battery: { level: 80 } },
    network: { links: [] },
    uplinks: { interfaces: {} },
  });
  const clients = topo.nodes.filter(node => node.group === 'client');
  assert.equal(clients.length, 1);
  assert.equal(clients[0].detail.Moonlight, 'paired');
  assert.equal(clients[0].detail.Attached, 'yes (USB)');
  assert.equal(clients[0].battery, 80);
});

test('failover candidates are marked, dimmed and carry a reason', () => {
  const topo = D.deriveTopology(SNAPSHOT);
  const candidates = topo.edges.filter(edge => edge.candidate);
  const names = candidates.map(edge => edge.iface).sort();
  assert.deepEqual(names, ['wlan1', 'wwan0']);
  const wifi = candidates.find(edge => edge.iface === 'wlan1');
  assert.equal(wifi.health, 'standby');
  assert.match(wifi.healthReason, /No internet route/);
  const wwan = candidates.find(edge => edge.iface === 'wwan0');
  assert.equal(wwan.health, 'down');
});

test('missing snapshot data is reported as not available, never zeroed', () => {
  const topo = D.deriveTopology({});
  const host = topo.nodes.find(node => node.id === 'host');
  assert.equal(host.detail.Address, 'not reported');
  assert.equal(topo.edges.length, 0);
  const uplink = topo.nodes.find(node => node.group === 'uplink');
  assert.ok(uplink);
  assert.equal(uplink.sublabel, 'not available');
  assert.match(uplink.reason, /does not report an uplink/);
});

test('a link with no identifiable client ends at a node that says so', () => {
  const topo = D.deriveTopology({
    network: { links: [{ interface: 'wlan0', kind: 'wifi', state: 'idle',
      detail: 'wlan0: Wi-Fi link', reachable: false }] },
  });
  const edge = topo.edges[0];
  assert.equal(edge.target, 'client:unidentified');
  assert.equal(edge.health, 'degraded');
  const node = topo.nodes.find(item => item.id === 'client:unidentified');
  assert.match(node.detail.Device, /does not identify/);
});

test('layout puts the host in the centre and groups clients and uplinks', () => {
  const topo = D.deriveTopology(SNAPSHOT);
  const layout = D.layoutGraph(topo, 1000, 600);
  assert.equal(layout.positions.host.x, 500);
  assert.equal(layout.positions.host.y, 300);
  for (const node of topo.nodes.filter(item => item.group === 'client')) {
    assert.ok(layout.positions[node.id].x < 500);
  }
  for (const node of topo.nodes.filter(item => item.group === 'uplink')) {
    assert.ok(layout.positions[node.id].x > 500);
  }
  const again = D.layoutGraph(topo, 1000, 600);
  assert.deepEqual(again.positions, layout.positions);
});

test('edgePath and sparklinePath produce drawable paths', () => {
  const path = D.edgePath({ x: 0, y: 0 }, { x: 10, y: 10 });
  assert.match(path, /^M 0 0 C /);
  assert.equal(D.sparklinePath([], 100, 30), '');
  assert.equal(D.sparklinePath([5], 100, 30), '');
  const spark = D.sparklinePath([0, 5, 10], 100, 40);
  assert.match(spark, /^M 0\.0 40\.0 L 50\.0 20\.0 L 100\.0 0\.0$/);
});

test('pingPongOffset stays in [0,1] and clamps junk', () => {
  assert.equal(D.pingPongOffset(0), 0);
  assert.equal(D.pingPongOffset(0.5), 1);
  assert.equal(D.pingPongOffset(1), 0);
  assert.equal(D.pingPongOffset(-1), 0);
  assert.equal(D.pingPongOffset('nonsense'), 0);
});

test('snapshotEvents reports only changes that are in the snapshots', () => {
  assert.deepEqual(D.snapshotEvents(null, SNAPSHOT, 1), []);
  const after = JSON.parse(JSON.stringify(SNAPSHOT));
  after.stream.active = false;
  after.stream.session = null;
  after.network.links[0].state = 'unavailable';
  after.uplinks.active = 'wlan1';
  after.remote.clients[0].connected = false;

  const events = D.snapshotEvents(SNAPSHOT, after, 1234);
  const messages = events.map(event => event.message).join(' | ');
  assert.match(messages, /Stream ended/);
  assert.match(messages, /usb0: in-use → unavailable/);
  assert.match(messages, /Uplink moved to wlan1/);
  assert.match(messages, /Panel client disconnected: panel-1/);
  events.forEach(event => assert.equal(event.ts, 1234));
});

test('timeline append keeps the newest entries and a bounded length', () => {
  const history = Array.from({ length: 5 }, (_, index) => ({ ts: index }));
  const result = D.appendTimeline(history, [{ ts: 99 }], 3);
  assert.deepEqual(result.map(item => item.ts), [3, 4, 99]);
  assert.deepEqual(D.appendTimeline(null, null, 3), []);
});
