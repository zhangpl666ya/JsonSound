# JsonSound

合并了 **听音** 与 **编曲** 的独立 AI 声音工具包。主要工作由 AI 通过命令行完成，人类通过统一窗口 `程序/JsonSound.exe` 查看波形/多元素卡点、开关轨道、单听和留言。

## 装（换一台电脑也行，只管编曲）
要 Python 3.10–3.13。在仓库根目录：
```
python 装.py                                    # Linux、macOS 用 python3
python 编曲/编曲.py 登记 示例/编曲.json --开窗      # 看示例、听示例
```
会在 `环境/配乐/` 里建一套单独的 Python，再下 34 MB 真乐器录音（鼓、马林巴、弦乐拨奏和短弓、铜管短奏）。钢琴、弦乐长音、木管等用 `python 编曲/编曲.py 装音色 钢琴` 补。

**许可**：录音全部是 CC0-1.0（公有领域，可商用），来自 [VCSL](https://github.com/sgossner/VCSL) 和 [VSCO-2-CE](https://github.com/sgossner/VSCO-2-CE)，提交号和校验值写在 `编曲/音色包.json`。听音的模型不包含在内，尤其是不许商用的 SongFormer 和 MuQ-MuLan。

## 桌面入口
- 双击桌面 **JsonSound** 图标，或运行 `程序/JsonSound.exe [歌.mp3 | 编曲.json]`。
- 首页内置 **听音** / **编曲** 两个标签，直接延续原有的“最近打开”记录；直接拖入音频自动进听音，拖入 `编曲.json` 自动进编曲。

## 给 AI 的命令
- **听音**：
  ```
  "C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/听音/听音.py" 看歌 歌.mp3 [--拆]
  ```
- **编曲**：`python 编曲/编曲.py 新|查|做|留言|登记|音色|装音色`，照抄的例子、退出码和 `--json` 见 [AGENTS.md](./AGENTS.md#编曲照抄就能用)。

## 给 AI 的交付铁律：主动导入并方便主人直接查看
完成听音或编曲后，**不要只扔给主人一个文件路径**，AI 必须主动完成导入登记，让主人在 JsonSound 里点开即看：
1. **置顶写入最近打开列表**（UTF-8）：
   - 编曲项目用 `python 编曲/编曲.py 登记 编曲.json`，它会写入 `%LOCALAPPDATA%\听音改片\编曲.最近.json` 首位：`{"路径":"<编曲.json绝对路径>","时":<毫秒时间戳>,"说":"<层数 · 小节数>","图":null,"认":null}`
   - 听音音频写入 `%LOCALAPPDATA%\听音改片\听音.最近.json` 首位：`{"路径":"<音频绝对路径>","时":<毫秒时间戳>,"说":"<时长，BPM，小节数>","图":null,"认":null}`
2. **主动拉起窗口供主人试听/审阅**（当主人需要直接试听或审核编曲/卡点时；注意不要在后台自动播放发声）：
   ```powershell
   Start-Process -FilePath "C:\Users\39173\Desktop\JsonSound\程序\JsonSound.exe" -ArgumentList '"<编曲.json或音频绝对路径>"'
   ```
3. **联动 JsonCut**：若配乐用于视频剪辑，需同时在 JsonCut 的 `project.json` 对应音频资产里写入 `sheetSrc`（指向 `.谱.json`）与 `scoreSrc`（指向 `编曲.json`），并确保工程已导入打开在 JsonCut 中。

## 目录说明
- `听音/`：拍子、拆层、多元素卡点识别与页面（详见 `听音/说明.md`）。
- `编曲/`：分层编曲、渲染、单听与留言页面（详见 `编曲/说明.md`）。
- `程序/`：`JsonSound.exe` 统一窗口及其源码（改完跑 `做程序.ps1` 重编）。
- `环境/`：由 `装.py` 建；作者机器上是指向本机 Python 虚拟环境、模型、音色库与 ffmpeg 的目录连接（junction），不重复占用磁盘空间。
