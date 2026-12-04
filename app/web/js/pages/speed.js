/* Sunbeam web client — Speed test card.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    // ---- Speed test -----------------------------------------------------------
    // Ten seconds down, ten seconds up, sampled continuously. Every element occupies its
    // space in every state, so starting or finishing a test never moves the card.

    speedTestSeconds: 10,

    speedUi: {
      phase: 'idle',          // idle | download | upload | done | error | cancelled
      down: [],               // {t, mbps} samples for the current run
      up: [],
      started: 0,
      abort: null,
      xhr: null,
      history: []
    },

    async refreshSpeedAdvice() {
      const el = document.getElementById('speed-advice');
      if (!el) return;
      try {
        const response = await fetch('/api/state');
        const state = await response.json();
        const advice = state && state.speed && state.speed.advice;
        if (!advice || !advice.bitrate_kbps) { el.hidden = true; return; }
        el.hidden = false;
        el.textContent = `Measured ${advice.measured_mbps} Mbps → Sunshine `
          + `${Math.round(advice.bitrate_kbps / 1000)} Mbps at ${advice.resolution}`
          + ` · ${advice.fps} fps (ceiling ${advice.cap_mbps} Mbps)`;
      } catch (_) {
        el.hidden = true;
      }
    },

    initSpeedCard() {
      this.refreshSpeedAdvice();
      this.loadSpeedHistory();
      // A returning user should see the last measurement, not an empty card. This is the
      // only place that restores it now: a cancelled test must not, because it would
      // look like the run that just stopped had produced those numbers.
      if (this.speedUi.history.length) {
        this.restoreLastSpeedResult();
      } else {
        this.renderSpeedIdle();
      }
      this.renderSpeedHistory();
    },

    setSpeedPhase(phase, label, remaining) {
      this.speedUi.phase = phase;
      const phaseEl = document.getElementById('speed-phase');
      const remEl = document.getElementById('speed-remaining');
      if (phaseEl) phaseEl.textContent = label;
      if (remEl) remEl.textContent = remaining || '';
    },

    setSpeedProgress(fraction) {
      const fill = document.getElementById('speed-progress-fill');
      if (fill) fill.style.width = `${Math.max(0, Math.min(1, fraction)) * 100}%`;
    },

    setSpeedValues(down, up) {
      const dEl = document.getElementById('speed-value-down');
      const uEl = document.getElementById('speed-value-up');
      const dUnit = document.getElementById('speed-unit-down');
      const uUnit = document.getElementById('speed-unit-up');
      if (dEl) dEl.textContent = down === null || down === undefined ? '—' : this.formatSpeed(down);
      if (uEl) uEl.textContent = up === null || up === undefined ? '—' : this.formatSpeed(up);
      // The unit follows the magnitude; a gigabit link must not read "11230 Mbps".
      if (dUnit) dUnit.textContent = down === null || down === undefined ? 'Mbps' : this.speedUnit(down);
      if (uUnit) uUnit.textContent = up === null || up === undefined ? 'Mbps' : this.speedUnit(up);
    },

    setSpeedNote(text, isError) {
      const note = document.getElementById('speed-note');
      if (!note) return;
      note.textContent = text || '';
      note.classList.toggle('error', !!isError);
    },

    setSpeedTile(id, text, tone) {
      const el = document.getElementById(`speed-tile-${id}`);
      if (!el) return;
      el.textContent = text;
      el.className = `speed-tile-value${tone ? ' ' + tone : ''}`;
    },

    formatSpeed(mbps) {
      if (!Number.isFinite(mbps)) return '—';
      if (mbps >= 1000) return (mbps / 1000).toFixed(2);
      if (mbps >= 100) return mbps.toFixed(0);
      if (mbps >= 10) return mbps.toFixed(1);
      return mbps.toFixed(2);
    },

    // Speed unit follows the magnitude, same as the rest of the app's rate formatting.
    speedUnit(mbps) {
      return Number.isFinite(mbps) && mbps >= 1000 ? 'Gbps' : 'Mbps';
    },

    renderSpeedIdle() {
      this.setSpeedPhase('idle', 'Idle', '');
      this.setSpeedProgress(0);
      this.setSpeedValues(null, null);
      this.setSpeedTile('latency', '—', 'faint');
      this.setSpeedTile('loaded', '—', 'faint');
      this.setSpeedTile('jitter', '—', 'faint');
      this.setSpeedTile('loss', '—', 'faint');
      this.setSpeedNote('Ten seconds each way. Run a test to measure this link.');
      this.drawSpeedGraph();
      this.drawSpeedTrend();
    },

    restoreLastSpeedResult() {
      const last = this.speedUi.history[this.speedUi.history.length - 1];
      if (!last) {
        this.setSpeedValues(null, null);
        this.setSpeedTile('latency', '—', 'faint');
        this.setSpeedTile('loaded', '—', 'faint');
        this.setSpeedTile('jitter', '—', 'faint');
        this.setSpeedTile('loss', '—', 'faint');
        return;
      }
      this.setSpeedValues(last.down, last.up);
      this.setSpeedTile('latency', Number.isFinite(last.latency) && last.latency !== null
        ? `${last.latency.toFixed(1)} ms` : 'n/a', 'faint');
      this.setSpeedTile('loaded', 'n/a', 'faint');
      this.setSpeedTile('jitter', 'n/a', 'faint');
      this.setSpeedTile('loss', 'n/a', 'faint');
    },

    resetSpeedButton() {
      const btn = document.getElementById('btn-speed-test');
      if (!btn) return;
      btn.textContent = 'Run';
      btn.classList.remove('btn-cancel');
      btn.disabled = false;
    },

    async startSpeedTest() {
      if (this.speedUi.phase === 'download' || this.speedUi.phase === 'upload') {
        this.cancelSpeedTest();
        return;
      }
      await this.runSpeedTest();
    },

    cancelSpeedTest() {
      const ui = this.speedUi;
      if (ui.abort) { try { ui.abort.abort(); } catch (e) {} }
      if (ui.xhr) { try { ui.xhr.abort(); } catch (e) {} }
      ui.cancelled = true;
      // Partial samples are thrown away, so the card must not keep showing them.
      ui.down = [];
      ui.up = [];
      this.setSpeedPhase('cancelled', 'Cancelled', '');
      this.setSpeedProgress(0);
      // A cancelled test measured nothing. Putting the previous result back reads as if
      // this run produced it; the history below still holds the old figure.
      this.setSpeedValues(null, null);
      this.setSpeedTile('latency', 'n/a', 'faint');
      this.setSpeedTile('loaded', 'n/a', 'faint');
      this.setSpeedTile('jitter', 'n/a', 'faint');
      this.setSpeedTile('loss', 'n/a', 'faint');
      this.drawSpeedGraph();
      this.setSpeedNote('Cancelled — nothing was measured.');
      this.resetSpeedButton();
    },

    async fetchLinkInfo() {
      try {
        const res = await fetch('/api/link', {
          headers: { 'Authorization': `Bearer ${this.token}` },
          cache: 'no-store'
        });
        if (res.ok) return await res.json();
      } catch (e) {
        // Link detail is decoration; the measurement does not depend on it.
      }
      return null;
    },

    pushSpeedSample(dir, mbps) {
      const ui = this.speedUi;
      const list = dir === 'down' ? ui.down : ui.up;
      list.push({ t: performance.now() - ui.started, mbps });
      if (list.length % 2 === 0) this.drawSpeedGraph();
    },

    async runSpeedTest() {
      const ui = this.speedUi;
      if (ui.phase === 'download' || ui.phase === 'upload') return;

      ui.cancelled = false;
      ui.down = [];
      ui.up = [];
      ui.started = performance.now();
      ui.abort = new AbortController();

      const btn = document.getElementById('btn-speed-test');
      if (btn) {
        btn.textContent = 'Cancel';
        btn.classList.add('btn-cancel');
      }

      this.setSpeedValues(null, null);
      this.setSpeedTile('latency', '…', 'faint');
      this.setSpeedTile('loaded', '…', 'faint');
      this.setSpeedTile('jitter', '…', 'faint');
      this.setSpeedTile('loss', '…', 'faint');
      this.setSpeedNote('Measuring…');
      const empty = document.getElementById('speed-graph-empty');
      if (empty) empty.classList.add('hidden');

      const seconds = this.speedTestSeconds;
      const startedAt = Date.now();
      // Declared here so the finally block can stop them. Cancelling aborts a streaming
      // read, which throws past every clearInterval on the success path and left both
      // timers running: one pinging the link forever, one advancing the bar.
      let progressTimer = null;
      let loadedTimer = null;

      try {
        // 1. Idle latency, before anything saturates the link.
        this.setSpeedPhase('download', 'Idle latency', '');
        this.setSpeedProgress(0);
        const idle = await this.measureLatency(5, ui.abort.signal);
        if (ui.cancelled) return;
        if (idle.samples.length) {
          this.setSpeedTile('latency', `${idle.best.toFixed(1)} ms`);
          this.setSpeedTile('jitter', `${idle.jitter.toFixed(1)} ms`);
          this.setSpeedTile('loss', `${idle.loss.toFixed(0)}%`,
            idle.loss > 0 ? 'warn' : 'good');
        }

        // 2. Download, sustained for the window, with latency pings under load.
        const link = await this.fetchLinkInfo();
        const loadedPings = [];
        let loadedTimer = null;
        let downloadBytes = 0;
        let phaseStart = performance.now();

        const loadProbe = async () => {
          if (ui.cancelled) return;
          const start = performance.now();
          try {
            await fetch('/api/speed/ping', {
              headers: { 'Authorization': `Bearer ${this.token}` },
              signal: ui.abort.signal,
              cache: 'no-store'
            });
            loadedPings.push(performance.now() - start);
          } catch (e) {
            // A failed ping is data too: it counts against the loss figure while loaded.
            loadedPings.push(null);
          }
        };

        const tickProgress = () => {
          const elapsed = (performance.now() - ui.started) / 1000;
          const total = seconds * 2;
          this.setSpeedProgress(elapsed / total);
        };
        progressTimer = setInterval(tickProgress, 200);

        let lastSampleAt = 0;
        let lastBytes = 0;
        const downloadLoop = async () => {
          let n = 0;
          for (;;) {
            const elapsed = (performance.now() - phaseStart) / 1000;
            if (elapsed >= seconds || ui.cancelled) break;
            this.setSpeedPhase('download', 'Download',
              `${Math.max(0, seconds - elapsed).toFixed(1)} s left`);
            const res = await fetch(`/api/speed/down?bytes=16000000&n=${n++}`, {
              headers: { 'Authorization': `Bearer ${this.token}` },
              signal: ui.abort.signal,
              cache: 'no-store'
            });
            if (!res.ok) throw new Error(`Download failed: HTTP ${res.status}`);
            if (!res.body || !res.body.getReader) {
              const blob = await res.blob();
              downloadBytes += blob.size;
              continue;
            }
            const reader = res.body.getReader();
            for (;;) {
              const { done, value } = await reader.read();
              if (done) break;
              downloadBytes += value.length;
              const now = performance.now();
              if (now - lastSampleAt >= 100) {
                const delta = (downloadBytes - lastBytes) * 8 / ((now - lastSampleAt) / 1000) / 1e6;
                this.pushSpeedSample('down', delta);
                this.setSpeedValues(downloadBytes * 8 / ((now - phaseStart) / 1000) / 1e6, null);
                lastSampleAt = now;
                lastBytes = downloadBytes;
              }
            }
          }
        };

        loadedTimer = setInterval(loadProbe, 500);
        await downloadLoop();
        clearInterval(loadedTimer);
        loadedTimer = null;
        if (ui.cancelled) { clearInterval(progressTimer); return; }

        const downSeconds = (performance.now() - phaseStart) / 1000;
        const downAvg = downloadBytes * 8 / (downSeconds * 1e6);

        // 3. Upload, same window.
        phaseStart = performance.now();
        lastSampleAt = 0;
        lastBytes = 0;
        let uploadBytes = 0;
        const chunk = this.randomBytes(4_000_000);

        while ((performance.now() - phaseStart) / 1000 < seconds && !ui.cancelled) {
          const elapsed = (performance.now() - phaseStart) / 1000;
          this.setSpeedPhase('upload', 'Upload',
            `${Math.max(0, seconds - elapsed).toFixed(1)} s left`);
          await new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            ui.xhr = xhr;
            const sentBefore = uploadBytes;
            xhr.open('POST', '/api/speed/up');
            xhr.setRequestHeader('Authorization', `Bearer ${this.token}`);
            xhr.upload.onprogress = event => {
              const now = performance.now();
              if (now - lastSampleAt >= 100) {
                const delta = (sentBefore + event.loaded - lastBytes) * 8
                  / ((now - lastSampleAt) / 1000) / 1e6;
                this.pushSpeedSample('up', Math.max(0, delta));
                // Keep the finished download figure in view while upload runs.
                this.setSpeedValues(downAvg,
                  (sentBefore + event.loaded) * 8 / ((now - phaseStart) / 1000) / 1e6);
                lastSampleAt = now;
                lastBytes = sentBefore + event.loaded;
              }
            };
            xhr.onload = () => (xhr.status === 200 ? resolve() : reject(new Error(`Upload failed: HTTP ${xhr.status}`)));
            xhr.onerror = () => reject(new Error('Upload failed'));
            xhr.onabort = () => resolve();
            try { xhr.send(chunk); } catch (e) { reject(e); }
          });
          uploadBytes += chunk.length;
        }
        clearInterval(progressTimer);
        progressTimer = null;
        if (ui.cancelled) return;

        const upSeconds = (performance.now() - phaseStart) / 1000;
        const upAvg = uploadBytes * 8 / (upSeconds * 1e6);

        // 4. Summarise. Only measured values are shown; anything else says why.
        const downStats = this.summariseSamples(ui.down);
        const upStats = this.summariseSamples(ui.up);
        const loadedValid = loadedPings.filter(v => v !== null);
        const loadedAvg = loadedValid.length
          ? loadedValid.reduce((a, b) => a + b, 0) / loadedValid.length
          : null;
        const loadedLoss = loadedPings.length
          ? (loadedPings.length - loadedValid.length) / loadedPings.length * 100
          : 0;

        const result = {
          at: startedAt,
          down: downAvg,
          up: upAvg,
          downPeak: downStats.peak,
          upPeak: upStats.peak,
          downMin: downStats.min,
          upMin: upStats.min,
          downStability: downStats.stability,
          upStability: upStats.stability,
          latency: idle.samples.length ? idle.best : null,
          jitter: idle.samples.length ? idle.jitter : null,
          loss: idle.samples.length ? idle.loss : null,
          loaded: loadedAvg,
          loadedLoss,
          bytes: downloadBytes + uploadBytes,
          seconds: downSeconds + upSeconds,
          link: link || null
        };

        this.renderSpeedResult(result);
        this.addSpeedHistory(result);
        this.setSpeedPhase('done', 'Done', '');
        this.setSpeedProgress(1);
        this.setSpeedNote(link && link.summary
          ? `${link.summary} · measured over ${result.seconds.toFixed(1)} s`
          : `Measured over ${result.seconds.toFixed(1)} s`);

        try {
          await this.postCommand('speed.report', {
            down_mbps: parseFloat(downAvg.toFixed(2)),
            up_mbps: parseFloat(upAvg.toFixed(2)),
            latency_ms: result.latency === null ? null : parseFloat(result.latency.toFixed(2)),
            jitter_ms: result.jitter === null ? null : parseFloat(result.jitter.toFixed(2)),
            at: result.at / 1000
          });
        } catch (e) {
          console.error('Could not report results:', e);
        }
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error('Speed test error:', err);
        this.setSpeedPhase('error', 'Failed', '');
        this.setSpeedProgress(0);
        this.setSpeedNote(err.message || 'Speed test failed', true);
      } finally {
        // Whatever path got us here, the timers stop here.
        if (progressTimer !== null) clearInterval(progressTimer);
        if (loadedTimer !== null) clearInterval(loadedTimer);
        if (this.speedUi.phase !== 'cancelled') this.resetSpeedButton();
        this.drawSpeedGraph();
      }
    },

    // Mean, extremes and stability from the sample series. Samples under 15 ms of transfer
    // are noise from request boundaries, not throughput, so they are excluded from the minimum.
    summariseSamples(samples) {
      const values = samples.map(s => s.mbps).filter(v => Number.isFinite(v) && v > 0);
      if (!values.length) return { peak: null, min: null, stability: null };
      const mean = values.reduce((a, b) => a + b, 0) / values.length;
      const variance = values.reduce((a, b) => a + (b - mean) ** 2, 0) / values.length;
      const sd = Math.sqrt(variance);
      const meaningful = values.filter(v => v > mean * 0.05);
      return {
        peak: Math.max(...values),
        min: meaningful.length ? Math.min(...meaningful) : Math.min(...values),
        stability: Math.max(0, Math.min(100, 100 * (1 - sd / (mean || 1))))
      };
    },

    async measureLatency(count, signal) {
      // Sequential on purpose. A concurrent burst was tried and made things worse:
      // this link moves 16 KB per USB transfer, so parallel probes queue behind
      // each other and the "fastest" sample is already saturated. Sampling one at
      // a time keeps queueing out of it; the minimum is reported as latency because
      // the mean carries the browser's fixed per-request scheduling overhead, while
      // the mean is kept for jitter.
      const samples = [];
      const serverTimes = [];
      let failed = 0;
      const attempts = Math.max(1, count);
      for (let i = 0; i < attempts; i++) {
        const start = performance.now();
        try {
          const res = await fetch('/api/speed/ping', {
            headers: { 'Authorization': `Bearer ${this.token}` },
            signal,
            cache: 'no-store'
          });
          const elapsed = performance.now() - start;
          samples.push(elapsed);
          // Server timestamps let us separate its own processing from the wire.
          const body = await res.json().catch(() => null);
          if (body && typeof body.received === 'number' && typeof body.at === 'number') {
            serverTimes.push((body.at - body.received) * 1000);
          }
        } catch (e) {
          if (signal && signal.aborted) throw e;
          failed++;
        }
      }
      const avg = samples.length ? samples.reduce((a, b) => a + b, 0) / samples.length : 0;
      const best = samples.length ? Math.min(...samples) : 0;
      const serverProc = serverTimes.length
        ? serverTimes.reduce((a, b) => a + b, 0) / serverTimes.length
        : null;
      const jitter = samples.length
        ? samples.reduce((sum, v) => sum + Math.abs(v - avg), 0) / samples.length
        : 0;
      return {
        samples,
        avg,
        best,
        jitter,
        serverProc,
        loss: (failed / attempts) * 100
      };
    },

    renderSpeedResult(result) {
      this.setSpeedValues(result.down, result.up);
      this.setSpeedTile('latency', result.latency === null ? 'n/a' : `${result.latency.toFixed(1)} ms`,
        result.latency === null ? 'faint' : undefined);
      this.setSpeedTile('loaded', result.loaded === null ? 'n/a' : `${result.loaded.toFixed(1)} ms`,
        result.loaded === null ? 'faint' : (result.loaded > (result.latency || 0) * 3 ? 'warn' : undefined));
      this.setSpeedTile('jitter', result.jitter === null ? 'n/a' : `${result.jitter.toFixed(1)} ms`,
        result.jitter === null ? 'faint' : (result.jitter > 30 ? 'warn' : undefined));
      this.setSpeedTile('loss', result.loss === null ? 'n/a' : `${result.loss.toFixed(0)}%`,
        result.loss === null ? 'faint' : (result.loss > 0 ? 'warn' : 'good'));

      const set = (id, text) => {
        const el = document.getElementById(id);
        if (el) el.textContent = text;
      };
      set('speed-detail-peak',
        `${this.formatSpeed(result.downPeak)} ↓ / ${this.formatSpeed(result.upPeak)} ↑`);
      set('speed-detail-min',
        `${this.formatSpeed(result.downMin)} ↓ / ${this.formatSpeed(result.upMin)} ↑`);
      set('speed-detail-stability',
        `${result.downStability === null ? '—' : result.downStability.toFixed(0) + '%'} ↓ / ${result.upStability === null ? '—' : result.upStability.toFixed(0) + '%'} ↑`);
      set('speed-detail-bytes', this.formatBytes(result.bytes));
      const link = result.link || {};
      set('speed-detail-link', link.name || 'Not identified');
      set('speed-detail-iface', link.interface || '—');
      set('speed-detail-linkspeed', link.link_speed_mbps ? `${link.link_speed_mbps} Mbps` : 'Not reported by the driver');
      set('speed-detail-wifi',
        link.wifi ? `${link.wifi.band || '?'} · ch ${link.wifi.channel || '?'} · ${link.wifi.signal_dbm ? link.wifi.signal_dbm + ' dBm' : 'signal n/a'}`
          : 'Not on Wi-Fi');
      set('speed-detail-when', new Date(result.at).toLocaleString());
    },

    formatBytes(bytes) {
      if (!Number.isFinite(bytes) || bytes <= 0) return '—';
      if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
      if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
      return `${Math.round(bytes / 1e3)} kB`;
    },

    // ---- Graph ---------------------------------------------------------------

    clearCanvas(canvas) {
      const ratio = window.devicePixelRatio || 1;
      const width = canvas.clientWidth || 400;
      const height = canvas.clientHeight || 80;
      // Match the bitmap to the layout box, otherwise the CSS-stretched default 300x150 blurs.
      if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
      }
      const ctx = canvas.getContext('2d');
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, width, height);
    },

    drawSpeedGraph() {
      const canvas = document.getElementById('speed-graph');
      if (!canvas) return;
      const ui = this.speedUi;
      const empty = document.getElementById('speed-graph-empty');
      if (!ui.down.length && !ui.up.length) {
        // Nothing measured yet: an empty grid with a "1 Mbps" axis reads as a broken chart.
        this.clearCanvas(canvas);
        if (empty) empty.classList.remove('hidden');
        return;
      }
      const totalSeconds = this.speedTestSeconds * 2;
      this.paintSeries(canvas, [
        { points: ui.down, color: 'var(--accent)' },
        { points: ui.up, color: 'var(--good)' }
      ], totalSeconds);
      if (empty) empty.classList.add('hidden');
    },

    paintSeries(canvas, seriesList, totalSeconds) {
      const ratio = window.devicePixelRatio || 1;
      const width = canvas.clientWidth || 400;
      const height = canvas.clientHeight || 88;
      if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
      }
      const ctx = canvas.getContext('2d');
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const style = getComputedStyle(document.documentElement);
      const gridColor = style.getPropertyValue('--border').trim() || '#444';
      const dimColor = style.getPropertyValue('--text-faint').trim() || '#888';

      const padTop = 6;
      const padBottom = 4;
      const plotHeight = height - padTop - padBottom;

      const all = seriesList.flatMap(s => s.points.map(p => p.mbps)).filter(v => Number.isFinite(v));
      const peak = Math.max(1, ...all);

      // Horizontal guides, same muted border colour the rest of the app uses.
      ctx.strokeStyle = gridColor;
      ctx.lineWidth = 1;
      for (let i = 1; i <= 2; i++) {
        const y = padTop + (plotHeight * i) / 3;
        ctx.beginPath();
        ctx.moveTo(0, y + 0.5);
        ctx.lineTo(width, y + 0.5);
        ctx.stroke();
      }

      seriesList.forEach(series => {
        if (!series.points.length) return;
        if (series.points.length === 1) {
          // One run has no line to draw; a dot still shows where it sits.
          const point = series.points[0];
          const x = Math.min(width, (point.t / 1000 / totalSeconds) * width);
          const y = padTop + plotHeight - Math.min(1, point.mbps / peak) * plotHeight;
          ctx.fillStyle = series.color;
          ctx.beginPath();
          ctx.arc(Math.max(3, Math.min(width - 3, x)), y, 3, 0, Math.PI * 2);
          ctx.fill();
          return;
        }
        ctx.beginPath();
        series.points.forEach((point, index) => {
          const x = Math.min(width, (point.t / 1000 / totalSeconds) * width);
          const y = padTop + plotHeight - Math.min(1, point.mbps / peak) * plotHeight;
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = series.color;
        ctx.lineWidth = 2;
        ctx.lineJoin = 'round';
        ctx.stroke();
      });

      // Scale marker so the line has meaning.
      ctx.fillStyle = dimColor;
      ctx.font = '10px system-ui, sans-serif';
      ctx.fillText(`${this.formatSpeed(peak)} ${this.speedUnit(peak)}`, 2, padTop + 8);
    },

    // ---- History -------------------------------------------------------------

    loadSpeedHistory() {
      try {
        const raw = localStorage.getItem('ib_speed_history');
        const parsed = raw ? JSON.parse(raw) : [];
        this.speedUi.history = Array.isArray(parsed) ? parsed.slice(-20) : [];
      } catch (e) {
        this.speedUi.history = [];
      }
    },

    addSpeedHistory(result) {
      const entry = {
        at: result.at,
        down: result.down,
        up: result.up,
        latency: result.latency,
        link: result.link ? result.link.name : '',
        interface: result.link ? result.link.interface : ''
      };
      const history = [...this.speedUi.history, entry].slice(-20);
      this.speedUi.history = history;
      try { localStorage.setItem('ib_speed_history', JSON.stringify(history)); } catch (e) {}
      this.renderSpeedHistory();
    },

    renderSpeedHistory() {
      const list = document.getElementById('speed-history-list');
      const empty = document.getElementById('speed-trend-empty');
      const history = this.speedUi.history;
      if (empty) empty.classList.toggle('hidden', history.length > 0);

      if (list) {
        list.innerHTML = history.slice().reverse().map(item => {
          const when = new Date(item.at).toLocaleString();
          return `<li class="speed-history-item">
            <span class="speed-history-link">${this.escapeHtml(item.link || '—')}</span>
            <b>${this.formatSpeed(item.down)} ↓</b>
            <b>${this.formatSpeed(item.up)} ↑</b>
            <span>${this.escapeHtml(when)}</span>
          </li>`;
        }).join('');
      }
      this.drawSpeedTrend();
    },

    drawSpeedTrend() {
      const canvas = document.getElementById('speed-trend');
      if (!canvas) return;
      const history = this.speedUi.history.slice(-20);
      if (!history.length) {
        this.clearCanvas(canvas);
        return;
      }
      const points = history.map((item, index) => ({
        t: index,
        down: Number.isFinite(item.down) ? item.down : 0,
        up: Number.isFinite(item.up) ? item.up : 0
      }));
      const maxIndex = Math.max(1, points.length - 1);
      const style = getComputedStyle(document.documentElement);
      const down = points.map(p => ({ t: (p.t / maxIndex) * 1000, mbps: p.down }));
      const up = points.map(p => ({ t: (p.t / maxIndex) * 1000, mbps: p.up }));
      this.paintSeries(canvas, [
        { points: down, color: style.getPropertyValue('--accent').trim() || '#4da6ff' },
        { points: up, color: style.getPropertyValue('--good').trim() || '#4caf50' }
      ], 1);
    },

    randomBytes(size) {
      // crypto.getRandomValues rejects any request over 64 KiB, so fill in chunks.
      const out = new Uint8Array(size);
      const chunk = 65536;
      for (let offset = 0; offset < size; offset += chunk) {
        crypto.getRandomValues(out.subarray(offset, Math.min(offset + chunk, size)));
      }
      return out;
    }
  });
})(window);
