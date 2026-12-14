/* ==========================================================================
   images.js — 投喂区：上传、超限压缩、轮次窗口、清空
   图片一律存内存（base64），超过窗口就从 dataUrl 上抹掉
   ========================================================================== */
(function (AB) {
  'use strict';

  var MAX_BYTES = 3 * 1024 * 1024;
  var MAX_EDGE = 4096;
  function mb(b) { return (b / 1048576).toFixed(b < 1048576 ? 2 : 1) + 'MB'; }

  function fileToDataURL(file) {
    return new Promise(function (res, rej) {
      var r = new FileReader();
      r.onload = function (e) { res(e.target.result); };
      r.onerror = function () { rej(new Error('读文件失败')); };
      r.readAsDataURL(file);
    });
  }

  function loadImage(file) {
    return new Promise(function (res, rej) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () { URL.revokeObjectURL(url); res(img); };
      img.onerror = function () { URL.revokeObjectURL(url); rej(new Error('解码失败，可能不是有效图片')); };
      img.src = url;
    });
  }

  function encode(canvas, type, quality) {
    return new Promise(function (resolve, reject) {
      canvas.toBlob(function (blob) {
        if (blob) resolve(blob);
        else reject(new Error('图片编码失败'));
      }, type, quality);
    });
  }

  /* Preserve aspect ratio; use actual encoded bytes, not base64 length. */
  async function compress(img, file) {
    var ow = img.naturalWidth, oh = img.naturalHeight;
    var edge = Math.min(MAX_EDGE, Math.max(ow, oh));
    var c = document.createElement('canvas');
    try {
      for (var round = 0; round < 32; round++) {
        var scale = edge / Math.max(ow, oh);
        var w = Math.max(1, Math.round(ow * scale));
        var h = Math.max(1, Math.round(oh * scale));
        c.width = w; c.height = h;
        var ctx = c.getContext('2d');
        if (!ctx) throw new Error('无法创建图片画布');
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(img, 0, 0, w, h);
        // WebP preserves alpha; PNG fallback also preserves transparency.
        var type = 'image/webp';
        var best = await encode(c, type, 0.94);
        if (best.size <= MAX_BYTES) return {dataUrl: await fileToDataURL(best), before: file.size, after: best.size, w: w, h: h};
        var low = await encode(c, type, 0.80);
        if (low.size <= MAX_BYTES) {
          best = low;
          var lo = 0.80, hi = 0.94;
          for (var i = 0; i < 5; i++) {
            var q = (lo + hi) / 2;
            var candidate = await encode(c, type, q);
            if (candidate.size <= MAX_BYTES) { best = candidate; lo = q; }
            else hi = q;
          }
          return {dataUrl: await fileToDataURL(best), before: file.size, after: best.size, w: w, h: h};
        }
        if (edge === 1) break;
        edge = Math.max(1, Math.floor(edge * Math.max(0.5, Math.min(0.85, Math.sqrt(MAX_BYTES / low.size) * 0.95))));
      }
      throw new Error('无法将图片压缩至 3MB 以内');
    } finally { c.width = c.height = 1; }
  }

  /* ---------------- 收图 ---------------- */
  async function add(file) {
    if (!file || !/^image\//.test(file.type || '')) return;
    var dataUrl, info = '';
    try {
      /* 先解码看尺寸：文件不大但边长达 6000px 的图，模型照样吃不下 */
      var img = await loadImage(file);
      var big = Math.max(img.naturalWidth, img.naturalHeight) > MAX_EDGE;
      if (file.size > MAX_BYTES || big) {
        AB.toast('压缩中… ' + mb(file.size));
        var r = await compress(img, file);
        dataUrl = r.dataUrl;
        info = mb(r.before) + ' → ' + mb(r.after) + '（' + img.naturalWidth + '×' + img.naturalHeight + ' → ' + r.w + '×' + r.h + '）';
      } else {
        dataUrl = await fileToDataURL(file);
      }
    } catch (e) {
      AB.toast('读图失败：' + e.message);
      return;
    }
    var id = 'i' + Date.now() + Math.random().toString(36).slice(2, 6);
    AB.state.imgs.set(id, { dataUrl: dataUrl, active: true, round: AB.state.round + 1 });
    AB.state.pending = id;
    renderPending();
    renderGrid();
    if (info) AB.note('图片已压缩：' + info);
  }

  /* ---------------- 渲染 ---------------- */
  function renderGrid() {
    var g = AB.$('#grid');
    if (!g) return;
    g.innerHTML = '';
    AB.state.imgs.forEach(function (im) {
      var d = document.createElement('div');
      d.className = 'thumb' + (im.active ? '' : ' gone');
      d.innerHTML = (im.active ? '<img src="' + im.dataUrl + '">' : '') +
        '<div class="ph">MEMORY<br>PURGED</div><div class="tag">#' + im.round + '</div>';
      d.title = im.active ? '第 ' + im.round + ' 轮图片' : '已超出窗口，图片数据已清除';
      im.el = d;
      g.appendChild(d);
    });
    var act = 0;
    AB.state.imgs.forEach(function (im) { if (im.active) act++; });
    AB.$('#imgCnt').textContent = act + ' 张';
    renderRounds();
  }

  function renderRounds() {
    var el = AB.$('#rounds');
    if (!el) return;
    el.innerHTML = '';
    var L = AB.limit();
    for (var i = 1; i <= L; i++) {
      var r = AB.state.round - L + i;
      var s = document.createElement('i');
      if (r <= 0) {
        s.className = '';
      } else {
        var live = false;
        AB.state.imgs.forEach(function (im) { if (im.round === r) live = true; });
        s.className = live ? 'on' : 'dead';
      }
      el.appendChild(s);
    }
    if (AB.$('#limNote')) AB.$('#limNote').textContent = L;
  }

  function renderPending() {
    var p = AB.$('#pending');
    if (!p) return;
    p.innerHTML = '';
    if (!AB.state.pending) return;
    var im = AB.state.imgs.get(AB.state.pending);
    if (!im) { AB.state.pending = null; return; }
    var c = document.createElement('div');
    c.className = 'pchip';
    c.innerHTML = '<img src="' + im.dataUrl + '"><b>#' + (AB.state.round + 1) + '</b>';
    c.title = '点击取消这张图';
    c.onclick = function () {
      AB.state.imgs.delete(AB.state.pending);
      AB.state.pending = null;
      renderPending(); renderGrid();
    };
    p.appendChild(c);
  }

  /* ---------------- 轮次窗口 ---------------- */
  function prune() {
    var n = 0, L = AB.limit();
    AB.state.imgs.forEach(function (im) {
      if (im.active && (AB.state.round - im.round) >= L) {
        im.active = false;
        im.dataUrl = '';
        if (im.el) {
          im.el.classList.add('gone');
          var t = im.el.querySelector('img');
          if (t) t.remove();
        }
        n++;
      }
    });
    if (n) {
      renderGrid();
      AB.note('第 ' + AB.state.round + ' 轮：超出窗口的 ' + n + ' 张图片已从内存抹除，之后只保留文字记忆。');
    }
  }

  /* 手动清空：数据置空，界面上的缩略图一并标记已清除 */
  function clearAll() {
    var n = 0;
    AB.state.imgs.forEach(function (im) {
      if (im.active) n++;
      im.active = false;
      im.dataUrl = '';
    });
    AB.state.pending = null;
    AB.$all('.msg.u img').forEach(function (img) {
      var d = document.createElement('div');
      d.className = 'purged';
      d.textContent = 'PURGED';
      img.replaceWith(d);
    });
    renderGrid();
    renderPending();
    AB.note(n ? ('已清空 ' + n + ' 张图片缓存，接下来只能靠文字记忆改词。') : '当前没有可清的图片缓存。');
  }

  AB.images = {
    add: add,
    renderGrid: renderGrid,
    renderRounds: renderRounds,
    renderPending: renderPending,
    prune: prune,
    clearAll: clearAll
  };
})(window.AB);
