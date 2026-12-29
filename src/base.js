'use strict';
window.ML = (() => {
  const $ = (id) => document.getElementById(id);
  const clamp = (x, low, high) => Math.min(high, Math.max(low, x));
  const ms = (seconds) => Math.round(seconds * 1000) / 1000;
  const time = (seconds) => {
    const n = Math.round(Math.abs(seconds) * 1000);
    const pad = (v) => String(v).padStart(2, '0');
    return (
      (seconds < 0 ? '−' : '') +
      (n >= 3600000 ? pad(Math.floor(n / 3600000)) + ':' : '') +
      pad(Math.floor(n / 60000) % 60) +
      ':' +
      pad(Math.floor(n / 1000) % 60) +
      '.' +
      String(n % 1000).padStart(3, '0')
    );
  };
  function parseTime(input) {
    const parts = input.trim().replaceAll('：', ':').replace('，', '.').replace(',', '.').split(':');
    if (
      parts.length > 3 ||
      !parts.every((p, i) => (i === parts.length - 1 ? /^(?:\d+\.?\d*|\.\d+)$/ : /^\d+$/).test(p))
    )
      return NaN;
    if (parts.slice(1).some((p) => Number(p) >= 60)) return NaN;
    return parts.reduce((acc, p) => acc * 60 + Number(p), 0);
  }
  const signed = (n) => (ms(n) >= 0 ? '+' : '') + ms(n).toFixed(3) + ' s';
  const number = (n) => '#' + String(n).padStart(2, '0');
  const icon = (name, size = 17) => {
    const body = window.motionIcons[name];
    if (!body) throw new Error('Missing icon: ' + name);
    return (
      '<svg viewBox="0 0 24 24" width="' +
      size +
      '" height="' +
      size +
      '" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      body +
      '</svg>'
    );
  };
  function insertIcons(root = document) {
    for (const node of root.querySelectorAll('i[data-icon]')) {
      node.outerHTML = icon(node.dataset.icon, Number(node.dataset.size) || 17);
    }
  }
  const raf = () => new Promise((resolve) => requestAnimationFrame(resolve));
  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  let toastTimer;
  function toast(text) {
    clearTimeout(toastTimer);
    $('toast').textContent = text;
    $('toast').hidden = false;
    toastTimer = setTimeout(() => {
      $('toast').hidden = true;
    }, 3500);
  }
  // Local classic script avoids file-origin fetch and canvas origin restrictions.
  let loading;
  async function sampleFiles() {
    if (!window.motionSamples) {
      loading ??= new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = 'samples/embedded.js';
        s.onload = resolve;
        s.onerror = () => {
          loading = null;
          reject(new Error('样例未加载，请先完整解压文件夹。'));
        };
        document.head.append(s);
      });
      await loading;
    }
    return window.motionSamples.map((encoded, i) => {
      const data = atob(encoded);
      const bytes = new Uint8Array(data.length);
      for (let j = 0; j < bytes.length; j++) bytes[j] = data.charCodeAt(j);
      return new File([bytes], i ? 'B.mp4' : 'A.mp4', { type: 'video/mp4', lastModified: 0 });
    });
  }
  return {
    $,
    clamp,
    time,
    parseTime,
    ms,
    signed,
    number,
    icon,
    insertIcons,
    raf,
    download,
    toast,
    sampleFiles,
  };
})();
