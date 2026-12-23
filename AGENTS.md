# JsonSound — AI Agent 使用与开发总览 (`AGENTS.md`)

> 本文档面向外部 AI Agent（Antigravity / Claude Code / Cursor 等），用于**无需通读整个仓库**即可准确调用 JsonSound 的「听音」与「编曲」流水线，或直接参与功能开发与体验优化。
> 细节实验记录与编曲技法可辅读 [听音/说明.md](./听音/说明.md) 与 [编曲/说明.md](./编曲/说明.md)（注意：两份旧说明中部分示例路径仍写着 `Desktop/音画/`，请**一律以本文档的 `Desktop/JsonSound/` 路径为准**）；联动视频剪辑请见 `C:\Users\39173\Desktop\jsoncut\AGENTS.md`。

---

## 编曲：照抄就能用

只要 Python 3.10–3.14（Linux、macOS 上把 `python` 换成 `python3`）。命令都在仓库根目录跑，用哪个 Python 都行，会自己换到装好的环境。

```
python 装.py                                      # 只要一次：建环境、装依赖、下 34 MB 录音（CC0）、试出一次声
python 编曲/编曲.py 新 我的歌/编曲.json              # 拷一份能直接出声的谱，在它上面改
python 编曲/编曲.py 查 我的歌/编曲.json --json       # 查对错，不出声
python 编曲/编曲.py 做 我的歌/编曲.json --json       # 出声：我的歌/出/成品.wav
python 编曲/编曲.py 登记 我的歌/编曲.json --开窗      # 给人看：Windows 开 JsonSound.exe，别处给一个网址
python 编曲/编曲.py 留言 我的歌/编曲.json --json      # 读人留的意见，每条有"号"
python 编曲/编曲.py 留言 我的歌/编曲.json --删 1a2b3c  # 改完一条删一条
python 编曲/编曲.py 音色                            # 全部音色，标出没装的
python 编曲/编曲.py 装音色 钢琴 弦乐                  # 补装；--谱 X 装这份谱要的，--全 约 540 MB
```

**窗口开着时，改完 编曲.json 存盘就行**：窗口一秒左右看到，自己重新出声，不用重开。你同时跑 `做` 也不会打架（会排队）。谱写坏了，窗口留着上一版，写出哪个字段错。

**最小的谱**（一小节 16 格，空格和 `|` 只为好读；完整写法见 [编曲/说明.md](./编曲/说明.md)）：
```json
{"速度": 120,
 "层": [{"名": "鼓", "乐器": {"底鼓": "底鼓", "拍手": "拍手"}, "型": {"A": {"底鼓": "x... x... x... x...", "拍手": ".... x... .... x..."}}},
        {"名": "旋律", "乐器": "马林巴", "主旋律": true, "音": {"A": "E5 . . G5 . . E5 . D5 . C5 - . . . ."}}],
 "循环": {"小节": 2, "用": {"鼓": "A", "旋律": "A"}},
 "段落": [{"名": "主歌", "小节": 4, "用": {"鼓": "A"}}, {"名": "副歌", "小节": 4, "用": {"鼓": "A", "旋律": "A"}}]}
```

| 退出码 | 意思 | 怎么办 |
|---|---|---|
| 0 | 成了 | |
| 1 | 程序自己出错 | 看标准错误里的 traceback |
| 2 | 谱有错，或命令写错 | 照 `错` 里每条的 `在`（字段路径，数组从 0 数）和 `改` 去改，一次给全 |
| 3 | 缺依赖、音色或 ffmpeg | 照 `装` 里的命令装 |

`--json`：标准输出只有一个对象，过程都在标准错误。都有 `好`、`码`，没成时有 `说`。
- `查`：`错`、`提醒`、`留言`（几条）。每条毛病是 `{"级","在","错","改"}`，如 `{"级":"错","在":"层[2].乐器","错":"没有音色\"橡皮底音\"","改":"是不是想写\"橡皮低音\"？"}`。
- `做`：另有 `成品`、`时长`、`响度`（LUFS）、`峰值`（dB）、`静音`、`每段响`、`对点`、`步`。只做前几步（`--到 1`）时，窗口留着上一版成品；谱变过会标"成品还是上一版"。**你听不见，就看这几样**：`静音` 要是 false，`每段响` 看起伏，`对点` 里不能有"没有一下"。
- `留言`：`[{"号","在","到"?,"层"?,"话","时"}]`。人留的话有底子（`出/留言.编曲.json`）：你整份重写时漏掉的，窗口或下一次 `做`、`留言` 会放回去。**所以删留言只能用 `--删`，手改 JSON 删掉的会回来。**

---

## 一、底层架构速览（双引擎 + 统一桌面壳）

JsonSound 合并了 **听音**（把音频转成 AI 可读的结构化乐谱/卡点/分轨）与 **编曲**（按 5 步分层从 JSON 谱面渲染真乐器+合成器配乐）两套独立 Python 引擎，共用一个轻量桌面壳。

```
┌──────────────────────────────────────────────────────────────────────┐
│ 1. 桌面壳 程序/JsonSound.exe (C# WinForms + WebView2, 程序/窗口.cs)    │
│    - 首页 (听音/页面/首页.html) 经虚拟主机 https://home.example/ 加载   │
│    - 打开音频 → 拉起 听音/界面.py；打开 编曲.json → 拉起 编曲/界面.py  │
│    - 注入 FramelessChromeScript 实现无边框拖拽、面包屑、窗口状态记忆   │
└───────────────┬──────────────────────────────────────┬───────────────┘
                │ 听音模式 (HTTP/SSE + ?k=token)        │ 编曲模式 (HTTP/SSE + ?k=token)
┌───────────────▼──────────────────┐  ┌────────────────▼──────────────────┐
│ 2A. 听音引擎 (听音/)              │  │ 2B. 编曲引擎 (编曲/)               │
│ - 听音.py: 看歌 / 排 / 验片       │  │ - 编曲.py: 5步渲染+干声缓存/快混   │
│ - 界面.py: HTTP+SseBus(/alive)   │  │ - 音色.py: 48kHz CC0采样+合成引擎  │
│ - GPU 子进程:                     │  │ - 界面.py: Popen进度推送+POST/cancel│
│   听段.py (SongFormer + MuQ)     │  │   监听 编曲.json 变动并自动重渲    │
│   听词.py (faster-whisper)       │  │ - 页面/混音引擎.js: 0ms分轨+独奏补偿│
│   拆层.py (Demucs + 53乐器细分)   │  └───────────────────────────────────┘
│   认层.py (AST 乐器名复核)        │
└──────────────────────────────────┘
                │ 共用目录连接 环境/ → C:\Users\39173\Desktop\音画\环境
                ▼ (4 套独立 .venv + ffmpeg.exe + ML 权重 + VCSL/VSCO-2-CE 音色库)
```

### 本地数据与缓存位置 (`%LOCALAPPDATA%\听音改片\`)
- `听音.最近.json` / `编曲.最近.json`：首页最近打开记录（最多 60 条，`{"路径","时","说","图","认"}`）
- `JsonSound.窗口.txt`：窗口位置与最大化状态
- `标记/<sha24>.json`：人类在窗口按 `G` 标出的高潮区间（**切勿删除**）
- `听过/`、`听段/`、`听词/`、`拆层/`、`封面/`、`页面缓存/`：可安全清理的派生缓存

---

## 二、AI 使用与交付指南（执行听音 / 编曲任务时）

### 1. 权威命令行（直接复制使用）
```powershell
# 【听音】分析歌曲（剪辑卡点通常无需 --拆；需要编曲表/鼓点/乐器名时再加 --拆）
"C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/听音/听音.py" 看歌 "<歌.mp3>" [--拆] [--重拆]

# 【听音】把小节.拍剪辑表转为精确帧号时间表
"C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/听音/听音.py" 排 "<剪辑.json>"

# 【听音】验收导出成片的音画同步（退出码: 0过 / 1不过 / 3需看图 / 2用法错）
"C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/听音/听音.py" 验片 "<成片.mp4>" "<剪辑.时间表.json>"

# 【编曲】见最上面「编曲：照抄就能用」
```

### 2. 核心数据协议速查
- **听音输出 `歌.谱.json`（+ `歌.谱.png`、`歌.层.png`）**：
  - 关键字段：`速度`、`每小节拍`、`小节[]`（`号/起/止/拍/力/响/段/高潮/层/层变/有`）、`轻重[]`、`重点[]`（`秒/位置/抢/谁/该多大`）、`鼓点[]`、`歌词[]`、`情绪`、`风格`、`编曲表`。
  - **卡点规则**：优先看 `重点`（`抢 >= 3`），动作幅度看 `该多大`（`>= 5` 大动作/硬切，`3–5` 小动作，`< 3` 微动），不要自己心算秒和帧。
  - **AI 必看图**：一定要查看生成的 `歌.谱.png`（以及拆层后的 `歌.层.png`），标红小节不可轻信。
- **编曲输入 `编曲.json` → 输出 `出/`**：
  - 顶层：`速度`、`每小节拍`(4)、`每拍格`(4)、`开头空`、`摇摆`、`画面`(可选 mp4)、`对点`(动作点列表或路径)、`层[]`、`循环`、`段落[]`、`点缀[]`、`停[]`、`混音`、`响度`(-14)、`母带`（片子配乐用 `"轻"`）、`混响秒`、`留言[]`。
  - 渲染产物：`出/1_循环/*.wav`、`2_旋律.wav`、`3_排段落.wav`、`4_点缀.wav`、`成品.wav`、`分轨/*.wav`、`听/*.wav`、`出/结果.json`（含对点、每段响度、提醒），以及 `出/.cache/`（`CACHE_VER = 1` 干声缓存 + `manifest.json` 哈希跳过索引，上限保留最新 96 条）。
  - **审美铁律**：主旋律优先用真乐器录音（钢琴、铜管短奏、弦乐短弓、颤音琴等），**少用/禁用** `墨`、`玻璃`、`锯齿主音`；律动/宣传片不必强塞一条从头唱到尾的单主旋律，多用多声部呼应或双层低音（`橡皮低音` + `圆低音`）+ 留白呼吸。
  - **处理留言**：人说“看留言”时：`编曲.py 留言 X --json` 逐条读，改谱，改完一条就 `--删 号`，回话说每条怎么改的。

### 3. 交付铁律与联动 JsonCut
1. **内部测试严禁自动放声**（不要为了测试去播放音频，靠 `出/结果.json` 的对点/每段响度以及对 `成品.wav` 跑 `听音 看歌 --拆` 做自检）。
2. **置顶登记到最近列表**（UTF-8）：
   - 编曲 → `编曲.py 登记 X`（不用手写）；它写的是 `%LOCALAPPDATA%\听音改片\编曲.最近.json` 首位：`{"路径":"<编曲.json绝对路径>","时":<ms>,"说":"<层数 · 小节数>","图":null,"认":null}`
   - 听音 → `%LOCALAPPDATA%\听音改片\听音.最近.json` 首位：`{"路径":"<音频绝对路径>","时":<ms>,"说":"<时长，BPM，小节数>","图":null,"认":null}`
3. **需要主人试听时主动拉起窗口**：
   `Start-Process -FilePath "C:\Users\39173\Desktop\JsonSound\程序\JsonSound.exe" -ArgumentList '"<编曲.json或音频绝对路径>"'`
4. **联动 JsonCut**：若配乐用于视频剪辑，需在 JsonCut 的 `project.json` 对应音频 `assets` 里写入 `sheetSrc`（`.谱.json`）和 `scoreSrc`（`编曲.json`）。

### 4. Stage 2 & Stage 3 (P1/P2) 已落地能力与已知注意
- **已落地（P1 内核丝滑度升级）**：
  - **分层干声缓存与快混模式 (`编曲/编曲.py`)**：`出/.cache/`（`CACHE_VER = 1`，保留最新 96 条）按内容哈希缓存段落格/循环/点缀干声（含跨段 `收` 尾音补齐）并用 `manifest.json` 跳过未变中间 WAV；仅改 `混音`、`段落[].用` 或 `混响秒` 时 0 次乐器重新合成，2–5 秒完成快混。
  - **Web Audio 0ms 分轨对齐与独奏响度补偿 (`编曲/页面/混音引擎.js` + `编曲.js`)**：使用解码缓存 `AudioBuffer` + 共享采样钟 `AudioBufferSourceNode` 消除漂移，并在开启 `S` / 鼓件单听时经 `revGain -> soloBusGain -> safetyLimiter -> masterGain` 做有界响度补偿（仅 `M` 静音不抽吸）。
  - **SSE 实时进度与取消重渲 (`听音/界面.py` `SseBus` + `编曲/界面.py`)**：`编曲.py` 输出 `@@PROGRESS`（`1/5 循环 → 5/5 母带`），`/alive` 实时推送，`GET /status` & `/state` 返回 `'进度'`，`POST /cancel` 可安全中止后台渲染树而不破坏已有 `成品.wav` 与 `结果.json`。
- **已落地（P2 体验统一、双向联动与发版隔离）**：
  - **统一交互语法 (`听音/页面/听音.js` + `编曲/页面/编曲.js`)**：双端统一支持 `Ctrl+Wheel` 缩放、`Shift+Wheel` 横向平移、`Space` 播放/暂停、`ArrowLeft`/`ArrowRight` 按小节跳转（保留原有单指/滚轮直觉手势）。
  - **听音结构面板与模板生成 (`听音/界面.py` + `听音/页面/听音.*`)**：底部可折叠详情抽屉展示 `歌词时间轴`（点击跳转）、`风格与情绪`、`编曲表`（`GET /lyrics`、`GET /arrangement` 并兼容预生成的 `歌.谱.json`）；支持「以此曲结构生成编曲模板」（`POST /template`）生成 starter `编曲.json`、置顶登记到 `编曲.最近.json` 并一键在编曲模式打开。
  - **编曲直改微调与一键送到 JsonCut (`编曲/界面.py` + `编曲/页面/编曲.*`)**：支持直接在顶部修改 BPM（`PUT /tempo`）与按 `音色.py` 目录切换各层/鼓件音色（`PUT /instrument`），经撤销安全写回并自动触发快混/重渲；右上「送到 JsonCut」（`POST /send_jsoncut`）自动探测运行中的 JsonCut (`/api/jsonsound/import`) 或查找 `JSONCUT_EXE` / `../jsoncut/app/JsonCut.exe` 配合 `%LOCALAPPDATA%\JsonCut\recent.json` 启动。
  - **非商用模型隔离与相对路径解耦 (`听音/听音.py` + `听段.py` + `拆层.py` + `编曲/*.py` + `程序/窗口.cs`)**：
    - 设置环境变量 `JSONSOUND_COMMERCIAL_SAFE=1` 或仓库根目录 `config.json` 中 `"commercial_safe": true`，可彻底跳过非商用的 **SongFormer** 与 **MuQ-MuLan** 模型加载，100% 基于 MIT/BSD/CC0 的 Beat This + Demucs + Whisper + AST 运行并返回明确的跳过状态；默认本地未开启时保持原有完整行为。
    - 全部运行时脚本均基于仓库根目录相对解析 `环境/` 与 `ffmpeg.exe`，并支持 `JSONSOUND_ENV_DIR`、`JSONSOUND_FFMPEG`、`JSONSOUND_SOUND_LIB`、`JSONSOUND_DATA_DIR` 等环境变量覆盖，同时兼容现有 `环境/` 目录连接（junction）。
- **已落地（听音窗口的状态与反馈）**：
  - **步骤推送 (`听音/界面.py` `Steps`)**：`/alive` 推 `steps` 事件：`{"歌", "步": [{"名", "态": 等|正在|好|跳过|错, "底", "起"?, "说"?}]}`，五步是 读取声音 → 认拍子和重拍 → 算频谱和响度 → 认段落和风格 → 认歌词（前三步 `底:true`，没有它整页看不了）。`听音.hear(src, say)` 每开始一步叫一次 `say(步名)`；**加步骤只加真的在做的，不要编百分比**。
  - **重试**：`POST /retry` 只重做 `错` 的步骤；失败结果不留在 `Once` 里（`forget()`）。没装模型、没有显卡算 `跳过`，不算 `错`。
  - **页面 (`听音.js`)**：开窗就能播放，分析好了 `main()` 接手、声音不断；依赖结果的按钮用 `gate(按钮, 原因)` 置灰；提示用 `say()`，**请求真正成功后才说成功**。`N` 键或徽章跳到下一处待确认的小节。
- **开发避让注意**：
  - **开发期改合成器需清缓存**：`<out>/.cache/` 依赖 `层名 + 型/音/和弦/乐器` 与节拍时间等哈希；若开发时修改了 `编曲.py` / `音色.py` 的合成逻辑，对比音频前请删除 `<out>/.cache/` 或递增 `CACHE_VER`。
  - **分轨解码与原子写入约定**：`AudioBufferSourceNode` 单听会在需要时以并发上限 4 解码完整 `听/*.wav` 到内存，并需用户交互触发 `AudioContext.resume()`；Python 端写入临时 WAV 必须使用 `.tmp.wav` 或显式 `format='WAV'` 再 `os.replace`，避免 `soundfile` 因 `.tmp` 扩展名报错或在取消时覆写旧的 `成品.wav`。

---

## 三、开发与维护指南（改造代码时）

### 1. 核心文件地图
| 路径 | 职责 |
|---|---|
| `程序/窗口.cs` | C# WinForms + WebView2 统一桌面壳 |
| `程序/做程序.ps1` | 生成图标并调用 `csc.exe` 编译 `程序/JsonSound.exe` |
| `听音/听音.py` | 听音主引擎：`看歌` / `排` / `验片`、Beat This、ERB 响度、图谱绘制 |
| `听音/听段.py` / `听词.py` / `拆层.py` / `认层.py` | GPU 子进程（SongFormer+MuQ / Whisper / Demucs+53乐器 / AST） |
| `听音/界面.py` + `听音/页面/*` | 共享本地 HTTP/SSE (`SseBus`) 基类 + 首页与听音 Canvas 界面 |
| `编曲/编曲.py` | 5 步编曲渲染、`<out>/.cache/` 分层干声缓存与快混、侧链闪避、4 频段卷积混响、母带与对点 |
| `编曲/命令.py` / `查谱.py` | 命令行（`编曲.py` 直接运行时走这里）、退出码、`--json`；查谱。**引擎多认或少认一种写法时，查谱要一起改**，`自测/test_agent_cli.py` 会对照 |
| `编曲/留言.py` | 人留的话的底子：被整份重写盖掉就放回，说过要删的才删 |
| `编曲/音色包.py` / `音色包.json` | 按需下载录音：来源提交号、许可、每个文件的大小和 sha256 |
| `装.py` / `requirements.txt` / `示例/编曲.json` | 一条命令安装、编曲依赖、能直接出声的示例（`新` 拷的就是它） |
| `.github/workflows/check.yml` | 云端检查：全新 Windows 和 Ubuntu 从安装到出声，再跑自测 |
| `编曲/音色.py` | 48kHz CC0 真乐器采样加载/变调/无缝拉长 + 程序合成器/鼓组 |
| `编曲/界面.py` + `编曲/页面/*` | 编曲服务（`@@PROGRESS` 解析、`POST /cancel`）、文件监听重渲、编曲矩阵 UI、留言系统 |
| `编曲/页面/混音引擎.js` | 纯 JS Web Audio `AudioBufferSourceNode` 0ms 分轨同步调度与独奏总线响度补偿 |
| `自测/编曲.json` | 编曲流水线最小自测样例（运行 `编曲.py 做 自测/编曲.json`） |
| `自测/假听音.py` | 用假数据打开真的听音窗口（不用模型和 torch）：`--等 秒`、`--坏 拍子\|段落\|歌词\|拆层`、`--坏几次 N` |
| `自测/test_listen_steps.py` / `自测/听音窗口.mjs` | 听音窗口的后台步骤与重试；无头浏览器走一遍四种状态并可截图（要 playwright） |
| `自测/桌面窗口.py` | 在 Windows 上真的打开 `JsonSound.exe`，读窗口上的字（没装听音环境的电脑；云端在跑） |
| `自测/test_agent_cli.py` / `自测/编曲窗口.mjs` / `自测/验声.py` | 查谱和引擎对照、退出码、留言、抢着出声；AI 干活时窗口跟不跟得上（要 playwright）；成品是不是静音（只用标准库） |
| `自测/test_fast_mix.py` / `自测/test_solo_audio.mjs` / `自测/test_stage3_features.py` | 零放声自动化测试：干声缓存/快混/SSE 取消、Web Audio 0ms 同步/独奏补偿、商用安全隔离/模板生成/编曲微调与 JsonCut 联动 |

### 2. 常用构建与自测命令
```powershell
# 重编桌面外壳 程序/JsonSound.exe
powershell -ExecutionPolicy Bypass -File "C:\Users\39173\Desktop\JsonSound\程序\做程序.ps1"

# 编曲回归自测（输出到 自测/出/）
python 编曲/编曲.py 做 自测/编曲.json --json

# 零放声自动化测试（干声缓存/快混/SSE取消 + Web Audio 0ms分轨/独奏补偿 + Stage 3 特性）
"C:/Users/39173/Desktop/JsonSound/环境/配乐/.venv/Scripts/python.exe" -m unittest "C:/Users/39173/Desktop/JsonSound/自测/test_fast_mix.py" "C:/Users/39173/Desktop/JsonSound/自测/test_stage3_features.py" -v
node --test "C:/Users/39173/Desktop/JsonSound/自测/test_solo_audio.mjs"

# 听音窗口：后台步骤（要 numpy、ffmpeg），和无头浏览器走一遍（要 playwright；JSONSOUND_TEST_PYTHON 指定 Python）
"C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" -m unittest "C:/Users/39173/Desktop/JsonSound/自测/test_listen_steps.py" -v
node "C:/Users/39173/Desktop/JsonSound/自测/听音窗口.mjs" [截图放哪]

# 单独启动本地页面调试（不经桌面壳）
"C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/听音/界面.py" "<歌.mp3>"
"C:/Users/39173/Desktop/JsonSound/环境/配乐/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/编曲/界面.py" "<编曲.json>"
```

### 3. 修改代码时的注意事项
- `编曲/界面.py` 通过 `importlib` 复用 `听音/界面.py` 的 HTTP/SSE 底座，改动 `听音/界面.py` 的服务基类时需同时验证编曲窗口。
- `环境/` 在主人机器上是指向 `C:\Users\39173\Desktop\音画\环境` 的目录连接（含 4 套独立 `.venv`）；别的机器上由 `装.py` 建，只有编曲那一套。`装.py` 见到能用的环境不会动它。
- 桌面端关闭窗口会直接 `Kill()` 子 Python 进程；如果改造后台渲染或拆层，需补齐进程树清理与 `busy(true)` 关闭保护。
