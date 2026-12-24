"""Short-lived full-duplex streams. Only the current utterance uses the mic."""
import time, threading, queue
from pathlib import Path
import numpy as np
import sounddevice as sd
import onnxruntime as ort
from aec_audio_processing import AudioProcessor

def load_vad():
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=opt.inter_op_num_threads=1
    opt.add_session_config_entry('session.intra_op.allow_spinning','0')
    return ort.InferenceSession(str(Path(__file__).with_name('vad.onnx')),opt,providers=['CPUExecutionProvider'])

def scale16(x):
    return (np.frombuffer(x,dtype='<i2').reshape(-1,3).sum(axis=1)//3).astype('<i2').tobytes()

class Detector:
    def __init__(self,model):
        self.model=model
        self.ap=AudioProcessor(enable_aec=True,enable_ns=True,enable_agc=False)
        self.ap.set_stream_format(16000,1)
        self.ap.set_reverse_stream_format(16000,1)
        self.state=np.zeros((2,1,128),np.float32)
        self.ctx=np.zeros(64,np.float32)
        self.buf=b''
        self.frames=0
        self.count=0
        self.maxp=0
        self.peak=0
        self.raw_state=np.zeros_like(self.state)
        self.raw_context=np.zeros_like(self.ctx)
        self.ref_hist=np.zeros(5120,np.float32)
        self.mic_hist=np.zeros(1024,np.float32)
        self.rawbuf=b''
        self.independent=0
        self.window=np.hanning(1024).astype('float32')
        self.cleaned=b''
        self.last=0
    def matches_playback(self):
        """Check both speech detection paths against the actual playback.

        Find the strongest delayed copy over the last 256 ms. The same vowel
        can sound different through a room, so compare frequency bands too.
        """
        ref,mic=self.ref_hist,self.mic_hist
        energy=np.r_[0.,np.cumsum(ref**2,dtype='float64')]
        power=energy[1024:]-energy[:-1024]
        scores=np.abs(np.correlate(ref,mic,'valid'))/np.sqrt(power*float(mic@mic)+1e-9)
        scores[power<.001]=0
        offset=int(scores.argmax())
        corr=scores[offset]
        if corr>.58:return True
        if corr<.17:return False
        def bands(x):
            mag=np.abs(np.fft.rfft(self.window*x))[7:287].reshape(70,4).sum(axis=1)
            return mag/(np.linalg.norm(mag)+1e-7)
        similarity=float(bands(mic)@bands(ref[offset:offset+1024]))
        return similarity>.81 or (corr>.38 and similarity>.74)
    def detect(self,raw,playing,lag):
        self.frames+=1
        ref=scale16(playing)
        mic=scale16(raw)
        self.rawbuf+=mic
        self.ref_hist[:-160]=self.ref_hist[160:]
        self.ref_hist[-160:]=np.frombuffer(ref,'<i2')/32768.
        self.mic_hist[:-160]=self.mic_hist[160:]
        self.mic_hist[-160:]=np.frombuffer(mic,'<i2')/32768.
        self.ap.set_stream_delay(max(0,min(int(lag),400)))
        self.ap.process_reverse_stream(ref)
        self.cleaned=self.ap.process_stream(mic)
        self.buf+=self.cleaned
        if len(self.buf)<1024:return False
        a=np.frombuffer(self.buf[:1024],dtype='<i2').astype('float32')/32768
        self.buf=self.buf[1024:]
        ins=np.concatenate((self.ctx,a))[None,:]
        self.ctx=a[-64:]
        prob,self.state=self.model.run(None,{'input':ins,'state':self.state,'sr':np.array(16000,dtype='int64')})
        p=float(prob[0,0])
        rms=float(np.sqrt(np.mean(a*a)))
        self.maxp=max(self.maxp,p)
        self.peak=max(self.peak,rms)
        self.last=p
        # Double talk can be suppressed by AEC. Test the raw audio only when
        # speech is strong and independent of the recent speaker waveform.
        raw_window=np.frombuffer(self.rawbuf[:1024],'<i2').astype('float32')/32768.
        self.rawbuf=self.rawbuf[1024:]
        raw_prob,self.raw_state=self.model.run(None,{'input':np.r_[self.raw_context,raw_window][None,:],
            'state':self.raw_state,'sr':np.array(16000,dtype='int64')})
        self.raw_context=raw_window[-64:]
        clean_speech=p>.63 and rms>.004
        near_speech=(raw_prob[0,0]>.80 and rms>.006 and
                     float(np.mean(raw_window**2))>.008**2 and (p>.20 or rms>.015))
        if not (clean_speech or near_speech) or self.matches_playback():
            # A brief overlap with a loud vowel should not erase the entire
            # near-end onset. Still require three positive analysis windows.
            self.count=max(0,self.count-1)
            self.independent=0
            return False
        self.count=self.count+1 if clean_speech else 0
        self.independent=self.independent+1 if near_speech else 0
        return self.frames>=16 and (self.count>=3 or self.independent>=3)

def duplex(data,model,valid,onstart,observe=False,captions=None,progress=None):
    # An exact reference follows the actual output callback including underruns.
    mono=np.frombuffer(data,dtype='<i2')
    wave=np.empty(len(mono)*2,dtype='<i2')
    wave[::2]=mono
    wave[1::2]=(mono.astype('int32')+np.r_[mono[1:],mono[-1]])//2
    buf=wave.tobytes()
    blocks=queue.Queue(maxsize=24)
    gate=Detector(model)
    offset=0
    flag=threading.Event()
    def callback(indata,outdata,frames,ti,status):
        nonlocal offset
        if not valid() or flag.is_set():
            outdata[:]=bytes(len(outdata));raise sd.CallbackAbort()
        sz=len(outdata)
        ref=buf[offset:offset+sz].ljust(sz,b'\x00')
        outdata[:]=ref
        if offset==0:onstart()
        offset+=sz
        if progress is not None:progress[0]=min(len(data),offset//2)
        lag=(ti.outputBufferDacTime-ti.inputBufferAdcTime)*1000
        if not 1<=lag<=450:lag=60
        try:blocks.put_nowait((bytes(indata),ref,lag))
        except queue.Full:pass
        if offset>=len(buf):raise sd.CallbackStop()
    interrupted=False
    prefix=bytearray()
    kwargs={}
    host=next((h for h in sd.query_hostapis() if h['name']=='Windows WASAPI'),None)
    if host:
        kwargs['device']=(host['default_input_device'],host['default_output_device'])
        kwargs['extra_settings']=sd.WasapiSettings(auto_convert=True)
    with sd.RawStream(samplerate=48000,channels=1,blocksize=480,latency='low',dtype='int16',callback=callback,**kwargs) as stream:
        while stream.active and valid():
            try:raw,out,lag=blocks.get(timeout=.025)
            except queue.Empty:continue
            hit=gate.detect(raw,out,lag)
            if captions and captions.live.is_set() and captions.wanted:
                prefix.extend(gate.cleaned)
                if len(prefix)>15360:del prefix[:-15360]
            else:prefix.clear()
            if hit:
                interrupted=True
                if not observe:
                    flag.set()
                    stream.abort()
                    if captions and prefix:captions.interrupted(bytes(prefix))
                    break
        if not valid():stream.abort()
        elif not interrupted and offset<len(buf):
            raise RuntimeError('双工音频流提前结束')
    return interrupted,gate
