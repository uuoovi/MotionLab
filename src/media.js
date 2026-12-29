'use strict';
(() => {
  const { $, clamp, ms, raf } = ML;
  const unsupported = '文件损坏或编码不受支持，请重新选择。建议 MP4（H.264）。';
  const invalidTime = '此处未解码出对应帧，请回到有效位置或更换视频。';
  const ceilMs = (n) => Math.ceil(n * 1000 - 1e-6) / 1000;
  const lastMs = (end) => ms(ceilMs(end) - 0.001);
  function release(video) {
    if (!video) return;
    video.onerror = video.onended = video.onresize = video.onloadeddata = null;
    video.pause();
    const url = video.getAttribute('src');
    video.removeAttribute('src');
    video.load();
    video.remove();
    if (url?.startsWith('blob:')) URL.revokeObjectURL(url);
  }
  function disposeMedia(media) {
    release(media?.video);
    media?.probe?.input?.dispose();
    if (media?.prepared) media.prepared.width = 0;
  }

  // A media element's duration includes audio. Measure the actual video track,
  // including edit-list offsets and the last packet readable from this local file.
  async function probeFile(file, signal) {
    if (!file.size) throw new Error('这是空文件，请重新选择。');
    if (!window.Mediabunny) throw new Error('未找到本地媒体组件，请完整解压应用文件夹后重新打开。');
    const { Input, BlobSource, MP4, QTFF, WEBM, MATROSKA, OGG, EncodedPacketSink } = window.Mediabunny;
    const input = new Input({ source: new BlobSource(file), formats: [MP4, QTFF, WEBM, MATROSKA, OGG] });
    const abort = () => input.dispose();
    signal.addEventListener('abort', abort, { once: true });
    try {
      const track = await input.getPrimaryVideoTrack();
      if (!track) throw new Error(unsupported);
      const first = await track.getFirstTimestampOrNull();
      const bound = await track.computeDurationOrNull({ skipLiveWait: true });
      if (!Number.isFinite(first) || !Number.isFinite(bound) || bound < Math.max(0, first))
        throw new Error(unsupported);
      const packets = new EncodedPacketSink(track);
      // A streamed WebM may have no duration on its final block. Expose just
      // that timestamp at the UI's 1 ms precision. Do not infer a frame rate.
      const last = await packets.getPacket(bound + 0.000001, {
        metadataOnly: true,
        skipLiveWait: true,
      });
      const finalPoint =
        last?.duration === 0 && Math.abs(last.timestamp - bound) < 0.000002 ? last.timestamp : null;
      const end = finalPoint === null ? bound : ms(ceilMs(finalPoint) + 0.001);
      if (end <= Math.max(0, first)) throw new Error(unsupported);
      return { input, first: ceilMs(Math.max(first, 0)), end, packets, finalPoint };
    } catch {
      input.dispose();
      throw new Error(unsupported);
    } finally {
      signal.removeEventListener('abort', abort);
    }
  }

  function dimensions(video) {
    const width = video.videoWidth,
      height = video.videoHeight;
    if (!width || !height) throw new Error('没有可显示的视频画面，请选择视频文件。');
    if (width * height > 33554432 || Math.max(width, height) > 16384) {
      throw new Error('视频分辨率过高，请降低分辨率后再试。');
    }
    return { width, height };
  }

  function loadNative(file, signal) {
    const video = document.createElement('video');
    video.preload = 'auto';
    video.muted = video.playsInline = true;
    video.disableRemotePlayback = true;
    return new Promise((resolve, reject) => {
      const done = (ok) => {
        signal.removeEventListener('abort', abort);
        video.onloadeddata = video.onerror = null;
        if (ok) resolve(video);
        else {
          release(video);
          reject(new Error(unsupported));
        }
      };
      const abort = () => done(false);
      signal.addEventListener('abort', abort, { once: true });
      video.onerror = abort;
      video.onloadeddata = () => done(true);
      video.src = URL.createObjectURL(file);
      video.load();
    });
  }

  // A seek can complete with currentTime == target but leave a stale frame in a
  // truncated recording. Compare the decoded timestamp. Some VFR WebM durations
  // are absent or estimated by Chrome, so corroborate ambiguous cases with the
  // presentation timestamp of the packet covering target, never a fixed FPS.
  async function frameCovers(video, target, probe) {
    if (target < probe.first || target >= probe.end) return false;
    const clockMatches = Math.abs(video.currentTime - target) <= 0.002;
    const point = probe.finalPoint != null && target >= probe.finalPoint;
    if (typeof VideoFrame === 'undefined') return clockMatches && !point;
    let frame;
    let stamp, duration;
    try {
      frame = new VideoFrame(video);
      stamp = frame.timestamp / 1e6;
      duration = (frame.duration ?? 0) / 1e6;
    } catch {
      return false;
    } finally {
      frame?.close();
    }
    if (!Number.isFinite(stamp)) return false;
    if (point) return clockMatches && Math.abs(stamp - probe.finalPoint) <= 0.000002;
    if (clockMatches && stamp <= target + 0.002 && target < stamp + duration + 0.002 && duration > 0)
      return true;
    try {
      const packet = await probe.packets.getPacket(target + 0.000001, {
        metadataOnly: true,
        skipLiveWait: true,
      });
      if (!packet) return false;
      if (clockMatches) return Math.abs(packet.timestamp - stamp) <= 0.002;
      // Some browsers cap currentTime at the *start* of the final picture.
      // Accept only the interval proved by the last packet and decoded PTS,
      // never a repeated frame at or past the actual end of the video track.
      return (
        Number.isFinite(video.duration) &&
        Math.abs(video.currentTime - video.duration) <= 0.002 &&
        video.currentTime < target &&
        Math.abs(packet.timestamp - stamp) <= 0.000002 &&
        Math.abs(packet.timestamp + packet.duration - probe.end) <= 0.000002 &&
        target >= packet.timestamp &&
        target < packet.timestamp + packet.duration
      );
    } catch {
      return false;
    }
  }
  async function waitFrame(video, target, probe, cancelled, seek = true) {
    const deadline = performance.now() + 15000;
    if (seek) video.currentTime = target;
    let settled = 0,
      priorLimit = -1;
    while (settled < 2) {
      await raf();
      if (cancelled()) return false;
      if (video.error || performance.now() > deadline) throw new Error(invalidTime);
      if (video.seeking || video.readyState < 2) {
        settled = 0;
        continue;
      }
      // An edit list can put the first video frame after zero. During loading
      // Chromium then extends its seekable time as it encounters later packets.
      // Retry the requested instant only when that limit actually advanced.
      if (
        target > video.currentTime + 0.002 &&
        video.duration > video.currentTime + 0.002 &&
        video.duration > priorLimit + 0.000001
      ) {
        priorLimit = video.duration;
        video.currentTime = target;
        settled = 0;
        continue;
      }
      settled++;
    }
    const covers = await frameCovers(video, target, probe);
    if (cancelled()) return false;
    if (!covers) throw new Error(invalidTime);
    return true;
  }
  function paint(video, canvas) {
    const { width, height } = dimensions(video);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const ctx = canvas.getContext('2d', { alpha: false, willReadFrequently: true });
    if (!ctx) throw new Error('无法分配画布，请尝试较小的文件。');
    ctx.drawImage(video, 0, 0, width, height);
    return { width, height };
  }

  // Stage before committing. In particular, a failed replacement cannot discard
  // either the previous source or the historical PNGs.
  async function prepareMedia(file, signal, requestedTime) {
    const deadline = AbortSignal.timeout(30000);
    const guard = AbortSignal.any([signal, deadline]);
    const media = { file };
    try {
      guard.throwIfAborted();
      const probe = (media.probe = await probeFile(file, guard));
      guard.throwIfAborted();
      const video = (media.video = await loadNative(file, guard));
      dimensions(video);
      const { first, end } = probe;
      const duration = Math.max(end, Number.isFinite(video.duration) ? video.duration : 0);
      if (first > lastMs(end)) throw new Error('未找到可定位的画面，请检查录屏。');
      const target = requestedTime ?? first;
      if (target < first || target >= end) throw new Error('该位置没有可用画面。');
      if (first > 0 && target > first && target >= video.duration) {
        const primed = await waitFrame(video, first, probe, () => guard.aborted);
        if (!primed) throw new Error('读取已取消。');
      }
      const ok = await waitFrame(video, target, probe, () => guard.aborted, target !== 0);
      if (!ok) throw new Error('读取已取消。');
      const prepared = (media.prepared = document.createElement('canvas'));
      const size = paint(video, prepared);
      prepared.getContext('2d').getImageData(0, 0, 1, 1);
      return Object.assign(media, {
        time: target,
        source: {
          id: crypto.randomUUID(),
          name: file.name,
          size: file.size,
          lastModified: file.lastModified,
          ...size,
          first,
          end,
          duration,
        },
      });
    } catch (e) {
      disposeMedia(media);
      if (deadline.aborted) throw new Error('读取超时，请检查文件并重新选择。');
      throw e;
    }
  }

  class Track {
    constructor(key, changed) {
      this.key = key;
      this.changed = changed;
      this.frame = $('frame-' + key);
      this.screen = $('screen-' + key);
      this.picture = $('picture-' + key);
      this.video = this.source = this.file = this.media = null;
      this.time = this.revision = this.run = 0;
      this.error = '';
      this.pending = this.missing = this.loading = this.playing = false;
      this.observer = new ResizeObserver(() => this.fit());
      this.observer.observe(this.screen);
    }
    get duration() {
      return this.source?.duration ?? 0;
    }
    get first() {
      return this.source?.first ?? 0;
    }
    get last() {
      return this.source ? lastMs(this.source.end) : 0;
    }
    get timelineLast() {
      return Math.max(0, lastMs(this.duration));
    }
    contains(t) {
      return !!this.source && t >= this.first && t <= this.last;
    }
    get ready() {
      const v = this.video;
      return (
        !!v &&
        v.paused &&
        !this.playing &&
        !this.pending &&
        !this.loading &&
        !this.missing &&
        !v.error &&
        !v.seeking &&
        v.readyState >= 2 &&
        this.contains(this.time) &&
        this.confirmed?.target === this.time &&
        Math.abs(v.currentTime - this.confirmed.native) <= 0.002 &&
        this.frame.width === v.videoWidth &&
        this.frame.height === v.videoHeight
      );
    }
    // Use the actual presentation timestamp, never an assumed frame rate.
    // A fractional packet start is rounded up to the next addressable millisecond.
    get frameStart() {
      if (!this.ready || typeof VideoFrame === 'undefined') return null;
      if (this.stampRevision === this.revision) return this.stamp;
      let frame;
      try {
        frame = new VideoFrame(this.video);
        const start = ceilMs(frame.timestamp / 1e6);
        this.stamp = this.contains(start) && start <= this.time + 0.002 ? start : null;
        this.stampRevision = this.revision;
        return this.stamp;
      } catch {
        return null;
      } finally {
        frame?.close();
      }
    }
    async load(file) {
      this.task?.abort();
      const task = (this.task = new AbortController());
      this.loading = true;
      this.error = '';
      this.changed();
      try {
        const media = await prepareMedia(file, task.signal);
        if (task.signal.aborted) {
          disposeMedia(media);
          return false;
        }
        this.install(media);
        return true;
      } catch (err) {
        if (!task.signal.aborted)
          this.error = (this.video ? '替换失败，仍保留原视频。' : '') + err.message;
        return false;
      } finally {
        if (this.task === task) {
          this.loading = false;
          this.changed();
        }
      }
    }
    stageCurrent() {
      if (!this.ready) throw new Error(invalidTime);
      const prepared = this.media.prepared;
      prepared.width = this.frame.width;
      prepared.height = this.frame.height;
      prepared.getContext('2d').drawImage(this.frame, 0, 0);
      return { ...this.media, source: this.source, time: this.time };
    }
    install(media) {
      this.revision++;
      this.run++;
      this.task?.abort();
      disposeMedia(this.media);
      this.media = media;
      const { video, source, prepared } = media;
      Object.assign(this, { video, source, file: media.file, time: media.time });
      this.confirmed = { target: this.time, native: video.currentTime };
      video.id = 'video-' + this.key;
      video.hidden = true;
      video.setAttribute('aria-hidden', 'true');
      this.picture.prepend(video);
      this.frame.width = prepared.width;
      this.frame.height = prepared.height;
      this.frame.getContext('2d', { alpha: false, willReadFrequently: true }).drawImage(prepared, 0, 0);
      prepared.width = 0;
      this.error = '';
      this.loading = this.playing = this.pending = this.missing = false;
      video.onended = () => {
        if (this.playing) this.ended?.();
      };
      video.onerror = () => this.fail('解码中断，请更换文件或转码为 H.264。');
      video.onresize = () => {
        if (!this.playing || this.video !== video) return;
        try {
          this.source = { ...this.source, ...dimensions(video) };
          this.fit();
          this.changed();
        } catch (e) {
          this.fail(e.message);
        }
      };
      this.fit();
    }
    fit() {
      if (!this.source) return;
      const { width, height } = this.source;
      const scale = Math.min(this.screen.clientWidth / width, this.screen.clientHeight / height);
      this.picture.style.width = width * scale + 'px';
      this.picture.style.height = height * scale + 'px';
    }
    fail(message) {
      this.revision++;
      this.run++;
      this.video?.pause();
      this.error = message;
      this.playing = this.pending = false;
      this.missing = true;
      this.failed?.();
      this.changed();
    }
    gap(target) {
      this.run++;
      this.revision++;
      this.video.pause();
      this.playing = this.pending = false;
      this.missing = true;
      this.time = target;
      if (!this.video.error) this.error = '';
    }
    seek(target) {
      if (!this.video || !Number.isFinite(target)) return;
      this.run++;
      this.video.pause();
      this.playing = false;
      if (this.video.error) return this.fail('当前文件解码中断，请重新选择。');
      this.error = '';
      this.missing = false;
      this.time = clamp(ms(target), this.first, this.last);
      this.pending = true;
      const revision = ++this.revision;
      this.changed();
      this.decode(this.video, revision, this.time);
    }
    async decode(video, revision, target) {
      const stale = () => revision !== this.revision;
      await raf();
      if (stale()) return;
      try {
        if (!(await waitFrame(video, target, this.media.probe, stale)) || stale()) return;
        this.source = { ...this.source, ...paint(video, this.frame) };
        this.confirmed = { target, native: video.currentTime };
        this.fit();
        this.pending = false;
        this.changed();
      } catch (e) {
        if (!stale()) this.fail(e.message);
      }
    }
    capture() {
      if (!this.ready) throw new Error('请等待两侧画面完成定位。');
      const image = this.frame.toDataURL('image/png');
      if (!image.startsWith('data:image/png;base64,')) throw new Error('截图失败，请尝试降低分辨率。');
      return { source: { ...this.source }, time: this.time, image };
    }
  }
  Object.assign(ML, { Track, prepareMedia, disposeMedia, waitFrame, dimensions, paint, ceilMs, lastMs });
})();
