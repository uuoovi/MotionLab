'use strict';
(() => {
  const { $, time, ms, fields, categories, toast } = ML;
  const MAX_BYTES = 256 * 1024 * 1024,
    BLOCK_SIZE = 4 * 1024 * 1024;
  const MARKER = 'MotionLab',
    VERSION = 1;
  const digestCache = new WeakMap();
  const hex = (bytes) => Array.from(bytes, (x) => x.toString(16).padStart(2, '0')).join('');
  function check(ok, message = '项目结构不完整或数据无效。') {
    if (!ok) throw new Error(message);
  }
  async function fingerprint(file, signal, progress) {
    if (digestCache.has(file)) {
      progress(file.size, file.size);
      return digestCache.get(file);
    }
    check(!!window.crypto?.subtle, '此浏览器不能校验本地文件，请在近期 Chrome 或 Edge 中打开。');
    // Hash fixed-size blocks, then hash their ordered binary digests. File names and
    // modification dates deliberately do not participate. Memory is bounded for long films.
    const parts = new Uint8Array(32 * Math.ceil(file.size / BLOCK_SIZE));
    for (let pos = 0; pos < file.size; pos += BLOCK_SIZE) {
      signal.throwIfAborted();
      const bytes = await file.slice(pos, pos + BLOCK_SIZE).arrayBuffer();
      const digest = await crypto.subtle.digest('SHA-256', bytes);
      parts.set(new Uint8Array(digest), (32 * pos) / BLOCK_SIZE);
      progress(Math.min(file.size, pos + BLOCK_SIZE), file.size);
    }
    const value = hex(new Uint8Array(await crypto.subtle.digest('SHA-256', parts)));
    digestCache.set(file, value);
    return value;
  }
  function sourceData(s) {
    check(s && typeof s.id === 'string' && /^[a-f0-9-]{36}$/.test(s.id));
    check(
      typeof s.name === 'string' && s.name.length > 0 && s.name.length <= 1024 && !/[\\/\0]/.test(s.name)
    );
    check(Number.isSafeInteger(s.size) && s.size > 0 && Number.isFinite(s.lastModified));
    const { width, height, first, end, duration } = s;
    check(
      [width, height].every((n) => Number.isInteger(n) && n > 0 && n <= 16384) &&
        width * height <= 33554432
    );
    check(
      [first, end, duration].every(Number.isFinite) &&
        first >= 0 &&
        end > first &&
        end <= duration &&
        duration < 1e10
    );
    return {
      id: s.id,
      name: s.name,
      size: s.size,
      lastModified: s.lastModified,
      width,
      height,
      first,
      end,
      duration,
    };
  }
  function reference(node) {
    const source = sourceData(node?.source);
    check(
      Number.isFinite(node.time) &&
        node.time === ms(node.time) &&
        node.time >= source.first &&
        node.time < source.end
    );
    return { source, time: node.time };
  }
  async function still(node) {
    const shot = reference(node);
    const image = node.image;
    const prefix = 'data:image/png;base64,';
    check(
      typeof image === 'string' &&
        image.startsWith(prefix + 'iVBORw0KGgo') &&
        image.length > prefix.length + 32,
      '项目必须使用内嵌 PNG 截图。'
    );
    // Check IHDR before the browser allocates a large raster.
    const head = Uint8Array.from(atob(image.slice(prefix.length, prefix.length + 32)), (c) =>
      c.charCodeAt(0)
    );
    const header = new DataView(head.buffer);
    check(
      header.getUint32(12) === 0x49484452 &&
        header.getUint32(16) === shot.source.width &&
        header.getUint32(20) === shot.source.height,
      '项目截图尺寸不一致。'
    );
    const img = new Image();
    img.src = image;
    await img.decode();
    check(
      img.naturalWidth === shot.source.width && img.naturalHeight === shot.source.height,
      '项目截图无法验证。'
    );
    return [{ ...shot, image }, img];
  }
  function alignment(r) {
    check(
      typeof r.aligned === 'boolean' &&
        Number.isFinite(r.offset) &&
        r.offset === ms(r.b.time - r.a.time),
      '项目偏移与两侧时间不一致。'
    );
    return { aligned: r.aligned, offset: r.offset };
  }
  async function cleanRecord(r) {
    check(Number.isSafeInteger(r?.id) && r.id > 0);
    check(typeof r.kind === 'string' && Object.hasOwn(categories, r.kind));
    const [a, left] = await still(r.a);
    const [b, right] = await still(r.b);
    const rec = { id: r.id, kind: r.kind, a, b, ...alignment(r), rect: null };
    for (const [key] of [...fields, ['cause']]) {
      check(typeof r[key] === 'string', '项目批注格式有误。');
      rec[key] = r[key];
    }
    check(!!rec.observation.trim());
    if (r.rect !== null) {
      const { x, y, w, h } = r.rect;
      check(
        [x, y, w, h].every(Number.isFinite) &&
          x >= 0 &&
          w > 0 &&
          y >= 0 &&
          h > 0 &&
          x + w <= 1.000000001 &&
          y + h <= 1.000000001,
        '标记超出了 B 的实际画面。'
      );
      rec.rect = { x, y, w, h };
    }
    if (rec.aligned && rec.rect) {
      const local = ML.regionStats(left, right, ML.commonSize(a.source, b.source), rec.rect);
      if (local) rec.local = local;
    }
    if (r.diff) {
      const size = ML.commonSize(a.source, b.source);
      check(rec.aligned && size, '未对齐或宽高比不同的截图不能附带像素测量。');
      rec.diff = ML.compareFrames(left, right, size);
    }
    left.removeAttribute('src');
    right.removeAttribute('src');
    return rec;
  }
  async function parseProject(file, signal, progress) {
    check(file.size <= MAX_BYTES, '项目文件超过 256 MB，无法在此版本中打开。');
    let doc;
    try {
      doc = JSON.parse(await file.text());
    } catch {
      throw new Error('无法读取项目，请选择 MotionLab 保存的 .motionlab.json 文件。');
    }
    check(doc?.kind === MARKER && doc.version === VERSION, '无法识别此项目或版本。');
    const a = reference(doc.a),
      b = reference(doc.b);
    check(a.source.id !== b.source.id && Array.isArray(doc.issues));
    for (const k of ['a', 'b'])
      check(typeof doc[k].digest === 'string' && /^[a-f0-9]{64}$/.test(doc[k].digest));
    check([0.25, 0.5, 1, 1.5, 2].includes(doc.speed));
    const result = {
      a: { ...a, digest: doc.a.digest },
      b: { ...b, digest: doc.b.digest },
      ...alignment(doc),
      speed: doc.speed,
      issues: [],
      serial: doc.serial,
      active: Number.isSafeInteger(doc.active) ? doc.active : null,
    };
    let prev = 0;
    for (const r of doc.issues) {
      signal.throwIfAborted();
      const record = await cleanRecord(r);
      check(record.id > prev, '记录编号重复或顺序异常。');
      result.issues.push(record);
      prev = record.id;
      progress(result.issues.length, doc.issues.length);
    }
    check(Number.isSafeInteger(doc.serial) && doc.serial > prev && doc.serial < Number.MAX_SAFE_INTEGER);
    return result;
  }
  async function saveProject(state, signal, progress) {
    const { tracks, issues, serial, linked, offset, rate } = state;
    const [a, b] = tracks;
    check(
      tracks.every((t) => t.ready),
      '请将两个视频暂停在有效画面后再保存。'
    );
    check(
      issues.reduce((size, r) => size + r.a.image.length + r.b.image.length, 0) < MAX_BYTES,
      '内嵌截图超过项目上限，请改用 HTML 返工单保留证据。'
    );
    const data = {
      kind: MARKER,
      version: VERSION,
      serial,
      aligned: linked,
      offset,
      speed: rate,
      active: state.active,
    };
    for (const t of tracks) {
      const digest = await fingerprint(t.file, signal, (n, total) =>
        progress(t.key.toUpperCase(), n, total)
      );
      data[t.key] = { source: { ...t.source }, time: t.time, digest };
    }
    signal.throwIfAborted();
    const parts = [JSON.stringify(data).slice(0, -1) + ',"issues":['];
    for (const r of issues) {
      if (parts.length > 1) parts.push(',');
      parts.push(new Blob([JSON.stringify(r)]));
    }
    const blob = new Blob([...parts, ']}'], { type: 'application/json;charset=utf-8' });
    check(blob.size <= MAX_BYTES, '项目超过 256 MB。请改用 HTML 返工单保留证据。');
    const name = a.source.name
      .replace(/[\\/:*?"<>|]/g, '_')
      .replace(/\.[^.]+$/, '')
      .slice(0, 48);
    ML.download(blob, (name || 'MotionLab') + '-对比.motionlab.json');
  }

  function projectUI({ getState, commit, markSaved }) {
    const modal = $('project-dialog');
    let job,
      doc,
      bound,
      committing = false;
    const busy = (message, percent) => {
      $('project-message').textContent = message;
      $('project-progress').hidden = typeof percent !== 'number';
      if (typeof percent === 'number') $('project-progress').value = percent;
    };
    function stage(mode) {
      job?.abort();
      committing = false;
      job = new AbortController();
      doc = null;
      bound = {};
      $('project-title').textContent = mode === 'save' ? '保存本地项目' : '打开本地项目';
      $('project-error').hidden = true;
      $('bind-panel').hidden = true;
      $('project-resume').hidden = true;
      $('project-keep').hidden = true;
      $('project-report').hidden = true;
      $('project-cancel').textContent = '取消';
      modal.showModal();
      return job.signal;
    }
    function fault(e) {
      $('project-error').textContent = e.message || '未能完成操作，请检查文件。';
      $('project-error').hidden = false;
      $('project-progress').hidden = true;
    }
    function updateBinding(wait = false) {
      for (const k of ['a', 'b']) {
        $('bind-state-' + k).textContent = bound[k] ? '已校验 · ' + bound[k].name : '等待绑定';
        $('bind-state-' + k).classList.toggle('matched', !!bound[k]);
      }
      $('project-resume').disabled = wait || !bound.a || !bound.b;
      for (const name of ['bind-videos', 'bind-sample', 'project-report']) $(name).disabled = wait;
    }
    async function bindFiles(source) {
      const signal = job.signal;
      $('project-error').hidden = true;
      updateBinding(true);
      try {
        const files = await source;
        check(files.length >= 1 && files.length <= 2, '每次可选择一到两个视频。');
        let matches = 0;
        const twins = [];
        for (const file of files) {
          signal.throwIfAborted();
          if (![doc.a.source.size, doc.b.source.size].includes(file.size)) continue;
          const id = await fingerprint(file, signal, (n, total) => busy('校验 ' + file.name, n / total));
          signal.throwIfAborted();
          const roles = ['a', 'b'].filter(
            (k) => doc[k].digest === id && doc[k].source.size === file.size
          );
          if (roles.length === 2) twins.push(file);
          else if (roles.length === 1) bound[roles[0]] = file;
          if (roles.length) matches++;
        }
        if (twins.length) {
          // Both originals have identical bytes. Names only break ties after validation.
          const pool =
            twins.length === 2 ? twins : [...new Set([...twins, bound.a, bound.b].filter(Boolean))];
          const chosen = {};
          for (const k of ['a', 'b']) {
            const i = pool.findIndex((file) => file.name === doc[k].source.name);
            if (i >= 0) chosen[k] = pool.splice(i, 1)[0];
          }
          for (const k of ['a', 'b']) chosen[k] ??= pool.shift() ?? twins[0];
          bound = chosen;
        }
        if (matches !== files.length)
          throw new Error('有文件与原录屏内容不符。已保留匹配项，请选择项目使用的原文件。');
      } catch (e) {
        if (!signal.aborted) fault(e);
      } finally {
        if (!signal.aborted) {
          busy(
            bound.a && bound.a === bound.b
              ? '两侧原视频内容相同，已用同一份文件绑定。'
              : '按文件内容校验，原视频改名或移动后仍可绑定。'
          );
          updateBinding();
        }
      }
    }
    async function read(file) {
      if (!file) return;
      const signal = stage('read');
      busy('正在检查项目和截图…', 0);
      try {
        const parsed = await parseProject(file, signal, (n, total) =>
          busy('核对截图 ' + n + ' / ' + total, n / total)
        );
        signal.throwIfAborted();
        doc = parsed;
        busy('按文件内容校验，原视频改名或移动后仍可绑定。');
        $('bind-panel').hidden = false;
        $('project-report').hidden = !doc.issues.length;
        $('project-resume').hidden = false;
        $('project-keep').hidden = !getState().dirty;
        $('binding-summary').textContent =
          doc.issues.length +
          ' 条记录 · ' +
          (doc.aligned ? '已联动' : '独立定位') +
          ' · B − A ' +
          ML.signed(doc.offset);
        for (const k of ['a', 'b']) {
          $('bind-name-' + k).textContent = doc[k].source.name;
          $('bind-time-' + k).textContent = time(doc[k].time);
        }
        updateBinding();
      } catch (e) {
        if (!signal.aborted) {
          busy('没有更改当前工作台。');
          fault(e);
          $('project-cancel').textContent = '关闭';
        }
      }
    }
    async function resume() {
      if (committing || !doc || !bound.a || !bound.b) return;
      const signal = job.signal;
      committing = true;
      updateBinding(true);
      $('project-error').hidden = true;
      busy('正在恢复两侧画面…');
      const prepared = await Promise.allSettled(
        ['a', 'b'].map((k) => ML.prepareMedia(bound[k], signal, doc[k].time))
      );
      const failure = prepared.find((r) => r.status === 'rejected');
      if (signal.aborted || failure) {
        prepared.forEach((r) => {
          if (r.status === 'fulfilled') ML.disposeMedia(r.value);
        });
        if (!signal.aborted) {
          fault(failure.reason);
          busy('绑定失败，没有改动工作台。');
          updateBinding();
        }
        if (!signal.aborted) committing = false;
        return;
      }
      const media = prepared.map((r, i) => {
        const data = r.value;
        data.source.id = doc[i === 0 ? 'a' : 'b'].source.id;
        return data;
      });
      commit(doc, media);
      committing = false;
      modal.close();
      toast('已恢复两段视频和 ' + doc.issues.length + ' 条记录。');
    }
    $('project-input').onchange = (e) => {
      const f = e.target.files[0];
      e.target.value = '';
      read(f);
    };
    $('open-project').onclick = () => $('project-input').click();
    $('bind-input').onchange = (e) => {
      const files = [...e.target.files];
      e.target.value = '';
      if (files.length) bindFiles(files);
    };
    $('bind-videos').onclick = () => $('bind-input').click();
    $('bind-sample').onclick = () => bindFiles(ML.sampleFiles());
    $('project-report').onclick = () => {
      try {
        ML.download(ML.reportBlob(doc.issues), 'MotionLab-项目返工单.html');
      } catch {
        fault(new Error('报告生成失败，请检查内存和文件体积。'));
      }
    };
    $('project-resume').onclick = resume;
    function cancel() {
      job?.abort();
      doc = null;
      bound = {};
      modal.close();
    }
    $('project-cancel').onclick = cancel;
    modal.addEventListener('cancel', (event) => {
      event.preventDefault();
      cancel();
    });
    modal.addEventListener('close', () => {
      // Browsers queue 'close'. A new project may already have opened by then.
      if (!modal.open) cancel();
    });
    $('save-project').onclick = async () => {
      const signal = stage('save');
      busy('项目包含所有记录和截图，不含视频文件。正在核对原视频…', 0);
      try {
        await saveProject(getState(), signal, (side, n, total) =>
          busy('正在核对 ' + side + ' 视频 · ' + Math.floor((100 * n) / total) + '%', n / total)
        );
        if (signal.aborted) return;
        markSaved();
        modal.close();
        toast('已请求下载项目。请保留原视频，下次打开时重新绑定。');
      } catch (e) {
        if (!signal.aborted) {
          busy('尚未保存，当前记录仍在。');
          fault(e);
          $('project-cancel').textContent = '关闭';
        }
      }
    };
  }
  ML.projectUI = projectUI;
})();
