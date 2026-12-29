'use strict';
(() => {
  const { time, number, signed } = ML;
  function escapeHTML(text) {
    return String(text).replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  }
  const fields = [
    ['observation', '可见现象'],
    ['expected', '预期效果'],
    ['keep', '需保留的部分'],
    ['retest', '复验动作'],
  ];
  const categories = { fix: '修复要求', check: '回归对照', note: '待核实' };
  const defaultValue = '未填写';
  const style = `
  :root{font-family:Inter,"Segoe UI","PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;color:#1b2024;background:#f1f3f4;line-height:1.55}
  *{box-sizing:border-box}body{max-width:1320px;margin:auto;padding:36px clamp(14px,4vw,64px) 60px}
  header,.top,.label,.file,.mast{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.mast,header,.top,.file{justify-content:space-between}
  .brand{display:inline-flex;align-items:center;gap:9px;font-size:19px;letter-spacing:-.7px;font-weight:750}
  .logo{display:inline-flex;align-items:center;justify-content:center;width:29px;height:27px;background:#172521;color:#b5f66c;letter-spacing:-1px;border-radius:7px;font:bold italic 19px Arial}
  .mast{margin-bottom:28px}h1,h2,h3,p,figure{margin:0}h1{font-size:clamp(25px,3.2vw,38px);line-height:1.22;letter-spacing:-.04em}h2{font-size:19px}
  .sub,.file,footer,.note{color:#58646b;font-size:13px}.sub{margin:10px 0 0}
  .mono,.tag,code{font-family:Consolas,"SFMono-Regular",monospace;font-variant-numeric:tabular-nums}
  .count{background:#d8ecdc;color:#215c3f;border-radius:7px;padding:6px 12px;font-size:14px;font-weight:bold}
  article{background:white;border:1px solid #d6dbdd;border-radius:16px;padding:clamp(14px,2.4vw,30px);margin:26px 0;break-inside:avoid;box-shadow:0 3px 6px #20232103}
  .top{border-bottom:1px solid #e3e5e7;padding-bottom:15px;margin-bottom:20px}
  .tag{font-weight:700;color:white;background:#1d2b29;padding:5px 9px;border-radius:6px;line-height:1.3}
  .grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
  .file{justify-content:flex-start;gap:6px;margin:6px 0 12px;overflow-wrap:anywhere}.file bdi{min-width:0}
  .label{gap:9px}.label code{margin-left:auto;font-size:14px;font-weight:650}.side{background:#e0f3ee;color:#1a664d;font:bold 14px Arial;border-radius:5px;padding:4px 8px}.b .side{background:#eeeaff;color:#613baf}
  .imagebox{position:relative;display:block;margin:auto;max-width:100%;line-height:0;overflow:hidden;border-radius:5px;outline:1px solid #14191720}
  .imagebox img{width:100%;height:auto;display:block}.region{position:absolute;border:3px solid #ff315d;box-shadow:inset 0 0 0 1px #fff,0 0 0 1px #43061a99}
  dl{margin:12px 0 0}dt{font-size:13px;color:#506069;font-weight:600}dd{white-space:pre-wrap;overflow-wrap:anywhere;margin:5px 0 0;font-size:15px}
  .data{margin:15px 0;background:#f5f7f8;padding:10px 13px;color:#4b595e;border-radius:6px;font-size:13px;overflow-wrap:anywhere}
  .local{margin-top:7px}.color{white-space:nowrap}
  .color i{display:inline-block;width:13px;height:13px;border-radius:3px;margin-right:6px;vertical-align:-1px;outline:1px solid #131d243d}
  .data b{color:#1e3539}.copy{gap:14px 28px;margin:15px 0 22px}.copy>div{min-width:0;padding:8px 0}.cause{border-top:1px solid #e3e5e7;padding-top:14px}.cause dd{font-size:14px}
  .hi{color:#9d2b48}footer{line-height:1.8}footer p+p{margin-top:6px}
  @media(max-width:700px){.grid{grid-template-columns:minmax(0,1fr)}.copy{gap:6px}.top{align-items:flex-start}.mast{margin-bottom:18px}}
  @media print{body{padding:0}:root{background:white}*{print-color-adjust:exact;-webkit-print-color-adjust:exact}article{box-shadow:none}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
  `;
  function boxText(record) {
    if (!record.rect) return '未框选';
    const { x, y, w, h } = record.rect;
    const { width, height } = record.b.source;
    const left = Math.round(x * width),
      top = Math.round(y * height);
    return `B 左上角 (${left}, ${top})，宽 ${Math.round((x + w) * width) - left} × 高 ${Math.round((y + h) * height) - top} px`;
  }
  function region(record) {
    if (!record.rect) return '';
    const { x, y, w, h } = record.rect;
    return `<span class="region" style="left:${x * 100}%;top:${y * 100}%;width:${w * 100}%;height:${h * 100}%"></span>`;
  }
  function figure(record, key) {
    const { source, time: t, image } = record[key];
    const desc = key === 'a' ? 'A 参考版' : 'B 开发版';
    return `<figure class="${key}">
    <figcaption><div class="label"><b class="side">${desc[0]}</b><b>${desc.slice(2)}</b><code>${time(t)}</code></div>
    <div class="file"><bdi>${escapeHTML(source.name)}</bdi> · ${source.width} × ${source.height}</div></figcaption>
    <span class="imagebox" style="max-width:min(100%, ${Math.round((620 * source.width) / source.height)}px)">
      <img class="shot-${key}" src="${escapeHTML(image)}" alt="${number(record.id)} 图 ${desc} ${time(t)}">${key === 'b' ? region(record) : ''}
    </span></figure>`;
  }
  function localSummary(local, swatch = false) {
    if (!local) return '';
    const color = (side, values) => {
      const label = side + ' (' + values.join(', ') + ')';
      return swatch
        ? '<span class="color"><i style="background:rgb(' +
            values.join(',') +
            ')"></i>' +
            label +
            '</span>'
        : label;
    };
    return (
      '框内 RGB 平均绝对差 ' +
      local.mae.toFixed(3) +
      ' / 255（在 ' +
      local.width +
      ' × ' +
      local.height +
      ' 上取 ' +
      local.w +
      ' × ' +
      local.h +
      ' 像素）　框内平均 RGB　' +
      color('A', local.left) +
      '　' +
      color('B', local.right)
    );
  }
  function issueHTML(record) {
    return `<article data-id="${record.id}">
      <div class="top"><div class="label"><span class="tag">${number(record.id)}</span><h2>${categories[record.kind] || '修复要求'}</h2></div>
      <div class="note">${record.aligned ? '已手动对齐' : '独立取时'} · B − A <b class="mono">${signed(record.offset)}</b></div></div>
      <div class="grid">${figure(record, 'a')}${figure(record, 'b')}</div>
      <div class="data"><b>测量数据　</b>${record.rect ? '<span class="hi">红框</span> · ' : ''}${boxText(record)}${record.diff ? '　|　全画面 RGB 平均绝对差 ' + record.diff.mae.toFixed(3) + ' / 255（' + record.diff.width + ' × ' + record.diff.height + '）' : ''}
        ${record.local ? '<p class="local">' + localSummary(record.local, true) + '</p>' : ''}</div>
      <h2>人工观察与要求</h2>
      <dl class="copy grid">${fields.map(([key, label]) => `<div><dt>${label}</dt><dd>${escapeHTML(record[key] || defaultValue)}</dd></div>`).join('')}</dl>
      <dl class="cause"><dt>可能原因 · 待核实</dt><dd>${escapeHTML(record.cause || '未知')}</dd></dl>
    </article>`;
  }
  function reportBlob(issues, date = new Date()) {
    const head = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
    <title>动效返工单 · MotionLab</title><style>${style}</style></head>
    <body><div class="mast"><div class="brand"><span class="logo">///</span>MotionLab</div><div class="note">导出于 ${escapeHTML(date.toLocaleString('zh-CN', { hour12: false }))} · 本地时间</div></div>
    <header><h1>动效返工单</h1><span class="count">共 ${issues.length} 条记录</span></header>
    <p class="sub">以 A 为参考，修改 B。图号与记录编号对应，红框标出要复查的区域。时间码精确显示到毫秒，偏移量 = B 时间 − A 时间。</p>
    <main>`;
    const tail = `</main>
    <footer><p>两版截图已内嵌，可离线复查。位置以 B 原图左上角为原点。时间码是视频定位时间，实际画面取决于解码帧。</p>
    <p>像素差异仅用于定位。RGB 来自浏览器解码画面，色彩转换、压缩、随机效果或滚动节奏均会影响数值。代码原因与性能需另行验证。</p></footer>
    </body></html>`;
    return new Blob([head, ...issues.map((record) => new Blob([issueHTML(record)])), tail], {
      type: 'text/html;charset=utf-8',
    });
  }
  function reportText(issues) {
    const lines = [
      '动效返工单 · MotionLab',
      '请对照随附 HTML 的同编号截图，以 A 为参考修改 B。按各条复验动作检查，并反馈结果与未确认项。',
    ];
    for (const r of issues) {
      lines.push(
        '',
        number(r.id) + ' ' + categories[r.kind] + ' · 请见图 ' + number(r.id) + ' A / B',
        'A 参考版　' + r.a.source.name + '　' + time(r.a.time),
        'B 开发版　' + r.b.source.name + '　' + time(r.b.time),
        '偏移 B − A　' + signed(r.offset) + (r.aligned ? '（已手动对齐）' : '（独立取时）'),
        '标记位置　' + boxText(r)
      );
      if (r.diff)
        lines.push(
          '全画面 RGB 平均绝对差　' +
            r.diff.mae.toFixed(3) +
            ' / 255（' +
            r.diff.width +
            ' × ' +
            r.diff.height +
            '，仅用于定位）'
        );
      if (r.local) lines.push(localSummary(r.local));
      for (const [key, label] of fields) lines.push(label + '　' + (r[key] || defaultValue));
      lines.push('可能原因（待核实）　' + (r.cause || '未知'));
    }
    return lines.join('\n');
  }
  Object.assign(ML, { reportBlob, reportText, fields, boxText, categories });
})();
