'use strict';
(() => {
  const { $ } = ML;
  function attach(root) {
    const input = root.querySelector('.divider');
    const set = () => root.style.setProperty('--split', input.value + '%');
    set();
    input.addEventListener('input', set);
  }
  attach($('artboard'));
  function splitView(a, b) {
    attach($('wipe-plane'));
    let requested = false,
      last = '';
    const panel = $('wipe-panel');
    function show(value) {
      requested = value;
    }
    function update(blocked, reset) {
      if (reset) requested = false;
      $('wipe').setAttribute('aria-pressed', String(requested));
      $('wipe').title = blocked || '拖动分隔线对比两幅画面，左侧 A，右侧 B';
      $('wipe').disabled = !!blocked;
      $('pair').classList.toggle('wiping', requested);
      panel.hidden = !requested;
      if (!requested) {
        if (last) {
          $('wipe-a').width = $('wipe-b').width = 0;
          last = '';
        }
        return false;
      }
      panel.classList.toggle('waiting', !!blocked);
      $('wipe-progress').hidden = !blocked;
      const key = a.revision + '/' + b.revision;
      if (!blocked && last !== key) {
        for (const track of [a, b]) {
          const dest = $('wipe-' + track.key);
          dest.width = track.frame.width;
          dest.height = track.frame.height;
          dest.getContext('2d', { alpha: false }).drawImage(track.frame, 0, 0);
          $('wipe-name-' + track.key).textContent = track.source.name;
        }
        $('wipe-plane').style.setProperty('--aspect', a.source.width / a.source.height);
        last = key;
      }
      return true;
    }
    return { show, update };
  }
  ML.splitView = splitView;
})();
