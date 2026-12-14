/* ==========================================================================
   app.js — 装配层：把各模块接起来，管事件和启动
   业务逻辑不写在这里，这里只负责「谁来调谁」
   ========================================================================== */
(function (AB) {
  'use strict';

  var $ = AB.$;

  /* ============================ 预设包下拉 ============================ */
  /* 两套预设 id 可能同名（都叫 standard），所以分开存，切模式不互相覆盖 */
  function presetKey() {
    var m = AB.prompt.mode && AB.prompt.mode();
    if (m === 'mossjson') return 'presetMossJson';
    if (m === 'moss') return 'presetMoss';
    return (m === 'krea2') ? 'presetK2' : 'preset';
  }
  function renderPresets() {
    var sel = $('#presetSel');
    if (!sel) return;
    var key = presetKey();
    var list = AB.prompt.presets();
    sel.replaceChildren();
    var groups = new Map();
    list.forEach(function (p) {
      var parent = sel;
      if (AB.mode === 'mossjson' && p.group) {
        if (!groups.has(p.group)) {
          var group = document.createElement('optgroup');
          group.label = p.group;
          groups.set(p.group, group);
          sel.appendChild(group);
        }
        parent = groups.get(p.group);
      }
      var option = new Option(p.name, p.id);
      option.title = p.desc || '';
      parent.appendChild(option);
    });
    /* 换模式后 preset 可能还是另一套的 id，落回这套的第一个 */
    var ids = list.map(function (p) { return p.id; });
    if (ids.indexOf(AB.state.cfg[key]) < 0) AB.state.cfg[key] = ids[0] || '';
    sel.value = AB.state.cfg[key];
    updatePresetNote();
  }
  function updatePresetNote() {
    var p = AB.prompt.presets().filter(function (x) { return x.id === $('#presetSel').value; })[0];
    $('#presetSel').title = p ? p.desc : '';
  }

  /* ============================ 参考词库 ============================ */
  function curLibs() {
    var c = AB.state.cfg;
    return Array.isArray(c.libs) ? c.libs : (c.libs = []);
  }
  function renderLib() {
    var box = $('#libList');
    if (!box) return;
    var custom = AB.state.cfg.libMode === 'custom';
    var libs = AB.prompt.library();

    box.innerHTML = libs.length
      ? libs.map(function (l) {
          return '<label class="mck"><input type="checkbox" data-id="' + AB.esc(l.id) + '"' +
            (curLibs().indexOf(l.id) >= 0 ? ' checked' : '') + '>' +
            '<span>' + AB.esc(l.name) + '</span><em>' +
            (l.tier === 'nsfw' ? 'NSFW · ' : '') + l.text.length + ' 字</em></label>';
        }).join('')
      : '<div class="hint" style="margin:8px">没有词库</div>';

    AB.$all('#libList input').forEach(function (c) {
      c.disabled = !custom;
      c.style.opacity = custom ? '1' : '.45';
      c.onchange = function () {
        var id = c.dataset.id;
        var arr = curLibs().slice();
        if (c.checked) { if (arr.indexOf(id) < 0) arr.push(id); }
        else arr = arr.filter(function (x) { return x !== id; });
        AB.state.cfg.libs = arr;
        updateLibNote();
        updateLibTip();
        AB.persist();
      };
    });
    updateLibNote();
    updateLibTip();
  }
  function updateLibNote() {
    var el = $('#libNote');
    if (!el) return;
    el.textContent = (AB.state.cfg.libMode === 'custom')
      ? ('自定义：已勾 ' + curLibs().length + ' 章')
      : ('当前是 ' + (AB.state.cfg.libMode === 'sfw' ? 'SFW' : 'NSFW') + ' 模式，勾选需切到自定义');
  }
  function updateLibTip() {
    var el = $('#libTip');
    if (!el) return;
    var ids = AB.prompt.libIds(AB.state.cfg.libMode, curLibs());
    var chars = AB.prompt.libChars(ids);
    el.textContent = ids.length
      ? (ids.length + ' 章 · ' + (chars / 10000).toFixed(1) + '万字')
      : '不挂词库';
  }

  /* ============================ AI 人格校准 ============================ */
  function personaDefault() {
    return (window.AB_PERSONA && window.AB_PERSONA.text) || '';
  }
  function notePersona() {
    var el = $('#cPersonaNote');
    if (!el) return;
    var own = (AB.state.cfg.personaText || '').trim();
    var txt = own || personaDefault();
    el.textContent = (AB.state.cfg.personaOn === false)
      ? '已关掉：只跑预设包。'
      : ((own ? '自定义 ' : '默认包 ') + txt.length + ' 字符，每个请求都会贴在最前面。');
  }

  /* ============================ 背景图 ============================ */
  function applyBg(v) {
    var n = Math.max(0, Math.min(60, parseInt(v, 10)));
    if (isNaN(n)) n = 16;
    document.documentElement.style.setProperty('--bg-img', String(n / 100));
    var box = $('#cBgVal');
    if (box) box.textContent = n + '%';
    var slider = $('#cBg');
    if (slider && String(n) !== slider.value) slider.value = n;
    return n;
  }

  /* 背景图那块的小字：把当前用的是哪张图说清楚 */
  function noteBg(ui) {
    var el = $('#bgHint');
    if (!el) return;
    var name = (ui && ui.bg_image && ui.bg_exists) ? ui.bg_image : 'assets/bg.jpg（默认）';
    el.textContent = '0 = 纯底色，数值越大背景越显。当前图：' + name + '，换图在启动器里选。';
  }

  /* ============================ 模式外观 ============================ */
  /* anima 和 krea2 共用一个界面，这里处理两种模式下的差异：
     牌子名、danbooru 词库的去留、空态文案、输入框提示、标题 */
  var MODE_TXT = {
    anima: {
      et: '只出正向提示词',
      es: '丢图 + 一句话（可空），拿回一整段可直接复制的 prompt。<br>' +
          '想改？下一轮直接说「改成黑发」「去掉场景」，其他一个字都不会动。',
      ph: '补充要求（可空）：反推这张图 / 只留人物和服装 / 改成夜景…',
      title: 'Anima 反推 · 反推台'
    },
    krea2: {
      et: '只出 Krea2/Qwen 两段式',
      es: '第一行元信息 tag（画质 / 美学 / 画风 / 分级），空一行，接着一整段英文散文。<br>' +
          '画面内容不拆 tag。想改？下一轮直接说「只要人物」「光写足点」，设定一个字都不动。',
      ph: '补充要求（可空）：反推这张图 / 只要人物和光影 / 压缩到 60 词…',
      title: 'Krea2/Qwen 反推 · 反推台'
    },
    moss: {
      et: 'MOSS · 标准图片',
      es: '输出两段：清洗后的 tag 行、空行、<|块名|>分块正文。负面不输出。<br>' +
          '丢图、丢 tag 串、或只写一句话都行。想改？下一轮说「换成夜景」「只留人物」即可。',
      ph: '反推这张图 / 一句需求 / 一串 tag —— 例：雨夜便利店门口等车的少女',
      title: 'MOSS 反推 · 标准图片'
    },
    mossjson: {
      et: 'MOSS · Layout JSON',
      es: '交一份官方 Layout JSON：summary + items（每个物体一个框、一句内容）。<br>' +
          '要物体精确互锁、图内落字、或一页多格时用这个；普通场景还是走「标准图片」更省字。',
      ph: '写一个画面：雨夜便利店门口，她刚把伞收起来… / 或丢一张图反推成 JSON',
      title: 'MOSS 反推 · Layout JSON'
    }
  };

  function applyMode() {
    var m = (AB.prompt.mode && AB.prompt.mode()) || 'anima';
    var t = MODE_TXT[m] || MODE_TXT.anima;
    var noLib = (m !== 'anima');           /* 词库只有 anima 吃 */

    /* 挂个类名，CSS 想按模式微调时有抓手 */
    document.body.classList.toggle('k2', noLib);
    document.documentElement.setAttribute('data-mode', m);

    var brand = $('#brandName');
    if (brand) {
      brand.textContent = (m === 'mossjson') ? 'MOSS·JSON'
        : (m === 'moss') ? 'MOSS'
        : (m === 'krea2' ? 'KREA2' : 'ANIMA');
    }

    /* danbooru tag 词库只对 anima 有意义：顶栏两个字段 + 设置里整块都收掉 */
    ['#libMode', '#libTip'].forEach(function (sel) {
      var el = $(sel);
      if (!el) return;
      var box = el.closest ? el.closest('.field') : null;
      if (box) box.style.display = noLib ? 'none' : '';
    });
    var libSec = $('#libSec');
    if (libSec) libSec.hidden = noLib;

    /* 投喂区文案：JSON / 标准图片都照常丢图 */
    var poem = false;
    var rh = document.querySelector('.rail .rhead span');
    if (rh) rh.textContent = poem ? '参考画面（可空）' : '投喂区';
    var dph = document.querySelector('#drop .dph');
    if (dph) {
      dph.innerHTML = poem
        ? '丢现成漫画页<br><span>或只写一句话</span>'
        : '拖图片进来<br><span>或点击 / Ctrl+V</span>';
    }

    /* 空态文案和输入提示跟着换，别让人拿 anima 的说明看漫画的输出 */
    var et = $('#chatEmpty .et'), es = $('#chatEmpty .es'), tx = $('#txt');
    if (et) et.textContent = t.et;
    if (es) es.innerHTML = t.es;
    if (tx) tx.placeholder = t.ph;

    document.title = t.title;
  }

  /* ============================ 视图切换 ============================ */
  var VIEWS = ['reverse', 'dan', 'preset'];
  function showView(name) {
    if (VIEWS.indexOf(name) < 0) name = 'reverse';
    var boxes = { reverse: $('#viewReverse'), dan: $('#viewDan'), preset: $('#viewPreset') };
    if (!boxes.reverse || !boxes.dan) return;
    VIEWS.forEach(function (k) { if (boxes[k]) boxes[k].hidden = (k !== name); });
    AB.$all('#viewTabs button').forEach(function (b) {
      b.classList.toggle('on', b.dataset.view === name);
    });
    AB.state.cfg.view = name;
    AB.persist();
    /* 模型预设页：第一次切过去确保清单在 */
    if (name === 'preset' && AB.preset) AB.preset.load();
  }

  /* ============================ 组请求 ============================ */
  function buildMessages(userText, imgId) {
    var out = [{ role: 'system', content: AB.prompt.system() }];

    AB.state.msgs.slice(-14).forEach(function (m) {
      if (m.role === 'assistant') {
        out.push({ role: 'assistant', content: m.text });
        return;
      }
      var im = m.img ? AB.state.imgs.get(m.img) : null;
      var plain = m.text + (im && !im.active ? '（该轮图片已超出窗口清除，只能依据文字修改）' : '');
      if (im && im.active) {
        out.push({ role: 'user', content: [
          { type: 'text', text: plain },
          { type: 'image_url', image_url: { url: im.dataUrl } }
        ]});
      } else {
        out.push({ role: 'user', content: plain });
      }
    });

    var cur = imgId ? AB.state.imgs.get(imgId) : null;
    if (cur && cur.active) {
      out.push({ role: 'user', content: [
        { type: 'text', text: userText },
        { type: 'image_url', image_url: { url: cur.dataUrl } }
      ]});
    } else {
      out.push({ role: 'user', content: userText });
    }
    return out;
  }

  /* ============================ 发送 ============================ */
  /* run 只管跑一轮：userText 和 imgId 都得是定好的 */
  async function run(userText, imgId, savedTarget) {
    var S = AB.state;
    if (S.busy) return;
    var target=null;
    if(AB.prompt.mode()==='mossjson') {try{target=savedTarget===undefined?AB.mossEditor.target():savedTarget;}catch(e){AB.toast(e.message);return;}}
    var p = AB.clients.current();
    if (!p) { AB.toast('先去设置里添加连接'); return; }
    if (!S.cfg.model) { AB.toast('这个连接还没勾选模型'); return; }

    /* 图要是已经被清掉了，这轮退化成纯文字 */
    var im = imgId ? S.imgs.get(imgId) : null;
    if (!(im && im.active)) imgId = null;

    if (imgId) {
      S.round++;
      im.round = S.round;
    }
    S.pending = null;
    AB.images.renderPending();

    AB.chat.user(userText, imgId);
    S.msgs.push({ role: 'user', text: userText, img: imgId || null });
    AB.images.renderGrid();
    AB.images.prune();

    S.busy = true;
    S.aborted = false;
    $('#send').disabled = true;
    var stopBtn = $('#stopBtn');
    if (stopBtn) stopBtn.hidden = false;          /* 跑起来才亮出终止键 */

    var bubble = AB.chat.assistant('', imgId);
    var pre = bubble.querySelector('pre');
    pre.textContent = '…';

    /* 这一发的终止开关：输入区那个 ■ 一按，流当场断掉 */
    var ctl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    S.abort = ctl;

    try {
      var final = await AB.net.chat({
        model: S.cfg.model,
        messages: buildMessages(userText + (target ? "\n必须使用目标画布 "+target.width+" × "+target.height+"，所有绝对 xyxy 坐标按该画布重新构图。" : ""), imgId),
        stream: true,
        temperature: 0.6
      }, function (partial, meta) {
        if (partial) {
          pre.textContent = partial;
        } else if (meta && meta.thinking) {
          /* 推理模型先想半天，给个进度别让人以为卡死 */
          pre.textContent = '…（模型在思考，已想 ' + meta.thinking + ' 字）';
        }
        $('#chat').scrollTop = $('#chat').scrollHeight;
      }, ctl ? ctl.signal : undefined);

      var cleaned = AB.prompt.clean(final) || (final || '').trim();
      if(target && cleaned){try{cleaned=JSON.stringify(AB.mossEditor.resize(AB.mossEditor.parse(cleaned),target.width,target.height),null,2);}catch(e){AB.toast("JSON 无法校验目标尺寸，请检查结果");}}
      pre.textContent = cleaned || '(这个模型什么都没返回 —— 换个模型，或检查连接模式)';
      if (!cleaned) pre.style.color = 'var(--bad)';

      /* ask / img 记下来，「重跑这次」要用 */
      S.msgs.push({ role: 'assistant', text: cleaned, ask: userText, img: imgId || null, target: target });
      bubble.dataset.mi = String(S.msgs.length - 1);
    } catch (err) {
      var aborted = S.aborted ||
        (err && (err.name === 'AbortError' || /abort/i.test(String(err.message || ''))));
      var partial = (pre.textContent || '').trim();

      if (aborted) {
        /* 手动终止：半成品不扔，留在气泡里，下一轮可以接着改 */
        if (partial && partial !== '…') {
          var keep = AB.prompt.clean(partial) || partial;
          pre.textContent = keep;
          S.msgs.push({ role: 'assistant', text: keep, ask: userText, img: imgId || null });
          bubble.dataset.mi = String(S.msgs.length - 1);
          AB.note('已终止本轮 —— 上面是终止前收到的部分，可以接着让它改');
        } else {
          bubble.remove();
          S.msgs.pop();
          AB.note('已终止本轮，没收到内容');
        }
      } else {
        pre.remove();
        bubble.insertAdjacentHTML('afterbegin',
          '<div class="err">连不上／出错：' + AB.esc(err.message) +
          '<br>' + (S.cfg.mode === 'direct'
            ? '直连被跨域拦了的话，改成代理模式：先双击 start.bat 再刷新本页。'
            : '确认 start.bat 开着，且设置里的代理地址是 http://127.0.0.1:8899') + '</div>');
        S.msgs.pop();
      }
    } finally {
      S.busy = false;
      S.abort = null;
      $('#send').disabled = false;
      if (stopBtn) stopBtn.hidden = true;
    }
  }

  /* 点发送：料从输入框和待发送区取 */
  function send() {
    var text = $('#txt').value.trim();
    var pendingId = AB.state.pending;
    if (!text && !pendingId) { AB.toast('先丢一张图，或写句话'); return; }
    var m = (AB.prompt && AB.prompt.mode && AB.prompt.mode()) || 'anima';
    var tip = (m === 'moss' || m === 'mossjson') ? '反推这张图' : '反推这张图，只输出正向提示词';
    var ut = text || (pendingId ? tip : '沿用上一版，按我的要求修改');
    var target;
    if(m==='mossjson'){try{target=AB.mossEditor.target();}catch(e){AB.toast(e.message);return;}}
    $('#txt').value = '';
    autoSize();
    run(ut, pendingId, target);
  }

  /* 重跑某条结果对应的那一轮：要求原样、图片原样，直接再来一次 */
  function replay(mi) {
    var m = AB.state.msgs[mi];
    if (!m || !m.ask) { AB.toast('这条还没跑完，重不了'); return; }
    if (AB.state.busy) { AB.toast('正在跑，等这轮完'); return; }
    var im = m.img ? AB.state.imgs.get(m.img) : null;
    var alive = !!(im && im.active);
    if (m.img && !alive) AB.toast('原图已被清掉，这轮只按文字重跑');
    run(m.ask, alive ? m.img : null, m.target);
  }

  /* ============================ 设置抽屉 ============================ */
  var galConf = null;          // /api/danconf 拿回来的整份图库配置（三个站各一份）

  /* 站点换了：把该站存过的账号填进格子，顺便换提示语 */
  function fillGalFields(site) {
    var login = $('#cDanLogin'), key = $('#cDanKey'), hint = $('#cGalHint'), note = $('#danCfgNote');
    if (!login || !key) return;
    var one = site;
    if (galConf) {
      (galConf.sites || []).some(function (s) { if (s.id === site) { one = s; return true; } return false; });
    }
    var isSiteObj = one && one.id;
    var lname = isSiteObj ? (one.login || '') : '';
    var uname = isSiteObj ? (one.user_id || '') : '';
    var hasKey = isSiteObj ? !!one.has_key : false;
    login.value = site === 'gelbooru' ? (uname || lname) : lname;
    login.placeholder = site === 'gelbooru' ? 'user_id（Gelbooru 个人页里那串数字）'
      : (site === 'danbooru' ? '用户名' : '这个站不用填');
    login.disabled = (site === 'safebooru' || site === 'konachan');
    key.value = '';
    key.placeholder = hasKey ? '已保存（留空则不改）' : 'API Key';
    key.disabled = (site === 'safebooru' || site === 'konachan');
    if (hint) {
      hint.textContent = site === 'gelbooru'
        ? 'Gelbooru 不用填也能用（走网页版，一页 42 张）；填了 user_id + API Key 才走 dapi。'
        : (site === 'safebooru'
            ? 'Safebooru 不需要账号，填了代理就能搜。'
            : (site === 'konachan'
                ? 'Konachan 不需要账号，但它挂在 Cloudflare 后面，代理节点得能过验证。'
                : 'Danbooru 填了能突破匿名限制：一次能搜多个 tag，翻页也更远。'));
    }
    if (note) {
      note.textContent = site === 'gelbooru'
        ? (hasKey ? '已填 key，Gelbooru 可用' : '没填 key，Gelbooru 搜不了')
        : ((site === 'safebooru' || site === 'konachan') ? site + ' 免登录'
                                : (hasKey ? '已登录，一次可搜多个 tag' : '没填账号：一次最多搜 2 个 tag'));
    }
  }

  function openDrawer() {
    var c = AB.state.cfg;
    $('#cMode').value = c.mode;
    $('#cProxy').value = c.proxy;
    $('#cComfy').value = c.comfy || AB.DEFAULT_COMFY;
    $('#cLimit').value = String(AB.limit());
    applyBg(c.bgImg);
    if (AB.net.uiConf) {
      AB.net.uiConf().then(function (ui) {
        if (!ui) return;
        AB.applyUi(ui);
        applyBg(AB.state.cfg.bgImg);
        noteBg(ui);
      });
    }
    $('#cExtra').value = c.extra;
    var po = $('#cPersonaOn');
    if (po) po.checked = c.personaOn !== false;
    var pt = $('#cPersona');
    if (pt) pt.value = c.personaText || '';
    notePersona();
    $('#connForm').hidden = true;
    $('#libMode').value = c.libMode || 'nsfw';

    /* 图库配置：代理、站点账号 */
    if (AB.net.danConf) {
      AB.net.danConf().then(function (d) {
        if (!d) return;
        galConf = d;
        var sel = $('#cGalSite');
        if (sel) sel.value = d.site || 'danbooru';
        if ($('#cDanProxy')) $('#cDanProxy').value = d.proxy || '';
        fillGalFields((sel && sel.value) || d.site || 'danbooru');
      });
    }
    AB.clients.renderList();
    renderLib();
    $('#drawer').classList.add('on');
  }

  async function saveSettings() {
    var c = AB.state.cfg;
    c.mode = $('#cMode').value;
    c.proxy = $('#cProxy').value.trim() || AB.DEFAULT_PROXY;
    c.comfy = ($('#cComfy').value.trim() || AB.DEFAULT_COMFY).replace(/\/+$/, '');
    c.limit = Math.max(1, parseInt($('#cLimit').value, 10) || 5);
    c.bgImg = applyBg($('#cBg').value);
    c.extra = $('#cExtra').value;
    var po = $('#cPersonaOn');
    var pt = $('#cPersona');
    if (po) c.personaOn = po.checked;
    if (pt) c.personaText = pt.value;
    AB.persist();

    /* 图库配置走服务端文件（三个站各存一份，代理共用） */
    if (AB.net.danConfSave) {
      var gsite = $('#cGalSite') ? $('#cGalSite').value : 'danbooru';
      var gval = $('#cDanLogin') ? $('#cDanLogin').value.trim() : '';
      var dan = { site: gsite, proxy: $('#cDanProxy').value.trim() };
      if (gsite === 'gelbooru') { dan.user_id = gval; dan.login = gval; }
      else if (gsite === 'danbooru') { dan.login = gval; }
      var dk = $('#cDanKey').value.trim();
      if (dk) dan.api_key = dk;                    // 留空表示不改
      try {
        await AB.net.danConfSave(dan);
        if (AB.dan && AB.dan.switchSite && AB.dan.site() !== gsite) AB.dan.switchSite(gsite);
      } catch (e) {}
    }

    AB.images.renderRounds();
    AB.clients.renderTop();
    AB.clients.status('已保存');
    setTimeout(function () {
      $('#drawer').classList.remove('on');
      AB.clients.status('');
    }, 420);
  }

  /* ============================ 事件 ============================ */
  var txt;

  function autoSize() {
    txt.style.height = 'auto';
    txt.style.height = Math.min(txt.scrollHeight, 120) + 'px';
  }

  function bind() {
    txt = $('#txt');

    /* 顶栏：视图切换 */
    AB.$all('#viewTabs button').forEach(function (b) {
      b.onclick = function () { showView(b.dataset.view); };
    });

    $('#send').onclick = send;

    /* 终止键：断掉当前这一发，内容留着 */
    var sb = $('#stopBtn');
    if (sb) sb.onclick = function () {
      var S = AB.state;
      if (!S.busy || !S.abort) return;
      S.aborted = true;
      sb.disabled = true;
      AB.toast('正在终止…');
      try { S.abort.abort(); } catch (e) {}
      setTimeout(function () { sb.disabled = false; }, 1200);
    };

    txt.addEventListener('input', autoSize);
    txt.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
    });

    $('#presetSel').onchange = function () {
      AB.state.cfg[presetKey()] = $('#presetSel').value;
      updatePresetNote();
      AB.persist();
    };
    $('#libMode').onchange = function () {
      AB.state.cfg.libMode = $('#libMode').value;
      renderLib();
      AB.persist();
    };
    $('#provSel').onchange = function () {
      AB.state.cfg.providerId = $('#provSel').value;
      AB.state.cfg.model = '';
      AB.clients.renderTop();
      AB.persist();
    };
    $('#modelSel').onchange = function () {
      AB.state.cfg.model = $('#modelSel').value;
      AB.persist();
    };

    /* 投喂区 */
    $('#drop').onclick = function () {
      var i = document.createElement('input');
      i.type = 'file';
      i.accept = 'image/*';
      i.multiple = true;
      i.onchange = function () { Array.prototype.forEach.call(i.files, AB.images.add); };
      i.click();
    };
    ['dragenter', 'dragover'].forEach(function (ev) {
      $('#drop').addEventListener(ev, function (e) { e.preventDefault(); $('#drop').classList.add('over'); });
    });
    ['dragleave', 'drop'].forEach(function (ev) {
      $('#drop').addEventListener(ev, function (e) { e.preventDefault(); $('#drop').classList.remove('over'); });
    });
    $('#drop').addEventListener('drop', function (e) {
      Array.prototype.forEach.call(e.dataTransfer.files, AB.images.add);
    });
    document.addEventListener('paste', function (e) {
      Array.prototype.slice.call((e.clipboardData || {}).items || [])
        .filter(function (i) { return i.type.indexOf('image/') === 0; })
        .forEach(function (i) { AB.images.add(i.getAsFile()); });
    });
    $('#clearImg').onclick = AB.images.clearAll;

    /* 设置抽屉 */
    $('#cfgBtn').onclick = openDrawer;
    $('#drawer').onclick = function (e) { if (e.target.id === 'drawer') $('#drawer').classList.remove('on'); };
    $('#save').onclick = saveSettings;
    if ($('#cGalSite')) $('#cGalSite').onchange = function () { fillGalFields(this.value); };
    $('#syncTo').onclick = async function () {
      var ok = await AB.net.pushToServer();
      AB.clients.status(ok ? 'providers.json 已更新' : '写回失败（代理模式才支持）');
    };
    $('#wipe').onclick = function () {
      if (!confirm('清掉本机浏览器里保存的连接和设置？（不动 providers.json）')) return;
      try {
        localStorage.removeItem(AB.NS + '_cfg');
        localStorage.removeItem(AB.NS + '_providers');
      } catch (e) {}
      AB.state.providers = [];
      AB.state.cfg.providerId = '';
      AB.state.cfg.model = '';
      AB.state.msgs = [];
      AB.state.imgs.clear();
      AB.state.round = 0;
      AB.state.pending = null;
      AB.clients.renderTop();
      AB.clients.renderList();
      AB.images.renderGrid();
      AB.images.renderPending();
      AB.clients.status('本机数据已清空');
    };

    /* 连接表单 */
    $('#addConn').onclick = function () { AB.clients.openForm(); };
    $('#fCancel').onclick = function () { $('#connForm').hidden = true; };
    $('#fFetch').onclick = AB.clients.doFetch;
    $('#fSearch').oninput = AB.clients.renderFModels;
    $('#fSave').onclick = AB.clients.saveConn;

    /* 背景透明度：拖动就实时变，松手才存 */
    $('#cBg').oninput = function () { applyBg(this.value); };
    $('#cBg').onchange = function () {
      AB.state.cfg.bgImg = applyBg(this.value);
      AB.persist();
      if (AB.net.uiSave) AB.net.uiSave({ bg_opacity: AB.state.cfg.bgImg });   /* 写回服务端，启动器也跟着变 */
    };

    /* 词库 */
    $('#libNone').onclick = function () {
      AB.state.cfg.libs = [];
      renderLib();
      AB.persist();
    };

    /* AI 人格校准 */
    var pon = $('#cPersonaOn');
    if (pon) pon.onchange = function () {
      AB.state.cfg.personaOn = pon.checked;
      AB.persist();
      notePersona();
    };
    var pres = $('#cPersonaReset');
    if (pres) pres.onclick = function () {
      AB.state.cfg.personaText = '';
      var ta = $('#cPersona');
      if (ta) ta.value = '';
      AB.persist();
      notePersona();
      AB.toast('已恢复默认校准包');
    };
    var pta = $('#cPersona');
    if (pta) pta.onchange = function () {
      AB.state.cfg.personaText = pta.value;
      AB.persist();
      notePersona();
    };
  }

  /* ============================ 启动 ============================ */
  async function boot() {
    AB.theme.init();
    applyBg(AB.state.cfg.bgImg);
    applyMode();
    renderPresets();
    renderLib();
    AB.clients.renderList();
    bind();
    AB.images.renderGrid();

    /* 模型预设页：绑定 + 预读工作流与模型清单（出图弹窗要用） */
    if (AB.preset) {
      AB.preset.init();
      setTimeout(function () { AB.preset.load().catch(function () {}); }, 0);
    }

    /* ?view=dan&q=hatsune_miku 可以直接落到图库并搜一把；?view=preset 直接进预设页。
       不带参数一律先开反推（不再记上次停在哪个页签）。 */
    var url = new URLSearchParams(location.search);
    showView(url.get('view') || 'reverse');

    await AB.net.bootServer();
    AB.clients.renderTop();

    /* 外观以服务端那份为准：启动器里调的背景图与不透明度 */
    var ui = AB.net.uiConf ? await AB.net.uiConf() : null;
    if (ui) {
      AB.applyUi(ui);
      applyBg(AB.state.cfg.bgImg);
      noteBg(ui);
    }

    /* 图库这会儿才上线：开关已经拿到了，图片该走哪条路照它来 */
    if (AB.dan) {
      AB.dan.init();
      var urlQ = new URLSearchParams(location.search).get('q');
      if (urlQ) AB.dan.search(urlQ);
      /* 没带 q 的话，init 里已经拉过一屏最新，不用重复 */
    }
  }

  AB.app = {
    send: send,
    run: run,
    replay: replay,
    boot: boot,
    showView: showView,
    renderPresets: renderPresets,
    renderLib: renderLib
  };
  document.addEventListener('DOMContentLoaded', boot);
})(window.AB);
