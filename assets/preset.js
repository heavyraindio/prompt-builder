/* ==========================================================================
   preset.js — 「模型预设」页
   一个工作流 = 一套配方。预设 = 配方里可换的那几样：
       大模型（可选存） / lora 堆 / 画风触发词
   不进预设、改完立刻生效的：分辨率 + 缩放 Latent 比例（存在 cfg.live[工作流]）
   ========================================================================== */
(function (AB) {
  'use strict';

  var $ = AB.$;
  var RAW = '__raw__';                       // 「工作流原值」的伪预设名

  var S = {
    wfs: [], families: [], presets: {}, active: {},
    loras: null, models: null,               // 模型清单（懒加载）
    cur: '', family: 'anima',
    desc: null, draft: null,                 // 工作流描述 / 正在编辑的配方
    dragging: -1
  };

  function base() { return AB.net.proxyBase(); }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function famWfs(fam) { return S.wfs.filter(function (w) { return w.family === fam; }); }
  function curMeta() { return S.wfs.filter(function (w) { return w.id === S.cur; })[0] || null; }

  /* ============================ 实时参数（分辨率 / 缩放） ============================ */
  function liveOf(wfId) {
    var live = AB.state.cfg.live = AB.state.cfg.live || {};
    return live[wfId] || (live[wfId] = {});
  }

  function liveNow() {
    var l = liveOf(S.cur);
    var lat = (S.desc && S.desc.latent) || {};
    return {
      width: parseInt(l.width, 10) || lat.width || 1024,
      height: parseInt(l.height, 10) || lat.height || 1024,
      scale_by: parseFloat(l.scale_by) || (S.desc && S.desc.scale ? S.desc.scale.value : 1) || 1
    };
  }

  function setLive(key, v) {
    var l = liveOf(S.cur);
    l[key] = v;
    AB.persist();
  }

  /* 供出图用：按工作流 id（或家族名）取实时参数 */
  AB.presetLive = function (wfOrFam) {
    var w = S.wfs.filter(function (x) { return x.id === wfOrFam; })[0] || famWfs(wfOrFam)[0];
    if (!w) return null;
    var l = liveOf(w.id);
    if (l.width && l.height) return { width: l.width, height: l.height, scale_by: l.scale_by };
    return null;                            // 没动过就交给工作流自带的值
  };

  /* ============================ 工作流 / 预设清单 ============================ */
  function load(force) {
    if (S.loaded && !force) return Promise.resolve();
    return AB.net.comfyWorkflows().then(function (j) {
      S.wfs = j.workflows || [];
      S.families = j.families || [];
      S.presets = j.presets || {};
      S.active = j.active || {};
      S.loaded = true;
      if (!S.cur) {
        var fam = AB.presetFamily();
        S.cur = (famWfs(fam)[0] || S.wfs[0] || {}).id || '';
      }
      renderWfList();
      renderPresets();
      return loadDetail();
    }).catch(function (e) {
      AB.toast('读工作流失败：' + (e.message || e));
    });
  }

  function loadDetail(preName) {
    if (!S.cur) return Promise.resolve();
    return AB.net.comfyWorkflow(S.cur).then(function (j) {
      S.desc = j;
      var pre = null;
      if (preName && S.presets[preName]) pre = S.presets[preName];
      else {
        var cur = S.active[j.family];
        if (cur && S.presets[cur] && (S.presets[cur].workflow || S.cur) === S.cur) pre = S.presets[cur];
      }
      S.draft = draftFrom(j, pre);
      renderAll();
    }).catch(function (e) {
      AB.toast('读工作流详情失败：' + (e.message || e));
    });
  }

  /* 工作流原值 → 编辑草稿；给了预设就按预设覆盖 */
  function draftFrom(desc, pre) {
    var sp = (desc && desc.sampler) || {};
    var d = {
      model: (desc.model && desc.model.value) || '',
      style: (desc.style && desc.style.text) || '',
      steps: sp.steps == null ? '' : sp.steps,
      cfg: sp.cfg == null ? '' : sp.cfg,
      loras: ((desc.lora && desc.lora.items) || []).map(function (x) {
        return {
          name: x.name || '', lora: x.lora || '',
          weight: x.weight == null ? 1 : x.weight,
          text_encoder_weight: x.text_encoder_weight == null ? 1 : x.text_encoder_weight,
          hidden: !!x.hidden,
          trigger: x.loraWorks || x.trigger || ''
        };
      })
    };
    if (pre) {
      if (typeof pre.style === 'string' && pre.style) d.style = pre.style;
      if (pre.steps != null && pre.steps !== '') d.steps = pre.steps;
      if (pre.cfg != null && pre.cfg !== '') d.cfg = pre.cfg;
      if (Array.isArray(pre.loras) && pre.loras.length) {
        d.loras = pre.loras.map(function (x) {
          return {
            name: x.name || x.lora || '', lora: x.lora || '',
            weight: x.weight == null ? 1 : x.weight,
            text_encoder_weight: x.text_encoder_weight == null ? 1 : x.text_encoder_weight,
            hidden: !!x.hidden,
            trigger: x.loraWorks || x.trigger || ''
          };
        });
      }
      if (pre.model) d.model = pre.model;
    }
    return d;
  }

  /* ============================ 渲染 ============================ */
  function renderWfList() {
    var box = $('#pwList');
    if (!box) return;
    var html = '';
    S.families.forEach(function (f) {
      html += '<div class="pfam">' + AB.esc(f.label) + '</div>';
      f.workflows.forEach(function (w) {
        html += '<button class="pw' + (w.id === S.cur ? ' on' : '') + '" data-id="' + AB.esc(w.id) + '">' +
                AB.esc(w.name) + '</button>';
      });
    });
    box.innerHTML = html || '<div class="ptip">comfy/ 下还没有工作流</div>';
    AB.$all('#pwList .pw').forEach(function (b) {
      b.onclick = function () { selectWf(b.dataset.id); };
    });
    var st = $('#pwStat');
    if (st) st.textContent = S.wfs.length + ' 套';
  }

  function preList(fam) {
    return Object.keys(S.presets)
      .filter(function (k) { return (S.presets[k].family || '') === fam; })
      .sort(function (a, b) { return (S.presets[b].updated || 0) - (S.presets[a].updated || 0); });
  }

  function renderPresets() {
    var box = $('#plist');
    if (!box) return;
    var fam = (curMeta() || {}).family || S.family;
    var cur = S.active[fam] || '';
    var names = preList(fam);

    var html = '<button class="pl' + (!cur ? ' on' : '') + '" data-id="' + RAW + '">' +
               '<span class="nm">工作流原值</span><span class="md">' +
               AB.esc(((S.desc && S.desc.lora && S.desc.lora.items) || []).length + ' lora') + '</span></button>';
    names.forEach(function (n) {
      var p = S.presets[n];
      var md = (p.loras || []).length + ' lora';
      if (p.model) md += ' · ' + String(p.model).replace(/\.safetensors$/i, '');
      html += '<button class="pl' + (n === cur ? ' on' : '') + '" data-id="' + AB.esc(n) + '">' +
              '<span class="nm">' + AB.esc(n) + '</span>' +
              '<span class="md">' + AB.esc(md) + '</span>' +
              '<span class="del" data-del="' + AB.esc(n) + '" title="删除预设">×</span></button>';
    });
    box.innerHTML = html;

    var st = $('#plStat');
    if (st) st.textContent = names.length + ' 条';
    updatePickTag();

    AB.$all('#plist .pl').forEach(function (b) {
      b.onclick = function (e) {
        if (e.target.dataset.del) return;
        usePreset(b.dataset.id);
      };
    });
    AB.$all('#plist .del').forEach(function (b) {
      b.onclick = function (e) {
        e.stopPropagation();
        delPreset(b.dataset.del);
      };
    });
  }

  function renderAll() {
    var d = S.desc || {};
    var m = curMeta();
    $('#pWfName').textContent = m ? m.label : '—';
    $('#pWfPath').textContent = m ? ('comfy/' + m.family + '/' + m.name + '.json') : '';
    $('#pModelNode').textContent = d.model && d.model.node ? ('节点 ' + d.model.node + ' · ' + (d.model.field || '')) : '工作流里没认到大模型节点';
    $('#pStyleNode').textContent = d.style && d.style.node ? ('节点 ' + d.style.node + ' · ' + (d.style.title || '')) : '没认到画风文本框';
    $('#pLatNode').textContent = d.latent && d.latent.node ? ('节点 ' + d.latent.node + ' · ' + (d.latent.title || '')) : '没认到';
    var samp = d.sampler || {};
    var sNode = $('#pSamplerNode');
    if (sNode) sNode.textContent = samp.node
      ? ('节点 ' + samp.node + ' · ' + (samp.sampler_name || '') + (samp.scheduler ? ' / ' + samp.scheduler : ''))
      : '没认到采样器';
    var sIn = $('#pSteps'), cIn = $('#pCfg');
    if (sIn) sIn.value = (S.draft.steps === '' ? '' : S.draft.steps);
    if (cIn) cIn.value = (S.draft.cfg === '' ? '' : S.draft.cfg);
    var negN = $('#pNegNode');
    if (negN) {
      var fixNeg = d.fixed_negative || (d.negative && d.negative.text) || '';
      negN.textContent = d.negative && d.negative.node
        ? ('负面固定：' + String(fixNeg).slice(0, 60) + (String(fixNeg).length > 60 ? '…' : ''))
        : '没认到负面节点';
      negN.title = fixNeg;
    }
    renderModelSelect();
    renderLive();
    renderLoras();
    $('#pStyle').value = S.draft.style || '';
    renderPresets();
    renderWfListRunless();
    updateModelNote();
  }

  function renderWfListRunless() {
    AB.$all('#pwList .pw').forEach(function (b) {
      b.classList.toggle('on', b.dataset.id === S.cur);
    });
  }

  function renderModelSelect() {
    var sel = $('#pModel');
    if (!sel) return;
    var want = S.draft.model || '';
    sel.innerHTML = '<option value="">（保持工作流里那个）</option>';
    if (!S.models) {
      if (want) sel.innerHTML += '<option value="' + AB.esc(want) + '">' + AB.esc(want) + '</option>';
      sel.value = want;
      return;
    }
    S.models.forEach(function (x) {
      sel.innerHTML += '<option value="' + AB.esc(x.file) + '">' + AB.esc(x.file) + '</option>';
    });
    if (want && !S.models.some(function (x) { return x.file === want; })) {
      sel.innerHTML += '<option value="' + AB.esc(want) + '">' + AB.esc(want) + '（不在模型目录里）</option>';
    }
    sel.value = want;
  }

  function updateModelNote() {
    var el = $('#pModelNote');
    if (!el) return;
    el.textContent = S.draft && S.draft.model
      ? '出图时用这个；保存预设会问你要不要把它一起存进去。'
      : '空着 = 用工作流自带的那个。';
  }

  function renderLive() {
    var v = liveNow();
    $('#pW').value = v.width;
    $('#pH').value = v.height;
    $('#pScale').value = v.scale_by;
    $('#pScaleR').value = Math.max(1, Math.min(2, v.scale_by));
    var lat = (S.desc && S.desc.latents) || [];
    var chips = ['832×1216', '960×1280', '1216×832', '1024×1024', '792×1184'];
    lat.forEach(function (l) {
      if (l.width && l.height) chips.push(l.width + '×' + l.height);
    });
    var seen = {};
    $('#pChips').innerHTML = chips.filter(function (c) {
      if (seen[c]) return false;
      seen[c] = 1;
      return true;
    }).map(function (c) {
      var wh = c.replace('×', 'x').split('x');
      var on = (+wh[0] === +v.width && +wh[1] === +v.height);
      return '<button data-w="' + wh[0] + '" data-h="' + wh[1] + '" class="' + (on ? 'on' : '') + '">' + c + '</button>';
    }).join('');
    AB.$all('#pChips button').forEach(function (b) {
      b.onclick = function () {
        $('#pW').value = b.dataset.w;
        $('#pH').value = b.dataset.h;
        setLive('width', +b.dataset.w);
        setLive('height', +b.dataset.h);
        renderLive();
        AB.toast('分辨率 ' + b.dataset.w + '×' + b.dataset.h + '（实时生效）');
      };
    });
  }

  /* ---------------- lora 堆 ---------------- */
  function renderLoras() {
    var box = $('#pLoraRows');
    if (!box) return;
    var list = (S.draft && S.draft.loras) || [];
    $('#pLoraStat').textContent = list.length
      ? (list.filter(function (x) { return !x.hidden; }).length + ' 生效 / 共 ' + list.length)
      : '空';

    if (!list.length) {
      box.innerHTML = '<div class="lempty">还没有 lora —— 上面搜一个加进来</div>';
      return;
    }
    var head = '<div class="lhead"><span></span><span>lora</span><span>模型权重</span>' +
               '<span>文本权重</span><span>启用</span><span>触发词</span><span></span></div>';
    box.innerHTML = head + list.map(function (x, i) {
      return '<div class="lrow' + (x.hidden ? ' off' : '') + '" draggable="true" data-i="' + i + '">' +
        '<span class="hd" title="拖拽排序">⠿</span>' +
        '<span class="lnm" title="' + AB.esc(x.lora || x.name) + '">' + AB.esc(x.name || x.lora) + '</span>' +
        '<input type="number" step="0.05" data-f="weight" value="' + x.weight + '">' +
        '<input type="number" step="0.05" data-f="text_encoder_weight" value="' + x.text_encoder_weight + '">' +
        '<label class="sw"><input type="checkbox" data-f="hidden"' + (x.hidden ? '' : ' checked') + '><i></i></label>' +
        '<input class="trig" data-f="trigger" placeholder="触发词" value="' + AB.esc(x.trigger || '') + '">' +
        '<button class="del" title="移除">×</button></div>';
    }).join('');

    AB.$all('#pLoraRows .lrow').forEach(function (row) {
      var i = +row.dataset.i;
      [].forEach.call(row.querySelectorAll('input[data-f]'), function (inp) {
        inp.oninput = inp.onchange = function () {
          var f = inp.dataset.f;
          if (f === 'hidden') S.draft.loras[i].hidden = !inp.checked;
          else S.draft.loras[i][f] = parseFloat(inp.value);
          $('#pLoraStat').textContent = S.draft.loras.filter(function (x) { return !x.hidden; }).length +
            ' 生效 / 共 ' + S.draft.loras.length;
          row.classList.toggle('off', !!S.draft.loras[i].hidden);
        };
      });
      row.querySelector('.del').onclick = function () {
        S.draft.loras.splice(i, 1);
        renderLoras();
      };
      row.addEventListener('dragstart', function (e) {
        S.dragging = i;
        row.classList.add('drag');
        e.dataTransfer.effectAllowed = 'move';
      });
      row.addEventListener('dragend', function () {
        S.dragging = -1;
        row.classList.remove('drag');
      });
      row.addEventListener('dragover', function (e) {
        e.preventDefault();
        if (S.dragging < 0 || S.dragging === i) return;
        var moved = S.draft.loras.splice(S.dragging, 1)[0];
        S.draft.loras.splice(i, 0, moved);
        S.dragging = i;
        renderLoras();
      });
    });
  }

  /* ============================ lora 候选 ============================ */
  function ensureLoras() {
    if (S.lorasFam === undefined) S.lorasFam = '';
    var fam = AB.presetFamily();
    var scope = (fam === 'moss') ? 'moss' : '';
    if (S.loras && S.lorasFam === scope) return Promise.resolve(S.loras);
    return AB.net.comfyModels('loras', scope).then(function (j) {
      S.loras = j.items || [];
      S.lorasFam = scope;
      return S.loras;
    });
  }

  function ensureModels() {
    if (S.models) return Promise.resolve(S.models);
    return AB.net.comfyModels('checkpoints').then(function (j) {
      S.models = j.items || [];
      renderModelSelect();
      return S.models;
    });
  }

  function acShow(kw) {
    var box = $('#pLoraAc');
    var q = (kw || '').trim().toLowerCase();
    var list = (S.loras || []).filter(function (x) {
      if (!q) return true;
      return x.name.toLowerCase().indexOf(q) >= 0;
    }).slice(0, 60);
    if (!list.length) {
      box.innerHTML = '<div class="lempty">没搜到</div>';
      box.hidden = false;
      return;
    }
    box.innerHTML = list.map(function (x, i) {
      return '<div class="acrow" data-i="' + i + '" data-name="' + AB.esc(x.name) + '">' +
        (x.preview ? '<img loading="lazy" src="' + AB.net.comfyLoraImg(x.file) + '">' : '<span class="ph"></span>') +
        '<span class="nm">' + AB.esc(x.name) + '</span>' +
        (x.folder ? '<span class="fd">' + AB.esc(x.folder) + '</span>' : '') +
        '</div>';
    }).join('');
    box.hidden = false;
    box.dataset.cur = JSON.stringify(list.map(function (x) { return x.name; }));
    AB.$all('#pLoraAc .acrow').forEach(function (r) {
      r.onclick = function () { addLora(r.dataset.name); };
    });
  }

  /* 加一条 lora：触发词从 weilin-info.json 读出来，追加进画风框（你改过的字不动） */
  function addLora(name) {
    if (!name) return;
    var exist = S.draft.loras.filter(function (x) { return x.name === name || x.lora.indexOf(name) === 0; })[0];
    if (exist) { AB.toast('这条已经在堆里了'); return; }
    var item = {
      name: name, lora: /\.(safetensors|ckpt|pt)$/i.test(name) ? name : name + '.safetensors',
      weight: 1, text_encoder_weight: 1, hidden: false, trigger: ''
    };
    S.draft.loras.push(item);
    renderLoras();
    $('#pLoraAc').hidden = true;
    $('#pLoraFind').value = '';

    AB.net.comfyLoraInfo(item.lora).then(function (info) {
      if (!info) return;
      if (info.trigger) {
        item.trigger = info.trigger;
        appendTrigger(info.trigger);
        renderLoras();
        AB.toast('触发词：' + info.trigger);
      }
    }).catch(function () {});
  }

  /* 触发词进「画风」框：只补没有的，已有内容一个字不碰 */
  function appendTrigger(trig) {
    trig = String(trig || '').trim();
    if (!trig) return;
    var ta = $('#pStyle');
    var cur = ta.value || '';
    if (cur.indexOf(trig) >= 0) return;
    var next = cur.replace(/\s*$/, '');
    if (next && !/[,，]\s*$/.test(next)) next += ',';
    next = (next ? next + ' ' : '') + trig + ', ';
    ta.value = next;
    S.draft.style = next;
  }

  /* ============================ 动作 ============================ */
  function selectWf(id) {
    S.cur = id;
    renderWfListRunless();
    return loadDetail();
  }

  function usePreset(name) {
    var fam = (curMeta() || {}).family || S.family;
    /* 在预设页点谁 = 出图就用谁，跟出图弹窗里那份选择记在同一处 */
    AB.state.cfg.pick = AB.state.cfg.pick || {};
    AB.state.cfg.pick[fam] = (name === RAW) ? RAW : name;
    AB.persist();
    if (name === RAW) {
      S.draft = draftFrom(S.desc, null);
      S.active[fam] = '';
      AB.net.comfyPreset({ action: 'activate', name: '', family: fam }).catch(function () {});
      renderAll();
      AB.toast('用工作流原值');
      return;
    }
    var p = S.presets[name];
    if (!p) return;
    if (p.workflow && p.workflow !== S.cur) {
      S.cur = p.workflow;
      renderWfListRunless();
      loadDetail(name).then(function () {
        AB.toast('切到预设：' + name);
      });
    } else {
      S.draft = draftFrom(S.desc, p);
      S.active[fam] = name;
      renderAll();
      AB.toast('切到预设：' + name);
    }
    AB.net.comfyPreset({ action: 'activate', name: name, family: fam }).catch(function () {});
  }

  function delPreset(name) {
    if (!confirm('删掉预设「' + name + '」？')) return;
    AB.net.comfyPreset({ action: 'delete', name: name }).then(function (j) {
      S.presets = j.presets || {};
      S.active = j.active || {};
      renderPresets();
      AB.toast('已删除');
    }).catch(function (e) { AB.toast('删不掉：' + (e.message || e)); });
  }

  function openSave() {
    if (!S.desc) { AB.toast('工作流还没读进来'); return; }
    var fam = (curMeta() || {}).family || S.family;
    $('#pName').value = S.active[fam] || '';
    $('#pKeepNote').textContent = S.draft.model
      ? ('当前配方的大模型：' + S.draft.model)
      : '当前配方没指定大模型（用工作流自带那个）。';
    $('#pSaveBox').hidden = false;
    $('#pName').focus();
  }

  function doSave(keepModel) {
    var name = $('#pName').value.trim();
    if (!name) { AB.toast('先给预设起个名'); return; }
    AB.net.comfyPreset({
      action: 'save', name: name, workflow: S.cur,
      keep_model: !!keepModel, model: S.draft.model,
      style: $('#pStyle').value, loras: S.draft.loras,
      steps: (S.draft.steps === '' ? null : S.draft.steps),
      cfg: (S.draft.cfg === '' ? null : S.draft.cfg),
      note: ''
    }).then(function (j) {
      S.presets = j.presets || {};
      S.active = j.active || {};
      S.draft.style = $('#pStyle').value;
      $('#pSaveBox').hidden = true;
      renderPresets();
      AB.toast('已存预设：' + name + (keepModel ? '（含模型）' : '（不含模型）'));
    }).catch(function (e) { AB.toast('存失败：' + (e.message || e)); });
  }

  /* ============================ 出图用：可选项 ============================ */
  AB.presetFamily = function () {
    var m = (AB.prompt && AB.prompt.mode && AB.prompt.mode()) || 'anima';
      if (m === 'moss' || m === 'mossjson') return 'moss';
    return (m === 'krea2') ? 'krea2' : 'anima';
  };

  /* 出图弹窗列的东西：当前家族（krea2 模式把 qwen 也带上）的预设 + 工作流原值 */
  AB.presetChoices = function () {
    var famNow = AB.presetFamily();
    var fams = famNow === 'krea2' ? ['krea2', 'qwen'] : [famNow];
    var out = [];
    fams.forEach(function (fam) {
      var wf = famWfs(fam)[0] || null;
      if (!wf) return;
      var multi = fams.length > 1 || preList(fam).length > 1;
      out.push({ id: RAW, family: fam, workflow: wf.id,
                 label: (multi ? fam + ' · ' : '') + '工作流原值', sub: wf.name });
      preList(fam).forEach(function (n) {
        var p = S.presets[n];
        out.push({ id: n, family: fam, workflow: p.workflow || wf.id,
                   label: (multi ? fam + ' · ' : '') + n,
                   sub: (p.loras || []).length + ' lora' + (p.model ? ' · ' + String(p.model).replace(/\.safetensors$/i, '') : '') });
      });
    });
    return out;
  };

  AB.presetLoaded = function () { return S.loaded; };
  AB.presetRefresh = function () { return load(true); };

  /* 顶栏那个常驻小标：出图会用的配方是哪个，一眼能看见；点一下跳预设页 */
  AB.presetPick = function () {
    var fam = AB.presetFamily();
    var id = (AB.state.cfg.pick || {})[fam] || '';
    return (id && id !== RAW) ? id : '';
  };

  function updatePickTag() {
    var el = $('#pickTag');
    if (!el) return;
    var id = AB.presetPick();
    el.textContent = id || '工作流原值';
    el.title = id
      ? ('出图用预设「' + id + '」；点一下去模型预设页改')
      : '出图用工作流自带配方；点一下去模型预设页挑一个';
  }
  AB.presetUpdateTag = updatePickTag;

  /* ============================ 绑定 ============================ */
  function bind() {
    /* 模型 / 触发词 = 编辑草稿 */
    $('#pModel').onchange = function () {
      S.draft.model = this.value;
      updateModelNote();
    };
    $('#pStyle').oninput = function () { S.draft.style = this.value; };

    /* 步数 / CFG：跟着预设走，保存时一起落盘 */
    var st = $('#pSteps'), cf = $('#pCfg');
    if (st) st.oninput = st.onchange = function () {
      var v = parseInt(st.value, 10);
      S.draft.steps = isNaN(v) ? '' : v;
    };
    if (cf) cf.oninput = cf.onchange = function () {
      var v = parseFloat(cf.value);
      S.draft.cfg = isNaN(v) ? '' : v;
    };

    /* 分辨率 / 缩放 = 实时生效（不进预设） */
    function liveNum(sel, key, cast) {
      var el = $(sel);
      el.oninput = function () {
        var v = cast(el.value);
        if (isNaN(v)) return;
        setLive(key, v);
        if (key === 'scale_by') $('#pScaleR').value = Math.max(1, Math.min(2, v));
      };
      el.onchange = function () {
        var v = cast(el.value);
        if (isNaN(v)) return;
        setLive(key, v);
        renderLive();
      };
    }
    liveNum('#pW', 'width', function (v) { return parseInt(v, 10); });
    liveNum('#pH', 'height', function (v) { return parseInt(v, 10); });
    liveNum('#pScale', 'scale_by', function (v) { return parseFloat(v); });
    $('#pScaleR').oninput = function () {
      var v = Math.round(parseFloat(this.value) * 100) / 100;
      setLive('scale_by', v);
      $('#pScale').value = v;
    };

    /* lora 搜索 */
    var find = $('#pLoraFind');
    find.onfocus = function () {
      ensureLoras().then(function () { acShow(find.value); });
    };
    find.oninput = function () {
      ensureLoras().then(function () { acShow(find.value); });
    };
    find.onkeydown = function (e) {
      if (e.key === 'Escape') $('#pLoraAc').hidden = true;
      if (e.key === 'Enter') {
        e.preventDefault();
        var first = $('#pLoraAc .acrow');
        if (first) addLora(first.dataset.name);
      }
    };
    $('#pLoraAdd').onclick = function () {
      var first = $('#pLoraAc .acrow');
      if (first) addLora(first.dataset.name);
      else AB.toast('先在上面搜一个');
    };
    $('#pLoraClear').onclick = function () {
      if (!S.draft.loras.length) return;
      if (!confirm('清空 lora 堆？')) return;
      S.draft.loras = [];
      renderLoras();
    };
    document.addEventListener('click', function (e) {
      var box = $('#pLoraAc');
      if (!box || box.hidden) return;
      if (box.contains(e.target) || find.contains(e.target)) return;
      box.hidden = true;
    });

    /* 顶部按钮 */
    $('#pReload').onclick = function () { S.loaded = false; load(true).then(function () { AB.toast('已重读'); }); };
    $('#pRevert').onclick = function () {
      S.draft = draftFrom(S.desc, null);
      renderAll();
      AB.toast('已还原成工作流值（没保存就不落盘）');
    };
    $('#pSave').onclick = openSave;
    $('#pNew').onclick = openSave;
    $('#pSaveCancel').onclick = function () { $('#pSaveBox').hidden = true; };
    $('#pKeepYes').onclick = function () { doSave(true); };
    $('#pKeepNo').onclick = function () { doSave(false); };
    $('#pSaveBox').onclick = function (e) { if (e.target.id === 'pSaveBox') $('#pSaveBox').hidden = true; };
    $('#pName').onkeydown = function (e) {
      if (e.key === 'Enter') { e.preventDefault(); doSave(!!S.draft.model); }
    };

    /* 顶栏「配方」小标：点一下就去模型预设页 */
    var tag = $('#pickTag');
    if (tag) {
      tag.onclick = function () {
        if (AB.app && AB.app.showView) AB.app.showView('preset');
      };
    }
  }

  /* 切到某个家族（反推页模式变化时叫一下） */
  function show(family) {
    S.family = family || AB.presetFamily();
    if (!famWfs(S.family).length) return Promise.resolve();
    if (S.cur && (curMeta() || {}).family === S.family) return Promise.resolve();
    return selectWf(famWfs(S.family)[0].id);
  }

  function init() {
    if (!$('#viewPreset')) return;
    bind();
    /* 大模型清单：进页面就拉，省得点开下拉是空的 */
    ensureModels().catch(function () {});
    return ensureLoras().catch(function () {});
  }

  AB.preset = {
    init: init,
    load: load,
    show: show,
    render: function () { if (S.cur) loadDetail(); },
    liveOf: liveOf
  };
})(window.AB);
