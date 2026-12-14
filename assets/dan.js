/* ==========================================================================
   dan.js — 图库：Danbooru / Gelbooru / Safebooru 三站共用一套界面
   顶栏左侧按钮切换站点（记在浏览器里），所有请求带 site 参数由本地服务转发
   搜图 / 搜 tag / 看图 / 按分类取 tag，两个出口：
     「发送图片」→ 投喂区（走压缩逻辑）
     「发送 tag」→ 反推栏的补充要求输入框
   ========================================================================== */
(function (AB) {
  'use strict';

  var CATS = [
    { key: 'tag_string_artist',    name: 'Artist',    cls: 'artist'    },
    { key: 'tag_string_copyright', name: 'Copyright', cls: 'copyright' },
    { key: 'tag_string_character', name: 'Character', cls: 'character' },
    { key: 'tag_string_general',   name: 'General',   cls: 'general'   }
  ];

  var SITES = [
    { id: 'danbooru',  label: 'Danbooru',  short: 'Dan' },
    { id: 'gelbooru',  label: 'Gelbooru',  short: 'Gel' },
    { id: 'safebooru', label: 'Safebooru', short: 'Safe' },
    { id: 'konachan', label: 'Konachan', short: 'Kona' }
  ];
  var SITE_KEY = 'anima_gallery_site';

  function readSite() {
    var v = null;
    try { v = localStorage.getItem(SITE_KEY); } catch (e) {}
    for (var i = 0; i < SITES.length; i++) if (SITES[i].id === v) return v;
    return 'danbooru';
  }
  function siteLabel(id) {
    for (var i = 0; i < SITES.length; i++) if (SITES[i].id === id) return SITES[i].label;
    return 'Danbooru';
  }
  function postLink(p) {
    if (p && p.post_url) return p.post_url;
    if (S.site === 'danbooru') return 'https://danbooru.donmai.us/posts/' + ((p && p.id) || '');
    if (S.site === 'gelbooru')
      return 'https://gelbooru.com/index.php?page=post&s=view&id=' + ((p && p.id) || '');
    if (S.site === 'konachan')
      return 'https://konachan.net/post/show/' + ((p && p.id) || '');
    return 'https://safebooru.org/index.php?page=post&s=view&id=' + ((p && p.id) || '');
  }

  var S = { site: readSite(), mode: 'posts', kw: '', page: 1, posts: [], tags: [], sel: null,
          busy: false, loading: false, total: 0, per: 40 };

  function el(id) { return AB.$('#' + id); }
  function stat(html) { var e = el('danStat'); if (e) e.innerHTML = html; }
  function msg(html) {
    el('danGrid').innerHTML = '<div class="danempty">' + html + '</div>';
  }

  /* 所有图库请求都从这里出门：自动带上当前站点 */
  function dan(params) {
    var p = {};
    for (var k in params) p[k] = params[k];
    p.site = S.site;
    return AB.net.dan(p);
  }

  /* ---------------- 图片怎么加载 ----------------
     结论先说：本地服务那条路（流式兜底）永远能走通，所以它是"稳"；
     浏览器直连是"快"（省一跳、还吃浏览器缓存），但得浏览器自己能上 D 站。
     于是：先按上次的结论来；没结论时先用稳的那条，同时后台试一次，把结论记住。 */
  var PREF_KEY = 'anima_dan_direct_v1';
  var DIRECT = readPref();        // true 能直连 / false 只能走代理 / null 还没结论
  var PROBED = false;

  /* 直连能不能成，每个站结论不一样（gelbooru 防盗链基本只能走本地），所以按站分开记 */
  function prefKey() { return PREF_KEY + ':' + S.site; }
  function resetNetState() { DIRECT = readPref(); PROBED = false; }

  function readPref() {
    try {
      var raw = localStorage.getItem(prefKey());
      if (!raw) return null;
      var o = JSON.parse(raw);
      if (!o || typeof o.v !== 'boolean') return null;
      if (Date.now() - (o.t || 0) > 6 * 3600 * 1000) return null;   // 超过 6 小时就重新试
      return o.v;
    } catch (e) { return null; }
  }
  function writePref(v) {
    DIRECT = v;
    try { localStorage.setItem(prefKey(), JSON.stringify({ v: v, t: Date.now() })); } catch (e) {}
  }

  /* 启动器里那个开关：关掉就不许本地服务代下，图片只让浏览器自己去取 */
  function localOn() {
    return !(AB.state && AB.state.danDownload === false);
  }

  function warnNoPath() {
    stat('图片加载不出来：直连不通，而启动器里关掉了「图库图片下载」—— 开开关，或给浏览器挂上代理');
  }

  /* 拿第一张图试个路：能出来 → 以后都直连；出不来 → 老老实实走本地 */
  function probeDirect(url) {
    if (PROBED || DIRECT !== null || !url) return;
    PROBED = true;
    var im = new Image(), done = false;
    im.referrerPolicy = 'no-referrer';
    im.onload = function () { if (!done) { done = true; writePref(true); } };
    im.onerror = function () {
      if (!done) { done = true; writePref(false); }
      if (!localOn()) warnNoPath();
    };
    im.src = url;      // 不加超时：结论没出来就继续用稳的那条，别去打断正在加载的图
  }

  function imgTag(url, cls, lazy) {
    if (!url) return '';
    var local = localOn() ? AB.net.danImg(url) : '';
    /* DIRECT === false：只知道代理这条路（或者压根没得选）
       其它情况：先用本地（稳），探测出直连可用后下面的图再走直连 */
    var useDirect = (DIRECT === true) && !!local;
    var src = useDirect ? url : (local || url);
    var fb = useDirect ? local : '';          // 直连失败才回退到本地；本地也不通就没退路了
    return '<img' + (cls ? ' class="' + cls + '"' : '') + (lazy ? ' loading="lazy"' : '') +
      ' referrerpolicy="no-referrer" src="' + AB.esc(src) + '"' +
      (fb ? ' data-fb="' + AB.esc(fb) + '"' : '') + '>';
  }

  /* 只认真正的 onerror（404 / 被墙 / 403）—— 不玩计时器抢跑，那会把好端端的加载打断 */
  function bindFallback(root) {
    if (!root) return;
    [].forEach.call(root.querySelectorAll('img[data-fb]'), function (im) {
      var fb = im.getAttribute('data-fb');
      if (!fb) return;
      im.onerror = function () {
        im.removeAttribute('data-fb');
        writePref(false);                 // 直连在这个网里就是不灵，后面别再试了
        im.src = fb;
        im.onerror = function () { markBad(im); };
      };
    });
  }

  function markBad(im) {
    var box = im.closest ? im.closest('.danitem') : null;
    if (box) box.classList.add('bad');
    im.classList.add('bad');
    if (!localOn()) warnNoPath();
  }

  /* ---------------- 搜索 ---------------- */
  var generation = 0, ended = false, failed = false, firstPage = 1;
  var seen = new Set(), seenUrls = new Set(), skipped = 0;
  async function run(page, append) {
    if (append && (S.loading || ended || failed || S.mode !== 'posts')) return;
    var token = append ? generation : ++generation;
    var target = Math.max(1, Math.trunc(Number(page) || 1));
    if (!Number.isSafeInteger(target)) return;
    S.loading = true;
    if (!append) {
      ended = failed = false; seen.clear(); seenUrls.clear(); skipped = 0; S.posts = []; S.total = null;
      S.sel = null; S.page = target; firstPage = target; emptySide(); emptyGrid();
      el('danGrid').scrollTop = 0;
    }
    stat('查询中…');
    try {
      if (S.mode === 'tags') {
        var t = await dan({api:'tags', kw:S.kw, limit:60});
        if (token !== generation) return;
        S.tags = Array.isArray(t) ? t : (t.tags || []);
        renderTags(); el('danPager').innerHTML = ''; stat(S.tags.length + ' 个 tag');
      } else {
        var res = await dan({api:'posts', limit:PER, page:target, tags:S.kw});
        if (token !== generation) return;
        var list = Array.isArray(res) ? res : (res.posts || []);
        S.per = res.per || PER;
        if (!Array.isArray(res) && res.total > 0) S.total = Number(res.total);
        if (!append && Array.isArray(res)) {
          var got = await dan({api:'counts', tags:S.kw}).catch(function(){return null;});
          if (token !== generation) return;
          if (got && got.counts && Number.isFinite(Number(got.counts.posts))) S.total = Number(got.counts.posts);
        }
        var start = S.posts.length;
        list.forEach(function(p){
          var url=p.preview_file_url || p.large_file_url || p.file_url || '';
          var key=p.id == null ? url : String(p.id);
          if (!url || seen.has(key) || seenUrls.has(url)) return;
          seen.add(key); seenUrls.add(url); S.posts.push(p);
        });
        S.page = target;
        ended = !list.length || list.length < S.per || (S.total !== null && target >= maxPages(S.total));
        renderGrid(start, append);
        if (!S.posts.length && ended) msg('这一页没有可显示的图片。');
        stat('已加载 <b>'+S.posts.length+'</b> 张 · 第 '+firstPage+'–'+S.page+' 页'+(ended?' · 已到末尾':'')+(skipped?' · 跳过 '+skipped+' 张加载失败图片':''));
      }
    } catch(e) {
      if (token !== generation) return;
      failed = true;
      if (!append) msg('图源请求失败：'+AB.esc(String(e.message || e).slice(0,200)));
      stat('第 '+target+' 页加载失败，可重试或选择其他页');
      S.retryPage = target; S.retryAppend = !!append;
    } finally {
      if (token === generation) { S.loading = false; renderPager(S.total); }
    }
  }

  var rows=[], mounted=new Map(), virtualWidth=0, virtualHeight=0, layoutPending=false;
  function renderGrid(start,append){var g=el('danGrid');if(!append||!g.querySelector('.danvirtual')){g.innerHTML='<div class="danvirtual"></div>';mounted.clear();}layoutVirtual();}
  function ratio(p){return Math.max(.08,Math.min(12,Number(p._ratio||(p.image_width||p.width)/(p.image_height||p.height))||1));}
  function layoutVirtual(){var g=el('danGrid'),v=g.querySelector('.danvirtual');if(!v||g.clientWidth<10)return;var w=v.clientWidth;if(w<10)return;virtualWidth=w;rows=[];var row=[],sum=0,y=0;
    function flush(full){var avail=w-3*(row.length-1),h=avail/sum;if(!full)h=Math.min(190,h);var x=0;var cells=row.map(function(p,i){var cw=full&&i===row.length-1?w-x:Math.floor(h*ratio(p));var cell={p:p,x:x,w:cw};x+=cw+3;return cell;});rows.push({y:y,h:h,cells:cells});y+=h+3;row=[];sum=0;}
    S.posts.forEach(function(p){if(p._bad)return;row.push(p);sum+=ratio(p);if(sum*190+3*(row.length-1)>=w)flush(true);});if(row.length)flush(false);virtualHeight=y;v.style.height=y+'px';mounted.forEach(function(n){n.remove();});mounted.clear();paintVirtual();}
  function paintVirtual(){var g=el('danGrid'),v=g.querySelector('.danvirtual');if(!v)return;var lo=g.scrollTop-600,hi=g.scrollTop+g.clientHeight+600,keep=new Set();var left=0,right=rows.length;while(left<right){var mid=(left+right)>>1;if(rows[mid].y+rows[mid].h<lo)left=mid+1;else right=mid;}
    for(var k=left;k<rows.length&&rows[k].y<hi;k++){var r=rows[k];r.cells.forEach(function(cell){var p=cell.p;keep.add(p);if(mounted.has(p))return;var d=document.createElement('div');d.className='danitem'+(S.sel===p?' on':'');d.style.cssText='position:absolute;left:'+cell.x+'px;top:'+r.y+'px;width:'+cell.w+'px;height:'+r.h+'px';var im=document.createElement('img');im.decoding='async';im.referrerPolicy='no-referrer';d.appendChild(im);d.onclick=function(){select(p,d);};var paths=[];[p.preview_file_url,p.large_file_url,p.file_url].filter(Boolean).forEach(function(u){if(localOn())paths.push(AB.net.danImg(u)+(u===p.preview_file_url?'&thumb=1':''));paths.push(u);});paths=Array.from(new Set(paths));var n=0;im.onerror=function(){if(!d.isConnected)return;if(++n<paths.length)im.src=paths[n];else{p._bad=true;skipped++;scheduleLayout();}};im.onload=function(){if(!d.isConnected||!im.naturalHeight)return;var a=im.naturalWidth/im.naturalHeight;if(Math.abs(a-ratio(p))>.04&&!p._ratio){p._ratio=a;scheduleLayout();}};v.appendChild(d);mounted.set(p,d);im.src=paths[0];});}
    mounted.forEach(function(n,p){if(!keep.has(p)){n.remove();mounted.delete(p);}});}
  function scheduleLayout(){if(layoutPending)return;layoutPending=true;requestAnimationFrame(function(){layoutPending=false;layoutVirtual();});}
  var PER=40, AUTHED=false;
  function maxPages(total){return total === null ? null : Math.max(1,Math.ceil(total/S.per));}
  function renderPager(total){
    var box=el('danPager'); if(S.mode!=='posts'){box.innerHTML='';return;}
    var pages=maxPages(total), cur=S.page, html='<button data-p="1">首页</button><button data-p="'+(cur-1)+'" '+(cur<=1?'disabled':'')+'>‹</button>';
    for(var i=Math.max(1,cur-2);i<=Math.min(pages===null?cur+2:pages,cur+2);i++)html+='<button data-p="'+i+'" class="'+(i===cur?'on':'')+'">'+i+'</button>';
    html+='<button data-p="'+(cur+1)+'" '+(ended?'disabled':'')+'>›</button>';
    if(pages!==null)html+='<button data-p="'+pages+'">末页 '+pages+'</button>';
    html+='<input id="danJump" type="number" min="1" step="1" placeholder="页码" aria-label="跳转页码"><button id="danJumpGo">跳转</button><button id="danMore" '+(ended&&!failed?'disabled':'')+'>'+(failed?'重试':'加载更多')+'</button><label><input id="danAuto" type="checkbox" '+(autoLoad?'checked':'')+'> 自动加载</label><span>第 '+cur+' / '+(pages===null?'未知':pages)+' 页</span>';
    box.innerHTML=html;
    box.querySelectorAll('[data-p]').forEach(function(b){b.onclick=function(){run(+b.dataset.p);};});
    function jump(){var n=Number(el('danJump').value);if(Number.isSafeInteger(n)&&n>=1&&(pages===null||n<=pages))run(n);else stat('请输入有效页码');}
    el('danJumpGo').onclick=jump;el('danJump').onkeydown=function(e){if(e.key==='Enter')jump();};
    el('danMore').onclick=function(){if(failed){failed=false;run(S.retryPage,S.retryAppend);}else run(cur+1,true);};
    el('danAuto').onchange=function(){autoLoad=this.checked;};
  }
  var autoLoad=true;

  /* ---------------- 结果：tag 列表 ---------------- */
  function catLabel(c) {
    return { 1: 'Artist', 3: 'Copyright', 4: 'Character', 0: 'General' }[c] || 'General';
  }
  function catCls(c) {
    return { 1: 'artist', 3: 'copyright', 4: 'character', 0: 'general' }[c] || 'general';
  }

  function renderTags() {
    var g = el('danGrid');
    if (!S.tags.length) { msg('没找到 tag。'); return; }
    g.innerHTML = '<div class="danlist">' + S.tags.map(function (t) {
      return '<div class="dantag" data-t="' + AB.esc(t.name) + '">' +
        '<span class="cat ' + catCls(t.category) + '">' + catLabel(t.category) + '</span>' +
        '<span class="nm">' + AB.esc(t.name) + '</span>' +
        '<span class="ct">' + (t.post_count || 0).toLocaleString() + ' 帖</span></div>';
    }).join('') + '</div>';

    AB.$all('#danGrid .dantag').forEach(function (row) {
      var name = row.dataset.t;
      /* 点 tag 名：塞进搜索框继续搜图 */
      row.querySelector('.nm').onclick = function () {
        el('danKw').value = name;
        S.mode = 'posts';
        el('danMode').value = 'posts';
        S.kw = name;
        run(1);
      };
      /* 右侧小按钮：直接送到补充要求 */
      row.oncontextmenu = function (e) { e.preventDefault(); toPrompt(name); };
    });
    g.scrollTop = 0;
  }

  /* ---------------- 详情 ---------------- */
  function select(post, node) {
    if (!post) return;
    S.sel = post;
    el("danSide").classList.add("detail-open");
    AB.$all('#danGrid .danitem').forEach(function (d) { d.classList.remove('on'); });
    if (node) node.classList.add('on');
    renderDetail(post);
    fillDetail(post);          // gelbooru 网页版列表没有原图和分类 tag，点开再补
  }

  /* 列表里 info 不全的（就是 gelbooru 走网页那条路），补一次详情页 */
  function fillDetail(post) {
    if (!post || post.file_url || post._detail) return;
    post._detail = true;
    dan({ api: 'post', id: post.id }).then(function (p) {
      if (!p || p.error || !p.id) { post._detail = false; return; }
      ['file_url', 'large_file_url', 'rating', 'score',
       'tag_string_general', 'tag_string_artist',
       'tag_string_copyright', 'tag_string_character'].forEach(function (k) {
        if (p[k]) post[k] = p[k];
      });
      if (S.sel === post) renderDetail(post);
    }).catch(function () { post._detail = false; });
  }

  function renderDetail(p) {
    var big = p.large_file_url || p.file_url || p.preview_file_url || '';
    var localBig = (big && localOn()) ? AB.net.danImg(big) : '';
    var bigDirect = (DIRECT === true) && !!localBig;
    var bigSrc = bigDirect ? big : (localBig || big);
    var bigFb = bigDirect ? localBig : '';
    var tagsOf = function (key) {
      return (p[key] || '').split(/\s+/).filter(Boolean);
    };

    var html =
      (big ? '<img class="danimg" id="danBig" referrerpolicy="no-referrer" src="' +
             AB.esc(bigSrc) + '"' + (bigFb ? ' data-fb="' + AB.esc(bigFb) + '"' : '') + '>' : '') +
      '<div class="danacts">' +
        '<button class="primary" id="danSendImg">发送图片</button>' +
        '<button id="danSendAll">发送全部 tag</button>' +
      '</div>' +
      '<div class="danmeta">#' + p.id + ' · ' + AB.esc(p.rating || '?') +
        ' · 分数 ' + (p.score || 0) + ' · ' + AB.esc(siteLabel(S.site)) + ' · ' +
        '<a href="' + AB.esc(postLink(p)) + '" target="_blank">在原站打开</a></div>';

    /* gelbooru 系不给 tag 分类，全塞 General —— 空的那几类就别占地方了 */
    var blocks = CATS.filter(function (c) {
      return tagsOf(c.key).length > 0;
    });
    if (!blocks.length) blocks = [CATS[3]];
    blocks.forEach(function (c) {
      var arr = tagsOf(c.key);
      html += '<div class="blk"><div class="blkhead">' +
        '<span class="cat ' + c.cls + '">' + c.name + '</span>' +
        '<span class="n">' + arr.length + ' 个</span>' +
        (arr.length ? '<button data-cat="' + c.key + '">发送本类</button>' : '') +
        '</div><div class="tagwrap">' +
        arr.map(function (t) {
          return '<button class="tg' + (t.length > 26 ? ' long' : '') + '" data-t="' + AB.esc(t) + '">' +
            AB.esc(t) + '</button>';
        }).join('') +
        '</div></div>';
    });

    var side = el('danSide');
    side.innerHTML = '<button class="ghost" id="danCloseDetail">关闭详情 ×</button>' + html;
    el("danCloseDetail").onclick = function(){ S.sel=null; emptySide(); };
    bindFallback(side);

    /* 单个 tag：单击进搜索栏，双击进补充要求
       双击要区分，所以单击延后一点点再执行 */
    AB.$all('#danSide .tg').forEach(function (b) {
      b.onclick = function () {
        clearTimeout(b._clickTimer);
        b._clickTimer = setTimeout(function () { toSearch(b.dataset.t); }, 230);
      };
      b.ondblclick = function () {
        clearTimeout(b._clickTimer);
        toPrompt(b.dataset.t);
      };
    });
    /* 整类 → 补充要求 */
    AB.$all('#danSide .blkhead button').forEach(function (b) {
      b.onclick = function () {
        var arr = tagsOf(b.dataset.cat);
        if (arr.length) toPrompt(arr.join(', '));
      };
    });
    /* 全部 */
    el('danSendAll').onclick = function () {
      var all = [];
      CATS.forEach(function (c) { all = all.concat(tagsOf(c.key)); });
      if (all.length) toPrompt(all.join(', '));
    };
    /* 发送图片 → 投喂区 */
    el('danSendImg').onclick = function () { sendImage(p, big); };

    var bimg = el('danBig');
    if (bimg) bimg.onclick = function () { window.open(big, '_blank'); };
  }

  function emptyGrid() {
    var g = el('danGrid');
    if (!g) return;
    g.innerHTML = '<div class="danempty">正在拉 ' + siteLabel(S.site) + ' 的最新投稿…</div>';
  }

  function emptySide() {
    el("danSide").classList.remove("detail-open");
    el('danSide').innerHTML =
      '<div class="ph">搜点什么，然后点一张图。<br><br>' +
      '选中后这里会把它的 tag 列出来（Danbooru 会分成 <b>Artist</b> / <b>Copyright</b> / <b>Character</b> / <b>General</b>，' +
      'Gelbooru 和 Safebooru 只有一坨 General）。<br><br>' +
      '<b>单击</b> tag → 进上面的搜图栏，直接搜它<br>' +
      '<b>双击</b> tag → 进反推栏的补充要求<br>' +
      '「发送本类」「发送全部」→ 一样进补充要求<br>' +
      '「发送图片」→ 图直接进投喂区</div>';
  }

  /* ---------------- 图库切换 ---------------- */
  function renderSites() {
    var box = el('danSites');
    if (!box) return;
    box.innerHTML = SITES.map(function (s) {
      return '<button data-site="' + s.id + '"' + (s.id === S.site ? ' class="on"' : '') + '>' +
        s.label + '</button>';
    }).join('');
    AB.$all('#danSites button').forEach(function (b) {
      b.onclick = function () { switchSite(b.dataset.site); };
    });
  }

  function switchSite(id) {
    if (!id || id === S.site) return;
    for (var i = 0; i < SITES.length; i++) {
      if (SITES[i].id === id) break;
      if (i === SITES.length - 1 && SITES[i].id !== id) return;
    }
    S.site = id;
    try { localStorage.setItem(SITE_KEY, id); } catch (e) {}
    resetNetState();
    S.posts = []; S.tags = []; S.sel = null; S.total = 0; S.page = 1;
    acClose();
    renderSites();
    el('danSide').innerHTML = '';
    emptySide();
    emptyGrid();
    stat('');
    run(1);
  }

  /* ---------------- 两个出口 ---------------- */
  /* 单击 tag：塞进搜索栏并搜。已有就不重复加，多个 tag 自然组成组合搜索 */
  function toSearch(tag) {
    var box = el('danKw');
    if (!box) return;
    var parts = (box.value || '').trim().split(/\s+/).filter(Boolean);
    if (parts.indexOf(tag) < 0) parts.push(tag);
    box.value = parts.join(' ');
    S.kw = box.value;
    acClose();
    run(1);
  }

  function toPrompt(text) {
    var box = el('txt');
    if (!box) return;
    var cur = box.value.trim().replace(/[,\s]+$/, '');
    box.value = cur ? (cur + ', ' + text) : text;
    box.dispatchEvent(new Event('input'));
    box.scrollTop = box.scrollHeight;
    AB.toast('已送到补充要求');
  }

  async function sendImage(post, url) {
    if (!localOn()) {
      AB.toast('启动器里关掉了图库图片下载，先把开关打开');
      return;
    }
    var btn = el('danSendImg');
    if (btn) { btn.disabled = true; btn.textContent = '取图中…'; }
    try {
      var file = await AB.net.danFetchFile(url, 'dan_' + post.id + '.jpg');
      await AB.images.add(file);
      AB.toast('图片已进投喂区');
      AB.app.showView('reverse');
    } catch (e) {
      AB.toast('取图失败：' + String(e.message || e).slice(0, 50));
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '发送图片'; }
    }
  }

  /* 滚到底自动续下一页 */
    /* ---------------- 搜索补全 ---------------- */
  var acTimer = null, acItems = [], acIdx = 0;

  function acBox() { return el('danAc'); }

  function curWord() {
    var parts = (el('danKw').value || '').split(/\s+/);
    return parts[parts.length - 1] || '';
  }
  function replaceWord(w) {
    var parts = (el('danKw').value || '').split(/\s+/);
    parts[parts.length - 1] = w;
    el('danKw').value = parts.join(' ') + ' ';
  }
  function highlight(name, kw) {
    var i = name.toLowerCase().indexOf(kw.toLowerCase());
    if (i < 0) return AB.esc(name);
    return AB.esc(name.slice(0, i)) + '<b>' + AB.esc(name.slice(i, i + kw.length)) + '</b>' +
           AB.esc(name.slice(i + kw.length));
  }

  function acClose() {
    var b = acBox();
    if (b) { b.hidden = true; b.innerHTML = ''; }
    acItems = []; acIdx = 0;
  }

  function acOpen(list, kw) {
    var b = acBox();
    if (!b || !list.length) { acClose(); return; }
    acItems = list.slice(0, 12);
    acIdx = 0;
    b.innerHTML = acItems.map(function (t, i) {
      return '<div class="acitem' + (i === 0 ? ' on' : '') + '" data-i="' + i + '">' +
        '<span class="cat ' + catCls(t.category) + '">' + catLabel(t.category) + '</span>' +
        '<span class="nm">' + highlight(t.name, kw) + '</span>' +
        '<span class="ct">' + (t.post_count || 0).toLocaleString() + '</span></div>';
    }).join('');
    b.hidden = false;
    AB.$all('#danAc .acitem').forEach(function (row) {
      row.onmousedown = function (e) {       // 用 mousedown，抢在输入框 blur 之前
        e.preventDefault();
        acPick(+row.dataset.i);
      };
    });
  }

  function acMove(d) {
    if (!acItems.length) return;
    acIdx = (acIdx + d + acItems.length) % acItems.length;
    AB.$all('#danAc .acitem').forEach(function (r, i) { r.classList.toggle('on', i === acIdx); });
    var cur = AB.$all('#danAc .acitem')[acIdx];
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest' });
  }

  function acPick(i) {
    var t = acItems[i];
    if (!t) return;
    replaceWord(t.name);
    acClose();
    search();
  }

  function acQuery() {
    var w = curWord();
    if (w.length < 2) { acClose(); return; }
    dan({ api: 'tags', kw: w, limit: 12 })
      .then(function (r) { acOpen(Array.isArray(r) ? r : (r.tags || []), w); })
      .catch(function () { acClose(); });
  }

  /* 统一入口：给关键词就搜，不给就读输入框 */
  function search(kw) {
    S.kw = (kw != null ? kw : (el('danKw').value || '')).trim();
    if (el('danKw')) el('danKw').value = S.kw;
    run(1);
  }

  /* ---------------- 初始化 ---------------- */
  function init() {
    var grid=el("danGrid");
    grid.addEventListener("scroll",function(){paintVirtual();if(autoLoad && grid.scrollHeight-grid.scrollTop-grid.clientHeight<450)run(S.page+1,true);},{passive:true});
    if(window.ResizeObserver)new ResizeObserver(scheduleLayout).observe(grid);
    renderSites();
    emptyGrid();
    emptySide();
    /* 关键词留空 = 直接看 D 站最新投稿 */
    el('danGo').onclick = function () { search(); };
    el('danKw').oninput = function () {
      clearTimeout(acTimer);
      acTimer = setTimeout(acQuery, 220);      // 打两个字以上才开始补全
    };
    el('danKw').onkeydown = function (e) {
      var box = acBox();
      var open = box && !box.hidden && acItems.length;
      if (open) {
        if (e.key === 'ArrowDown') { e.preventDefault(); acMove(1); return; }
        if (e.key === 'ArrowUp')   { e.preventDefault(); acMove(-1); return; }
        if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); acPick(acIdx); return; }
        if (e.key === 'Escape')    { acClose(); return; }
      }
      if (e.key === 'Enter') { e.preventDefault(); acClose(); search(); }
    };
    el('danKw').onblur = function () { setTimeout(acClose, 120); };
    document.addEventListener('mousedown', function (e) {
      if (!e.target.closest || !e.target.closest('.acwrap')) acClose();
    });
    el('danKw').onfocus = function () { if (curWord().length >= 2) acQuery(); };
    el('danMode').onchange = function () {
      S.mode = el('danMode').value;
      acClose();
      search();
    };

    /* 查一次是否填了 D 站账号，决定能翻多少页 */
    AB.net.danConf().then(function (c) {
      AUTHED = !!c.authed;
      if (AUTHED && S.posts.length) renderPager(S.total);
    });

    /* 打开图库就先给一屏最新的，不用等用户输入 */
    var hasQ = new URLSearchParams(location.search).get('q');
    if (!hasQ) run(1);
  }

  AB.dan = { init: init, run: run, search: search, toPrompt: toPrompt, emptyGrid: emptyGrid,
             switchSite: switchSite, site: function () { return S.site; } };
})(window.AB);
