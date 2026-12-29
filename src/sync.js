'use strict';
(() => {
  const { ms, clamp, toast } = ML;
  // The timeline uses integer milliseconds at rest. The offset always means B − A.
  class Transport {
    constructor(tracks, render, tick, moved) {
      this.tracks = tracks;
      [this.a, this.b] = tracks;
      this.render = render;
      this.tick = tick;
      this.moved = moved;
      this.linked = false;
      this.delta = 0;
      this.rate = 1;
      for (const t of tracks) {
        t.ended = () => (this.linked ? this.finishPair() : this.pause(t));
        t.failed = () => {
          if (!this.linked) return;
          const peer = t === this.a ? this.b : this.a;
          if (peer.playing) {
            peer.video.pause();
            peer.seek(peer.video.currentTime);
          }
        };
      }
    }
    get playing() {
      return this.tracks.some((t) => t.playing);
    }
    get gap() {
      return this.tracks.some((t) => t.missing);
    }
    get busy() {
      return this.tracks.some((t) => t.loading || t.pending);
    }
    get complete() {
      return this.tracks.every((t) => !!t.source);
    }
    get offset() {
      return this.linked ? this.delta : ms(this.b.time - this.a.time);
    }
    get common() {
      return [
        ms(Math.max(this.a.first, this.b.first - this.delta)),
        ms(Math.min(this.a.last, this.b.last - this.delta)),
      ];
    }
    align() {
      if (!this.tracks.every((t) => t.ready)) return;
      this.moved();
      this.delta = ms(this.b.time - this.a.time);
      this.linked = true;
      this.render();
    }
    unlink() {
      if (!this.linked) return;
      this.moved();
      if (this.playing) this.pause(this.a);
      this.linked = false;
      this.delta = 0;
      for (const t of this.tracks) if (t.missing && !t.video.error) t.seek(t.time);
      this.render();
    }
    setOffset(value) {
      if (
        !this.linked ||
        !Number.isFinite(value) ||
        value > ms(this.b.last - this.a.first) ||
        value < ms(this.b.first - this.a.last)
      ) {
        toast('偏移超出范围，两段视频没有共同区间。');
        return;
      }
      const anchor = this.a.missing ? this.b : this.a;
      this.delta = ms(value);
      this.locate(anchor, anchor.time);
    }
    position(t, target) {
      if (t.contains(target)) t.seek(target);
      else t.gap(target);
    }
    locate(t, value, exactTime = false) {
      if (!t.source || !Number.isFinite(value)) return;
      this.moved();
      // A typed time is a request for that instant, including the exclusive
      // end boundary. Only sliders and relative nudges stop at the last tick.
      const time = exactTime ? ms(value) : clamp(ms(value), 0, t.timelineLast);
      this.position(t, time);
      if (this.linked) {
        const other = t === this.a ? this.b : this.a;
        this.position(other, ms(time + (t === this.a ? this.delta : -this.delta)));
      }
      this.render();
    }
    backToOverlap() {
      if (!this.linked) {
        for (const t of this.tracks)
          if (t.missing && !t.video.error) {
            t.seek(t.error ? t.confirmed.target : t.time);
          }
        return;
      }
      const [start, end] = this.common;
      const failed = this.tracks.find((t) => t.missing && t.error);
      const fallback = failed
        ? failed.confirmed.target - (failed === this.b ? this.delta : 0)
        : this.a.time;
      this.locate(this.a, clamp(fallback, start, end));
    }
    pause(t) {
      if (this.linked) {
        if (this.playing) this.locate(this.a, this.a.video.currentTime);
      } else if (t.playing) this.locate(t, clamp(t.video.currentTime, t.first, t.last));
    }
    pauseAll() {
      this.tracks.forEach((t) => this.pause(t));
    }
    finishPair() {
      if (!this.playing) return;
      const { a, b, delta } = this;
      const d = ms(a.last + delta - b.last);
      // Stop at the first instant outside the overlap. Hide the exhausted side.
      if (d > 0) this.locate(a, ms(b.last + 0.001 - delta));
      else if (d < 0) this.locate(b, ms(a.last + 0.001 + delta));
      else this.locate(a, this.common[1]);
    }
    speed(rate) {
      this.rate = rate;
      for (const t of this.tracks) if (t.video) t.video.playbackRate = rate;
    }
    async toggle(t) {
      const group = this.linked ? this.tracks : [t];
      if (group.some((u) => u.playing)) return this.pause(t);
      if (!group.every((u) => u.ready)) return;
      this.moved();
      if (group.some((u) => u.time >= u.last || u.video.ended)) {
        if (this.linked) {
          this.a.video.currentTime = this.common[0];
          this.b.video.currentTime = ms(this.common[0] + this.delta);
        } else t.video.currentTime = t.first;
      }
      const master = group[0];
      const run = ++master.run;
      for (const track of group) {
        track.error = '';
        track.video.playbackRate = this.rate;
        track.playing = true;
      }
      this.render();
      try {
        await Promise.all(group.map((u) => u.video.play()));
        const update = () => {
          if (!master.playing || master.run !== run) return;
          if (group.some((u) => !!u.video.error)) {
            this.pause(t);
            return;
          }
          if (!this.linked && t.video.currentTime >= t.source.end) return this.pause(t);
          if (this.linked) {
            const target = this.a.video.currentTime + this.delta;
            if (
              target >= this.b.source.end ||
              this.a.video.currentTime >= this.a.source.end ||
              this.a.video.ended ||
              this.b.video.ended
            )
              return this.finishPair();
            const follower = this.b.video;
            if (!follower.seeking && target >= this.b.first) {
              const drift = target - follower.currentTime;
              if (Math.abs(drift) > 0.08) follower.currentTime = target;
              else {
                const correction = Math.abs(drift) < 0.012 ? 0 : clamp(drift, -0.05, 0.05);
                const rate = clamp(this.rate + correction, 0.25, 2.1);
                if (Math.abs(follower.playbackRate - rate) > 0.005) follower.playbackRate = rate;
              }
            }
          }
          for (const track of group) {
            track.time = ms(track.video.currentTime);
            this.tick(track);
          }
          requestAnimationFrame(update);
        };
        update();
      } catch (err) {
        if (master.run !== run || !master.playing) return;
        this.pause(t);
        toast('播放中断，请重新定位或检查视频编码。');
      }
    }
  }
  ML.Transport = Transport;
})();
