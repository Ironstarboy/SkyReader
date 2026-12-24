# 云读 · SkyReader

Windows 桌面实时字幕和 Skydive 回复朗读工具。说话时，屏幕上方显示本地识别的字幕。Skydive 出现黑色回复气泡时，云读提取文字并调用本机语音朗读。可以在朗读过程中插话，也可以单独使用实时字幕。

## 在 Windows 上运行

已在 Windows 10 22H2 x64 和 Python 3.12 上测试。仓库只提供代码、图标和文档，模型需另行下载。先安装 Git 和 uv，在 PowerShell 中执行以下命令。

```powershell
git clone https://github.com/Ironstarboy/SkyReader.git
cd SkyReader
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## 获取本地模型

在仓库根目录将下方整段复制到 PowerShell 执行。首次下载约 150 MB，脚本会核对每个上游压缩包的 SHA-256，只提取所需文件。已有的同名文件若内容不同，脚本会停止并提示文件名。

| 用途 | 下载来源 | 放置位置 |
|---|---|---|
| 中英实时字幕 | [X-ASR 160 ms INT8 含标点版](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-x-asr-160ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05.tar.bz2) | `asr/` 下的编码器、解码器、连接器和词表 |
| 回复气泡识别 | [RapidOCR 1.4.4](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/#files) 中的 `ch_PP-OCRv4_rec_infer.onnx` | 根目录 `ocr.onnx` |
| 开口打断 | [Silero VAD 6.3](https://pypi.org/project/silero-vad/6.3/#files) 中的 `silero_vad_16k_op15.onnx` | 根目录 `vad.onnx` |

```powershell
@'
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
import hashlib, json, shutil, tarfile, zipfile

def fetch(url, digest, destination):
    with urlopen(url, timeout=120) as response, destination.open('wb') as out:
        shutil.copyfileobj(response, out)
    with destination.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            raise ValueError('SHA-256 mismatch: ' + destination.name)
    return destination

def put(name, data):
    p = Path(name)
    if p.exists():
        if p.read_bytes() != data:
            raise FileExistsError('Different file already exists: ' + str(p))
    else:
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(data)
    print('OK', p)

with TemporaryDirectory() as temp:
    d = Path(temp)
    stem = 'sherpa-onnx-x-asr-160ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05'
    url = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/' + stem + '.tar.bz2'
    archive = fetch(url, '8a6fca056e1a342546edd78be4d50274e2c01898e7b8ae8fc336f6410319c399', d/'asr.tar.bz2')
    needed = {'encoder.int8.onnx', 'decoder.onnx', 'joiner.int8.onnx', 'tokens.txt', 'bpe.model'}
    with tarfile.open(archive, 'r|bz2') as tar:
        for member in tar:
            name = Path(member.name).name
            if member.isfile() and name in needed:
                put('asr/' + name, tar.extractfile(member).read())
                needed.remove(name)
    if needed:
        raise ValueError('Missing ASR files: ' + str(needed))
    for package, digest, source, target in [
        ('rapidocr-onnxruntime/1.4.4', '971d7d5f223a7a808662229df1ef69893809d8457d834e6373d3854bc1782cbf',
         'rapidocr_onnxruntime/models/ch_PP-OCRv4_rec_infer.onnx', 'ocr.onnx'),
        ('silero-vad/6.3', '4ac390372ab796e13051684f3f61bb87e2ee49ed947626285f4d55a19e6a3b90',
         'silero_vad/data/silero_vad_16k_op15.onnx', 'vad.onnx')
    ]:
        with urlopen('https://pypi.org/pypi/' + package + '/json', timeout=30) as response:
            files = json.load(response)['urls']
        url = next(f['url'] for f in files if f['digests']['sha256'] == digest)
        with zipfile.ZipFile(fetch(url, digest, d/(target + '.whl'))) as z:
            put(target, z.read(source))
'@ | .\.venv\Scripts\python.exe -
```

## 选择音色并启动

启动前先确认语音配置。仓库不包含微软语音包和系统级语音引擎。默认音色「晓晓」需要额外注册本地 SAPI 5 语音，详见[使用说明](使用说明.md)。如果系统已安装 Microsoft Huihui Desktop，可在首次启动前用以下命令选择「慧慧」。已有设置的用户不会被覆盖。

```powershell
if (!(Test-Path -LiteralPath .\settings.json)) {
    [IO.File]::WriteAllText((Join-Path $PWD 'settings.json'), '{"voice":"慧慧 · 系统"}', [Text.UTF8Encoding]::new($false))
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
