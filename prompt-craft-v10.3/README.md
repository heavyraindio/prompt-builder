# 提示词工坊（prompt-craft）

**一份能单独交付的提示词写作方法**：从「想画什么」到「可编译的提示词」，再到「出图后判断它错在哪一句」。

规则全部来自 174 张出图实验（G1–G106 编号，每条带实测数值），不是审美偏好。合并自 `moss-replica` 与 `aesthetic-core` 两个包。

**下载**：[最新发行版](https://github.com/Luxvanyu/prompt-craft/releases/latest)——附件名形如 `prompt-craft-v<版本>.zip`，同目录有 `.sha256` 可核对。也可以直接 clone 本仓库：`main` 是完整版，`lite` 分支是轻量版。

---

## 1. 装到哪里

```
<skills 根目录>/prompt-craft/
├── SKILL.md                入口：七维决策 + 反默认清单 + 模型翻译 + 自检
├── README.md               这份说明
├── LICENSE
├── references/
│   ├── eye.md                       动笔之前：找那个不对劲的地方 / 把感受翻成物理量 / 只偷一件 / 什么时候停（1600 字，无检查项）
│   ├── entry.md                     填空式入口：00 三问 + 01–08 八槽 + 09/10 两闸，填完就是草稿
│   ├── aesthetic.md                 审美内核正文：为什么不好看、七维决策的哲学层
│   ├── aesthetic/                   附录 A–I（九个专题，按需加载）
│   │   ├── a-value-and-light.md     附录 A 明度与光
│   │   ├── b-composition.md         附录 B 构图
│   │   ├── c-color.md               附录 C 色彩
│   │   ├── d-material.md            附录 D 材质
│   │   ├── e-moment.md              附录 E 瞬间
│   │   ├── f-recipes.md             附录 F 配方（12 套调好参数的方案）
│   │   ├── g-translate.md           附录 G 翻译（七维如何压进 35 个标签）
│   │   ├── h-style-extraction.md    附录 H 风格提取（学这个风格的提取流程）
│   │   └── i-critique.md            附录 I 批评（出图后的诊断法）
│   ├── style-heads.md               12 个风格主头 + 6 层质感 + 互斥纪律
│   ├── genres.md                    题材卡：只收多张样本互相印证的（现 G-01 图形海报式插画）；单张参考图走反推
│   ├── reverse-engineer.md          反推流程（参考图 → 提示词：先量再写、默认出 Layout、色号不是色名、返图差值改哪句）
│   ├── reverse-patterns.md          换角色与易退化构图（角色识别度 / 清理替换 / 九类配方，逐条标证据等级）
│   ├── graphic-design.md            平面设计与海报版式（空间主旨 / 字体层级 / 色彩角色 / 统一结构油墨 / 反公式化五骨）
│   ├── word-budget.md               字数预算（450–1100 词三档怎么切、超了按什么顺序删）
│   ├── composition.md               景别 8 级 / 视角 5 种 / 构图 9 种 / 改构图症状表
│   ├── symptoms.md                  症状 → 改哪句 → 规则编号（出图不对时看这个）
│   ├── layout.md                    Layout 草稿的六个顶层字段与 bbox 规则（宽高 / 坐标空间 / items）
│   ├── moss-rules.md                MOSS 实测规则正文 + 完整索引 G1–G106
│   ├── casebook.md                  G1–G98 的实测实录（证据层；G99–G106 的判据写在 moss-rules 对应条目里）
│   ├── gap-audit.md                 缺口台账（已验证 / 判死 / 按规矩不做）
│   ├── lexicon.md                   法典词典：7526 条中英词表 + 三条翻译纪律 + 词表反用法
│   ├── real-corpus.md               一万条真提示词的实测分布：tag 密度 / 画师数 / 质量词 / 参数基线
│   ├── scene-anatomy.md             64 条 NAI 串的切片分析（参考用；SKILL 里不再索引，从 lexicon.md §八 进）
│   ├── decoupling.md                [P1] 强先验解绑协议：翅膀去光环、饮品去手拿、白裙去头纱三重切断法
│   ├── action-and-motion.md         [P2] 大动态与动作格斗库：四大动作相位、双手解剖闭环、羽翼气动力学
│   ├── multi-character.md           [P3] 双人战术对峙系统：四手全清点（Quad-Lock）、空间属性防火墙
│   ├── medium-and-optics.md         [P4] 介质成像与物理光学：水洼倒影物理证据链、雨窗防避让、纯物理光学
│   ├── battle-damage-and-couture.md [P5] 战损物理与机能装束：三级战损体系、焦羽抽丝、机能四层穿搭法
│   ├── mixed-lighting-and-split-tones.md [P6] 混合光源与色温分裂：主副光权力阶梯、暗部脊梁色彩隔离
│   ├── cinematic-geometries.md      [P7] 21:9宽银幕与极端机位：翼展全屏填塞、60度陡峭大俯拍四事实
│   ├── storyboard-and-continuity.md [P8] 序列叙事与漫画多格分镜：跨格角色硬锚定、BBox坐标硬隔离
│   ├── scenery-and-scale.md         [P9] 无人空景与静物尺度：建筑模数不可动物理尺、厘米级三合一锁定
│   ├── moss-pages.md                MOSS 分格页版面引擎：页面 JSON 七条铁律、角色卡 base+variants、scene-roll（重活在 moss-manga 技能）
│   └── handbook.md                 这份手册：怎么用 / 押在哪几条上 / 已知会犯的错 / 打包清单 / 维护纪律
└── scripts/
    ├── crop.py                      切块看图：九宫格 + 指定局部，放大到可辨认尺寸（反推第一步）
    ├── look.py                      第二双眼睛：图 + 二十问发给视觉更强的模型，换回可核对答案与 UNCLEAR
    ├── probe.py                     测一张图：mean/dark/mid/nw/p1/p99/sat/lit/shadow/soft/strong/flat + 6×6 网格
    ├── design_scan.py               反推前测：与 probe 同口径的数值 + 色带 / 12×6 热力锚点 / 五等分明度
    ├── lint.py                      草稿十四道关自检（先验解绑 / 动作解剖 / 双人防串色 / 美学质感 / 平面排版）
    ├── align_bboxes.py              Layout 框对齐：算 16 倍数分辨率 / 铺网格读框 / 16px 吸附 + 层级排序 + 主色采样 + 叠框
    ├── preview.py                   把草稿的 bbox 画出来看
    ├── compile_prompt.py            草稿 → MOSS 官方编译格式（abs+xyxy → abs_centralized+yxyx）
    ├── verify.py                    参考图 vs 出图：逐项对照 + 6×6 差值矩阵 + 诊断清单 + 三联色差热图
    ├── render_krea2_html.py         Krea 2 独立渲染器：生成带一键复制与拆解表的 HTML 海报
    ├── translate.py                 多引擎通用编译器：一键转 MOSS / NAI v5 3-tier / Anima 9-slot / Krea 2
    ├── lexicon.py                   词表查询：中英模糊查 / --exact / --cat / --in / --scene / --neg
    ├── corpus.py                    真提示词查询：概况 / --stat / --find / --show / --params
    └── fetch_lexicon.py             一次性下载五部法典（+ `--packs` 两个图包），建索引，不入库
```

依赖：`python` + `numpy` + `Pillow`。`preview.py` 找不到字体时会自动降级，不必改。
`lexicon.py` 需要先跑一次 `fetch_lexicon.py` 抓数据（可选，7 MB，不入库）。
`corpus.py` 需要先跑 `fetch_lexicon.py --packs`（可选，42 MB，不入库）。

---

## 2. 五分钟上手

```bash
# ① 起草：按 entry.md 的 00–10 填槽位，产出 draft.json
# ② 看布局：bbox 画出来，检查人物有没有压中线、有没有超出画框
python scripts/preview.py draft.json --out layout.png
# ③ 自检：十四道关，退出码 1 = 有 FAIL
python scripts/lint.py draft.json
# ④ 编译成 MOSS 官方格式
python scripts/compile_prompt.py draft.json --output out.txt
# ⑤ 或一键跨引擎转译到 NAI v5 / Anima / Krea 2
python scripts/translate.py draft.json --target all
# ⑥ 出图后：先量，再对照症状表
python scripts/probe.py out.png
```

**顺序不能换**：预览 → 调 y → lint → 编译/转译。反过来会出现「lint 过了但 bbox 把人放在画面外」。

---

## 3. 三条铁律

1. **一图一主张**：一张图只讲一件事，每件道具都是这件事的证据物。两件事同时发生，人物就会被拆成两个。
2. **明度先于色彩**：先分配暗 / 中 / 亮三档各占多少面积，再谈颜色。颜色写在暗部等于没写。
3. **阴影最亮处必须暗于亮部最暗处**：这是硬光成立的定义。做不到就是阴天。

---

## 4. 十二条最容易翻车的

| # | 坑 | 一句话正解 |
|---|---|---|
| 1 | 人物总是画大 | **提示词长度是尺寸主因**：1000 词以上放大 1.3–2.9 倍；**character 块** 控到 200–320 词即回 1.0 倍（G64）。整份 caption 长度见 `references/word-budget.md` 三档 |
| 2 | 给比例句没用 | 比例句只是安全带；真正管用的是「头顶比某件同深度物体的哪条边低多少」，且那条边必须**水平贯穿**（G54/G56） |
| 3 | 人总是居中 | 模型听 bbox 不听形容词；bbox 中心要真的偏出 0.42–0.58 禁区（G65） |
| 4 | 灯被画进画面 | 光源不许给名词（tube/lamp/bulb/fixture 全禁），只写落点 + 衰减 + 未照亮区（G41） |
| 5 | 硬光变阴天 | 必须写边缘硬度：`cut like a blade, with no gradient at all`（G6） |
| 6 | 整张发灰 | 压亮度只能靠**暗部面积**；写「不是白是浅蓝灰」反而更亮 |
| 7 | 高调图飘 | 高调必须有黑锚点：`the darkest thing in the whole picture`（G4） |
| 8 | 小道具变巨物 | 名字先验 > bbox；占画面 2% 以下**不给 bbox**，写进它所在那块的 caption（G47/G67） |
| 9 | 场景自带的东西画错 | 「没有」一定失败，只能认下先验再规定它的样子（路面必有画线、水面必有涟漪、容器里必有东西）（G27/G42/G44） |
| 10 | 角色带着官方配件 | 光环 / 兽耳 / 校徽是「作品级通用件」，跨作品一律不继承（G66）；按 `decoupling.md` 解绑 |
| 11 | 光斑出来是窗格 | 四重否认也压不住；要给光一个**会产出正确形状的出处**（G80 补二） |
| 12 | 介质风格做不出来 | 细小重复单元（网点/像素/dither）判死（G97）；能活的是错位套印、线稿排线（G96/G98） |

---

## 5. 脚本速查

### crop.py — 切块看图

反推一张参考图时，第一件事不是写提示词，也不是跑 probe，是**把图切开看**。整图扫一眼只能拿到印象，细节全是猜的。

```bash
python scripts/crop.py REF.png --grid 3 --out ./crops
python scripts/crop.py REF.png --region hands,0.05,0.55,0.45,0.85 --region face,0.30,0.10,0.60,0.40
```

- `--grid N` 切 N×N，自带 12% 重叠（`--overlap` 可调），防止关键东西正好落在两块中间
- `--region 名字,x0,y0,x1,y1` 全部用画幅比例，可重复多次
- `--long` 输出长边目标像素，默认 900，只会放大不会缩小
- 只看长边 ≥900 的块下判断；更小的细节宁可标「看不清」

### look.py — 第二双眼睛

我的视觉前端会把大图压到长边 ~1000px，鞘上一行十几像素宽的字、手指、绳结，在那个尺度上根本不存在。这不是「不够仔细」，是物理上看不见。`look.py` 换一个压得没那么狠的视觉模型来看同一张图。

```bash
python scripts/look.py REF.png --sop                  # 内置二十问，一次读完
python scripts/look.py REF.png -q "左手在哪？握着什么？"
python scripts/look.py crops/Ghip.png crops/Ghead.png -Q questions.txt
```

- 每个问题都必须是**离散、可验证**的（「几个」「在哪」「朝哪」），连续形容词问不出东西
- 它的 system prompt 强制：只答看得见的，答不出就写 `UNCLEAR` 加「哪里看不清、为什么」，**不许用这类图通常长什么样的先验填空**
- 用 `GEMINI_API_KEY`（本机 `.credentials.yaml` 里已有），`LOOK_MODEL` 或 `-m` 换模型
- 它不是答案，是**第二意见**：两边一致才直接写，不一致就回去看裁切块或降粒度
- Gemini 3 默认开思考，思考 token 会把答案挤断，脚本已带 `thinkingConfig.thinkingBudget = 0`

### probe.py — 单张实测

```bash
python scripts/probe.py IMG
python scripts/probe.py IMG --patch "0.1,0.2,0.3,0.4@左墙"
```

输出：`mean med dark mid bright nw p1 p99 rgb sat lit shadow soft strong flat`、6×6 明度网格、16×11 色块十六进制。

### design_scan.py — 反推前测（与 probe 同口径）

```bash
python scripts/design_scan.py REF.png
python scripts/design_scan.py REF.png --json      # 给 verify.py 当参考基线
```

输出的 `mean / med / dark / mid / bright / nw / p1 / p99 / sat / lit / shadow / soft / strong / flat`
与 `probe.py` 逐位相同（同式重算），所以「参考图 → 出图」两侧可以逐项相减。在此之上多给三样：

- **五等分明度** L0–L4（等分阈值 `.20/.40/.60/.80`）：只看分布形状，**不要**和 `dark/mid/bright` 混比，两把尺不同；
- **空间色带**：左/中/右与上/中/下六段的色相角 + 有彩占比；近单色或六段同色相时会直接说明「不提供分区信息」；
- **12×6 热力锚点**：最抢眼 5 块与最平 3 块，分数归一到 0–100，只用于本图内部排序，跨图不可比。

目标分辨率由 `align_bboxes.py` 的 `dims_for_ratio` 现算，与 `align_bboxes.py dims` 同一个数，不另立标准。

### lint.py — 十四道关

```bash
python scripts/lint.py draft.json
python scripts/lint.py draft.json --ref ref.png            # 加参考图对照（关 2/关 4）
python scripts/lint.py draft.json --intent blown,leak,tilt,soft   # 有意的过曝/漏光/歪/失焦
```

关：1 结构 / 2 数值 / 3 矛盾 / 4 覆盖 / 5 禁用 / 6 机位 / 7 世界逻辑 / 8 曝光 / 9 色彩落点 / 10 构图落位 / 11 先验解绑 / 12 动作与解剖锁定 / 13 美学质感与反八股（全 WARN，不拦交付）。

### verify.py — 参考图 vs 出图

```bash
python scripts/verify.py 参考图.png 出图.png --out-dir . --tag 名字
python scripts/verify.py 参考图.png 出图.png --no-map       # 只打表，不出热图
```

输出四块：逐项对照表（mean/med/dark/mid/bright/nw/p1/p99/sat/lit/shadow/soft/strong/hue/rgb）、
6×6 明度矩阵三张并排（参考 | 出图 | 差值）、诊断清单（`[严重]/[明显]/[轻微]`，每条带「该改哪句话」）、
三联对比图 `_verify_<tag>.jpg`（参考 | 出图 | 色差热图，**红得多＝差得多，黑＝一致**）。
退出码 1 = 有 `[严重]` 项。

### translate.py — 多引擎转译

```bash
python scripts/translate.py draft.json --target all
python scripts/translate.py draft.json --target nai      # NAI v5 / v4.5 (带负向)
python scripts/translate.py draft.json --target anima    # Anima
python scripts/translate.py draft.json --target krea2    # Krea 2
```

支持一键转译输出至 MOSS、NovelAI、Anima 与 Krea 2，并自动适配各引擎语法。

> **转译结果是起点，不是终点。** 脚本给的是骨架（基础 tag + 空间句），风格头、明度定调、材质可见行为仍需按 `references/style-heads.md` 手写；质量词与画师串一律不自动加——那是本 skill 第一条纪律。

### preview.py — 布局预览

```bash
python scripts/preview.py draft.json --out layout.png
python scripts/preview.py draft.json --img out.png --out overlay.png
```

画出所有 bbox + 面积占比 + 像素尺寸 + 中线偏移 + 三分线。

### compile_prompt.py — 编译

```bash
python scripts/compile_prompt.py draft.json --output out.txt
```

### align_bboxes.py — Layout 框对齐

有参考图、且要出 Layout 时才用。三件事：

```bash
# 1. 按原图比例算 16 倍数分辨率（默认基准面积 1536×1344 ≈ 2.06M，--area 可改）
python scripts/align_bboxes.py dims REF.png      # -> orig=1000x1279 (ratio=0.782) -> target=1024x1296

# 2. 原图叠 10% 网格，照格读坐标，不靠目测
python scripts/align_bboxes.py grid REF.png -o grid.png

# 3. 16px 吸附 + 背景到前景排序 + 主色采样 + 画叠框
python scripts/align_bboxes.py verify draft.json --ref REF.png \
    --out-draft aligned.json --out-overlay overlay.png --extract-palette \
    --bg-text "KIVOTOS,山海經"
```

`verify` 会：把每个框吸附到 16 的倍数（挪超过 8px 会告警，说明原始坐标读错了）；按 **背景文字 → 背景大物件 → 局部道具 → 角色 → 前景文字** 重排 `items`；`--extract-palette` 时按框内像素占比采 3 个主色（就近重复会自动合并）；`--out-overlay` 画红=character / 蓝=object / 黄=text 的框，中文标签需要系统字体，没有就退成占位符。

草稿里可以写 `"z_layer": "bg"` 或 `"fg"` 指定层级（比 `--bg-text` 的子串匹配可靠）。它只是工作标记，`verify` 会剥掉；`compile_prompt.py` 也认这两个值并跳过，不会报 unknown fields。

---

---

## 5.5 依赖与换机器

| 依赖 | 必需？ | 缺了会怎样 |
|---|---|---|
| Python 3.9+ | **必需** | 所有脚本都跑不了 |
| numpy | **必需** | `lint.py` 直接 import 失败；`probe.py` / `verify.py` 的 `flat` 与梯度指标会退回 PIL 近似，与 lint 对不上 |
| Pillow 9+ | **必需** | `probe.py` / `verify.py` / `render_krea2_html.py` 跑不了 |
| 词典数据（7 MB） | 可选 | 只有 `lexicon.py` 用；不装也能读 `references/lexicon.md` 里挑好的词 |
| 图包数据（42 MB） | 可选 | 只有 `corpus.py` 用；不装也能读 `references/real-corpus.md` 里量好的结论 |
| json-prompt-visualizer 技能 | 可选 | 只影响 `canvas.py` 画布预览 |
| 系统中文字体 | 可选 | 只影响 `render_krea2_html.py` 生成的 HTML 字体回退 |

```bash
pip install numpy Pillow
python scripts/fetch_lexicon.py           # 可选：抓法典数据，建词典索引（一次性）
python scripts/fetch_lexicon.py --packs   # 可选：再抓两个图包，给 corpus.py 查完整提示词
```

`fetch_lexicon.py` 从 `novelai.quicktagcloud.com` 拉五部社区法典并合成 `scripts/.lexicon/index.json`；
数据不入库（已在 `.gitignore`），站点改版时脚本会打印五个直链供手动下载。之后 `python scripts/lexicon.py 逆光` 查词。
加 `--packs` 会把两个图包（10958 条完整提示词 + 参数）也下到同一目录，`python scripts/corpus.py` 就能查
「别人这个位置写的什么」；图包不进索引，`--packs-only` 可以只下图包不重建索引。

**外部依赖的路径写法**：包里凡是要调本机 skills 目录下别的东西（`canvas.py`、`moss-manga/` 的脚本、法典索引），一律写成 `<skills 根目录>/…`，把前缀换成你自己的就行，没有写死的绝对路径。另外 `canvas.py` 的 `shortName()` 补丁没跟着本包分发，别人拿到的是原版——框头会退化成「物体」，不影响出图，只影响画布可读性。

**已知限制**：

- 所有阈值（词数、bbox 放大倍数、`flat` 的 0.35/0.55）都是在 MOSS-Image 上标定的。换模型时 G 编号的**机制**多半仍成立，但数值要重新测。
- `lint.py` 关 13 是启发式检查（正则 + 关键词表）：会误报也会漏报，全部只是 WARN，不必逐条消掉——**它是提示灯，不是及格线**。为了让灯灭而往提示词里塞它认识的短语，是本包最不希望你做的事（那样等于用脚本亲手制造八股）。
- `verify.py` 的 `getdata()` 接口在 Pillow 14 会移除，本包已屏蔽告警，但届时需要换写法。

---

## 6. JSON 格式（MOSS Layout，官方）

```json
{
  "width": 1536, "height": 1024,
  "bbox_coord_space": "abs", "bbox_format": "xyxy",
  "summary": {"caption": "……", "canvas": "single"},
  "items": [
    {"label": "object",    "caption": "……", "bbox": [0, 0, 1536, 520]},
    {"label": "character", "caption": "……", "bbox": [300, 470, 470, 830]}
  ]
}
```

- **普通场景用纯 caption**，不要 JSON：`{"caption": "…"}` 单键。整份长度按 `references/word-budget.md` 三档（紧 450–550 / 标准 600–800 / 宽 850–1100）；**单个 character 块** 200–320 词。官方原话：*A detailed image does not automatically need Layout.*
- Layout 只留给：要落字的图 / 多格 / 几个物体位置必须精确互锁。
