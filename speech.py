"""Offline Windows speech, including a preheated local Narrator voice."""
import threading,queue,time,re,os
import pythoncom,win32com.client as com
import sounddevice as sd
import numpy as np
from barge import load_vad,duplex

TOKEN=r'Software\Microsoft\Speech\Voices\Tokens\SkyReader_Xiaoxiao'

class Voice:
    def __init__(self):
        self.speaker=com.Dispatch('SAPI.SpVoice')
        self.voices={}
        for token in self.speaker.GetVoices():
            if 'Huihui' in token.GetDescription():self.voices['hui']=token
        for prefix in ['HKEY_LOCAL_MACHINE','HKEY_CURRENT_USER']:
            try:
                token=com.Dispatch('SAPI.SpObjectToken')
                token.SetId(prefix+'\\'+TOKEN)
                if token.GetAttribute('NaturalVoiceType')!='Narrator;Local':continue
                self.voices['xiao']=token
                break
            except pythoncom.com_error:pass
        self.fmt=com.Dispatch('SAPI.SpAudioFormat')
        self.fmt.Type=26  # 24 kHz 16-bit mono
        self.current=None
    def audio(self,text,speed,sid):
        if sid not in self.voices:raise RuntimeError('本机没有该离线音色')
        if self.current!=sid:
            self.speaker.Voice=self.voices[sid]
            self.current=sid
        stream=com.Dispatch('SAPI.SpMemoryStream')
        stream.Format=self.fmt
        self.speaker.AudioOutputStream=stream
        self.speaker.Rate=round((speed-1)*9)
        self.speaker.Speak(text,16)
        data=np.frombuffer(bytes(stream.GetData()),dtype='<i2')
        if self.speaker.Status.LastHResult<0 or data.size<40:raise RuntimeError('本地合成未返回声音')
        nz=np.flatnonzero(np.abs(data)>72)
        if nz.size:
            data=data[max(0,nz[0]-650):nz[-1]+1400]
        return data.tobytes()

def phrases(text):
    # Supply pauses only in the spoken version. Never send markup to SAPI.
    text=re.sub(r'(?<=[\u4e00-\u9fff])(?=当前|接下来|另外|但是|不过|因此|然后|如果|同时|也就是|所以|你可以|建议你|这样一来|例如|除此之外|总之|需要注意|应该不会|没有设置)','，',text)
    text=re.sub(r'(?<=\d)\s*×(?!\s*\d)','倍',text)
    for part in re.findall(r'.+?(?:[。！？!?；;]+[”’」]*|$)',text,re.S):
        part=part.strip()
        while len(part)>26:
            cuts=list(re.finditer(r'[，,：、]|(?=并且|也可以|我们|通过|可以|以及|或者|需要)',part[6:23]))
            pos=6+cuts[0].end() if cuts else 20
            if part[pos-1].isascii() and part[pos].isascii():
                b=re.search(r'[^a-zA-Z0-9./_-]',part[pos:])
                if not b:break
                pos+=b.start()
            yield part[:pos].rstrip('，,')+'，',.16
            part=part[pos:].strip()
        if re.search(r'\w',part):
            yield part,(.16 if part[-1] in ',，、：' else .31)

class Player:
    def __init__(self,notify,speed=1.0,sid='xiao'):
        self.notify=notify
        self.generation=0
        self.guard=threading.Lock()
        self.turn=0
        self.muted_through=0
        self.items=queue.Queue()
        self.audioq=queue.Queue(maxsize=4)
        self.speed=speed
        self.sid=sid
        self.barge=True
        self.detector=None
        self.captions=None
        self.ready=threading.Event()
        threading.Thread(target=self.worker,daemon=True).start()
        threading.Thread(target=self.playback,daemon=True).start()
    def stop(self,expected=None,message='已停止'):
        with self.guard:
            if expected is not None and expected!=self.generation:return
            self.muted_through=self.turn
            self.generation+=1
            self.notify('sound',message)
    def reply(self,text,started,turn):
        with self.guard:
            if turn<=self.muted_through or turn<self.turn:return
            if turn>self.turn:
                self.turn=turn
                self.generation+=1
            self._queue(text,started)
    def enqueue(self,text,started=None):
        # Manual replay/preview are independent of automatic turn suppression.
        with self.guard:self._queue(text,started)
    def _queue(self,text,started):
        for chunk,gap in phrases(text):
            self.items.put((self.generation,chunk,gap,started))
            started=None
        self.items.put((self.generation,None,0,None))
    def worker(self):
        pythoncom.CoInitialize()
        try:
            voice=Voice()
            voice.audio('你好。',1.,self.sid)
            self.ready.set()
        except Exception as e:
            self.notify('error','本机音色加载失败 '+str(e));return
        self.notify('sound','本地音色已就绪')
        while True:
            n,text,gap,started=self.items.get()
            if n!=self.generation:continue
            if text is None:
                self.audioq.put((n,None,0,0,None));continue
            try:
                t=time.perf_counter()
                data=voice.audio(text,self.speed,self.sid)
                if n==self.generation:self.audioq.put((n,data,gap,round(1000*(time.perf_counter()-t)),started))
            except Exception as e:
                if n==self.generation:
                    self.stop(n);self.notify('error','合成失败 '+str(e))
    def playback(self):
        # WASAPI requires COM on the thread that starts the duplex stream.
        pythoncom.CoInitialize()
        try:self.playback_loop()
        finally:pythoncom.CoUninitialize()
    def playback_loop(self):
        due=0
        prev=-1
        try:self.detector=load_vad()
        except Exception:self.notify('error','打断功能不可用，仍可手动停止')
        while True:
            n,data,gap,ms,started=self.audioq.get()
            if n!=self.generation:continue
            if data is None:
                self.notify('sound','播放完成');continue
            started_playback=False
            try:
                if prev==n:
                    while n==self.generation and time.monotonic()<due:time.sleep(.01)
                if n!=self.generation:continue
                if self.captions:
                    self.captions.playing(True)
                    started_playback=True
                self.notify('sound','正在朗读 · 合成 %d ms'%ms)
                if self.barge and self.detector is not None:
                    progress=[0]
                    def begin():
                        if started:self.notify('latency',round((time.monotonic()-started)*1000))
                        self.notify('mic',True)
                    try:
                        hit,_=duplex(data,self.detector,lambda:n==self.generation and self.barge,begin,
                                     captions=self.captions,progress=progress)
                        if hit:self.stop(n,'已打断 · 等待新回复')
                        due=time.monotonic()+gap
                        prev=n
                        continue
                    except Exception:
                        if n!=self.generation:continue
                        self.notify('error','双工音频中断，继续播放剩余内容')
                        if progress[0]:
                            # Resume just before the last submitted sample to
                            # include audio still in the device queue on failure.
                            data=data[max(0,progress[0]-2400):]
                            started=None
                    finally:self.notify('mic',False)
                if n!=self.generation:continue
                with sd.RawOutputStream(samplerate=24000,channels=1,dtype='int16',latency='low') as stream:
                    if started:self.notify('latency',round((time.monotonic()-started)*1000))
                    for off in range(0,len(data),1440):
                        if n!=self.generation:
                            stream.abort();break
                        stream.write(data[off:off+1440])
                due=time.monotonic()+gap
                prev=n
            except Exception as e:
                if n==self.generation:
                    self.stop(n);self.notify('error','播放失败 '+str(e))
            finally:
                if self.captions and started_playback:self.captions.playing(False)
