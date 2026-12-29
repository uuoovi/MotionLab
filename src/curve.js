'use strict';
(() => {
  const { $, clamp, ms, time } = ML;
  function sampleSize(size) {
    const gcd = (x, y) => (y === 0 ? x : gcd(y, x % y));
    const units = gcd(size.width, size.height);
    const w = size.width / units,
      h = size.height / units;
    const k = clamp(Math.floor(384 / Math.max(w, h)), 1, units);
    return { width: w * k, height: h * k };
  }

  // A separate pair of native decoders leaves the user's playheads and frozen
  // captures untouched. Failed points remain missing rather than becoming zeros.
  async function scan(job, files, refresh) {
    const signal = job.controller.signal;
    const both = await Promise.allSettled(files.map((file) => ML.prepareMedia(file, signal)));
    try {
      const failure = both.find((r) => r.status === 'rejected');
      if (failure) throw failure.reason;
      const media = both.map((r) => r.value);
      const [a, b] = media.map((m) => m.video);
      for (let i = 0; i < job.count; i++) {
        signal.throwIfAborted();
        const pos = Math.min(
          job.end,
          ms(job.start + (i * (job.end + 0.001 - job.start)) / (job.count - 1))
        );
        const point = { pos, value: null };
        try {
          const results = await Promise.all(
            media.map((m, k) =>
              ML.waitFrame(m.video, ms(pos + k * job.offset), m.probe, () => signal.aborted)
            )
          );
          if (signal.aborted) return;
          const common = ML.commonSize(ML.dimensions(a), ML.dimensions(b));
          if (
            results.every(Boolean) &&
            common &&
            common.width * job.size.height === common.height * job.size.width &&
            common.width >= job.size.width
          ) {
            // Take the identical RGB path used by live captures before downscaling.
            ML.paint(a, media[0].prepared);
            ML.paint(b, media[1].prepared);
            point.value = ML.compareFrames(media[0].prepared, media[1].prepared, job.size).mae;
          }
        } catch {
          signal.throwIfAborted();
          if (media.some((m) => m.video.error)) throw new Error('采样时遇到损坏的视频，已停止。');
        }
        if (point.value === null) job.gaps++;
        else if (!job.peak || point.value > job.peak.value) job.peak = point;
        job.points.push(point);
        refresh(job);
      }
    } finally {
      for (const r of both) if (r.status === 'fulfilled') ML.disposeMedia(r.value);
    }
  }

  function createCurve(transport, locate) {
    const panel = $('curve-panel'),
      button = $('curve'),
      graph = $('curve-graph');
    const ctx = graph.getContext('2d');
    let job = null,
      hover = null,
      locked = false;
    const { a, b } = transport;
    function identify() {
      return transport.linked ? [a.source.id, b.source.id, transport.delta].join(':') : '';
    }
    function nearest() {
      if (!job) return 0;
      return clamp(
        Math.round(((a.time - job.start) / (job.end - job.start)) * (job.count - 1)),
        0,
        job.count - 1
      );
    }
    function paint() {
      if (!job || panel.hidden) return;
      const dpr = window.devicePixelRatio || 1;
      const w = graph.clientWidth,
        h = graph.clientHeight;
      if (!w || !h) return;
      const width = Math.round(w * dpr),
        height = Math.round(h * dpr);
      if (graph.width !== width || graph.height !== height) {
        graph.width = width;
        graph.height = height;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const max = Math.max(1, Math.ceil(job.peak?.value || 0));
      const x = (i) => 5 + (i * (w - 10)) / (job.count - 1);
      const y = (val) => h - 6 - (val / max) * (h - 13);
      for (const f of [0, 0.5, 1]) {
        ctx.fillStyle = '#363a43';
        ctx.fillRect(0, Math.round(y(max * f)), w, 1);
      }
      const fill = ctx.createLinearGradient(0, 0, 0, h);
      fill.addColorStop(0, 'rgba(188,244,116,.36)');
      fill.addColorStop(1, 'rgba(188,244,116,.035)');
      const line = (segment) => {
        if (!segment.length) return;
        const first = segment[0],
          last = segment[segment.length - 1];
        ctx.beginPath();
        for (const p of segment) ctx.lineTo(x(p.i), y(p.value));
        ctx.strokeStyle = '#baf36e';
        ctx.lineJoin = 'round';
        ctx.lineWidth = 1.7;
        ctx.stroke();
        ctx.lineTo(x(last.i), y(0));
        ctx.lineTo(x(first.i), y(0));
        ctx.closePath();
        ctx.fillStyle = fill;
        ctx.fill();
      };
      const section = [];
      for (const [i, p] of job.points.entries()) {
        if (p.value === null) {
          line(section);
          section.length = 0;
          continue;
        }
        section.push({ i, value: p.value });
      }
      line(section);
      const hoverIndex = hover ?? nearest();
      for (const [i, p] of job.points.entries()) {
        if (p.value === null) continue;
        ctx.fillStyle = i === hoverIndex ? '#f7fcf1' : '#bef983';
        ctx.beginPath();
        ctx.arc(x(i), y(p.value), i === hoverIndex ? 3.6 : 1.7, 0, 2 * Math.PI);
        ctx.fill();
      }
      const current = x(clamp((a.time - job.start) / (job.end - job.start), 0, 1) * (job.count - 1));
      ctx.fillStyle = '#b4a5ff';
      ctx.fillRect(current - 1, 0, 2, h);
      if (hover !== null) {
        ctx.fillStyle = '#ffffff78';
        ctx.fillRect(x(hover), 0, 1, h);
      }
      const point = job.points[hoverIndex];
      const display = point
        ? (hover === null ? '最近采样点' : '所指采样点') +
          '　A ' +
          time(point.pos) +
          '　' +
          (point.value === null ? '未比较' : point.value.toFixed(3) + ' / 255')
        : '正在采样…';
      $('curve-value').textContent = display;
      $('curve-max').textContent = max;
      graph.setAttribute('aria-valuetext', display);
      graph.setAttribute('aria-valuenow', hoverIndex);
    }
    function refresh(current) {
      if (current !== job) return;
      const { size, count, points, gaps, peak } = job;
      $('curve-status').textContent =
        job.failure ||
        (points.length < count
          ? '正在采样 ' + points.length + ' / ' + count
          : '已采样 ' + (points.length - gaps) + ' 点' + (gaps ? ' · 跳过 ' + gaps + ' 点' : ''));
      $('curve-size').textContent =
        size.width +
        ' × ' +
        size.height +
        ' · 约每 ' +
        ((job.end - job.start) / (count - 1)).toFixed(3) +
        ' 秒';
      $('curve-peak').disabled = locked || !peak || points.length !== count || peak.value <= 0;
      $('curve-peak').textContent =
        peak && points.length === count
          ? '跳到采样峰值 ' + peak.value.toFixed(3) + ' ↗'
          : '定位采样峰值';
      $('curve-peak').title =
        peak && peak.value > 0 ? '定位至采样峰值 A ' + time(peak.pos) : '暂无非零采样点';
      $('curve-close').title = points.length < count ? '停止采样并收起' : '收起曲线';
      paint();
    }
    function close() {
      job?.controller.abort();
      job = null;
      hover = null;
      panel.hidden = true;
      button.setAttribute('aria-pressed', 'false');
    }
    function update(blocked, canNavigate) {
      if (job && (identify() !== job.key || transport.tracks.some((t) => t.loading || t.video?.error)))
        close();
      const [start, end] = transport.common;
      const reason = blocked || (end <= start ? '共同区间过短，请重新对齐。' : '');
      button.title = job ? '收起差异曲线' : reason || '在共同区间等距采样，点击曲线定位';
      button.disabled = !job && !!reason;
      locked = !canNavigate;
      graph.setAttribute('aria-disabled', String(locked));
      if (job) {
        panel.hidden = locked && (!transport.playing || transport.gap) && !transport.busy;
        if (!panel.hidden) refresh(job);
      }
    }
    function activate() {
      if (job) return close();
      if (button.disabled || !transport.linked) return;
      const [start, end] = transport.common;
      const count = Math.min(81, Math.ceil((end - start) * 8) + 1, Math.round((end - start) * 1000) + 1);
      const size = sampleSize(ML.commonSize(a.source, b.source));
      job = {
        controller: new AbortController(),
        points: [],
        peak: null,
        gaps: 0,
        key: identify(),
        size,
        count,
        start,
        end,
        offset: transport.delta,
      };
      const current = job;
      panel.hidden = false;
      graph.setAttribute('aria-valuemax', count - 1);
      button.setAttribute('aria-pressed', 'true');
      $('curve-start').textContent = time(start);
      $('curve-end').textContent = time(end);
      refresh(job);
      scan(job, [a.file, b.file], refresh).catch((e) => {
        if (current === job && !current.controller.signal.aborted) {
          current.failure = e.message || '采样失败，请重新打开曲线。';
          refresh(current);
        }
      });
    }
    function pointAt(e) {
      const r = graph.getBoundingClientRect();
      return clamp(
        Math.round(((e.clientX - r.left - 5) / (r.width - 10)) * (job.count - 1)),
        0,
        job.count - 1
      );
    }
    function go(point) {
      if (!point || point.value === null || locked) return;
      locate(a, point.pos);
    }
    graph.onpointermove = (e) => {
      if (job) {
        hover = pointAt(e);
        paint();
      }
    };
    graph.onpointerleave = () => {
      hover = null;
      paint();
    };
    graph.onclick = (e) => {
      if (job) go(job.points[pointAt(e)]);
    };
    graph.onkeydown = (e) => {
      if (!job || locked) return;
      const move = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity }[e.key];
      if (move === undefined) return;
      e.preventDefault();
      hover = null;
      go(job.points[clamp(nearest() + move, 0, job.points.length - 1)]);
    };
    button.onclick = activate;
    $('curve-peak').onclick = () => go(job?.peak);
    $('curve-close').onclick = close;
    new ResizeObserver(paint).observe(graph);
    return { update, paint, close };
  }
  ML.createCurve = createCurve;
})();
