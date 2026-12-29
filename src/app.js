'use strict';
(() => {
  const { $, icon, insertIcons, time, parseTime, ms, signed, clamp, Track, toast, number } = ML;
  function trackTemplate(k) {
    const label = k.toUpperCase();
    return `<section class="deck deck-${k}" id="deck-${k}">
      <div class="deck-head">
        <b class="badge" id="badge-${k}">${label}</b><b id="label-${k}">${k === 'a' ? '参考版' : '开发版'}</b>
        <span class="file-name" id="name-${k}"></span><span class="fill"></span>
        <span class="resolution" id="dim-${k}"></span>
        ${k === 'b' ? '<span class="row" id="legend-row" hidden><span>0</span><span id="legend"></span><span>255</span></span>' : ''}
        <button class="square quiet" id="replace-${k}" title="更换 ${label} 视频" aria-label="更换 ${label} 视频">${icon('folder-open')}</button>
      </div>
      <div id="screen-${k}" class="screen">
        <div id="picture-${k}" class="picture" hidden>
          <canvas id="frame-${k}" aria-label="${label} 当前画面"></canvas>
          ${k === 'b' ? '<canvas id="heatmap" aria-label="RGB 绝对差热力图" hidden></canvas>' : ''}
          <div id="region-${k}" class="region" hidden></div>
        </div>
        <button id="pick-${k}">${icon('plus')}选择 ${label} 视频</button>
        <div class="missing" id="missing-${k}" hidden>${icon('video', 24)}无对应画面</div>
        <span class="pending" id="pending-${k}" hidden></span>
        <div role="alert" class="error" id="error-${k}" hidden></div>
      </div>
      <div class="timeline">
        <input type="range" id="range-${k}" min="0" max="1" step="0.001" value="0" aria-label="${label} 时间轴">
        <div class="row">
          <button class="quiet square" id="play-${k}" aria-label="播放 ${label}">${icon('play')}</button>
          <input type="text" class="clock mono" aria-label="${label} 时间码" id="time-${k}" spellcheck="false" value="00:00.000" title="输入秒数或分:秒.毫秒，按回车定位">
          <span class="small mono">/</span><span class="small mono" id="duration-${k}"></span>
          <span class="fill"></span>
          <button class="quiet square" id="back-${k}" aria-label="${label} 后退 0.04 秒" title="时间微调 −0.04 秒">${icon('chevron-left')}</button>
          <button class="quiet square" id="next-${k}" aria-label="${label} 前进 0.04 秒" title="时间微调 +0.04 秒">${icon('chevron-right')}</button>
        </div>
      </div>
    </section>`;
  }

  $('pair').innerHTML = trackTemplate('a') + trackTemplate('b');
  $('pair').append($('wipe-panel'));
  insertIcons();
  const tracks = ['a', 'b'].map((k) => new Track(k, render));
  const [a, b] = tracks;
  const issues = [];
  let editing = null,
    serial = 1,
    shown = false;
  const canMark = () => tracks.every((t) => t.ready);
  const transport = new ML.Transport(tracks, render, clock, moved);
  const curve = ML.createCurve(transport, locate);
  const split = ML.splitView(a, b);
  let selected = null,
    archived = false;
  function moved() {
    if ($('export-scope').value === 'selected' || archived) $('export-scope').value = 'all';
    expandExport(false);
    selected = null;
    if (archived) {
      archived = false;
      for (const k of ['a', 'b']) $('archived-img-' + k).removeAttribute('src');
    }
  }
  function renderTrack(t) {
    const k = t.key;
    const disabled = !t.source || !!editing || t.loading;
    const label = k.toUpperCase();
    const node = (prefix) => $(prefix + '-' + k);
    node('name').textContent = t.source?.name ?? '';
    node('name').title = t.source?.name ?? '';
    node('dim').textContent = t.source ? t.source.width + ' × ' + t.source.height : '';
    node('picture').hidden = !t.source || t.missing;
    if (t.video) t.video.hidden = !t.playing;
    t.frame.hidden = t.playing;
    node('pick').hidden = !!t.source || t.loading;
    node('replace').disabled = !!editing;
    node('missing').hidden = !t.missing;
    node('pending').hidden = !t.pending && !t.loading;
    node('pending').textContent = t.loading ? '正在读取…' : '定位中…';
    node('error').hidden = !t.error;
    node('error').textContent = t.error;
    node('duration').textContent = time(t.duration);
    node('duration').title = t.source ? '画轨范围 ' + time(t.first) + ' – ' + time(t.source.end) : '';
    node('screen').classList.toggle('is-pending', t.pending);
    node('time').classList.toggle('wide', t.duration >= 3600);
    for (const part of ['range', 'time', 'back', 'next']) node(part).disabled = disabled;
    const play = node('play');
    play.disabled =
      disabled || t.pending || t.missing || (transport.linked && (transport.busy || transport.gap));
    const action = (t.playing ? '暂停 ' : '播放 ') + label;
    if (play.getAttribute('aria-label') !== action) {
      play.innerHTML = icon(t.playing ? 'pause' : 'play');
      play.setAttribute('aria-label', action);
    }
    play.title = transport.linked ? (t.playing ? '暂停联动' : '联动播放') : action;
    clock(t);
  }
  function clock(t) {
    const k = t.key;
    const range = $('range-' + k);
    const input = $('time-' + k);
    range.max = String(t.timelineLast || 1);
    range.value = String(t.time);
    range.style.setProperty('--pct', clamp((100 * t.time) / (t.timelineLast || 1), 0, 100) + '%');
    if (document.activeElement !== input) input.value = time(t.time);
    if (t === a && transport.playing) curve.paint();
    $('offset').textContent = transport.complete ? signed(transport.offset) : '—';
  }
  function render() {
    tracks.forEach(renderTrack);
    const { linked, gap, playing, complete, busy, common } = transport;
    $('syncbar').classList.toggle('linked', linked);
    $('align').hidden = linked;
    const frameDelta =
      !linked && !editing && canMark() && a.frameStart !== null && b.frameStart !== null
        ? ms(b.frameStart - a.frameStart)
        : null;
    const frameOption = $('align-starts');
    frameOption.hidden = frameDelta === null || ms(frameDelta - transport.offset) === 0;
    if (!frameOption.hidden) {
      frameOption.textContent = '按帧起点 ' + signed(frameDelta);
      frameOption.title =
        '仅当两幅画面已是同一动作时使用。定位到 A ' +
        time(a.frameStart) +
        ' 与 B ' +
        time(b.frameStart) +
        '，按解码帧的起点联动。';
    }

    $('align').disabled = !canMark() || !!editing;
    for (const id of ['offset-minus', 'offset-plus', 'unlink']) {
      $(id).hidden = !linked;
      $(id).disabled = !!editing || tracks.some((t) => t.loading);
    }
    $('return').hidden = !gap || tracks.some((t) => t.video?.error);
    $('return').innerHTML = icon('arrow-left') + (linked ? '回到共同区间' : '回到有效画面');
    $('joint-play').hidden = !linked || gap;
    $('joint-play').disabled = !!editing || busy;
    $('joint-play').innerHTML = playing ? icon('pause') + '暂停联动' : icon('play') + '联动播放';
    $('mode').innerHTML = linked ? icon('link-2', 16) + '已联动' : icon('unlink-2', 16) + '独立定位';
    $('overlap').textContent = linked ? '共同区间 A　' + time(common[0]) + ' – ' + time(common[1]) : '';
    $('hint').textContent = !complete
      ? '请选择参考版 A 与开发版 B。'
      : tracks.some((t) => t.missing && t.error)
        ? '无法确认当前画面，请重新定位或选择可正常解码的视频。'
        : gap
          ? '定位超出有效画面范围，当前不能截取或比较。'
          : playing
            ? '暂停后可标记问题，联动时两侧会一起暂停。'
            : linked
              ? 'B 时间 = A 时间 + 偏移量。请再核对另一处动作，节奏改变时可解除联动重新对齐。'
              : '分别拖动时间轴，或点击时间码输入秒数。将两侧停在同一事件后对齐。';
    $('mark').disabled = !canMark() || !!editing;
    $('export').disabled = !issues.length || !!editing || tracks.some((t) => t.loading);
    $('issues').disabled = !!editing;
    $('import').disabled = !!editing;
    $('swap').disabled = !canMark() || !!editing || archived;
    $('open-project').disabled = !!editing || tracks.some((t) => t.loading);
    $('save-project').disabled = !!editing || !canMark();
    $('save-project').title = canMark()
      ? '下载包含全部批注和截图的本地项目，不含原视频'
      : '请将两段视频暂停在有效画面后再保存';
    $('count').textContent = String(issues.length);
    $('drawer').hidden = !shown && !editing;
    $('history').hidden = !shown || !!editing;
    $('issues').setAttribute('aria-expanded', String(shown));
    $('editor').hidden = !editing;
    $('pair').hidden = archived;
    $('archive').hidden = !archived;
    $('snapshot-bar').hidden = !archived;
    $('syncbar').hidden = archived;
    $('rate').disabled = archived || !!editing;
    $('back-current').hidden = !!editing;
    $('snapshot-label').textContent = archived
      ? number(selected.id) + ' 已存截图　B − A ' + signed(selected.offset)
      : '';
    if (archived) {
      $('mark').disabled = true;
      $('hint').textContent = '正在查看已存截图。原始视频与其他批注不会改变。';
    }
    if (editing) $('hint').textContent = '截图和时间已锁定。在 B 画面上拖动框选，可重新绘制或拖动四角。';
    else if (selected && !archived && canMark())
      $('hint').textContent =
        '正在回看 ' + number(selected.id) + '　播放或定位即可继续对比，已存证据保持不变。';
    for (const item of $('entries').children)
      item.classList.toggle('selected', !!selected && +item.dataset.issue === selected.id);
    heatView();
    paintBox();
  }
  function locate(t, value) {
    if (!Number.isFinite(value) || !t.source || editing) return;
    transport.locate(t, value);
  }
  $('align').onclick = () => transport.align();
  $('align-starts').onclick = () => {
    if (editing || transport.linked || !canMark()) return;
    const first = a.frameStart,
      second = b.frameStart;
    if (first === null || second === null) return;
    transport.linked = true;
    transport.delta = ms(second - first);
    transport.locate(a, first);
  };
  $('unlink').onclick = () => transport.unlink();
  $('return').onclick = () => transport.backToOverlap();
  $('joint-play').onclick = () => transport.toggle(a);
  $('rate').onchange = (event) => transport.speed(+event.target.value);
  $('offset-minus').onclick = () => transport.setOffset(ms(transport.delta - 0.01));
  $('offset-plus').onclick = () => transport.setOffset(ms(transport.delta + 0.01));
  function showStudio() {
    $('home').hidden = $('local').hidden = true;
    $('studio').hidden =
      $('save-project').hidden =
      $('report-menu').hidden =
      $('swap').hidden =
      $('import').hidden =
        false;
  }
  let importGeneration = 0;
  async function importFiles(files, side = null) {
    if (editing || !files.length || document.querySelector('dialog[open]')) return;
    if (files.length > 2) return toast('一次请最多选择两段视频。');
    expandExport(false);
    $('export-scope').value = 'all';
    const generation = ++importGeneration;
    side ??= files.length === 1 && (a.source || a.loading) && !b.source && !b.loading ? 1 : 0;
    showStudio();
    const wasLinked = transport.linked,
      previousDelta = transport.delta;
    const originals = tracks.map((t) => t.source?.id);
    transport.pauseAll();
    transport.unlink();
    moved();
    const result = await Promise.all(files.map((file, i) => tracks[side + i].load(file)));
    if (generation !== importGeneration) return;
    if (
      wasLinked &&
      !result.some(Boolean) &&
      tracks.every((t, i) => t.source?.id === originals[i] && !t.video.error)
    ) {
      transport.linked = true;
      transport.delta = previousDelta;
      transport.locate(a, a.time);
      for (let i = 0; i < files.length; i++) {
        tracks[side + i].error = '替换失败，仍保留原视频。请选择完整、可解码的视频。';
      }
    }
    render();
  }
  for (const [i, t] of tracks.entries()) {
    const node = (prefix) => $(prefix + '-' + t.key);
    node('play').onclick = () => transport.toggle(t);
    node('range').oninput = (e) => locate(t, +e.target.value);
    node('back').onclick = () => locate(t, t.time - 0.04);
    node('next').onclick = () => locate(t, t.time + 0.04);
    node('time').onfocus = (e) => e.target.select();
    node('time').oninput = (e) => {
      e.target.dataset.edited = '1';
    };
    node('time').onblur = (e) => {
      delete e.target.dataset.edited;
      e.target.value = time(t.time);
    };
    node('time').onkeydown = (e) => {
      if (e.key === 'Escape') e.target.value = time(t.time);
      if (['Enter', 'Escape'].includes(e.key)) e.target.blur();
    };
    node('time').onchange = (e) => {
      const value = parseTime(e.target.value);
      if (!Number.isFinite(value) || value >= 1e10) toast('时间格式无效，请输入秒数或分:秒.毫秒。');
      else if (!editing) transport.locate(t, value, true);
      e.target.value = time(t.time);
    };
    node('replace').onclick = node('pick').onclick = () => node('file').click();
    node('file').onchange = (e) => {
      importFiles([...e.target.files], i);
      e.target.value = '';
    };
  }
  $('choose').onclick = $('import').onclick = () => $('pair-input').click();
  $('pair-input').onchange = (e) => {
    importFiles([...e.target.files]);
    e.target.value = '';
  };
  $('sample').onclick = async () => {
    try {
      $('sample').disabled = true;
      const generation = ++importGeneration;
      const files = await ML.sampleFiles();
      if (generation === importGeneration) await importFiles(files);
    } catch (e) {
      toast(e.message);
    } finally {
      $('sample').disabled = false;
    }
  };
  window.addEventListener('dragover', (e) => {
    if (e.dataTransfer.types.includes('Files')) e.preventDefault();
  });
  window.addEventListener('drop', (e) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    if (editing) return toast('请先保存或取消正在编辑的问题。');
    const files = [...e.dataTransfer.files];
    const side =
      files.length === 1 &&
      (e.target.closest('#deck-b') || (!e.target.closest('#deck-a') && a.source && !b.source))
        ? 1
        : 0;
    importFiles(files, side);
  });
  let wantHeat = false,
    heatKey = '',
    measurement = null;
  $('legend').style.background = ML.gradient;
  function heatView() {
    const { complete, linked, gap, playing } = transport;
    const resolution = ML.commonSize(a.source, b.source);
    const same = !!resolution;
    const settling = tracks.some((t) => t.pending);
    const mixed = complete && !same && !settling;
    const mismatch = '宽高比不同，已等比展示。暂停像素比较，仍可手动标记与导出。';
    const blocked = archived
      ? '请先返回当前视频。'
      : editing
        ? '请先保存或取消标记。'
        : !complete
          ? '请先导入两段视频。'
          : mixed
            ? mismatch
            : !linked
              ? '请先将两侧停在同一事件，点击「以当前两帧对齐」。'
              : gap
                ? '无对应画面，请重新定位。'
                : playing
                  ? '请先暂停联动播放。'
                  : !canMark()
                    ? '请等待定位完成。'
                    : '';
    // New destinations supersede pending seeks. Capture waits until both decoders settle.
    const navigate =
      !archived &&
      !editing &&
      complete &&
      same &&
      linked &&
      !gap &&
      tracks.every((t) => !t.loading && !t.video?.error);
    curve.update(blocked, navigate);
    $('heat').disabled = !!blocked;
    $('heat').title = blocked || '比较两个暂停画面的 RGB 通道绝对差';
    $('side').disabled = !!editing || archived;
    const reset = archived || editing || !complete || mixed || !linked || gap || playing;
    const wiping = split.update(blocked, reset || wantHeat);
    if (reset) wantHeat = false;
    if (wiping) $('hint').textContent = '向左拖显示更多 B，向右拖显示更多 A。标记时会回到并排视图。';
    let active = wantHeat && !blocked;
    const key = a.revision + '/' + b.revision;
    if (active && key !== heatKey) {
      try {
        measurement = ML.compareFrames(a.frame, b.frame, resolution, $('heatmap'));
        heatKey = key;
      } catch {
        measurement = null;
        wantHeat = active = false;
        toast('当前画面无法计算像素差，仍可并排检查。');
      }
    }
    $('heatmap').hidden = !active;
    $('heat').setAttribute('aria-pressed', String(wantHeat));
    $('side').setAttribute('aria-pressed', String(!wantHeat && !wiping));
    $('metrics').hidden = !active;
    $('deck-b').classList.toggle('heat-active', active);
    $('label-b').textContent = active ? '差异热力图' : '开发版';
    $('badge-b').textContent = active ? 'Δ' : 'B';
    $('name-b').hidden = $('dim-b').hidden = active;
    $('legend-row').hidden = !active;
    if (active) {
      b.frame.hidden = true;
      $('mae').textContent = measurement.mae.toFixed(3);
      $('compare-size').textContent = measurement.width + ' × ' + measurement.height;
      $('hint').textContent =
        '右侧显示逐像素 RGB 绝对差的均值。压缩、随机效果和滚动节奏也会产生差异，仅用于定位。';
    } else if (mixed && !archived && !gap && !editing) $('hint').textContent = mismatch;
  }
  $('side').onclick = () => {
    split.show(false);
    wantHeat = false;
    render();
  };
  $('wipe').onclick = () => {
    split.show(true);
    wantHeat = false;
    render();
  };
  $('heat').onclick = () => {
    wantHeat = true;
    render();
  };
  // BoxTool prevents default focus changes. A pending time edit must be
  // committed first, or the editor could silently capture the previous frame.
  function submitClock(action) {
    const input = document.activeElement;
    if (!input?.matches('.clock[data-edited]')) return false;
    const value = parseTime(input.value);
    input.blur();
    if (Number.isFinite(value) && value < 1e10) toast('时间码已提交，请核对画面后再' + action + '。');
    return true;
  }
  $('picture-b').addEventListener(
    'pointerdown',
    (e) => {
      if (e.button !== 0 || !e.isPrimary || !submitClock('框选')) return;
      e.preventDefault();
      e.stopImmediatePropagation();
    },
    true
  );
  const liveBox = new ML.BoxTool($('picture-b'), $('region-b'), setRect);
  for (const key of ['a', 'b']) {
    const deck = document.createElement('section');
    deck.className = 'deck deck-' + key;
    deck.innerHTML = `<div class="deck-head">
        <b class="badge">${key.toUpperCase()}</b>
        <b>${key === 'a' ? '参考版' : '开发版'}</b>
        <span id="archived-file-${key}" class="file-name"></span>
        <span class="fill"></span>
        <span class="mono" id="archived-time-${key}"></span>
      </div>
      <div class="screen archived-screen">
        <div class="archived-picture" id="archived-picture-${key}">
          <img id="archived-img-${key}" alt="${key.toUpperCase()} 已存截图" draggable="false">
          ${key === 'b' ? '<div id="archived-region" class="region" hidden></div>' : ''}
        </div>
      </div>`;
    $('archive').append(deck);
  }
  const archiveBox = new ML.BoxTool($('archived-picture-b'), $('archived-region'), setRect);
  function available(record) {
    return (
      a.source?.id === record.a.source.id &&
      b.source?.id === record.b.source.id &&
      !a.video?.error &&
      !b.video?.error
    );
  }
  function showFrozen(r) {
    transport.pauseAll();
    expandExport(false);
    $('export-scope').value = 'all';
    selected = r;
    archived = true;
    for (const k of ['a', 'b']) {
      const shot = r[k];
      $('archived-file-' + k).textContent = shot.source.name;
      $('archived-time-' + k).textContent = time(shot.time);
      $('archived-picture-' + k).style.setProperty('--aspect', shot.source.width / shot.source.height);
      $('archived-img-' + k).src = shot.image;
    }
  }
  function measureMark() {
    const record = editing;
    if (!record) return;
    delete record.local;
    const size = record.aligned && ML.commonSize(record.a.source, record.b.source);
    if (!size || !record.rect) return;
    const images = archived ? [$('archived-img-a'), $('archived-img-b')] : [a.frame, b.frame];
    if (archived && !images.every((img) => img.complete && img.naturalWidth)) {
      const wanted = record.rect;
      // Frozen evidence can take another frame to decode on slower machines.
      Promise.all(images.map((img) => img.decode()))
        .then(() => {
          if (editing === record && record.rect === wanted && archived) {
            measureMark();
            showLocal();
          }
        })
        .catch(() => {});
      return;
    }
    try {
      const local = ML.regionStats(...images, size, record.rect);
      if (local) record.local = local;
    } catch {
      toast('此框暂时无法测量颜色，截图与批注仍可保存。');
    }
  }
  function showLocal() {
    const local = (editing || selected)?.local;
    const panel = $('region-values');
    panel.hidden = !local || (!archived && !canMark());
    if (panel.hidden) return;
    $('region-mae').textContent = local.mae.toFixed(3);
    for (const [side, values] of [
      ['a', local.left],
      ['b', local.right],
    ]) {
      const output = $('rgb-' + side);
      output.textContent = side.toUpperCase() + ' (' + values.join(', ') + ')';
      output.style.setProperty('--rgb', 'rgb(' + values.join(',') + ')');
    }
    panel.title =
      '共同网格 ' +
      local.width +
      ' × ' +
      local.height +
      ' 中的 ' +
      local.w +
      ' × ' +
      local.h +
      ' 像素。颜色取各通道均值，不能反推 CSS 色值。';
  }
  function paintBox() {
    showLocal();
    const r = editing || selected;
    liveBox.display(
      !archived && canMark() ? r?.rect : null,
      !!editing && !archived,
      !editing && !archived && canMark()
    );
    archiveBox.display(archived ? r?.rect : null, !!editing && archived);
    if (!editing) return;
    const hasRect = !!editing.rect;
    $('box-help').textContent = hasRect ? '拖动框或四角调整' : '在 B 画面上拖动框选';
    $('clear-box').hidden = !hasRect;
    $('box-size').hidden = !hasRect;
    $('box-size').textContent = hasRect ? ML.boxText(editing) : '';
  }
  function setRect(rect) {
    if (editing) {
      editing.rect = rect;
      measureMark();
      paintBox();
    } else if (!archived) mark(rect);
  }
  function setEditor(record) {
    editing = record;
    if (!record.local) measureMark();
    $('editor').reset();
    $('editor').querySelector('.forms').scrollTop = 0;
    $('edit-title').textContent = (record.id === serial ? '标记问题 ' : '编辑问题 ') + number(record.id);
    $('edit-times').textContent = 'A ' + time(record.a.time) + '　B ' + time(record.b.time);
    for (const [field] of [...ML.fields, ['cause']]) $(field).value = record[field] ?? '';
    $('cause-section').open = !!record.cause;
    $('kind').value = record.kind || 'fix';
    render();
    $('observation').focus({ preventScroll: true });
  }
  function mark(rect = null) {
    if (!canMark() || editing || archived) return;
    try {
      const shot = {
        id: serial,
        a: a.capture(),
        b: b.capture(),
        offset: transport.offset,
        aligned: transport.linked,
        rect,
      };
      if (
        measurement &&
        heatKey === a.revision + '/' + b.revision &&
        transport.linked &&
        !$('heatmap').hidden
      ) {
        shot.diff = { ...measurement };
      }
      setEditor(shot);
    } catch (e) {
      toast(e.message);
    }
  }
  function jump(record) {
    split.show(false);
    wantHeat = false;
    if (editing || tracks.some((t) => t.loading)) return;
    if (available(record)) {
      transport.pauseAll();
      transport.unlink();
      moved();
      transport.linked = record.aligned;
      transport.delta = record.aligned ? record.offset : 0;
      a.seek(record.a.time);
      b.seek(record.b.time);
      selected = record;
    } else {
      showFrozen(record);
    }
    render();
  }
  function edit(record) {
    if (editing || tracks.some((t) => t.loading)) return;
    if (!available(record) || record !== selected || !canMark()) showFrozen(record);
    setEditor({ ...record, rect: record.rect ? { ...record.rect } : null });
  }
  function askRemove(record) {
    const dialog = $('confirm-remove');
    dialog.returnValue = '';
    $('remove-description').textContent =
      number(record.id) + ' 的两张截图、标记和批注将从当前列表中移除。已导出的文件不受影响。';
    dialog.onclose = () => {
      if (dialog.returnValue !== 'remove') return;
      issues.splice(issues.indexOf(record), 1);
      dirty = true;
      if (selected === record) moved();
      showEntries();
      render();
    };
    dialog.showModal();
  }
  function showEntries() {
    $('entries').replaceChildren();
    if (!issues.length) {
      $('entries').innerHTML =
        '<div class="empty-list">' +
        icon('message-square-plus', 24) +
        '<h3>还没有问题</h3><p>暂停两段视频后，在 B 上拖动框选，或点击「标记问题」。</p></div>';
    }
    for (const record of issues) {
      const item = document.createElement('div');
      item.className = 'entry';
      item.dataset.issue = record.id;
      item.innerHTML = `<button class="jump" data-jump="${record.id}" title="回看 ${number(record.id)}">
          <span class="entry-label"><b>${number(record.id)}</b><span class="entry-text"></span></span>
          <span class="thumbs"><img alt="A"><span class="thumb-b"><span class="thumb-image"><img alt="B"><span class="region" hidden></span></span></span></span>
          <span class="entry-category">${ML.categories[record.kind]}</span>
          <span class="pair-times mono">A ${time(record.a.time)}　B ${time(record.b.time)}</span>
        </button>
        <div class="entry-actions row">
          <span class="mono small">Δ ${signed(record.offset)}</span><span class="fill"></span>
          <button class="quiet" data-edit="${record.id}" title="编辑 ${number(record.id)}">${icon('pencil', 14)}编辑</button>
          <button class="quiet square" data-delete="${record.id}" title="删除 ${number(record.id)}" aria-label="删除 ${number(record.id)}">${icon('trash-2', 15)}</button>
        </div>`;
      item.querySelector('.entry-text').textContent = record.observation;
      const images = item.querySelectorAll('img');
      images[0].src = record.a.image;
      images[1].src = record.b.image;
      const thumb = item.querySelector('.thumb-image');
      thumb.style.width =
        Math.min(100, (100 * record.b.source.width * 9) / (record.b.source.height * 16)) + '%';
      if (record.rect) {
        const r = record.rect,
          outline = thumb.querySelector('.region');
        Object.assign(outline.style, {
          left: r.x * 100 + '%',
          top: r.y * 100 + '%',
          width: r.w * 100 + '%',
          height: r.h * 100 + '%',
        });
        outline.hidden = false;
      }
      item.querySelector('[data-jump]').onclick = () => jump(record);
      item.querySelector('[data-edit]').onclick = () => edit(record);
      item.querySelector('[data-delete]').onclick = () => askRemove(record);
      $('entries').append(item);
    }
  }
  $('mark').onclick = () => mark();
  $('clear-box').onclick = () => setRect(null);
  let dirty = false,
    savedCalibration = null;
  // Ordinary playback and scrubbing do not count as edits. A different mapping
  // between the two sources is work a user may need to preserve separately.
  const calibration = () =>
    transport.linked ? JSON.stringify([a.source.id, b.source.id, transport.delta]) : null;
  const changedProject = () => dirty || savedCalibration !== calibration();
  function unsavedEdit() {
    if (!editing) return false;
    const base = issues.find((r) => r.id === editing.id);
    if (JSON.stringify(base?.rect ?? null) !== JSON.stringify(editing.rect)) return true;
    return (
      $('kind').value !== (base?.kind || 'fix') ||
      [...ML.fields, ['cause']].some(([key]) => $(key).value !== (base?.[key] ?? ''))
    );
  }
  window.addEventListener('beforeunload', (e) => {
    if (changedProject() || unsavedEdit()) {
      e.preventDefault();
      e.returnValue = true;
    }
  });
  function cancelEditor() {
    const close = () => {
      editing = null;
      render();
    };
    if (!unsavedEdit()) return close();
    const dialog = $('confirm-discard');
    dialog.returnValue = '';
    dialog.onclose = () => {
      if (dialog.returnValue === 'discard') close();
    };
    dialog.showModal();
  }
  $('cancel').onclick = $('discard').onclick = cancelEditor;

  $('back-current').onclick = () => {
    moved();
    render();
  };
  $('editor').onsubmit = (e) => {
    e.preventDefault();
    if (!editing) return;
    liveBox.finish();
    archiveBox.finish();
    if (!$('observation').value.trim()) {
      toast('请先写下可见现象。');
      return $('observation').focus();
    }
    for (const [field] of [...ML.fields, ['cause']]) editing[field] = $(field).value;
    editing.kind = $('kind').value;
    dirty = true;
    const isNew = editing.id === serial;
    if (isNew) {
      issues.push(editing);
      serial++;
    } else {
      issues[issues.findIndex((r) => r.id === editing.id)] = editing;
    }
    selected = editing;
    editing = null;
    shown = true;
    showEntries();
    render();
    $('entries')
      .querySelector('[data-issue="' + selected.id + '"]')
      ?.scrollIntoView({ block: 'nearest' });
    toast(isNew ? '已加入问题列表。请导出返工单或保存项目。' : '已更新问题，原截图与时间保持不变。');
  };
  $('issues').onclick = $('close-list').onclick = () => {
    shown = !shown;
    if (shown) showEntries();
    render();
  };
  const currentSources = (r) => r.a.source.id === a.source?.id && r.b.source.id === b.source?.id;
  function selectedIssues() {
    switch ($('export-scope').value) {
      case 'selected':
        return issues.filter((item) => item === selected);
      case 'current':
        return issues.filter(currentSources);
      default:
        return issues;
    }
  }
  const imageSize = (items) => items.reduce((v, r) => v + r.a.image.length + r.b.image.length, 0);
  function describeExport() {
    const items = selectedIssues();
    const previous = items.filter((r) => !currentSources(r));
    $('scope-label').hidden = $('scope-current').hidden && $('scope-selected').hidden;
    $('export-size').textContent =
      items.length + ' 条记录 · 内嵌图片约 ' + (imageSize(items) / 1048576).toFixed(1) + ' MB';
    $('export-ids').textContent = items.length
      ? '将导出 ' + items.map((r) => number(r.id)).join('、')
      : '';
    const warnings = [];
    if (!items.length) warnings.push('当前范围还没有记录。');
    if (previous.length)
      warnings.push('包含 ' + previous.length + ' 条其他视频的记录，发送前请确认范围。');
    if (selected && !items.includes(selected))
      warnings.push('不包含正在查看的 ' + number(selected.id) + '。');
    $('export-warning').hidden = !warnings.length;
    $('export-warning').textContent = warnings.join(' ');
    const current = $('export-current');
    current.hidden = $('export-scope').value !== 'current';
    current.textContent = current.hidden ? '' : 'A　' + a.source.name + '\nB　' + b.source.name;
    $('download').disabled = $('copy').disabled = !items.length;
  }
  function expandExport(visible) {
    $('export-list').hidden = !visible;
    $('export').setAttribute('aria-expanded', String(visible));
    if (visible) {
      const current = $('scope-current'),
        one = $('scope-selected');
      current.hidden = issues.every(currentSources) || !issues.some(currentSources);
      one.hidden = !selected || issues.length < 2;
      one.textContent = one.hidden ? '' : '仅所选记录 ' + number(selected.id);
      if ($('export-scope').selectedOptions[0]?.hidden) $('export-scope').value = 'all';
      describeExport();
    }
  }
  $('export-scope').onchange = describeExport;
  $('export').onclick = () => expandExport($('export-list').hidden);
  document.addEventListener('click', (e) => {
    if (!e.target.closest('#report-menu') || e.target.closest('#download,#copy')) expandExport(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('export-list').hidden) {
      e.preventDefault();
      expandExport(false);
      $('export').focus();
    }
  });
  $('download').onclick = () => {
    const items = selectedIssues();
    if (!items.length) return;
    try {
      ML.download(ML.reportBlob(items), 'MotionLab-返工单.html');
      toast('已请求下载 ' + items.length + ' 条记录。请在浏览器的下载列表中确认。');
    } catch {
      toast('生成失败，可能是图片过大。请保留此窗口，检查可用内存后重试。');
    }
  };
  async function copy() {
    $('agent-text').value = ML.reportText(selectedIssues());
    if (!$('agent').open) $('agent').showModal();
    const message = $('clipboard-state');
    try {
      await navigator.clipboard.writeText($('agent-text').value);
      message.textContent = '已复制，请同时附上导出的 HTML 返工单。';
    } catch {
      message.textContent = '无法自动写入剪贴板。已选中文本，请按 Ctrl+C 复制。';
      $('agent-text').select();
    }
  }
  $('copy').onclick = $('copy-again').onclick = copy;
  $('close-agent').onclick = () => $('agent').close();
  // Exchanging two live sources preserves their identities. Saved evidence remains
  // attached to the original direction even if the user swaps more than once.
  $('swap').onclick = () => {
    if (!canMark() || editing || archived) return;
    try {
      const media = tracks.map((t) => t.stageCurrent());
      moved();
      $('export-scope').value = 'all';
      curve.close();
      split.show(false);
      wantHeat = false;
      a.media = b.media = null;
      a.install(media[1]);
      b.install(media[0]);
      if (transport.linked) transport.delta = ms(-transport.delta);
      render();
      toast('已对调 A 与 B，已有记录仍保留原来的顺序。');
    } catch {
      toast('无法对调画面，请尝试分侧重新选择。');
    }
  };
  $('help').onclick = () => {
    transport.pauseAll();
    $('guide').showModal();
    $('guide').scrollTop = 0;
  };
  $('guide-close').onclick = () => $('guide').close();
  let activeTrack = a;
  document.addEventListener('pointerdown', (event) => {
    if (event.target.closest('#deck-a')) activeTrack = a;
    if (event.target.closest('#deck-b')) activeTrack = b;
  });
  window.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.isComposing || e.altKey || document.querySelector('dialog[open]'))
      return;
    if (
      (liveBox.gesture || archiveBox.gesture) &&
      !((e.ctrlKey || e.metaKey) && e.key === 'Enter' && editing)
    ) {
      e.preventDefault();
      if (e.key === 'Escape') {
        liveBox.finish(true);
        archiveBox.finish(true);
      }
      return;
    }
    if (e.repeat) return;
    if (e.ctrlKey || e.metaKey) {
      if (e.key === 'Enter' && editing) {
        e.preventDefault();
        $('editor').requestSubmit();
      } else if (e.key.toLowerCase() === 's' && !$('studio').hidden) {
        e.preventDefault();
        if (submitClock('保存项目')) return;
        if (editing) toast('请先保存或取消正在编辑的问题。');
        else if ($('save-project').disabled) toast($('save-project').title);
        else $('save-project').click();
      }
      return;
    }
    if (e.key === 'Escape' && !e.target.closest('.clock')) {
      if (editing) {
        e.preventDefault();
        cancelEditor();
      } else if (archived) $('back-current').click();
      else if (shown) $('close-list').click();
      return;
    }
    if (e.target.closest('input:not([type=range]),textarea,select,[contenteditable]')) return;
    if (e.key === '?') return $('help').click();
    if ($('studio').hidden || editing || archived || !$('export-list').hidden) return;
    if (e.code === 'Space' && !e.target.closest('button,summary,a,[role=button]')) {
      e.preventDefault();
      const active = transport.linked ? a : tracks.find((t) => t.playing) || activeTrack;
      $('play-' + active.key).click();
      return;
    }
    if (e.key === 'a' || e.key === 'b') activeTrack = e.key === 'a' ? a : b;
    const action = { a: 'play-a', b: 'play-b', l: transport.linked ? 'unlink' : 'align', m: 'mark' }[
      e.key.toLowerCase()
    ];
    if (action) {
      e.preventDefault();
      $(action).click();
    }
  });
  ML.projectUI({
    getState: () => ({
      tracks,
      issues,
      serial,
      dirty: changedProject(),
      linked: transport.linked,
      offset: transport.offset,
      rate: transport.rate,
      active: archived ? null : (selected?.id ?? null),
    }),
    markSaved: () => {
      dirty = false;
      savedCalibration = calibration();
    },
    commit(doc, media) {
      split.show(false);
      curve.close();
      importGeneration++;
      transport.pauseAll();
      moved();
      showStudio();
      wantHeat = false;
      for (let i = 0; i < 2; i++) tracks[i].install(media[i]);
      transport.linked = doc.aligned;
      transport.delta = doc.aligned ? doc.offset : 0;
      transport.speed(doc.speed);
      $('rate').value = String(doc.speed);
      $('export-scope').value = 'all';
      issues.length = 0;
      for (const r of doc.issues) issues.push(r);
      serial = doc.serial;
      selected =
        issues.find(
          (r) =>
            r.id === doc.active &&
            available(r) &&
            r.aligned === doc.aligned &&
            r.a.time === a.time &&
            r.b.time === b.time
        ) || null;
      shown = !!issues.length;
      dirty = false;
      savedCalibration = calibration();
      showEntries();
      render();
      $('entries').querySelector('.selected')?.scrollIntoView({ block: 'nearest' });
    },
  });
  render();
})();
