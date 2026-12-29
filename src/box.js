'use strict';
(() => {
  const { clamp } = ML;
  // The drawing plane has exactly the displayed video's bounds, including portrait films.
  // Store geometry in [0,1] independently of zoom, side panels and screen resolution.
  class BoxTool {
    constructor(plane, outline, setRect) {
      this.plane = plane;
      this.outline = outline;
      this.setRect = setRect;
      this.state = null;
      this.gesture = null;
      for (const corner of ['nw', 'ne', 'sw', 'se']) {
        const handle = document.createElement('span');
        handle.className = 'handle';
        handle.dataset.corner = corner;
        outline.append(handle);
      }
      plane.addEventListener('pointerdown', (e) => this.down(e));
      plane.addEventListener('pointermove', (e) => this.move(e));
      plane.addEventListener('pointerup', (e) => this.end(e));
      plane.addEventListener('pointercancel', (e) => this.end(e, true));
      plane.addEventListener('lostpointercapture', (e) => this.end(e, true));
    }
    display(rect, editable = false, initial = false) {
      if (this.gesture && (editable !== this.editable || initial !== this.initial)) this.finish(true);
      this.plane.classList.toggle('drawing', editable);
      this.plane.classList.toggle('sketch', initial);
      this.editable = editable;
      this.initial = initial;
      this.state = rect;
      this.paint(rect);
    }
    paint(rect) {
      this.outline.hidden = !rect;
      if (!rect) return;
      const { x, y, w, h } = rect;
      Object.assign(this.outline.style, {
        left: x * 100 + '%',
        top: y * 100 + '%',
        width: w * 100 + '%',
        height: h * 100 + '%',
      });
    }
    point(e) {
      const bounds = this.plane.getBoundingClientRect();
      return {
        x: clamp((e.clientX - bounds.left) / bounds.width, 0, 1),
        y: clamp((e.clientY - bounds.top) / bounds.height, 0, 1),
      };
    }
    down(e) {
      if (!(this.editable || this.initial) || this.gesture || e.button !== 0 || !e.isPrimary) return;
      e.preventDefault();
      const start = this.point(e);
      const rect = this.state;
      const corner = e.target.dataset.corner;
      let move = false;
      if (rect && this.editable) {
        if (corner) {
          start.x = rect.x + (corner.includes('w') ? rect.w : 0);
          start.y = rect.y + (corner.includes('n') ? rect.h : 0);
        } else if (e.target === this.outline) move = true;
      }
      this.gesture = { start, move, before: rect, id: e.pointerId };
      this.plane.setPointerCapture(e.pointerId);
    }
    move(e) {
      const g = this.gesture;
      if (!g || e.pointerId !== g.id) return;
      const { x, y } = this.point(e);
      const { start, before } = g;
      if (g.move) {
        g.rect = {
          ...before,
          x: clamp(before.x + x - start.x, 0, 1 - before.w),
          y: clamp(before.y + y - start.y, 0, 1 - before.h),
        };
      } else {
        g.rect = {
          x: Math.min(x, start.x),
          y: Math.min(y, start.y),
          w: Math.abs(start.x - x),
          h: Math.abs(start.y - y),
        };
      }
      this.paint(g.rect);
    }
    end(e, cancel = false) {
      const g = this.gesture;
      if (!g || e.pointerId !== g.id) return;
      if (!cancel) this.move(e);
      this.finish(cancel);
    }
    finish(cancel = false) {
      const g = this.gesture;
      if (!g) return;
      this.gesture = null;
      if (this.plane.hasPointerCapture(g.id)) this.plane.releasePointerCapture(g.id);
      const { rect } = g;
      const bounds = this.plane.getBoundingClientRect();
      if (cancel || !rect || rect.w * bounds.width < 4 || rect.h * bounds.height < 4) {
        this.paint(this.state);
        return;
      }
      this.setRect(rect);
    }
  }
  ML.BoxTool = BoxTool;
})();
