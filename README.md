# JsonSound

合并了 **听音** 与 **编曲** 的独立 AI 声音工具包。主要工作由 AI 通过命令行完成，人类通过统一窗口 `程序/JsonSound.exe` 查看波形/多元素卡点、开关轨道、单听和留言。

## 桌面入口
- 双击桌面 **JsonSound** 图标，或运行 `程序/JsonSound.exe [歌.mp3 | 编曲.json]`。
- 首页内置 **听音** / **编曲** 两个标签，直接延续原有的“最近打开”记录；直接拖入音频自动进听音，拖入 `编曲.json` 自动进编曲。

## 给 AI 的命令
- **听音**：
  ```
  "C:/Users/39173/Desktop/JsonSound/环境/听音/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/听音/听音.py" 看歌 歌.mp3 [--拆]
  ```
- **编曲**：
  ```
  "C:/Users/39173/Desktop/JsonSound/环境/配乐/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/编曲/编曲.py" 做 编曲.json [--到 1-5]
  "C:/Users/39173/Desktop/JsonSound/环境/配乐/.venv/Scripts/python.exe" "C:/Users/39173/Desktop/JsonSound/编曲/编曲.py" 音色
  ```

## 目录说明
- `听音/`：拍子、拆层、多元素卡点识别与页面（详见 `听音/说明.md`）。
- `编曲/`：分层编曲、渲染、单听与留言页面（详见 `编曲/说明.md`）。
- `程序/`：`JsonSound.exe` 统一窗口及其源码（改完跑 `做程序.ps1` 重编）。
- `环境/`：指向本机 Python 虚拟环境、模型、音色库与 ffmpeg 的目录连接（junction），不重复占用磁盘空间。
