# -*- coding: utf-8 -*-
"""
Anima 反推台 · 本地服务
- 托管 index.html / presets.js
- /api/providers  读写 providers.json（key 只留在服务端，避免浏览器 CORS）
- /api/chat       把请求转发给对应模型商，SSE 流式回传给前端

启动：python server.py [端口]
"""
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import hashlib
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _SimpleResp:
    """把 requests 的响应包成 urllib 那副样子（只要 .status / .headers / .read()）。"""

    def __init__(self, status, headers, content):
        self.status = status
        self.headers = headers
        self._content = content

    def read(self, n=None):
        return self._content


class Server(ThreadingHTTPServer):
    # Windows 下默认的 SO_REUSEADDR 会让两个进程绑同一端口，
    # 于是旧窗口的旧代码会继续抢答。关掉它，冲突就当面报错。
    allow_reuse_address = False
    daemon_threads = True

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(ROOT, 'providers.json')
OUTDIR = os.path.join(ROOT, 'comfy_out')                      # 出图落地目录

# ---------------------------------------------------------------- 出图引擎
# 工作流按「家族」分文件夹躺 comfy/ 下：comfy/anima/*.json、comfy/krea2/*.json、comfy/qwen/*.json
# 文件名（去扩展名）就是显示名 —— 以后丢新的 api 格式工作流进去，自动认出来，不用改代码。
# 节点不靠固定 id：先按 class_type / 标题认角色，认不到才退。工作流改版换了 id 也不怕。
COMFY_DIR = os.path.join(ROOT, 'comfy')
PRESET_PATH = os.path.join(COMFY_DIR, 'presets.json')          # 模型预设：lora 堆 + 画风触发词 + 大模型
FAMILY_LABELS = {'anima': 'Anima', 'krea2': 'Krea2', 'qwen': 'Qwen', 'moss': 'MOSS'}
DEFAULT_FAMILY = 'anima'
PROMPT_FIELDS = ('positive', 'text', 'prompt', 'value')
PROMPT_TITLES = ('WeiLin 提示词编辑器', 'WeiLin 全能提示词编辑器', 'WeiLin Prompt Editor',
                 'Text (User Prompt)', 'User Prompt', 'MOSS Prompt', '正面提示词')
NEG_TITLES = ('Negative Prompt (empty = reference default)', 'Negative Prompt', 'Negative prompt',
              '反向提示词', '负面提示词')
STYLE_TITLES = ('Text (System prompt)', 'System Prompt', 'System prompt', '画风触发词', '画风')
LORA_TEXT_FIELDS = ('loraWorks', 'trigger')
SAMPLER_CLASSES = ('KSampler', 'KSamplerAdvanced', 'SamplerCustom')

# 模型目录：ComfyUI 通过 extra_model_paths 软链到 forge 的 webui 目录，这里只做「认得出来」。
# 想换路径不用改代码：在 providers.json 里加 model_dirs = {"loras": [...], "checkpoints": [...]}。
# loras 按家族分目录扫：moss 只认 models/Lora/moss，别的家族扫整个 models/Lora。
MODEL_DIRS = {
    'loras': [os.path.join(ROOT, 'models', 'Lora')],
    'loras_moss': [os.path.join(ROOT, 'models', 'Lora', 'moss')],
    'checkpoints': [os.path.join(ROOT, 'models', 'checkpoints')],
}
LORA_EXTS = ('.safetensors', '.ckpt', '.pt')
CKPT_EXTS = ('.safetensors', '.ckpt', '.gguf')
MODEL_NODE_FIELDS = (('UNETLoader', 'unet_name'), ('UNETLoaderGGUF', 'unet_name'),
                     ('CheckpointLoaderSimple', 'ckpt_name'), ('CheckpointLoader', 'ckpt_name'),
                     ('DiffusionModelLoader', 'model_name'), ('DiffusionLoader', 'model'))
DEFAULT_COMFY = 'http://127.0.0.1:8188'
# 固定负面：出图时写进负面节点。想换一份，在 providers.json 里加 fixed_negative 覆盖。
FIXED_NEGATIVE = ("worst quality, low quality, bad quality, lowres, jpeg artifacts, bad anatomy, "
                  "bad hands, bad feet, deformed limbs, extra limbs, missing fingers, extra fingers, "
                  "missing toes, extra toes, poorly drawn face, disfigured, wrong proportions, "
                  "watermark, signature, username, text, logo, artist name")
_DAN_OPENER = {'key': None, 'op': None}            # D 站连接的复用池

# requests 在就用它：Session 会把到 D 站的连接留着复用。
# 一屏几十张缩略图，每张省一次 TLS 握手 —— 实测总耗时能砍掉一半以上。
try:
    import requests as _requests
except Exception:
    _requests = None
_DAN_SESSION = {'key': None, 's': None}
DAN_HEADERS = {'User-Agent': 'AnimaBench/1.0 (local tool)', 'Accept': '*/*'}


def dan_session(proxy):
    """按代理配置缓存一个 Session（代理换了就重建）。"""
    key = proxy or '-'
    if _DAN_SESSION['key'] != key or _DAN_SESSION['s'] is None:
        try:
            if _DAN_SESSION['s'] is not None:
                _DAN_SESSION['s'].close()
        except Exception:
            pass
        s = _requests.Session()
        if proxy:
            s.proxies = {'http': proxy, 'https': proxy}
        s.headers.update(DAN_HEADERS)
        try:
            ad = _requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=32, max_retries=1)
            s.mount('https://', ad)
            s.mount('http://', ad)
        except Exception:
            pass
        _DAN_SESSION['key'], _DAN_SESSION['s'] = key, s
    return _DAN_SESSION['s']


def dan_open_stream(url, proxy, timeout=60, headers=None):
    """打开一张 D 站的图，回 (Content-Type, 能 for 出 bytes 的东西)。"""
    hdrs = dict(DAN_HEADERS)
    if headers:
        hdrs.update(headers)
    if _requests is not None:
        s = dan_session(proxy)
        r = s.get(url, stream=True, timeout=(10, timeout), headers=hdrs)
        r.raise_for_status()
        return (r.headers.get('Content-Type') or ''), r.iter_content(65536)

    handlers = [urllib.request.ProxyHandler({'http': proxy, 'https': proxy} if proxy else {})]
    op = urllib.request.build_opener(*handlers)
    resp = op.open(urllib.request.Request(url, headers=hdrs), timeout=timeout)
    return (resp.headers.get('Content-Type') or ''), iter(lambda: resp.read(65536), b'')

DAN_CACHE_LOCK = threading.Lock()
DAN_CACHE = os.path.join(ROOT, 'dan_cache')          # D 站图片缓存（只读历史件，不再写入）
COMFY_CURRENT = {'pid': None}                        # 正在等的那个任务
COMFY_CANCEL = set()                                 # 被要求中断的任务
# 界面外观（启动器写入 providers.json 的 ui 段，前端开机时来取）
UI_DEFAULTS = {
    'bg_opacity': 16,                 # 背景图不透明度，0 到 60
    'bg_image': 'assets/bg.jpg',      # 相对 ROOT 的路径，空 = 不铺背景图
    'dan_download': True,             # 图库图片要不要让本地服务兜底下载（关掉 = 只让浏览器直连）
}
DAN_DEFAULTS = {
    'base': 'https://danbooru.donmai.us',
    'proxy': '',            # 留空则直连
    'login': '',            # 可选，填了能突破匿名 2 tag 限制
    'api_key': '',
}

# ---------------------------------------------------------------- 图库站点表
# flavor: dan = danbooru 那套 REST 接口；gb = gelbooru 系的 dapi（safebooru 也用这套）
GALLERY_META = {
    'danbooru': {'label': 'Danbooru', 'base': 'https://danbooru.donmai.us',
                 'flavor': 'dan', 'hosts': ('donmai.us',)},
    'gelbooru': {'label': 'Gelbooru', 'base': 'https://gelbooru.com',
                 'flavor': 'gb', 'hosts': ('gelbooru.com',)},
    'safebooru': {'label': 'Safebooru', 'base': 'https://safebooru.org',
                  'flavor': 'gb', 'hosts': ('safebooru.org',)},
    # konachan = Moebooru 那一套接口（post.xml 带 count，tag.json 给分类）
    'konachan': {'label': 'Konachan', 'base': 'https://konachan.net',
                 'flavor': 'mb', 'hosts': ('konachan.net', 'konachan.com')},
}
GALLERY_ORDER = ('danbooru', 'gelbooru', 'safebooru', 'konachan')
# gelbooru 的 tag 类型编号 → danbooru 那套 0/1/3/4
GB_TAG_TYPE = {'0': 0, '1': 1, '3': 3, '4': 4, '5': 5}
GB_CATS = {'general': 0, 'tag': 0, 'artist': 1, 'copyright': 3, 'character': 4, 'metadata': 5,
           'deprecated': 0, 'unknown': 0}
GB_RATING = {'s': 'g', 'g': 'g', 'safe': 'g', 'general': 'g',
             'sensitive': 's', 'q': 'q', 'questionable': 'q', 'e': 'e', 'explicit': 'e'}
GB_DETAIL_CACHE = {}          # (site, id) → 详情页解析结果，点开过的图不重复抓


def gallery_conf(site=None):
    """图库配置：代理全场共用，账号 / base 按站点分开。
    老配置（providers.json 顶层 danbooru 段）继续认，缺的字段往默认值靠。"""
    try:
        cfg = load_cfg()
    except Exception:
        cfg = {}
    gal = cfg.get('gallery') or {}
    legacy = cfg.get('danbooru') or {}
    sid = site or gal.get('site') or 'danbooru'
    if sid not in GALLERY_META:
        sid = 'danbooru'
    meta = GALLERY_META[sid]
    conf = {'site': sid, 'label': meta['label'], 'base': meta['base'],
            'flavor': meta['flavor'], 'proxy': '', 'login': '',
            'api_key': '', 'user_id': ''}
    if sid == 'danbooru':                  # 老配置只有 danbooru 一份
        for k in ('base', 'login', 'api_key'):
            v = legacy.get(k)
            if v:
                conf[k] = v
    per = (gal.get('sites') or {}).get(sid) or {}
    for k in ('base', 'login', 'api_key', 'user_id', 'proxy'):
        v = per.get(k)
        if v:
            conf[k] = v
    if gal.get('proxy'):
        conf['proxy'] = gal['proxy']
    if legacy.get('proxy') and not conf['proxy']:
        conf['proxy'] = legacy['proxy']
    return conf


def gallery_img_host_ok(host):
    host = (host or '').lower()
    for meta in GALLERY_META.values():
        for h in meta['hosts']:
            if host == h or host.endswith('.' + h):
                return True
    return False


# ---------------------------------------------------------------- dapi 的 XML
# 不用 xml.etree：启动器是 PyInstaller 打的包，里面没带 xml 模块，一 import 就炸。
# 正则也尽量不用（同理，不保证打包进去了）—— dapi 结构极简单，手写扫描够用。
def _xml_unescape(s):
    if not s or '&' not in s:
        return s or ''
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] != '&':
            out.append(s[i])
            i += 1
            continue
        j = s.find(';', i)
        if j < 0 or j - i > 12:
            out.append(s[i])
            i += 1
            continue
        ent = s[i + 1:j]
        if ent == 'amp':
            out.append('&')
        elif ent == 'lt':
            out.append('<')
        elif ent == 'gt':
            out.append('>')
        elif ent == 'quot':
            out.append('"')
        elif ent == 'apos':
            out.append("'")
        elif ent[:2] in ('#x', '#X'):
            try:
                out.append(chr(int(ent[2:], 16)))
            except Exception:
                out.append('&' + ent + ';')
        elif ent[:1] == '#':
            try:
                out.append(chr(int(ent[1:])))
            except Exception:
                out.append('&' + ent + ';')
        else:
            out.append('&' + ent + ';')
        i = j + 1
    return ''.join(out)


def _xml_attrs(chunk):
    """把 a="b" c='d' e 这种属性串扫成 dict。"""
    out, i, n = {}, 0, len(chunk or '')
    while i < n:
        while i < n and chunk[i] in ' \t\r\n/':
            i += 1
        start = i
        while i < n and (chunk[i].isalnum() or chunk[i] in '_-:.'):
            i += 1
        key = chunk[start:i]
        while i < n and chunk[i] in ' \t\r\n':
            i += 1
        if i < n and chunk[i] == '=':
            i += 1
            while i < n and chunk[i] in ' \t\r\n':
                i += 1
            if i < n and chunk[i] in '"\'':
                q = chunk[i]
                i += 1
                vs = i
                while i < n and chunk[i] != q:
                    i += 1
                val = chunk[vs:i]
                i += 1
            else:
                vs = i
                while i < n and chunk[i] not in ' \t\r\n':
                    i += 1
                val = chunk[vs:i]
            if key:
                out[key] = _xml_unescape(val)
        elif i <= start:
            i = start + 1                     # 没往前走，防死循环
    return out


def xml_tag_attrs(text, tag):
    """把所有 <tag .../> 的属性扒出来，回一个 dict 列表。"""
    out = []
    text = text or ''
    needle = '<' + tag
    i = 0
    while True:
        k = text.find(needle, i)
        if k < 0:
            break
        j = k + len(needle)
        # 后面必须跟空白 / '/' / '>'，否则是 <posts> 这种同名前缀
        if j < len(text) and (text[j].isalnum() or text[j] in '_-:.'):
            i = j
            continue
        end = text.find('>', j)
        if end < 0:
            break
        out.append(_xml_attrs(text[j:end]))
        i = end + 1
    return out


def xml_root_attrs(text, tag):
    els = xml_tag_attrs(text, tag)
    return els[0] if els else {}
DEFAULT_PORT = 8899


def node_title(node):
    """节点标题：ComfyUI 导出的 API 格式把它放在 _meta.title 里，顺便去掉两头空格。"""
    if not isinstance(node, dict):
        return ''
    return str((node.get('_meta') or {}).get('title') or '').strip()


def find_node(api, titles, fallback_id=None):
    """先按标题逐个试，都不中再落 fallback id。返回 (id, 节点)，找不到是 (None, None)。"""
    for want in titles or []:
        for nid, node in api.items():
            if node_title(node) == want:
                return nid, node
    if fallback_id is not None and isinstance(api.get(str(fallback_id)), dict):
        return str(fallback_id), api[str(fallback_id)]
    return None, None


def _f(v, d=0.0):
    try:
        return float(v)
    except Exception:
        return d


def _i(v, d=0):
    try:
        return int(round(float(v)))
    except Exception:
        return d


# ---------------------------------------------------------------- 工作流发现
def list_workflows():
    """扫 comfy/<家族>/*.json，文件名即显示名。_ 开头的一律跳过（备份、草稿）。"""
    out = []
    if not os.path.isdir(COMFY_DIR):
        return out
    for fam in sorted(os.listdir(COMFY_DIR)):
        if fam.startswith(('.', '_')):
            continue
        d = os.path.join(COMFY_DIR, fam)
        if not os.path.isdir(d):
            continue
        label = FAMILY_LABELS.get(fam.lower(), fam)
        for fn in sorted(os.listdir(d)):
            if fn.startswith('_') or not fn.lower().endswith('.json'):
                continue
            stem = fn[:-5]
            out.append({
                'id': fam + '/' + stem,
                'family': fam,
                'family_label': label,
                'name': stem,
                'label': label + ' · ' + stem,
                'file': 'comfy/%s/%s' % (fam, fn),
            })
    return out


def workflow_path(wf_id):
    """wf_id 形如 anima/光影柔和 —— 只认 comfy/ 子文件夹里真实存在的 json。"""
    wf_id = str(wf_id or '').replace('\\', '/').strip('/')
    if not wf_id or '..' in wf_id:
        return None
    for w in list_workflows():
        if w['id'] == wf_id:
            return os.path.join(ROOT, w['file'].replace('/', os.sep))
    return None


def _refs(api):
    """被别的节点当输入引用过的节点 id。"""
    s = set()
    for node in api.values():
        if not isinstance(node, dict):
            continue
        for v in (node.get('inputs') or {}).values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                s.add(v[0])
    return s


def _ksamplers(api):
    return [(nid, n) for nid, n in api.items()
            if isinstance(n, dict) and str(n.get('class_type') or '') == 'KSampler']


def _pick_prompt(api):
    """提示词入口：WeiLin 系优先 → 标题命中 → 被采样器当正向用的文本节点。"""
    for nid, node in api.items():
        ct = str((node or {}).get('class_type') or '')
        if not ct.startswith('WeiLinPromptUI') or 'LoraStack' in ct:
            continue
        ins = node.get('inputs') or {}
        f = next((x for x in PROMPT_FIELDS if x in ins), '')
        if f:
            return nid, node, f
    for t in PROMPT_TITLES:
        for nid, node in api.items():
            if node_title(node) != t:
                continue
            ins = (node or {}).get('inputs') or {}
            f = next((x for x in PROMPT_FIELDS
                      if isinstance(ins.get(x), str)), '')
            if f:
                return nid, node, f
    pos = set()
    for _nid, k in _ksamplers(api):
        v = (k.get('inputs') or {}).get('positive')
        if isinstance(v, list) and v:
            pos.add(str(v[0]))
    for nid, node in api.items():
        if str(nid) not in pos:
            continue
        ins = (node or {}).get('inputs') or {}
        f = next((x for x in PROMPT_FIELDS if isinstance(ins.get(x), str)), '')
        t = node_title(node).lower()
        if f and '反向' not in t and 'neg' not in t:
            return nid, node, f
    return None, None, ''


def _pick_negative(api):
    """负面提示词节点：标题命中优先 → 采样器 negative 指到的 CLIPTextEncode。"""
    for t in NEG_TITLES:
        for nid, node in api.items():
            if node_title(node) != t:
                continue
            f = next((x for x in PROMPT_FIELDS
                      if isinstance(((node or {}).get('inputs') or {}).get(x), str)), '')
            if f:
                return nid, node, f
    neg = set()
    for _nid, k in _ksamplers(api):
        v = (k.get('inputs') or {}).get('negative')
        if isinstance(v, list) and v:
            neg.add(str(v[0]))
    for nid in neg:
        node = api.get(nid) or {}
        f = next((x for x in PROMPT_FIELDS
                  if isinstance((node.get('inputs') or {}).get(x), str)), '')
        if f:
            return nid, node, f
    return None, None, ''


def _pick_lora(api):
    """lora 堆：带 lora_str 输入、或 class_type 里带 LoraStack 的那个节点。
    没有堆就退回单个 LoRA 加载器（MOSS 这套工作流就是这种）。"""
    for nid, node in api.items():
        ct = str((node or {}).get('class_type') or '')
        if 'lora_str' in ((node or {}).get('inputs') or {}) or 'LoraStack' in ct:
            return nid, node
    for nid, node in api.items():
        ct = str((node or {}).get('class_type') or '')
        if ct in ('LoraLoaderModelOnly', 'LoraLoader') or 'LoraLoader' in ct:
            return nid, node
    return None, None


def _lora_items(node):
    """lora 堆内容：temp_lora_str 是「全部（含禁用）」，lora_str 是「生效的」。
    单个 LoRA 加载器则从 lora_name / strength_model 拼一条出来。"""
    ins = (node or {}).get('inputs') or {}
    for key in ('temp_lora_str', 'lora_str'):
        raw = ins.get(key)
        if not raw:
            continue
        try:
            arr = json.loads(raw)
        except Exception:
            continue
        if isinstance(arr, list) and arr:
            return [x for x in arr if isinstance(x, dict)]
    name = str(ins.get('lora_name') or '').strip()
    if name:
        rel = name.replace('/', '\\')
        return [{
            'name': os.path.splitext(os.path.basename(rel))[0],
            'lora': rel,
            'weight': _f(ins.get('strength_model'), 1.0),
            'text_encoder_weight': _f(ins.get('strength_clip'), 1.0),
            'hidden': False,
            'loraWorks': '',
        }]
    return []


def _latent_cands(api):
    """分辨率节点候选：采样器直接吃的最优先，其次是被引用过的。
    认三种：ResolutionPreset（resolution_json 里带宽高）、以及带数字宽高的空 latent 节点。"""
    refs = _refs(api)
    direct = set()
    for _nid, k in _ksamplers(api):
        v = (k.get('inputs') or {}).get('latent_image')
        if isinstance(v, list) and v:
            direct.add(str(v[0]))
    cands = []
    for nid, node in api.items():
        ct = str((node or {}).get('class_type') or '')
        ins = (node or {}).get('inputs') or {}
        if ct == 'ResolutionPreset':
            raw = ins.get('resolution_json')
            w = h = None
            if isinstance(raw, str):
                try:
                    j = json.loads(raw)
                    w, h = _i(j.get('width'), 0), _i(j.get('height'), 0)
                except Exception:
                    w = h = None
            cands.append((nid, node, str(nid) in direct, str(nid) in refs, 'res',
                          w or 1024, h or 1024))
            continue
        if 'width' not in ins or 'height' not in ins:
            continue
        if not (isinstance(ins.get('width'), (int, float)) and isinstance(ins.get('height'), (int, float))):
            continue
        cands.append((nid, node, str(nid) in direct, str(nid) in refs, 'latent',
                      _i(ins.get('width'), 1024), _i(ins.get('height'), 1024)))
    # res 型节点优先：宽高写在 json 里，改它不会破坏节点间的连线
    cands.sort(key=lambda c: (c[4] != 'res', not c[2], not c[3], c[0]))
    return cands


def _pick_scale(api):
    for nid, node in api.items():
        ins = (node or {}).get('inputs') or {}
        if 'scale_by' in ins and str((node or {}).get('class_type') or '') in (
                'LatentUpscaleBy', 'LatentUpscale', 'ImageScaleBy'):
            return nid, node
    return None, None


def _pick_style(api, prompt_node):
    """画风触发词框：提示词节点引到的文本节点 → 标题命中的系统提示词节点 → 标题带「画风」的。
    返回 (节点 id, 节点, 字段名)：PrimitiveStringMultiline 这类节点用的是 value，不是 text。"""
    def _field(node):
        ins = (node or {}).get('inputs') or {}
        for k in ('text', 'value'):
            if isinstance(ins.get(k), str):
                return k
        return ''

    for _k, v in ((prompt_node or {}).get('inputs') or {}).items():
        if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)):
            continue
        src = api.get(v[0])
        f = _field(src)
        if f:
            return v[0], src, f
    for t in STYLE_TITLES:
        for nid, node in api.items():
            if node_title(node) == t and _field(node):
                return nid, node, _field(node)
    for nid, node in api.items():
        if '画风' in node_title(node) and _field(node):
            return nid, node, _field(node)
    return None, None, ''


def _pick_sampler(api):
    """采样器：步数 / CFG / 采样器名 / 调度器从这里读。"""
    for nid, node in api.items():
        if str((node or {}).get('class_type') or '') in SAMPLER_CLASSES:
            return nid, node
    for nid, node in _ksamplers(api):
        return nid, node
    return None, None


def _pick_model(api):
    for nid, node in api.items():
        ct = str((node or {}).get('class_type') or '')
        ins = (node or {}).get('inputs') or {}
        for cls, fld in MODEL_NODE_FIELDS:
            if ct == cls and fld in ins:
                return nid, node, fld
    return None, None, ''


def describe_workflow(path, meta=None):
    """把一个 API 格式工作流拆成「角色表」：提示词在哪、lora 堆在哪、分辨率在哪……"""
    with open(path, 'r', encoding='utf-8-sig') as f:
        api = json.load(f)
    pn, pnode, pf = _pick_prompt(api)
    nn, nnode, nf = _pick_negative(api)
    ln, lnode = _pick_lora(api)
    lat = _latent_cands(api)
    sn, snode = _pick_scale(api)
    stn, stnode, stf = _pick_style(api, pnode)
    mn, mnode, mf = _pick_model(api)
    spn, spnode = _pick_sampler(api)

    def _ref(nid):
        return {'node': nid, 'title': node_title(api.get(nid))} if nid else None

    lat_list = [{
        'node': nid, 'title': node_title(node),
        'kind': kind, 'width': w, 'height': h,
        'used': bool(direct),
    } for nid, node, direct, _r, kind, w, h in lat]
    sin = (spnode or {}).get('inputs') or {}
    d = {
        'prompt': dict(_ref(pn) or {}, field=pf),
        'negative': dict(_ref(nn) or {}, field=nf,
                         text=((nnode or {}).get('inputs') or {}).get(nf) or ''),
        'lora': dict(_ref(ln) or {}, items=_lora_items(lnode),
                     single=bool(ln and 'lora_name' in ((lnode or {}).get('inputs') or {}))),
        'latent': (lat_list[0] if lat_list else None),
        'latents': lat_list,
        'scale': dict(_ref(sn) or {}, value=_f((snode or {}).get('inputs', {}).get('scale_by'), 1.0)),
        'style': dict(_ref(stn) or {}, field=stf,
                      text=((stnode or {}).get('inputs') or {}).get(stf) or ''),
        'model': dict(_ref(mn) or {}, field=mf,
                      value=((mnode or {}).get('inputs') or {}).get(mf) or ''),
        'sampler': dict(_ref(spn) or {},
                        steps=_i(sin.get('steps'), 0),
                        cfg=_f(sin.get('cfg'), 0.0),
                        sampler_name=str(sin.get('sampler_name') or ''),
                        scheduler=str(sin.get('scheduler') or '')),
    }
    if meta:
        d.update({k: meta[k] for k in ('id', 'family', 'family_label', 'name', 'label', 'file') if k in meta})
    return d


# ---------------------------------------------------------------- 模型预设
def load_presets():
    d = {'presets': {}, 'active': {}}
    if os.path.isfile(PRESET_PATH):
        try:
            with open(PRESET_PATH, 'r', encoding='utf-8-sig') as f:
                raw = json.load(f)
            if isinstance(raw.get('presets'), dict):
                d['presets'] = raw['presets']
            if isinstance(raw.get('active'), dict):
                d['active'] = raw['active']
        except Exception:
            pass
    return d


def save_presets(d):
    os.makedirs(COMFY_DIR, exist_ok=True)
    with open(PRESET_PATH, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def normalize_lora(x):
    """把预设里的一条 lora 补齐成 WeiLin 节点认得的样子。"""
    name = str(x.get('name') or x.get('lora') or '').strip().replace('/', '\\')
    lora = str(x.get('lora') or '').strip().replace('/', '\\')
    if not lora:
        lora = name if name.lower().endswith(LORA_EXTS) else name + '.safetensors'
    elif not lora.lower().endswith(LORA_EXTS):
        lora += '.safetensors'
    if not name:
        name = os.path.splitext(lora)[0]
    trig = ''
    for k in LORA_TEXT_FIELDS:
        if x.get(k):
            trig = str(x.get(k))
            break
    return {
        'name': name,
        'weight': _f(x.get('weight'), 1.0),
        'text_encoder_weight': _f(x.get('text_encoder_weight'), 1.0),
        'hidden': bool(x.get('hidden')),
        'display_name': str(x.get('display_name') or lora),
        'lora': lora,
        'trigger_weight': _f(x.get('trigger_weight'), 1.0),
        'loraWorks': trig,
    }


def apply_preset(api, desc, preset):
    """把预设写回工作流 JSON，返回「动了哪些」的说明。"""
    done = []
    lid = (desc.get('lora') or {}).get('node')
    if lid and lid in api and isinstance(preset.get('loras'), list):
        items = [normalize_lora(x) for x in preset['loras']
                 if isinstance(x, dict) and (x.get('lora') or x.get('name'))]
        ins = api[lid].setdefault('inputs', {})
        if 'lora_str' in ins:
            ins['lora_str'] = json.dumps([x for x in items if not x['hidden']], ensure_ascii=False)
        if 'temp_lora_str' in ins:
            ins['temp_lora_str'] = json.dumps(items, ensure_ascii=False)
        if 'lora_name' in ins:
            # 单个 LoRA 加载器（MOSS 这套）：只吃得下一条，取堆里第一条生效的
            live = [x for x in items if not x['hidden']]
            if live:
                ins['lora_name'] = live[0]['lora']
                if 'strength_model' in ins:
                    ins['strength_model'] = live[0]['weight']
                if 'strength_clip' in ins:
                    ins['strength_clip'] = live[0]['text_encoder_weight']
        done.append('lora×%d' % len(items))
    sid = (desc.get('style') or {}).get('node')
    if sid and sid in api and isinstance(preset.get('style'), str):
        sfield = (desc.get('style') or {}).get('field') or 'text'
        api[sid].setdefault('inputs', {})[sfield] = preset['style']
        done.append('触发词')
    m = desc.get('model') or {}
    if preset.get('model') and m.get('node') and m.get('field') and m['node'] in api:
        api[m['node']].setdefault('inputs', {})[m['field']] = preset['model']
        done.append('大模型')
    sp = desc.get('sampler') or {}
    if sp.get('node') and sp['node'] in api:
        ins = api[sp['node']].setdefault('inputs', {})
        if preset.get('steps') not in (None, ''):
            ins['steps'] = max(1, min(200, _i(preset.get('steps'), 16)))
            done.append('steps %s' % ins['steps'])
        if preset.get('cfg') not in (None, ''):
            ins['cfg'] = max(0.0, min(30.0, _f(preset.get('cfg'), 3.0)))
            done.append('cfg %s' % ins['cfg'])
    return done


def fixed_negative():
    """固定负面：providers.json 里给了 fixed_negative 就用那份，否则用常量。"""
    try:
        v = load_cfg().get('fixed_negative')
        if isinstance(v, str) and v.strip():
            return v.strip()
    except Exception:
        pass
    return FIXED_NEGATIVE


def write_negative(api, desc, text):
    """负面提示词写进认到的负面节点。"""
    nid = (desc.get('negative') or {}).get('node')
    fid = (desc.get('negative') or {}).get('field')
    if nid and fid and nid in api:
        api[nid].setdefault('inputs', {})[fid] = text or ''
        return True
    return False


def write_size(api, desc, width, height):
    """分辨率写回：res 型节点改 resolution_json（不破坏连线），普通 latent 直接改数字。"""
    lat = desc.get('latent') or {}
    nid = lat.get('node')
    if not nid or nid not in api:
        return None
    w = max(64, min(8192, _i(width, lat.get('width') or 1024)))
    h = max(64, min(8192, _i(height, lat.get('height') or 1024)))
    if lat.get('kind') == 'res':
        api[nid].setdefault('inputs', {})['resolution_json'] = json.dumps(
            {'version': 1, 'width': w, 'height': h}, ensure_ascii=False)
    else:
        ins = api[nid].setdefault('inputs', {})
        ins['width'] = w
        ins['height'] = h
    return (w, h)


# ---------------------------------------------------------------- 模型目录
def model_dirs(kind):
    try:
        v = (load_cfg().get('model_dirs') or {}).get(kind)
        if isinstance(v, list) and v:
            return [str(x) for x in v if str(x).strip()]
    except Exception:
        pass
    return MODEL_DIRS.get(kind, [])


def scan_models(kind):
    """列出模型文件。名字用 Windows 反斜杠的相对路径，和 ComfyUI 认的写法一致。"""
    exts = LORA_EXTS if str(kind).startswith('loras') else CKPT_EXTS
    items, seen = [], set()
    for base in model_dirs(kind):
        if not os.path.isdir(base):
            continue
        for root, dirs, files in os.walk(base):
            dirs[:] = [x for x in dirs if not x.startswith('.')]
            for fn in sorted(files):
                if not fn.lower().endswith(exts):
                    continue
                rel = os.path.relpath(os.path.join(root, fn), base).replace('/', '\\')
                if kind == 'loras_moss':
                    # ComfyUI 的 lora 根目录是 models/Lora，写回工作流时必须带 moss\ 前缀
                    rel = os.path.basename(os.path.normpath(base)) + '\\' + rel
                if rel.lower() in seen:
                    continue
                seen.add(rel.lower())
                items.append({
                    'file': rel,
                    'name': os.path.splitext(rel)[0],
                    'base': os.path.splitext(fn)[0],
                    'folder': os.path.dirname(rel),
                    'preview': os.path.isfile(os.path.splitext(os.path.join(root, fn))[0] + '.png'),
                })
    items.sort(key=lambda x: (x['folder'], x['base'].lower()))
    return items


def find_model(kind, rel):
    """把相对路径落成一个真实文件（只在配置的目录里找）。kind 可以是元组，按顺序试。"""
    rel = str(rel or '').strip()
    if not rel or '..' in rel:
        return None
    kinds = kind if isinstance(kind, (list, tuple)) else (kind,)
    for k in kinds:
        for base in model_dirs(k):
            base = os.path.normpath(base)
            if not os.path.isdir(base):
                continue
            p = os.path.normpath(os.path.join(base, rel.replace('/', os.sep).replace('\\', os.sep)))
            if p.startswith(base) and os.path.isfile(p):
                return p
    return None


def lora_info(rel):
    """lora 的触发词（读旁边的 weilin-info.json）+ 有没有预览图。"""
    p = find_model(('loras', 'loras_moss'), rel)
    if not p:
        return None
    trig = ''
    side = p + '.weilin-info.json'
    if os.path.isfile(side):
        try:
            with open(side, 'r', encoding='utf-8-sig') as f:
                info = json.load(f)
            tw = info.get('trainedWords') or []
            if isinstance(tw, list) and tw:
                first = tw[0]
                trig = (first.get('word') if isinstance(first, dict) else str(first)) or ''
        except Exception:
            pass
    png = os.path.splitext(p)[0] + '.png'
    return {
        'file': rel,
        'trigger': trig.replace('\ufeff', '').strip(),
        'preview': os.path.isfile(png),
        'preview_path': png if os.path.isfile(png) else '',
    }


THUMB_DIR = os.path.join(COMFY_DIR, '_thumbs')                # lora 预览图的小缩略缓存


def lora_thumb(png, width=96):
    """预览图缩成小 jpg（列表里一屏几十张，原图几 MB 太沉）。失败就返回 (None, None)。"""
    try:
        from PIL import Image
    except Exception:
        return None, None
    try:
        os.makedirs(THUMB_DIR, exist_ok=True)
        key = hashlib.md5(('%s|%d|%d' % (png, width, int(os.path.getmtime(png)))).encode('utf-8')).hexdigest()
        out = os.path.join(THUMB_DIR, key + '.jpg')
        if not os.path.isfile(out):
            im = Image.open(png)
            im.thumbnail((width, width))
            im.convert('RGB').save(out, 'JPEG', quality=82)
        with open(out, 'rb') as f:
            return f.read(), 'image/jpeg'
    except Exception:
        return None, None


def load_cfg():
    # 文件不在就当空配置：仓库里不带 providers.json，第一次保存时自动生成
    if not os.path.isfile(CFG_PATH):
        return {}
    with open(CFG_PATH, 'r', encoding='utf-8-sig') as f:
        return json.load(f)


def save_cfg(cfg):
    with open(CFG_PATH, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'AnimaReverseBench/1.0'

    def log_message(self, fmt, *args):
        sys.stderr.write('  %s\n' % (fmt % args))
        sys.stderr.flush()

    # ---------------------------------------------------------------- utils
    def _cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

    def _send(self, code, body=b'', ctype='application/json; charset=utf-8', nocache=False, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        if nocache:
            # 本地工具，宁可每次都问一次，也别让浏览器抱着旧 js/css 不放
            self.send_header('Cache-Control', 'no-cache, must-revalidate')
            self.send_header('Pragma', 'no-cache')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self._cors()
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'))

    # ---------------------------------------------------------------- routes
    def do_OPTIONS(self):
        self._send(204)

    def do_GET(self):
        path = self.path.split('?')[0]

        if path == '/api/ui':
            return self._json(self._ui_payload())

        if path == '/api/danconf':
            return self._json(self._gallery_conf_payload())

        if path == '/api/dan':
            return self._dan_api(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))

        if path == '/api/dan/img':
            return self._dan_img(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))

        if path == '/api/comfy/workflows':
            return self._json(self._comfy_workflow_list())

        if path == '/api/comfy/workflow':
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            return self._comfy_workflow_detail((q.get('id') or [''])[0])

        if path == '/api/comfy/models':
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            kind = (q.get('kind') or ['loras'])[0]
            if kind not in ('loras', 'checkpoints'):
                return self._json({'error': 'kind 只能是 loras 或 checkpoints'}, 400)
            fam = (q.get('family') or [''])[0].strip().lower()
            scope = 'loras_moss' if (kind == 'loras' and fam == 'moss') else kind
            return self._json({'kind': kind, 'scope': scope, 'items': scan_models(scope)})

        if path == '/api/comfy/lora-info':
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            info = lora_info((q.get('file') or [''])[0])
            if info is None:
                return self._json({'error': '找不到这个 lora 文件'}, 404)
            return self._json(info)

        if path == '/api/comfy/lora-img':
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            info = lora_info((q.get('file') or [''])[0])
            png = (info or {}).get('preview_path') or ''
            if not png:
                return self._send(204)
            data, ctype = lora_thumb(png, max(32, min(512, _i((q.get('w') or ['96'])[0], 96))))
            if data:
                return self._send(200, data, ctype)
            with open(png, 'rb') as f:                   # PIL 不在就原图顶上
                return self._send(200, f.read(), 'image/png')

        if path == '/api/providers':
            try:
                cfg = load_cfg()
            except Exception as exc:
                return self._json({'error': '读取 providers.json 失败: %s' % exc, 'providers': []}, 500)
            return self._json({'providers': cfg.get('providers', []), 'port': cfg.get('port', DEFAULT_PORT)})

        if path == '/favicon.ico':
            return self._send(204)

        rel = 'index.html' if path in ('/', '/index.html') else path.lstrip('/')
        full = os.path.normpath(os.path.join(ROOT, rel))
        if (os.path.commonpath([os.path.realpath(ROOT), os.path.realpath(full)]) != os.path.realpath(ROOT)
                or not (rel in ('index.html', 'reverse.html') or rel.startswith(('assets/', 'data/', 'comfy_out/')))
                or not os.path.isfile(full)):
            return self._json({'error': 'not found'}, 404)

        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        if full.endswith('.js'):
            ctype = 'application/javascript; charset=utf-8'
        elif full.endswith('.html'):
            ctype = 'text/html; charset=utf-8'
        elif full.endswith('.css'):
            ctype = 'text/css; charset=utf-8'
        with open(full, 'rb') as f:
            self._send(200, f.read(), ctype,
                       nocache=full.endswith(('.js', '.css', '.html')))

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        path = self.path.split('?')[0]
        try:
            payload = json.loads(raw.decode('utf-8')) if raw else {}
        except Exception:
            return self._json({'error': '请求体不是合法 JSON'}, 400)

        if path == '/api/providers':
            try:
                cfg = load_cfg()
                if isinstance(payload.get('providers'), list):
                    # key 一律不进这个文件：前端只回传地址与模型清单，这里再兜一道
                    cfg['providers'] = [
                        {k: v for k, v in prov.items() if k != 'key'}
                        for prov in payload['providers'] if isinstance(prov, dict)
                    ]
                save_cfg(cfg)
            except Exception as exc:
                return self._json({'error': str(exc)}, 500)
            return self._json({'ok': True})

        if path == '/api/chat':
            return self._proxy_chat(payload)

        if path == '/api/fetch-models':
            return self._fetch_models(payload)

        if path == '/api/ui':
            return self._ui_save(payload)

        if path == '/api/danconf':
            try:
                cfg = load_cfg()
            except Exception as exc:
                return self._json({'error': str(exc)}, 500)
            gal = cfg.get('gallery') or {}
            sid = (payload.get('site') or gal.get('site') or 'danbooru') or 'danbooru'
            if sid not in GALLERY_META:
                return self._json({'error': '不认识的图库: %s' % sid}, 400)
            gal['site'] = sid
            if 'proxy' in payload:
                gal['proxy'] = (payload.get('proxy') or '').strip()
            sites = gal.get('sites') or {}
            per = sites.get(sid) or {}
            for k in ('base', 'login', 'api_key', 'user_id'):
                if k in payload:
                    per[k] = (payload.get(k) or '').strip()
            if not per.get('base'):
                per['base'] = GALLERY_META[sid]['base']
            sites[sid] = per
            gal['sites'] = sites
            cfg['gallery'] = gal
            if sid == 'danbooru':          # 老字段同步一份，别让旧版本读不到
                d = cfg.get('danbooru') or {}
                d['base'] = per.get('base') or GALLERY_META['danbooru']['base']
                d['login'] = per.get('login') or ''
                if 'api_key' in payload:
                    d['api_key'] = per.get('api_key') or ''
                if 'proxy' in payload:
                    d['proxy'] = gal.get('proxy') or ''
                cfg['danbooru'] = d
            try:
                save_cfg(cfg)
            except Exception as exc:
                return self._json({'error': str(exc)}, 500)
            return self._json({'ok': True, 'site': sid})

        if path == '/api/comfy/preset':
            return self._comfy_preset_save(payload)

        if path == '/api/comfy/interrupt':
            return self._comfy_interrupt()

        if path == '/api/comfy/generate':
            return self._comfy_generate(payload)

        return self._json({'error': 'not found'}, 404)

    # ---------------------------------------------------------------- 界面外观
    def _ui_conf(self):
        conf = dict(UI_DEFAULTS)
        try:
            conf.update(load_cfg().get('ui') or {})
        except Exception:
            pass
        return conf

    def _ui_payload(self):
        conf = self._ui_conf()
        img = str(conf.get('bg_image') or '').strip().replace('\\', '/')
        full = os.path.normpath(os.path.join(ROOT, img)) if img else ''
        return {
            'bg_opacity': max(0, min(60, int(conf.get('bg_opacity') or 0))),
            'bg_image': img,
            'bg_exists': bool(img) and full.startswith(ROOT) and os.path.isfile(full),
            'dan_download': bool(conf.get('dan_download', True)),
        }

    def _ui_save(self, payload):
        try:
            cfg = load_cfg()
        except Exception as exc:
            return self._json({'error': str(exc)}, 500)
        ui = cfg.get('ui') or {}
        if 'bg_opacity' in payload:
            try:
                ui['bg_opacity'] = max(0, min(60, int(payload.get('bg_opacity') or 0)))
            except Exception:
                pass
        if 'bg_image' in payload:
            img = str(payload.get('bg_image') or '').strip().replace('\\', '/')
            if img:
                full = os.path.normpath(os.path.join(ROOT, img))
                if not full.startswith(ROOT):
                    return self._json({'error': '背景图路径只能放在本目录里'}, 400)
                if not os.path.isfile(full):
                    return self._json({'error': '找不到这个图片：%s' % img}, 400)
            ui['bg_image'] = img
        if 'dan_download' in payload:
            ui['dan_download'] = bool(payload.get('dan_download'))
        cfg['ui'] = ui
        try:
            save_cfg(cfg)
        except Exception as exc:
            return self._json({'error': str(exc)}, 500)
        return self._json({'ok': True, 'ui': self._ui_payload()})

    # ---------------------------------------------------------------- 图库
    def _gallery_conf_payload(self):
        cur = self._dan_conf()
        sites = []
        for sid in GALLERY_ORDER:
            c = self._dan_conf(sid)
            sites.append({
                'id': sid, 'label': c.get('label'), 'base': c.get('base') or '',
                'login': c.get('login') or '', 'user_id': c.get('user_id') or '',
                'has_key': bool(c.get('api_key')),
                'authed': bool(c.get('api_key') and (c.get('user_id') or c.get('login'))),
                'flavor': c.get('flavor'),
            })
        return {
            'site': cur.get('site'), 'label': cur.get('label'),
            'proxy': cur.get('proxy') or '',
            'login': cur.get('login') or '',
            'user_id': cur.get('user_id') or '',
            'has_key': bool(cur.get('api_key')),
            'authed': bool(cur.get('api_key') and (cur.get('user_id') or cur.get('login'))),
            'base': cur.get('base') or '',
            'flavor': cur.get('flavor'),
            'sites': sites,
            'dan_download': self._dan_download_on(),
        }

    def _dan_conf(self, site=None):
        return gallery_conf(site)

    def _dan_open(self, url, timeout=30, conf=None):
        """取图库的原始响应（搜图 / 搜 tag / 计数）。返回的东西只要有 .read() 就够用。"""
        conf = conf or self._dan_conf()
        proxy = conf.get('proxy') or ''
        if _requests is not None:
            r = dan_session(proxy).get(url, timeout=(10, timeout))
            r.raise_for_status()
            return _SimpleResp(r.status_code, r.headers, r.content)
        handlers = [urllib.request.ProxyHandler({'http': proxy, 'https': proxy} if proxy else {})]
        op = urllib.request.build_opener(*handlers)
        return op.open(urllib.request.Request(url, headers=DAN_HEADERS), timeout=timeout)

    def _dan_download_on(self):
        """启动器里那个开关：图库图片要不要本地服务兜底下载。"""
        try:
            v = (load_cfg().get('ui') or {}).get('dan_download')
        except Exception:
            v = None
        return True if v is None else bool(v)

    def _dan_api(self, q):
        api = (q.get('api') or ['posts'])[0]
        site = (q.get('site') or [''])[0] or None
        if api not in ('posts', 'tags', 'counts', 'post'):
            return self._json({'error': '不支持的接口: %s' % api}, 400)
        conf = self._dan_conf(site)
        if api == 'post' and conf.get('flavor') != 'gb':
            return self._json({'error': '只有 gelbooru 系站点需要单独拉详情'}, 400)
        if conf.get('flavor') == 'dan':
            return self._dan_api_dan(api, q, conf)
        if conf.get('flavor') == 'mb':
            return self._dan_api_mb(api, q, conf)
        return self._dan_api_gb(api, q, conf)

    # ---- danbooru 那套 REST 接口 -------------------------------------------
    def _dan_api_dan(self, api, q, conf):
        params = {k: v[0] for k, v in q.items() if k not in ('api', 'site')}
        kw = ((params.pop('kw', '') or '').strip()).replace(' ', '_')
        if conf.get('login') and conf.get('api_key'):
            params['login'] = conf['login']
            params['api_key'] = conf['api_key']

        if api == 'tags':
            if 'search[name_matches]' not in params:
                params['search[name_matches]'] = '*' + (kw or '') + '*'
            params.setdefault('search[order]', 'count')
            params.setdefault('limit', '12')
            endpoint = 'tags.json'
        elif api == 'counts':
            endpoint = 'counts/posts.json'          # D 站的计数接口在这个路径下
        else:
            endpoint = 'posts.json'

        url = conf['base'].rstrip('/') + '/' + endpoint + '?' + urllib.parse.urlencode(params)
        try:
            raw = self._dan_open(url, timeout=25, conf=conf).read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', 'ignore')[:300]
            return self._json({'error': 'D 站返回 %s: %s' % (exc.code, detail)}, 502)
        except Exception as exc:
            return self._json({
                'error': '连不上 D 站：%s。多半是没挂代理 —— 在 providers.json 的 gallery.proxy 里填上你的代理端口。' % exc
            }, 502)
        try:
            return self._send(200, raw, 'application/json; charset=utf-8')
        except Exception as exc:
            return self._json({'error': str(exc)}, 500)

    # ---- gelbooru 系的 dapi（gelbooru / safebooru 共用）---------------------
    def _gb_get(self, conf, params, timeout=25):
        base = (conf.get('base') or GALLERY_META[conf['site']]['base']).rstrip('/')
        p = dict(params)
        if conf.get('api_key'):
            p['api_key'] = conf['api_key']
        if conf.get('user_id'):
            p['user_id'] = conf['user_id']
        url = base + '/index.php?' + urllib.parse.urlencode(p)
        try:
            raw = self._dan_open(url, timeout=timeout, conf=conf).read()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise RuntimeError('%s 要求账号：填上 api_key + user_id（gelbooru 匿名不给 dapi）'
                                   % conf['label'])
            detail = exc.read().decode('utf-8', 'ignore')[:200]
            raise RuntimeError('%s 返回 %s: %s' % (conf['label'], exc.code, detail))
        except Exception as exc:
            raise RuntimeError('连不上 %s：%s。检查代理没？' % (conf['label'], exc))
        return raw

    def _dan_api_gb(self, api, q, conf):
        base = (conf.get('base') or GALLERY_META[conf['site']]['base']).rstrip('/')
        tags = ((q.get('tags') or [''])[0] or '').strip()
        kw = ((q.get('kw') or [''])[0] or '').strip()
        try:
            page = max(1, int((q.get('page') or ['1'])[0]))
            limit = max(1, min(100, int((q.get('limit') or ['40'])[0])))
        except Exception:
            page, limit = 1, 40

        try:
            if api == 'tags':
                return self._gb_tags(conf, base, kw or tags, limit)
            if api == 'post':
                pid = ((q.get('id') or [''])[0] or '').strip()
                if not pid.isdigit():
                    return self._json({'error': '缺少 post id'}, 400)
                return self._json(self._gb_html_detail(conf, base, pid))

            # gelbooru 没填 key 就不走 dapi（匿名 401），改抓网页列表
            if conf['site'] == 'gelbooru' and not conf.get('api_key'):
                return self._gb_html_posts(conf, base, tags, page, api == 'counts')

            params = {'page': 'dapi', 's': 'post', 'q': 'index',
                      'limit': 1 if api == 'counts' else limit,
                      'pid': page - 1}
            if tags:
                params['tags'] = tags
            raw = self._gb_get(conf, params)
            text = raw.decode('utf-8', 'ignore') if isinstance(raw, bytes) else str(raw)
            if '<post' not in text:
                return self._json({'error': '%s 没返回 dapi 数据 —— 大概率被拦了，检查代理或账号'
                                            % conf['label']}, 502)
            total = self._gb_total(text)
            if api == 'counts':
                return self._json({'counts': {'posts': total}, 'total': total})
            els = xml_tag_attrs(text, 'post')
            posts = [self._gb_post(e, conf, base) for e in els if (e.get('id') or '').strip()]
            return self._json({'posts': posts, 'total': total})
        except RuntimeError as exc:
            return self._json({'error': str(exc)}, 502)
        except Exception as exc:
            return self._json({'error': '取 %s 失败：%s' % (conf['label'], exc)}, 502)

    # ---- Moebooru（konachan）------------------------------------------------
    def _dan_api_mb(self, api, q, conf):
        base = (conf.get('base') or GALLERY_META[conf['site']]['base']).rstrip('/')
        tags = ((q.get('tags') or [''])[0] or '').strip()
        kw = ((q.get('kw') or [''])[0] or '').strip()
        try:
            page = max(1, int((q.get('page') or ['1'])[0]))
            limit = max(1, min(100, int((q.get('limit') or ['40'])[0])))
        except Exception:
            page, limit = 1, 40

        try:
            if api == 'tags':
                url = base + '/tag.json?' + urllib.parse.urlencode(
                    {'name': kw.replace(' ', '_') + '*', 'limit': max(limit, 12), 'order': 'count'})
                raw = self._dan_open(url, timeout=25, conf=conf).read()
                arr = json.loads((raw.decode('utf-8', 'ignore') or '[]'))
                out = []
                for t in (arr or []):
                    if not isinstance(t, dict) or not t.get('name'):
                        continue
                    out.append({'name': t['name'],
                                'post_count': int(t.get('count') or 0),
                                'category': int(t.get('type') or 0)})
                return self._json(out)
            if api == 'post':
                return self._json({'error': '这个站列表里就带全量 tag，不用单独拉详情'}, 400)

            params = {'tags': tags, 'limit': 1 if api == 'counts' else limit, 'page': page}
            url = base + '/post.xml?' + urllib.parse.urlencode(params)
            raw = self._dan_open(url, timeout=30, conf=conf).read()
            text = raw.decode('utf-8', 'ignore') if isinstance(raw, bytes) else str(raw)
            if '<post' not in text:
                return self._json({'error': '%s 被 Cloudflare 挡了（Just a moment）—— 换个代理节点，'
                                            '或稍后重试' % conf['label']}, 502)
            total = 0
            try:
                total = int(xml_root_attrs(text, 'posts').get('count') or 0)
            except Exception:
                total = 0
            if api == 'counts':
                return self._json({'counts': {'posts': total}, 'total': total})
            posts = [self._mb_post(e, conf, base) for e in xml_tag_attrs(text, 'post')
                     if (e.get('id') or '').strip()]
            return self._json({'posts': posts, 'total': total})
        except RuntimeError as exc:
            return self._json({'error': str(exc)}, 502)
        except Exception as exc:
            return self._json({'error': '取 %s 失败：%s' % (conf['label'], exc)}, 502)

    def _mb_post(self, el, conf, base):
        tag_list = (el.get('tags') or '').split()
        rating = (el.get('rating') or '?')[:1].lower()
        sample = el.get('sample_url') or el.get('jpeg_url') or ''
        file_url = el.get('file_url') or ''
        return {
            'id': el.get('id'),
            'rating': GB_RATING.get(rating, rating),
            'score': int(el.get('score') or 0),
            'preview_file_url': el.get('preview_url') or '',
            'large_file_url': sample or file_url,
            'file_url': file_url or sample,
            'tag_string_general': ' '.join(tag_list),
            'tag_string_artist': '',
            'tag_string_copyright': '',
            'tag_string_character': '',
            'width': int(el.get('width') or 0),
            'height': int(el.get('height') or 0),
            'site': conf['site'],
            'post_url': '%s/post/show/%s' % (base, el.get('id')),
        }

    # ---- gelbooru 网页版（没 key 时的活路）---------------------------------
    GB_HTML_PER = 42          # gelbooru 列表页一页固定 42 条

    def _gb_html(self, conf, params):
        raw = self._gb_get(conf, params, timeout=30)
        text = raw.decode('utf-8', 'ignore') if isinstance(raw, bytes) else str(raw)
        return text

    def _gb_html_posts(self, conf, base, tags, page, counts_only=False):
        per = self.GB_HTML_PER
        params = {'page': 'post', 's': 'list', 'pid': (page - 1) * per}
        if tags:
            params['tags'] = tags
        text = self._gb_html(conf, params)
        if 'thumbnail-preview' not in text:
            return self._json({'error': '%s 网页没给列表 —— 可能被风控了，等一会儿或填上 api_key'
                                        % conf['label']}, 502)
        total = self._gb_html_total(text, per)
        if counts_only:
            return self._json({'counts': {'posts': total}, 'total': total})
        posts, idx = [], 0
        while True:
            k = text.find('<article class="thumbnail-preview"', idx)
            if k < 0:
                break
            end = text.find('</article>', k)
            if end < 0:
                end = min(len(text), k + 4000)
            idx = end + 1
            p = self._gb_html_item(text[k:end], conf, base)
            if p:
                posts.append(p)
        return self._json({'posts': posts, 'total': self._gb_html_total(text, per), 'per': per})

    def _gb_html_total(self, text, per):
        """翻页条上有「最后一页」链接，pid 就是末页偏移，加一页就是总数。"""
        k = text.find('alt="last page"')
        if k < 0:
            return 0
        h = text.rfind('pid=', 0, k)
        if h < 0:
            return 0
        j = h + 4
        s = j
        while j < len(text) and text[j].isdigit():
            j += 1
        try:
            return int(text[s:j] or 0) + per
        except Exception:
            return 0

    def _gb_html_item(self, block, conf, base):
        img = block.find('<img')
        if img < 0:
            return None
        gt = block.find('>', img)
        attrs = _xml_attrs(block[img + 4:gt])
        src = attrs.get('src') or ''
        title = attrs.get('title') or ''
        pid = ''
        k = block.find('id="p')
        if k >= 0:
            j = s = k + 5
            while j < len(block) and block[j].isdigit():
                j += 1
            pid = block[s:j]
        if not pid or not src:
            return None

        toks = title.split()
        score, rating = 0, '?'
        while toks:
            last = toks[-1]
            if last.lower().startswith('rating:'):
                rating = GB_RATING.get(last.split(':', 1)[1].lower(), '?')
                toks.pop()
            elif last.lower().startswith('score:'):
                try:
                    score = int(last.split(':', 1)[1])
                except Exception:
                    score = 0
                toks.pop()
            else:
                break
        return {
            'id': pid,
            'rating': rating,
            'score': score,
            'preview_file_url': src,
            'large_file_url': '',        # 网页列表不给原图，点开再单独拉详情
            'file_url': '',
            'tag_string_general': ' '.join(toks),
            'tag_string_artist': '',
            'tag_string_copyright': '',
            'tag_string_character': '',
            'width': 0, 'height': 0,
            'site': conf['site'],
            'post_url': '%s/index.php?page=post&s=view&id=%s' % (base, pid),
        }

    def _gb_html_detail(self, conf, base, pid):
        """详情页：大图地址 + 评级 + 按分类的全量 tag。只在点开某张图时拉一次。"""
        cached = GB_DETAIL_CACHE.get((conf['site'], pid))
        if cached:
            return cached
        text = self._gb_html(conf, {'page': 'post', 's': 'view', 'id': pid})

        file_url = ''
        k = text.find('>Original image</a>')          # 侧栏这条才是原图，<img id="image"> 多半是 sample
        if k > 0:
            h = text.rfind('href="', 0, k)
            if h > 0:
                e = text.find('"', h + 6)
                file_url = _xml_unescape(text[h + 6:e])
        if not file_url:
            i = text.find('id="image"')
            if i > 0:
                s = text.find('src="', i)
                if s > 0:
                    e = text.find('"', s + 5)
                    file_url = _xml_unescape(text[s + 5:e])

        rating = '?'
        r = text.find('Rating:')
        if r > 0:
            seg = text[r + 7:r + 60].split('<')[0].strip().strip(':').strip().lower()
            rating = GB_RATING.get(seg, (seg[:1] or '?'))

        cats = {0: [], 1: [], 3: [], 4: []}
        idx = 0
        while True:
            k = text.find('class="tag-type-', idx)
            if k < 0:
                break
            j = idx = k + len('class="tag-type-')
            while j < len(text) and (text[j].isalnum() or text[j] == '-'):
                j += 1
            kind = text[idx:j].lower()
            endli = text.find('</li>', j)
            h = text.find('tags=', j)
            if h < 0 or (endli > 0 and h > endli):
                continue
            gt = text.find('>', h)
            ea = text.find('</a>', gt)
            if gt < 0 or ea < 0:
                continue
            name = _xml_unescape(text[gt + 1:ea]).strip().replace(' ', '_')
            cat = GB_CATS.get(kind, 0)
            if name and cat in cats:
                cats[cat].append(name)

        out = {
            'id': pid,
            'rating': rating,
            'file_url': file_url,
            'large_file_url': file_url,
            'preview_file_url': '',
            'tag_string_general': ' '.join(cats[0]),
            'tag_string_artist': ' '.join(cats[1]),
            'tag_string_copyright': ' '.join(cats[3]),
            'tag_string_character': ' '.join(cats[4]),
            'site': conf['site'],
            'post_url': '%s/index.php?page=post&s=view&id=%s' % (base, pid),
        }
        if len(GB_DETAIL_CACHE) < 300:
            GB_DETAIL_CACHE[(conf['site'], pid)] = out
        return out

    def _gb_total(self, text):
        """总数：挂在 <posts count="..."> 上；也有实现把它塞进第一个子节点，都试一遍。"""
        for attrs in (xml_root_attrs(text, 'posts'), xml_root_attrs(text, 'posts_attributes')):
            try:
                return int(attrs.get('count') or 0)
            except Exception:
                pass
        return 0

    def _gb_post(self, el, conf, base):
        """dapi 的一条 post → 前端认的 danbooru 造型。"""
        def g(k, d=''):
            return el.get(k, d) or d
        tags = (g('tags') or '').split()
        rating = GB_RATING.get((g('rating') or '?').lower(), (g('rating') or '?')[:1])
        sample = g('sample_url')
        file_url = g('file_url')
        return {
            'id': g('id'),
            'rating': rating,
            'score': int(g('score', '0') or 0),
            'preview_file_url': g('preview_url'),
            'large_file_url': sample or file_url,
            'file_url': file_url or sample,
            'tag_string_general': ' '.join(tags),
            'tag_string_artist': '',
            'tag_string_copyright': '',
            'tag_string_character': '',
            'source': g('source'),
            'width': int(g('width', '0') or 0),
            'height': int(g('height', '0') or 0),
            'site': conf['site'],
            'post_url': '%s/index.php?page=post&s=view&id=%s' % (base, g('id')),
        }

    def _gb_tags(self, conf, base, kw, limit):
        """补全 / 搜 tag。gelbooru 走 autocomplete2，safebooru 走它自己的 autocomplete.php。"""
        kw = (kw or '').replace(' ', '_')
        want = max(limit, 12)
        out = []

        if conf['site'] == 'gelbooru':
            raw = self._gb_get(conf, {'page': 'autocomplete2', 's': 'tag', 'q': 'index',
                                      'term': kw, 'limit': want})
            try:
                arr = json.loads(raw.decode('utf-8', 'ignore'))
            except Exception:
                arr = []
            for t in (arr or []):
                if not isinstance(t, dict):
                    continue
                name = (t.get('value') or t.get('name') or '').strip()
                if not name:
                    continue
                cat = t.get('category')
                if str(cat).isdigit():
                    cat = int(cat)
                else:
                    cat = GB_CATS.get(str(cat).lower(), 0)
                out.append({'name': name,
                            'post_count': int(str(t.get('post_count') or 0).replace(',', '') or 0),
                            'category': cat})
            return self._json(out[:want])

        # safebooru：/autocomplete.php 给的是 [{"label":"tag (123)","value":"tag"}]，
        # 但它一次只吐 10 个 —— 搜 tag 模式（要几十个）就走下面的 dapi 列表
        if limit <= 20:
            try:
                url = base + '/autocomplete.php?' + urllib.parse.urlencode({'q': kw})
                raw = self._dan_open(url, timeout=20, conf=conf).read()
                arr = json.loads(raw.decode('utf-8', 'ignore'))
                for t in (arr or []):
                    if not isinstance(t, dict):
                        continue
                    name = (t.get('value') or '').strip()
                    if not name:
                        continue
                    cnt = 0
                    label = str(t.get('label') or '')
                    if label.endswith(')'):
                        k = label.rfind('(')
                        if k > 0:
                            num = label[k + 1:-1].replace(',', '').strip()
                            if num.isdigit():
                                cnt = int(num)
                    out.append({'name': name, 'post_count': cnt, 'category': 0})
            except Exception:
                out = []
            if out:
                return self._json(out[:want])

        # 兜底：dapi 按名字硬捞，再按帖子数排
        raw = self._gb_get(conf, {'page': 'dapi', 's': 'tag', 'q': 'index',
                                  'name_pattern': '%' + kw + '%', 'limit': 500})
        text = raw.decode('utf-8', 'ignore') if isinstance(raw, bytes) else str(raw)
        for el in xml_tag_attrs(text, 'tag'):
            name = (el.get('name') or '').strip()
            if not name:
                continue
            try:
                pc = int(el.get('count') or 0)
            except Exception:
                pc = 0
            out.append({'name': name, 'post_count': pc,
                        'category': GB_TAG_TYPE.get(el.get('type') or '0', 0)})
        out.sort(key=lambda t: -t['post_count'])
        return self._json(out[:want])

    def _dan_img(self, q):
        if not self._dan_download_on():
            return self._json({'error': '图库图片下载已在启动器里关掉 —— 图片只让浏览器直连'}, 403)
        u = (q.get('u') or [''])[0]
        if not u:
            return self._json({'error': '缺少图片地址'}, 400)
        host = urllib.parse.urlparse(u).hostname or ''
        if not gallery_img_host_ok(host):                    # 只代理由图库域名来的图
            return self._json({'error': '只代理图库域名下的图片'}, 403)

        ext = os.path.splitext(urllib.parse.urlparse(u).path)[1].lower()
        if ext not in ('.jpg','.jpeg','.png','.webp','.gif','.avif'): ext = '.jpg'
        thumb = (q.get('thumb') or [''])[0] == '1'
        name = hashlib.md5(u.encode('utf-8')).hexdigest() + ext
        path = os.path.join(DAN_CACHE, name)

        # 本地有：一口吐完（正常情况前端根本走不到这 —— 图是浏览器直连的）
        if os.path.isfile(path):
            try:
                with open(path, 'rb') as f:
                    data = f.read()
                try: os.utime(path, None)
                except OSError: pass
                return self._send(200, data, mimetypes.guess_type(name)[0] or 'image/jpeg',
                                  extra={'Cache-Control': 'public, max-age=86400'})
            except Exception:
                pass

        try:
            extra = {}
            if host.endswith('gelbooru.com'):      # gelbooru 图片防盗链：没 Referer 直接 302
                extra['Referer'] = 'https://gelbooru.com/'
                extra['User-Agent'] = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                       'AppleWebKit/537.36 (KHTML, like Gecko) '
                                       'Chrome/126.0 Safari/537.36')
            ctype0, chunks = dan_open_stream(u, self._dan_conf().get('proxy') or '',
                                             timeout=60, headers=extra)
        except Exception as exc:
            return self._json({'error': '取图失败: %s' % exc}, 502)

        if ctype0 and 'html' in ctype0.lower():
            return self._json({'error': '这个图床要 Referer，取回来的是网页'}, 502)

        ctype = ctype0 or mimetypes.guess_type(name)[0] or 'image/jpeg'
        if thumb and ctype.lower().startswith('image/'):
            try:
                data = bytearray()
                for chunk in chunks:
                    data.extend(chunk)
                    if len(data) > 12 * 1024 * 1024:
                        return self._json({'error': '缩略图过大'}, 413)
                if not data: return self._json({'error': '空图片'}, 502)
                try:
                    with DAN_CACHE_LOCK:
                        os.makedirs(DAN_CACHE, exist_ok=True)
                        tmp = path + '.tmp'
                        with open(tmp, 'wb') as f: f.write(data)
                        os.replace(tmp, path)
                        files = [(os.path.getmtime(os.path.join(DAN_CACHE,n)), os.path.getsize(os.path.join(DAN_CACHE,n)), os.path.join(DAN_CACHE,n)) for n in os.listdir(DAN_CACHE) if os.path.isfile(os.path.join(DAN_CACHE,n)) and not n.endswith('.tmp')]
                        total = sum(f[1] for f in files)
                        for _, size, old in sorted(files):
                            if total <= 512 * 1024 * 1024: break
                            os.remove(old); total -= size
                except OSError: pass
                return self._send(200, bytes(data), ctype, extra={'Cache-Control':'public, max-age=86400'})
            except Exception as exc:
                return self._json({'error': '缩略图读取失败: %s' % exc}, 502)
        # 边下边吐：不用等整张图落地，前端立刻就开始显示
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.send_header('Transfer-Encoding', 'chunked')
        self._cors()
        self.end_headers()

        # 纯转发：不留本地副本。浏览器那边有 max-age 缓存，重复看同一张也不用再走这趟；
        # 真想要"下载前就秒出"，让浏览器自己挂代理直连才是正路（那时根本走不到这里）。
        try:
            for chunk in chunks:
                if not chunk:
                    continue
                self.wfile.write(('%X' % len(chunk)).encode() + b'\r\n' + chunk + b'\r\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass                                            # 前端自己取消了，正常
        except Exception as exc:
            sys.stderr.write('  转发图片中断: %s\n' % exc)
        finally:
            try:
                self.wfile.write(b'0\r\n\r\n')
                self.wfile.flush()
            except Exception:
                pass

    # ---------------------------------------------------------------- comfyui
    def _comfy_workflow_list(self):
        wfs = list_workflows()
        fams = {}
        for w in wfs:
            fams.setdefault(w['family'], {'id': w['family'], 'label': w['family_label'], 'workflows': []})
            fams[w['family']]['workflows'].append(
                {'id': w['id'], 'name': w['name'], 'label': w['label']})
        pre = load_presets()
        return {
            'workflows': wfs,
            'families': [fams[k] for k in sorted(fams)],
            'default_family': DEFAULT_FAMILY,
            'presets': pre['presets'],
            'active': pre['active'],
        }

    def _comfy_workflow_detail(self, wf_id):
        p = workflow_path(wf_id)
        if not p:
            return self._json({'error': '找不到这个工作流：%s' % wf_id}, 404)
        meta = next((w for w in list_workflows() if w['id'] == str(wf_id).replace('\\', '/').strip('/')), None)
        try:
            d = describe_workflow(p, meta)
        except Exception as exc:
            return self._json({'error': '读不动这个工作流：%s' % exc}, 500)
        pre = load_presets()
        d['presets'] = {k: v for k, v in pre['presets'].items()
                        if (v.get('family') or '') == (meta or {}).get('family', '')}
        d['active'] = pre['active'].get((meta or {}).get('family', ''), '')
        d['fixed_negative'] = fixed_negative()
        return self._json(d)

    def _comfy_preset_save(self, payload):
        action = str(payload.get('action') or 'save').lower()
        name = str(payload.get('name') or '').strip()
        if action != 'activate' and not name:
            return self._json({'error': '预设得有个名字'}, 400)

        store = load_presets()
        presets, active = store['presets'], store['active']

        if action == 'activate':
            fam = str(payload.get('family') or '').strip()
            if name and name in presets:
                fam = fam or (presets[name].get('family') or DEFAULT_FAMILY)
                active[fam] = name
            elif fam:
                active.pop(fam, None)                 # 名字空 = 回到「工作流原值」
            save_presets(store)
            return self._json({'ok': True, 'presets': presets, 'active': active})

        if action == 'delete':
            presets.pop(name, None)
            for fam, cur in list(active.items()):
                if cur == name:
                    active.pop(fam, None)
            save_presets(store)
            return self._json({'ok': True, 'deleted': name, 'presets': presets, 'active': active})

        # 保存／覆盖：先把落脚的工作流认清楚
        wf_id = str(payload.get('workflow') or '').replace('\\', '/').strip('/')
        if not wf_id or not workflow_path(wf_id):
            wf_id = next((w['id'] for w in list_workflows() if w['family'] == DEFAULT_FAMILY), '')
        if not wf_id:
            return self._json({'error': '没有可用的工作流'}, 400)
        fam = wf_id.split('/')[0]

        keep_model = bool(payload.get('keep_model'))
        model = str(payload.get('model') or '').strip()
        if keep_model and not model:
            try:
                desc = describe_workflow(workflow_path(wf_id))
                model = (desc.get('model') or {}).get('value') or ''
            except Exception:
                model = ''

        loras = payload.get('loras')
        loras = [normalize_lora(x) for x in loras if isinstance(x, dict)] if isinstance(loras, list) else []

        presets[name] = {
            'workflow': wf_id,
            'family': fam,
            'model': model if keep_model else '',
            'style': payload.get('style') if isinstance(payload.get('style'), str) else '',
            'loras': loras,
            'steps': (None if payload.get('steps') in (None, '') else _i(payload.get('steps'), 16)),
            'cfg': (None if payload.get('cfg') in (None, '') else _f(payload.get('cfg'), 3.0)),
            'note': str(payload.get('note') or '').strip(),
            'updated': int(time.time()),
        }
        active[fam] = name
        save_presets(store)
        return self._json({'ok': True, 'name': name, 'workflow': wf_id,
                           'presets': presets, 'active': active})

    def _comfy_generate(self, payload):
        positive = (payload.get('positive') or '').strip()
        if not positive:
            return self._json({'error': '提示词是空的'}, 400)

        try:
            base = (payload.get('comfy') or load_cfg().get('comfy_base') or DEFAULT_COMFY).rstrip('/')
        except Exception:
            base = DEFAULT_COMFY

        # 用哪套工作流：前端给 workflow，或给 preset 反查；都没有就走「该家族」的当前预设 / 第一套。
        # 注意：家族必须按前端说的来（krea2 模式不能落到 anima 上），所以兜底也要认 family。
        store = load_presets()
        want_fam = str(payload.get('family') or '').strip()
        fam = want_fam or DEFAULT_FAMILY
        wf_id = str(payload.get('workflow') or '').replace('\\', '/').strip('/')
        preset_name = str(payload.get('preset') or '').strip()
        preset = store['presets'].get(preset_name) if preset_name else None
        if preset and want_fam and (preset.get('family') or '') != want_fam:
            preset, preset_name = None, ''          # 点名了家族，别让别家的预设串进来
        if not wf_id and preset:
            wf_id = str(preset.get('workflow') or '')
        if not wf_id:
            cur = store['active'].get(fam)
            if preset is None and cur and store['presets'].get(cur):
                preset = store['presets'].get(cur)
                preset_name = cur
                wf_id = str(preset.get('workflow') or '')
        if not wf_id:
            wf_id = next((w['id'] for w in list_workflows() if w['family'] == fam), '')
        if not wf_id:
            wf_id = next((w['id'] for w in list_workflows() if w['family'] == DEFAULT_FAMILY), '')
        if not wf_id:
            return self._json({'error': 'comfy/ 下没有工作流 —— 把 API 格式的 json 丢进 comfy/anima/ 之类的文件夹就行'}, 500)

        tpl = workflow_path(wf_id)
        if not tpl:
            return self._json({'error': '找不到工作流 %s' % wf_id}, 500)
        try:
            desc = describe_workflow(tpl)
            with open(tpl, 'r', encoding='utf-8-sig') as f:
                api = json.load(f)
        except Exception as exc:
            return self._json({'error': '工作流 %s 读取失败: %s' % (wf_id, exc)}, 500)

        # 提示词入口：先按 class_type / 标题认
        node_id = (desc.get('prompt') or {}).get('node')
        field = (desc.get('prompt') or {}).get('field')
        node = api.get(node_id) if node_id else None
        if not isinstance(node, dict) or not field:
            return self._json({'error': '%s 里认不出提示词节点（找过 %s）'
                               % (wf_id, ' / '.join(PROMPT_FIELDS))}, 500)
        node.setdefault('inputs', {})[field] = positive

        # 负面提示词：moss 固定这一份；别的工作流只在负面节点空着时才填，不覆盖它原有的
        neg = (payload.get('negative') or '').strip()
        nid = (desc.get('negative') or {}).get('node')
        nfield = (desc.get('negative') or {}).get('field') or 'text'
        cur_neg = ''
        if nid and nid in api:
            cur_neg = str((api[nid].get('inputs') or {}).get(nfield) or '').strip()
        fam_now = str(payload.get('family') or fam or '')
        if fam_now == 'moss' or not cur_neg:
            neg = fixed_negative()
        if neg:
            write_negative(api, desc, neg)

        # 预设：lora 堆 + 画风触发词 +（可选）大模型 + 步数/CFG
        applied = apply_preset(api, desc, preset or {})

        # 实时参数：分辨率 + 缩放比例，改完立刻生效，不进预设
        lat = payload.get('latent') or {}
        size = None
        ln = desc.get('latent') or {}
        if ln.get('node') and (lat.get('width') or lat.get('height')):
            size = write_size(api, desc,
                              lat.get('width') or ln.get('width') or 1024,
                              lat.get('height') or ln.get('height') or 1024)
        sc = desc.get('scale') or {}
        if sc.get('node') and sc['node'] in api and lat.get('scale_by'):
            api[sc['node']].setdefault('inputs', {})['scale_by'] = max(0.1, min(4.0, _f(lat.get('scale_by'), 1.0)))

        # 成品出口：二采样/SaveImage 优先，最后兜底「谁有图算谁的」
        def _out_rank(nid):
            n = api.get(nid) or {}
            t = node_title(n)
            ct = str(n.get('class_type') or '')
            return (0 if 'SaveImage' in ct else 1, 0 if '二采样' in t else 1)
        out_ids = sorted([nid for nid, n in api.items()
                          if str((n or {}).get('class_type') or '') in ('SaveImage', 'PreviewImage')],
                         key=_out_rank)
        out_id = out_ids[0] if out_ids else None

        body = json.dumps({'prompt': api, 'client_id': 'anima-reverse-bench'}).encode('utf-8')
        req = urllib.request.Request(base + '/prompt', data=body,
                                     headers={'Content-Type': 'application/json'})
        try:
            res = json.loads(urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'ignore'))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', 'ignore')[:400]
            return self._json({'error': 'ComfyUI 拒绝了这个任务: %s' % detail}, 502)
        except Exception as exc:
            return self._json({'error': '连不上 ComfyUI（请先打开 ComfyUI）: %s' % exc}, 502)

        pid = res.get('prompt_id')
        if not pid:
            return self._json({'error': 'ComfyUI 没回 prompt_id: %s' % str(res)[:200]}, 502)

        COMFY_CURRENT['pid'] = pid
        deadline = time.time() + 600
        while time.time() < deadline:
            time.sleep(1.5)

            if pid in COMFY_CANCEL:
                COMFY_CANCEL.discard(pid)
                COMFY_CURRENT['pid'] = None
                return self._json({'error': '已中断', 'cancelled': True})
            try:
                hist = json.loads(urllib.request.urlopen(
                    base + '/history/' + pid, timeout=20).read().decode('utf-8', 'ignore'))
            except Exception:
                continue
            item = hist.get(pid)
            if not item:
                continue

            status = item.get('status') or {}
            if status.get('status_str') == 'error':
                return self._json({'error': 'ComfyUI 执行报错: %s' % json.dumps(
                    status.get('messages', status), ensure_ascii=False)[:300]}, 502)

            outs = item.get('outputs') or {}
            imgs = None
            # 认到的那个出口优先，其次别的出口，最后谁有图算谁的
            if out_id and isinstance(outs.get(out_id), dict) and outs[out_id].get('images'):
                imgs = outs[out_id]['images']
            if not imgs:
                for nid in out_ids:
                    if isinstance(outs.get(nid), dict) and outs[nid].get('images'):
                        imgs = outs[nid]['images']
                        break
            if not imgs:
                for v in outs.values():
                    if isinstance(v, dict) and v.get('images'):
                        imgs = v['images']
                        break
            if not imgs:
                continue

            im = imgs[0]
            q = urllib.parse.urlencode({
                'filename': im.get('filename', ''),
                'subfolder': im.get('subfolder', ''),
                'type': im.get('type', 'output'),
            })
            try:
                data = urllib.request.urlopen(base + '/view?' + q, timeout=60).read()
            except Exception as exc:
                return self._json({'error': '取图失败: %s' % exc}, 502)

            os.makedirs(OUTDIR, exist_ok=True)
            name = 'comfy_%s_%03d.png' % (time.strftime('%Y%m%d_%H%M%S'), int(time.time() * 1000) % 1000)
            with open(os.path.join(OUTDIR, name), 'wb') as f:
                f.write(data)
            COMFY_CURRENT['pid'] = None
            return self._json({'ok': True, 'file': 'comfy_out/' + name,
                               'url': '/comfy_out/' + name, 'source': im.get('filename'),
                               'workflow': wf_id, 'preset': preset_name or '',
                               'applied': applied,
                               'size': '%dx%d' % (size or (
                                   _i(lat.get('width'), ln.get('width') or 0),
                                   _i(lat.get('height'), ln.get('height') or 0))),
                               'prompt_node': node_id, 'prompt_field': field,
                               'negative': bool(neg)})

        COMFY_CURRENT['pid'] = None
        return self._json({'error': '等了 10 分钟还没出图'}, 504)

    def _comfy_interrupt(self):
        pid = COMFY_CURRENT.get('pid')
        try:
            base = (load_cfg().get('comfy_base') or DEFAULT_COMFY).rstrip('/')
        except Exception:
            base = DEFAULT_COMFY

        # 1) 掐掉正在跑的那一个
        try:
            req = urllib.request.Request(base + '/interrupt', data=b'', method='POST')
            urllib.request.urlopen(req, timeout=10).read()
        except Exception:
            pass

        # 2) 把还排在队里的删掉
        if pid:
            try:
                body = json.dumps({'delete': [pid]}).encode('utf-8')
                req = urllib.request.Request(base + '/queue', data=body, method='POST',
                                             headers={'Content-Type': 'application/json'})
                urllib.request.urlopen(req, timeout=10).read()
            except Exception:
                pass
            COMFY_CANCEL.add(pid)

        return self._json({'ok': True, 'pid': pid})

    # ---------------------------------------------------------------- models
    def _fetch_models(self, payload):
        base = (payload.get('api_base') or '').strip().rstrip('/')
        key = (payload.get('key') or '').strip()
        if not base:
            return self._json({'error': '没填接口地址'}, 400)

        candidates = [base + '/models']
        if not base.endswith('/v1'):
            candidates.append(base + '/v1/models')

        last_err = ''
        for url in candidates:
            headers = {'Accept': 'application/json'}
            if key:
                headers['Authorization'] = 'Bearer ' + key
            try:
                req = urllib.request.Request(url, headers=headers)
                resp = urllib.request.urlopen(req, timeout=30)
                data = json.loads(resp.read().decode('utf-8', 'ignore'))
            except urllib.error.HTTPError as exc:
                last_err = '上游 %s: %s' % (exc.code, exc.read().decode('utf-8', 'ignore')[:200])
                continue
            except Exception as exc:
                last_err = '连不上 %s: %s' % (url, exc)
                continue

            items = data.get('data') or data.get('models') or []
            models = []
            for m in items:
                mid = (m.get('id') or m.get('name')) if isinstance(m, dict) else str(m)
                if mid:
                    models.append(str(mid))
            if not models:
                last_err = '模型列表为空，返回内容：' + str(data)[:180]
                continue
            models = sorted(set(models))
            return self._json({'models': models, 'used_base': url[:-len('/models')]})

        return self._json({'error': last_err or '拉取失败'}, 502)

    # ---------------------------------------------------------------- proxy
    def _proxy_chat(self, payload):
        pid = payload.get('provider')
        try:
            cfg = load_cfg()
        except Exception as exc:
            return self._json({'error': '读取 providers.json 失败: %s' % exc}, 500)

        prov = next((p for p in cfg.get('providers', []) if p.get('id') == pid), None)
        if prov is None:
            return self._json({'error': '未知模型商: %s' % pid}, 400)

        base = (prov.get('api_base') or '').rstrip('/')
        if not base:
            return self._json({'error': '模型商 %s 没填 api_base' % pid}, 400)
        url = base + '/chat/completions'

        # key 由浏览器随请求带上来（本地保存），文件里那份只当老配置的兜底
        upkey = str(payload.get('key') or '').strip()
        body = {k: v for k, v in payload.items() if k not in ('provider', 'key')}
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'text/event-stream, application/json',
        }
        use_key = upkey or str(prov.get('key') or '')
        if use_key:
            headers['Authorization'] = 'Bearer ' + use_key

        req = urllib.request.Request(url, data=data, headers=headers, method='POST')
        try:
            resp = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', 'ignore')[:400]
            return self._json({'error': '上游 %s 返回 %s: %s' % (pid, exc.code, detail)}, 502)
        except Exception as exc:
            return self._json({'error': '连不上上游 %s: %s' % (url, exc)}, 502)

        ctype = resp.headers.get('Content-Type', 'application/json')

        # 流式：原样透传（chunked 编码回给浏览器）
        if 'event-stream' in ctype:
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Transfer-Encoding', 'chunked')
            self._cors()
            self.end_headers()
            try:
                while True:
                    chunk = resp.read(1024)
                    if not chunk:
                        break
                    self.wfile.write(('%X\r\n' % len(chunk)).encode() + chunk + b'\r\n')
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                sys.stderr.write('  转发中断: %s\n' % exc)
            finally:
                try:
                    self.wfile.write(b'0\r\n\r\n')
                    self.wfile.flush()
                except Exception:
                    pass
            return

        # 非流式：一次性转发
        try:
            data = resp.read()
        except Exception as exc:
            return self._json({'error': '读取上游响应失败: %s' % exc}, 502)
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self._cors()
        self.end_headers()
        self.wfile.write(data)


def port_in_use(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex(('127.0.0.1', port)) == 0
    finally:
        s.close()


def main():
    port = DEFAULT_PORT
    try:
        port = int(load_cfg().get('port', DEFAULT_PORT))
    except Exception:
        pass
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except Exception:
            pass

    if port_in_use(port):
        print('')
        print('  [!] 端口 %d 已经被占用了。' % port)
        print('      多半是上一次的服务窗口还开着 —— 把它关掉再双击 start.bat。')
        print('      或者换个端口跑：  python server.py 8900')
        print('')
        return

    try:
        srv = Server(('127.0.0.1', port), Handler)
    except OSError as exc:
        print('')
        print('  [!] 起不来: %s' % exc)
        print('')
        return

    # 端口已绑定成功，再等一小会儿拉浏览器，避免「拒绝连接」
    if os.environ.get('ANIMA_NO_BROWSER') != '1':
        def _open_browser():
            try:
                import webbrowser
                webbrowser.open('http://127.0.0.1:%d' % port)
            except Exception:
                pass
        threading.Timer(1.2, _open_browser).start()
    print('')
    print('  Anima 反推台')
    print('  ----------------------------------------')
    print('  打开:  http://127.0.0.1:%d' % port)
    print('  配置:  %s' % CFG_PATH)
    print('  关闭这个窗口即停止服务')
    print('')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n  已停止')
        srv.server_close()


if __name__ == '__main__':
    main()
