"""In-memory partial captions with follow, independent and off modes."""
import ctypes as ct,ctypes.wintypes as wt
from pathlib import Path
import queue,threading,time
import win32gui,win32process,pythoncom
import numpy as np
import sounddevice as sd
from surface import pattern,kernel

def skydive_pids():
    result=set()
    def visit(h,_):
        try:
            if win32gui.GetClassName(h).startswith('OpenAI.Skydive.'):
                result.add(win32process.GetWindowThreadProcessId(h)[1])
        except Exception:pass
        return True
    win32gui.EnumWindows(visit,None)
    for pid in result:
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:continue
        try:
            path=ct.create_unicode_buffer(2048)
            count=wt.DWORD(2048)
            if kernel.QueryFullProcessImageNameW(ct.c_void_p(handle),0,path,ct.byref(count)) and pattern.fullmatch(path.value):
                yield pid
        finally:kernel.CloseHandle(ct.c_void_p(handle))

class AudioGate:
    def __init__(self):
        from pycaw.pycaw import AudioUtilities,IAudioSessionManager2,IAudioSessionControl2
        from comtypes import CLSCTX_ALL
        device=AudioUtilities.GetMicrophone()
        self.manager=device.Activate(IAudioSessionManager2._iid_,CLSCTX_ALL,None).QueryInterface(IAudioSessionManager2)
        self.ctrl=IAudioSessionControl2
    def listening(self):
        pids=set(skydive_pids())
        if not pids:return False
        sessions=self.manager.GetSessionEnumerator()
        for i in range(sessions.GetCount()):
            obj=sessions.GetSession(i).QueryInterface(self.ctrl)
            if obj.GetProcessId() in pids and int(obj.GetState())==1:return True
        return False

def load_recognizer():
    import sherpa_onnx
    folder=Path(__file__).resolve().parent/'asr'
    paths={k:str(next(folder.glob(k+'*.onnx'))) for k in ('encoder','decoder','joiner')}
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(folder/'tokens.txt'),**paths,num_threads=2,provider='cpu',
        sample_rate=16000,feature_dim=80,decoding_method='greedy_search',
        enable_endpoint_detection=True,rule1_min_trailing_silence=1.7,
        rule2_min_trailing_silence=.72,rule3_min_utterance_length=17.)

class Partial:
    def __init__(self,asr):
        self.r=asr
        self.s=asr.create_stream()
        self.last=''
    def feed(self,f):
        self.s.accept_waveform(16000,f)
        while self.r.is_ready(self.s):self.r.decode_stream(self.s)
        result=self.r.get_result(self.s).strip()
        changed=result and result!=self.last
        if changed:self.last=result
        if self.r.is_endpoint(self.s):
            self.r.reset(self.s)
            self.last=''
        return result if changed else ''

MODES={'follow':'跟随 Skydive','independent':'独立实时字幕','off':'关闭字幕'}

def saved_mode(options):
    mode=options.get('caption_mode')
    if isinstance(mode,str) and mode in MODES:return mode
    return 'follow' if options.get('captions',True) else 'off'

class Captions:
    def __init__(self,notify,mode):
        self.notify=notify
        self.mode=mode
        self.paused=False
        self.end=threading.Event()
        self.live=threading.Event()
        self.busy=threading.Event()
        self.echo_until=0.
        self.resume_now=False
        self.frames=queue.Queue(maxsize=22)
        self.state=''
        self.epoch=0
        self.thread=threading.Thread(target=self.run,daemon=True,name='LocalSubtitles')
        self.thread.start()
    def set_mode(self,mode):
        if mode not in MODES:raise ValueError(mode)
        if self.mode==mode:return
        self.mode=mode
        self.stop_input()
    @property
    def wanted(self):
        return self.mode in ('follow','independent') and not self.paused and not self.end.is_set()
    def allowed(self,mode,gate):
        return self.wanted and mode==self.mode and (
            mode=='independent' or (mode=='follow' and gate is not None and gate.listening()))
    def status(self,value):
        if self.state!=value:
            self.state=value
            self.notify('caption_state',value)
    def put(self,raw):
        if not self.wanted or not self.live.is_set():return
        try:self.frames.put_nowait((self.epoch,raw))
        except queue.Full:pass
    def mic(self,indata,frames,stamp,status):
        if self.busy.is_set() or time.monotonic()<self.echo_until:
            return
        self.put(bytes(indata))
    def playing(self,yes):
        if yes:
            self.resume_now=False
            self.busy.set()
        else:
            self.echo_until=0. if self.resume_now else time.monotonic()+.18
            self.busy.clear()
    def interrupted(self,pcm):
        if self.live.is_set() and self.wanted:
            self.put(pcm)
            self.resume_now=True
            self.echo_until=0.
    def stop_input(self):
        if self.live.is_set():
            self.live.clear()
            self.epoch+=1
            self.notify('subtitle',(self.epoch,''))
    def run(self):
        pythoncom.CoInitialize()
        gate=None
        stream=None
        refresh=0
        try:
            try:
                reader=load_recognizer()
                threading.Thread(target=self.decode,args=(reader,),daemon=True,name='PartialASR').start()
            except Exception as exc:
                self.status('字幕模型加载失败 · '+type(exc).__name__)
                return
            while not self.end.is_set():
                try:
                    mode=self.mode
                    if stream is not None and (not self.live.is_set() or not stream.active):
                        self.stop_input()
                        stream.close();stream=None
                    if mode!='follow':gate=None
                    elif self.wanted and (gate is None or (stream is None and time.monotonic()>refresh)):
                        gate=AudioGate()
                        refresh=time.monotonic()+5
                    active=self.allowed(mode,gate)
                    if active and stream is None:
                        host=next(h for h in sd.query_hostapis() if h['name']=='Windows WASAPI')
                        if host['default_input_device']<0:raise RuntimeError('No input')
                        stream=sd.RawInputStream(device=host['default_input_device'],samplerate=16000,
                            channels=1,dtype='int16',blocksize=640,latency='low',callback=self.mic,
                            extra_settings=sd.WasapiSettings(auto_convert=True))
                        if self.allowed(mode,gate):
                            stream.start()
                            if self.allowed(mode,gate):
                                self.live.set()
                                self.status('独立字幕 · 正在聆听' if mode=='independent' else '跟随字幕 · 正在聆听')
                            else:active=False
                        else:active=False
                    if not active:
                        self.stop_input()
                        if stream is not None:
                            stream.close();stream=None
                        self.status('字幕已关闭' if self.mode=='off' else '字幕已暂停' if self.paused else '等待 Skydive 聆听')
                    self.end.wait(.075 if active else .13)
                except Exception as e:
                    gate=None
                    self.stop_input()
                    if stream is not None:
                        try:stream.close()
                        except Exception:pass
                        stream=None
                    self.status('字幕待重连 · '+type(e).__name__)
                    self.end.wait(1.)
        finally:
            self.stop_input()
            if stream is not None:stream.close()
            gate=None
            pythoncom.CoUninitialize()
    def decode(self,model):
        part=None
        n=-1
        while not self.end.is_set():
            try:epoch,data=self.frames.get(timeout=.15)
            except queue.Empty:
                if not self.live.is_set():part=None
                continue
            if epoch!=self.epoch or not self.wanted or not self.live.is_set():continue
            try:
                if epoch!=n or part is None:
                    part=Partial(model);n=epoch
                out=part.feed(np.frombuffer(data,'<i2').astype(np.float32)*(1./32768))
                if out and epoch==self.epoch and self.wanted and self.live.is_set():
                    self.notify('subtitle',(epoch,out))
            except Exception as e:
                part=None
                self.status('转写异常 · '+type(e).__name__)
