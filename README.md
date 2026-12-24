# 云读 · SkyReader

Windows 桌面实时字幕和 Skydive 回复朗读工具。说话时，屏幕上方显示本地识别的字幕。Skydive 出现黑色回复气泡时，云读提取文字并调用本机语音朗读。可以在朗读过程中插话，也可以单独使用实时字幕。

## 在 Windows 上运行

在 Windows 10 22H2 x64 和 Python 3.12 上测试。准备 Git LFS 和 uv，在 PowerShell 中执行：

```powershell
git clone https://github.com/Ironstarboy/SkyReader.git
cd SkyReader
git lfs pull
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

启动前先确认语音配置。仓库不包含微软语音包和系统级语音引擎。默认音色「晓晓」需要额外注册本地 SAPI 5 语音，详见[使用说明](使用说明.md)。如果系统已安装 Microsoft Huihui Desktop，可在首次启动前用以下命令选择「慧慧」。已有设置的用户不会被覆盖。

```powershell
if (!(Test-Path -LiteralPath .\settings.json)) {
    '{"voice":"慧慧 · 系统"}' | Set-Content -Encoding utf8 .\settings.json
}
.\启动云读.cmd
```

云读默认在托盘运行。单击图标打开面板，右键选择字幕模式。拖动字幕左上角的六点手柄可以调整位置。要识别 Skydive 气泡，需要另行安装并登录支持 Skydive 的 ChatGPT 桌面应用。

## 麦克风与隐私

- **跟随 Skydive** 为默认模式。检测到 Skydive 使用默认麦克风时才开启字幕采集。
- **独立实时字幕** 在收至托盘后仍持续使用麦克风，适合不打开 Skydive 时使用。
- **关闭字幕** 后，「开口打断」仍可在朗读时使用麦克风。两项都关闭后云读不使用麦克风。

字幕只表示本机的识别结果，不代表 Skydive 已接收指令。云读在本地处理画面和声音，不保存录音与字幕历史。OCR 和插话检测可能出错。屏幕共享时请注意字幕可能对他人可见。

## 模型来源

- 语音识别使用 [X-ASR](https://github.com/Gilgamesh-J/X-ASR) 的中英双语流式模型，取自 [sherpa-onnx 发布的 160 ms INT8 版](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-x-asr-160ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05.tar.bz2)。
- 文字识别使用 [RapidOCR](https://github.com/RapidAI/RapidOCR) 发行包中的 [PP-OCRv4](https://github.com/PaddlePaddle/PaddleOCR) 中文识别模型。
- 人声检测使用 [Silero VAD](https://github.com/snakers4/silero-vad)，见 [LICENSE-Silero](LICENSE-Silero)。

云读是独立开发的第三方工具。各模型和依赖的使用条件请查阅上游项目。
