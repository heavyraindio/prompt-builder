# -*- coding: utf-8 -*-
"""==========================================================================
Anima 反推台 · 本地启动器
- 点「开始」= 起本地服务，日志就在窗口里看，不弹黑框
- 背景图与不透明度在这儿调，写进 providers.json，网页一刷新就跟着变
- 界面深蓝配薄荷绿
=========================================================================="""
import importlib.util
import json
import time

# 下面这几个是给 PyInstaller 看的：server.py 是启动时用 importlib 动态载进来的，
# 打包器扫不到它的依赖，漏一个就会报 No module named 'http.server' 这类错
import email                # noqa: F401  http.server 的间接依赖
import hashlib              # noqa: F401  D 站图片缓存名
import http.server          # noqa: F401  服务本体
import mimetypes            # noqa: F401  静态文件类型
import socket               # noqa: F401  占端口检查
import socketserver         # noqa: F401  ThreadingHTTPServer 的底
import urllib.error         # noqa: F401  上游报错处理
import urllib.parse         # noqa: F401  D 站查询串
import os
import queue
import shutil
import subprocess
import sys

# D 站图片走 requests：Session 会把连接留着复用，一屏几十张图快几十倍。
# 打包时靠这行让 PyInstaller 把 requests 及其依赖一起收进来（server.py 是运行时动态载入的，扫不到）。
try:
    import requests            # noqa: F401
    import urllib3             # noqa: F401
except Exception:
    pass
import threading
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import filedialog

# 冻结成 exe 后 argv[0] 才是真身，源码跑的时候用 __file__
APP_DIR = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, 'frozen', False) else __file__))

# ------------------------------------------------ 配色
BG = '#0d1222'
CARD = '#182038'
LINE = '#323d59'
INK = '#f3f6ff'
INK_DIM = '#b1bed7'
ACC = '#84e6d2'
ACC_HI = '#acf7e6'
OK = ACC
BAD = '#ff9dae'
LOG_BG = '#10172b'

DEFAULT_PORT = 8899
UI_DEFAULTS = {'bg_opacity': 16, 'bg_image': 'assets/bg.jpg', 'dan_download': True}
# 可在 providers.json 中配置 comfy_dir
COMFY_DEFAULT = os.path.join(APP_DIR, 'ComfyUI')
COMFY_PORT = 8188


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Anima 反推台 · 启动器')
        self.configure(bg=BG)
        self.geometry('950x690')
        self.minsize(700, 640)

        self.srv = None
        self.thread = None
        self.mod = None                      # 动态载入的 server 模块
        self.sink = None
        self._save_job = None
        self.q = queue.Queue()               # 子线程 → 主线程的单行道

        self._set_icon()
        self._load_cfg()
        self._build()
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self._pump()                          # 主线程定时取消息，起泵
        self.log('启动器已就绪。点击「启动服务」打开工作台。\n')

    # ------------------------------------------------------------ 图标
    def _set_icon(self):
        """窗口/任务栏图标：assets/icon.png（exe 自己的图标是打包时 --icon 塞进去的）"""
        path = os.path.join(APP_DIR, 'assets', 'icon.png')
        if not os.path.isfile(path):
            return
        try:
            self._icon_img = tk.PhotoImage(file=path)   # 必须留着引用，不然会被回收
            self.iconphoto(True, self._icon_img)
        except Exception:
            pass

    # ------------------------------------------------------------ 配置
    def cfg_path(self):
        return os.path.join(APP_DIR, 'providers.json')

    def _load_cfg(self):
        self.cfg = {}
        try:
            with open(self.cfg_path(), 'r', encoding='utf-8-sig') as f:
                self.cfg = json.load(f) or {}
        except Exception:
            self.cfg = {}
        self.ui = dict(UI_DEFAULTS, **(self.cfg.get('ui') or {}))
        self.port = int(self.cfg.get('port') or DEFAULT_PORT)
        self.COMFY_DIR = str(self.cfg.get('comfy_dir') or COMFY_DEFAULT)
        self.DAN_DOWN = bool(self.ui.get('dan_download', True))   # 图库图片要不要本地兜底下载
        self.comfy_proc = None                  # 启动器拉起来的 ComfyUI 进程
        self.BG_IMAGE = str(self.ui.get('bg_image') or '')
        self.BG_OPACITY = max(0, min(60, int(self.ui.get('bg_opacity') or 0)))

    def _save_cfg(self, note=''):
        self.cfg['ui'] = {'bg_opacity': int(self.BG_OPACITY), 'bg_image': self.BG_IMAGE,
                          'dan_download': bool(self.DAN_DOWN)}
        self.cfg['port'] = int(self.port)
        self.cfg['comfy_dir'] = self.COMFY_DIR
        try:
            with open(self.cfg_path(), 'w', encoding='utf-8') as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            if note:
                self.log(note)
            return True
        except Exception as exc:
            self.log('[X] 写 providers.json 失败：%s\n' % exc)
            return False

    def _push_ui(self):
        """服务在跑的话顺手推一把，网页不用刷新也能变"""
        if not self.srv:
            return
        try:
            body = json.dumps({'bg_opacity': int(self.BG_OPACITY), 'bg_image': self.BG_IMAGE or '',
                               'dan_download': bool(self.DAN_DOWN)}).encode()
            req = urllib.request.Request('http://127.0.0.1:%d/api/ui' % self.port, data=body,
                                         headers={'Content-Type': 'application/json'})
            urllib.request.urlopen(req, timeout=1.5).read()
        except Exception:
            pass

    # ------------------------------------------------------------ 界面
    def _build(self):
        self.icons = {}
        for key in ('brand','play','square','panel-top','workflow','image','rotate-ccw','save','trash-2','external-link','palette','terminal'):
            file = os.path.join(APP_DIR, 'assets', 'studio', key + '.png')
            if os.path.isfile(file):
                self.icons[key] = tk.PhotoImage(file=file)
        def row(parent, color=CARD, pad=18, gap=0):
            f = tk.Frame(parent,bg=color)
            f.pack(fill='x',padx=pad,pady=gap)
            return f
        def label(parent,text,size=13,color=INK,icon=None,bold=False,side='left',**kw):
            w = tk.Label(parent,text=('  ' if icon else '')+text,fg=color,bg=parent['bg'],
                         image=self.icons.get(icon),compound='left',font=('Microsoft YaHei UI',-size,'bold' if bold else 'normal'),
                         padx=0,pady=0,bd=0,**kw)
            w.pack(side=side)
            return w
        def button(parent,key,text,command,primary=False,side='left'):
            base,hover,fg=(ACC,ACC_HI,BG) if primary else ('#27314b','#39486a',INK)
            b=tk.Button(parent,text='  '+text,image=self.icons.get(key),compound='left',command=command,
                        font=('Microsoft YaHei UI',-13,'bold'),fg=fg,bg=base,activeforeground=fg,
                        activebackground=hover,relief='flat',bd=0,highlightthickness=0,padx=13,pady=9,cursor='hand2')
            b.bind('<Enter>',lambda e:b.configure(bg=hover))
            b.bind('<Leave>',lambda e:b.configure(bg=base))
            b.pack(side=side,padx=(0,8) if side=='left' else 0)
            return b
        def line(parent):
            tk.Frame(parent,bg=LINE,height=1).pack(fill='x',padx=18,pady=13)
        head=row(self,BG,22,(20,17))
        label(head,'',icon='brand')
        title=tk.Frame(head,bg=BG)
        title.pack(side='left',padx=8)
        label(row(title,BG,0),'ANIMA   /   反推台',21,INK,bold=True)
        label(row(title,BG,0,(3,0)),'LOCAL STUDIO     ·     V7.2',11,ACC)
        self.pill=label(head,'  ●   未启动  ',13,INK_DIM,side='right')
        self.pill.configure(bg='#222c46',pady=7,padx=6)
        bar=row(self,CARD,22)
        actions=row(bar,CARD,14,12)
        self.bStart=button(actions,'play','启动服务',self.start,True)
        self.bStop=button(actions,'square','停止',self.stop)
        self.bOpen=button(actions,'panel-top','打开工作台',self.open_page)
        self.bComfy=button(actions,'workflow','启动 ComfyUI',self.start_comfy)
        self.ePort=tk.Entry(actions,width=7,justify='center',font=('Consolas',-15),bg=LOG_BG,fg=INK,
                            insertbackground=ACC,relief='flat',highlightthickness=1,highlightbackground=LINE,highlightcolor=ACC)
        self.ePort.insert(0,str(self.port))
        self.ePort.pack(side='right',ipady=7)
        label(actions,'服务端口   ',12,INK_DIM,side='right')
        body=tk.Frame(self,bg=BG)
        body.pack(fill='both',expand=True,padx=22,pady=(14,20))
        left=tk.Frame(body,bg=CARD,width=298)
        left.pack(side='left',fill='y')
        label(row(left,gap=(17,12)),'工作台外观',16,INK,'palette',True)
        self.lblBg=label(row(left,gap=(0,10)),self._bg_name(),12,INK_DIM,wraplength=258,justify='left')
        pick=row(left)
        button(pick,'image','选图片',self.pick_bg)
        button(pick,'rotate-ccw','恢复默认',self.reset_bg)
        slider=row(left,gap=(15,2))
        label(slider,'背景不透明度',13)
        self.lblOp=label(slider,'%d%%'%self.BG_OPACITY,14,ACC,bold=True,side='right')
        self.sOp=tk.Scale(left,from_=0,to=60,orient='horizontal',showvalue=0,bg=ACC,
                          troughcolor='#323e5c',activebackground=ACC_HI,highlightthickness=0,
                          bd=0,sliderrelief='flat',sliderlength=16,width=11,command=self._on_slider)
        self.sOp.set(self.BG_OPACITY)
        self.sOp.pack(fill='x',padx=18,pady=7)
        line(left)
        label(row(left),'ComfyUI',16,INK,'workflow',True)
        self.lblComfy=label(row(left,gap=(7,10)),self.COMFY_DIR,12,INK_DIM,wraplength=257,justify='left')
        button(row(left),'external-link','打开 ComfyUI',self.open_comfy)
        line(left)
        self.vDan=tk.BooleanVar(value=self.DAN_DOWN)
        tk.Checkbutton(left,text='  图库直连失败时由本地服务下载',variable=self.vDan,command=self.toggle_dan,
                       bg=CARD,fg=INK,activebackground=CARD,activeforeground=ACC,selectcolor=BG,
                       font=('Microsoft YaHei UI',-13),highlightthickness=0,bd=0,cursor='hand2').pack(anchor='w',padx=14)
        button(row(left,gap=(18,12)),'save','保存设置',self.save_ui,True)
        right=tk.Frame(body,bg=CARD)
        right.pack(side='left',fill='both',expand=True,padx=(14,0))
        logs=row(right,gap=(12,12))
        label(logs,'运行日志',16,INK,'terminal',True)
        button(logs,'trash-2','清空',self.clear_log,side='right')
        logbody=tk.Frame(right,bg=LOG_BG)
        logbody.pack(fill='both',expand=True,padx=15,pady=(0,15))
        self.txt=tk.Text(logbody,highlightthickness=0,bg=LOG_BG,fg='#c6d6ec',insertbackground=ACC,wrap='word',width=1,height=1,
                         relief='flat',bd=0,padx=15,pady=13,spacing3=5,font=('Consolas',-13),state='disabled')
        scroll=tk.Scrollbar(logbody,command=self.txt.yview,width=9,bd=0,highlightthickness=0,bg=LINE,troughcolor=LOG_BG)
        def update_scroll(first,last):
            if float(first)>0 or float(last)<1:
                if not scroll.winfo_manager():
                    scroll.pack(side='right',fill='y',before=self.txt)
            else:
                scroll.pack_forget()
            scroll.set(first,last)
        self.txt.configure(yscrollcommand=update_scroll)
        self.txt.pack(side='left',fill='both',expand=True)
        self.txt.tag_configure('ok',foreground=ACC)
        self.txt.tag_configure('error',foreground=BAD)
        self.txt.tag_configure('time',foreground='#91a0c2')
        self.update_idletasks()
        required=left.winfo_reqheight()
        left.configure(width=max(298,left.winfo_reqwidth()))
        left.pack_propagate(False)
        self.minsize(max(800,bar.winfo_reqwidth()+44),max(630,required+194))

    # ------------------------------------------------------------ 日志
    # Tk 控件只有主线程能碰。子线程（服务在那边跑）要写日志、改状态灯，
    # 一律塞进队列，主线程的 _pump 定时来取 —— 子线程直接调 Tk 会锁死。
    def _pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == 'log':
                    self._log_now(m[1])
                elif m[0] == 'pill':
                    self._pill_now(m[1], m[2], m[3])
        except queue.Empty:
            pass
        self._pump_job = self.after(120, self._pump)

    def log(self, s):
        if s:
            self.q.put(('log', s))

    def _log_now(self, s):
        self.txt.configure(state='normal')
        if self.txt.index('end-1c').endswith('.0') and s.strip():
            self.txt.insert('end', time.strftime('%H:%M:%S  '), 'time')
        self.txt.insert('end', s, 'error' if '[X]' in s else 'ok' if '已就绪' in s or '服务已起来' in s else 'normal')
        self.txt.see('end')
        self.txt.configure(state='disabled')

    def clear_log(self):
        self.txt.configure(state='normal')
        self.txt.delete('1.0', 'end')
        self.txt.configure(state='disabled')

    def set_pill(self, text, fg, bg):
        self.q.put(('pill', text, fg, bg))

    def _pill_now(self, text, fg, bg):
        self.pill.configure(text='  ●   %s  ' % text, fg=fg, bg=('#173b3d' if fg==OK else '#482539' if fg==BAD else '#222c46'))

    # ------------------------------------------------------------ 服务
    def load_server(self):
        if self.mod is not None:
            return self.mod
        path = os.path.join(APP_DIR, 'server.py')
        if not os.path.isfile(path):
            self.log('[X] 同目录下找不到 server.py，启动器要跟它放一块。\n')
            return None
        try:
            spec = importlib.util.spec_from_file_location('anima_server', path)
            m = importlib.util.module_from_spec(spec)
            sys.modules['anima_server'] = m
            spec.loader.exec_module(m)
            # 保证路径都指向启动器所在目录，冻结后在临时目录解包也不会迷路
            m.ROOT = APP_DIR
            m.CFG_PATH = os.path.join(APP_DIR, 'providers.json')
            m.OUTDIR = os.path.join(APP_DIR, 'comfy_out')
            m.DAN_CACHE = os.path.join(APP_DIR, 'dan_cache')
            self.mod = m
            return m
        except Exception as exc:
            self.log('[X] 载入 server.py 出错：%s\n' % exc)
            return None

    def start(self):
        if self.thread and self.thread.is_alive():
            self.log('· 服务已经在跑了。\n')
            return
        try:
            port = int(self.ePort.get().strip() or DEFAULT_PORT)
            if not 1 <= port <= 65535:
                raise ValueError
            self.port = port
        except Exception:
            self.log('[X] 端口请输入 1 到 65535 之间的整数。\n')
            return
        self._save_cfg()

        m = self.load_server()
        if m is None:
            return
        if m.port_in_use(self.port):
            self.log('[X] 端口 %d 已经被占了 —— 多半是上一个服务窗口还开着，\n'
                     '    把它关掉，或换个端口再点启动服务。\n' % self.port)
            self.set_pill('端口占用', BAD, '#fbe7e2')
            return

        self.sink = LogSink(self)
        sys.stdout = self.sink
        sys.stderr = self.sink

        def run():
            try:
                srv = m.Server(('127.0.0.1', self.port), m.Handler)
            except OSError as exc:
                self.log('[X] 起不来：%s\n' % exc)
                self.set_pill('起不来', BAD, '#fbe7e2')
                return
            self.srv = srv
            self.set_pill('运行中 :%d' % self.port, OK, '#e2f4ec')
            self.log('· 服务已起来： http://127.0.0.1:%d\n' % self.port)
            webbrowser.open('http://127.0.0.1:%d' % self.port)
            try:
                srv.serve_forever()
            except Exception as exc:
                self.log('[X] 服务异常退出：%s\n' % exc)
            finally:
                try:
                    srv.server_close()
                except Exception:
                    pass
                self.srv = None
                self.set_pill('已停止', INK_DIM, '#e3edf7')
                self.log('· 服务已停止。\n')

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self):
        if not self.srv:
            self.log('· 服务本来就没在跑。\n')
            return
        self.log('· 正在停服务…\n')
        try:
            self.srv.shutdown()
        except Exception as exc:
            self.log('  停止时出错：%s\n' % exc)

    def open_page(self):
        if not self.srv:
            self.log('· 服务没起呢，先点「启动服务」。\n')
            return
        webbrowser.open('http://127.0.0.1:%d' % self.port)

    # ------------------------------------------------------------ 外观设置
    def _bg_name(self):
        if not self.BG_IMAGE:
            return '（不铺背景图）'
        if os.path.isfile(os.path.join(APP_DIR, self.BG_IMAGE)):
            return self.BG_IMAGE
        return self.BG_IMAGE + '  （文件不在，已回落默认）'

    def pick_bg(self):
        p = filedialog.askopenfilename(
            title='挑一张背景图',
            filetypes=[('图片', '*.jpg *.jpeg *.png *.webp *.bmp'), ('所有文件', '*.*')])
        if not p:
            return
        ext = os.path.splitext(p)[1].lower() or '.jpg'
        dst_dir = os.path.join(APP_DIR, 'assets')
        os.makedirs(dst_dir, exist_ok=True)
        dst = os.path.join(dst_dir, 'bg_custom' + ext)
        try:
            shutil.copyfile(p, dst)
        except Exception as exc:
            self.log('[X] 拷图失败：%s\n' % exc)
            return
        self.BG_IMAGE = 'assets/bg_custom' + ext
        self.lblBg.configure(text=self._bg_name())
        self.log('· 背景图换成 %s\n' % self.BG_IMAGE)
        self.save_ui()

    def reset_bg(self):
        self.BG_IMAGE = 'assets/bg.jpg'
        self.lblBg.configure(text=self._bg_name())
        self.log('· 背景图回到默认 assets/bg.jpg\n')
        self.save_ui()

    def _on_slider(self, v):
        self.BG_OPACITY = max(0, min(60, int(float(v))))
        self.lblOp.configure(text='%d%%' % self.BG_OPACITY)
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(350, self.save_ui)      # 拖的时候别狂写盘

    def save_ui(self):
        self._save_job = None
        if self._save_cfg():
            self._push_ui()
            self.log('· 已保存：背景图 %s · 不透明度 %d%%\n' % (self._bg_name(), self.BG_OPACITY))

    # ------------------------------------------------------------ ComfyUI
    def _port_open(self, port):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        try:
            return s.connect_ex(('127.0.0.1', int(port))) == 0
        finally:
            s.close()

    def comfy_dir(self):
        return self.COMFY_DIR or COMFY_DEFAULT

    def start_comfy(self):
        """点一下起 ComfyUI：包里自带 python 就直接跑 main.py，没有才退回绘世启动器。"""
        d = self.comfy_dir()
        if not os.path.isdir(d):
            self.log('[X] 找不到 ComfyUI 目录：%s\n    点「换目录」选一个。\n' % d)
            return
        if self._port_open(COMFY_PORT):
            self.log('· ComfyUI 已经在 %d 端口上跑着了，直接开界面。\n' % COMFY_PORT)
            self.open_comfy()
            return

        py = os.path.join(d, 'python', 'python.exe')
        main = os.path.join(d, 'ComfyUI', 'main.py')
        if os.path.isfile(py) and os.path.isfile(main):
            cmd, cwd = [py, '-s', main, '--port', str(COMFY_PORT)], os.path.join(d, 'ComfyUI')
        else:
            exe = os.path.join(d, '绘世启动器.exe')
            if not os.path.isfile(exe):
                self.log('[X] 这目录里既没有 python\\python.exe，也没有绘世启动器.exe。\n')
                return
            cmd, cwd = [exe], d

        try:
            self.comfy_proc = subprocess.Popen(
                cmd, cwd=cwd, creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
        except Exception as exc:
            self.log('[X] 起 ComfyUI 失败：%s\n' % exc)
            return
        self.log('· 正在起 ComfyUI：%s\n  端口 %d，头一次加载模型要等一会儿，进度在它自己的黑窗口里。\n'
                 % (os.path.basename(cmd[0]), COMFY_PORT))
        threading.Thread(target=self._comfy_watch, daemon=True).start()

    def _comfy_watch(self):
        """端口开了再开界面 —— 免得浏览器一开就是「拒绝连接」"""
        import time
        for _ in range(150):                     # 最多等 2 分半
            if self._port_open(COMFY_PORT):
                self.log('· ComfyUI 起来了：http://127.0.0.1:%d\n' % COMFY_PORT)
                self.open_comfy()
                return
            time.sleep(1)
        self.log('· 等了两分半还没见端口动静 —— 去它那个黑窗口看红字。\n')

    def open_comfy(self):
        if not self._port_open(COMFY_PORT):
            self.log('· %d 端口没动静，ComfyUI 可能还没起来。\n' % COMFY_PORT)
        try:
            webbrowser.open('http://127.0.0.1:%d' % COMFY_PORT)
        except Exception as exc:
            self.log('[X] 打不开浏览器：%s\n' % exc)

    def toggle_dan(self):
        self.DAN_DOWN = bool(self.vDan.get())
        self._save_cfg()
        self._push_ui()
        self.log('· 图库图片下载：%s\n'
                 % ('开（直连不成时本地服务兜底）' if self.DAN_DOWN else '关（图片只让浏览器直连）'))

    # ------------------------------------------------------------ 收尾
    def _on_close(self):
        if self.srv:
            try:
                self.srv.shutdown()
                self.srv.server_close()
            except Exception:
                pass
        self.destroy()


class LogSink:
    """把 server.py 的 print / stderr 接进日志框。
    这里在服务线程里被调用，只能往队列里塞，不能碰 Tk。"""

    def __init__(self, gui):
        self.gui = gui

    def write(self, s):
        if s:
            self.gui.q.put(('log', s))

    def flush(self):
        pass

    def isatty(self):
        return False


def _selftest():
    """打包后自检：在 exe 里把服务起一把，结果写 _selftest.txt。
    窗口版（--noconsole）没有 stdout，所以不能靠 print。"""
    import time
    import urllib.request
    out = []
    app = Launcher()
    app.withdraw()
    keep_port = app.port                  # 自检只是试试能不能起，别把用户的端口改掉
    app.ePort.delete(0, 'end')
    app.ePort.insert(0, '8917')
    app.start()
    for _ in range(30):
        app.update()
        time.sleep(0.1)
    ok = False
    try:
        j = json.loads(urllib.request.urlopen('http://127.0.0.1:8917/api/ui', timeout=5).read())
        ok = isinstance(j, dict)
        out.append('api/ui -> %s' % j)
    except Exception as exc:
        out.append('api/ui 失败: %s' % exc)
    out.append('状态灯: %s' % app.pill.cget('text'))
    out.append('日志尾巴: %s' % app.txt.get('1.0', 'end')[-400:].replace('\n', ' | '))
    app.stop()
    for _ in range(15):
        app.update()
        time.sleep(0.1)
    app.cfg['port'] = keep_port           # 原样写回去
    app.port = keep_port
    try:
        app._save_cfg()
    except Exception:
        pass
    app.destroy()
    try:
        with open(os.path.join(APP_DIR, '_selftest.txt'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(out))
    except Exception:
        pass
    return ok


if __name__ == '__main__':
    # 窗口版模式下这两个是 None，任何 print 都会炸，先兜住
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w')
    if '--selftest' in sys.argv:
        sys.exit(0 if _selftest() else 1)
    Launcher().mainloop()
