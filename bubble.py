import re, time, zlib, unicodedata
import cv2 as cv, numpy as np, onnxruntime as ort
from pathlib import Path
from difflib import SequenceMatcher
cv.setNumThreads(2)

def lines(img):
    # Ignore the transparent area and identify opaque dark rounded rectangles.
    h,w=img.shape[:2]
    a=img[:,:,3] if img.shape[2]==4 else None
    g=cv.cvtColor(img,cv.COLOR_BGRA2GRAY if a is not None else cv.COLOR_BGR2GRAY)
    dark=cv.inRange(g,0,68)
    if a is not None:dark=cv.bitwise_and(dark,cv.inRange(a,146,255))
    found=[]
    for contour in cv.findContours(dark,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]:
        x,y,b,d=cv.boundingRect(contour)
        if b<27 or d<19 or b*d>h*w*.90 or cv.contourArea(contour)<.61*b*d:continue
        area=g[y:y+d,x:x+b]
        mask=np.zeros((d,b),np.uint8)
        cv.drawContours(mask,[contour],-1,255,-1,offset=(-x,-y))
        mask=cv.erode(mask,np.ones((5,5),np.uint8),borderType=cv.BORDER_CONSTANT,borderValue=0)
        ink=cv.bitwise_and(area,mask)
        if cv.countNonZero(ink)>0:
            active=(ink>126)
            if not 0.008<active.mean()<0.58:continue
            rows=np.any(active,axis=1).astype('uint8')[:,None]
            rows=cv.morphologyEx(rows,cv.MORPH_CLOSE,np.ones((4,1),np.uint8)).ravel()
            edges=np.flatnonzero(np.diff(np.r_[0,rows,0]))
            for top,bot in edges.reshape(-1,2):
                if bot-top<9:continue
                pix=ink[max(0,top-3):bot+2,:]
                cols=np.where((pix>116).any(0))[0]
                if len(cols)<5:continue
                pix=pix[:,max(0,cols[0]-3):cols[-1]+4]
                found.append((y+int(top),x,pix))
    return sorted(found,key=lambda f:f[:2])

def key(s):return ''.join(ch.lower() for ch in s if ch.isalnum())
class Reader:
    def __init__(self):
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=3
        opt.inter_op_num_threads=1
        opt.add_session_config_entry('session.intra_op.allow_spinning','0')
        self.net=ort.InferenceSession(str(Path(__file__).with_name('ocr.onnx')),opt,providers=['CPUExecutionProvider'])
        self.symbols=['']+self.net.get_modelmeta().custom_metadata_map['character'].splitlines()+[' ']
        self.cache={}
    def infer(self,img):
        padded=cv.copyMakeBorder(255-img,2,2,5,5,cv.BORDER_CONSTANT,value=255)
        width=min(3000,round(48*padded.shape[1]/padded.shape[0]))
        arr=cv.resize(padded,(width,48),interpolation=cv.INTER_CUBIC)
        inp=np.zeros((1,3,48,max(160,((width+7)//8)*8)),np.float32)
        inp[:,:,:,:width]=arr.astype('float32')/127.5-1
        pred=self.net.run(None,{self.net.get_inputs()[0].name:inp})[0][0]
        ids=pred.argmax(axis=-1)
        keep=(ids!=0) & (ids!=np.r_[-1,ids[:-1]])
        if not keep.any():return '',0.
        result=''.join(self.symbols[i] for i in ids[keep]).strip()
        return result,float(pred[keep].max(axis=1).mean())
    def read(self,img):
        result=[]
        for _,_,pixels in lines(img)[:20]:
            fingerprint=(pixels.shape,zlib.crc32(pixels.tobytes()))
            if fingerprint not in self.cache:
                if len(self.cache)>60:self.cache.clear()
                self.cache[fingerprint]=self.infer(pixels)
            txt,conf=self.cache[fingerprint]
            if conf>.72 and key(txt) and key(txt) not in {'listening','working','skydive','stop','正在聆听','正在听','正在工作'}:
                result.append(txt)
        return ''.join(result)

class Stream:
    def __init__(self):
        self.last=self.spoken=self.confirmed=''
        self.turn=0
        self.changed=self.visible=0.
    def feed(self,text,t=None):
        t=time.monotonic() if t is None else t
        if not text:
            if t-self.visible>1.35:self.last=self.spoken=self.confirmed=''
            return ''
        self.visible=t
        if self.last!=text:
            self.last=text
            self.changed=t
        age=t-self.changed
        if age<.05:return ''
        k=key(text)
        if not k:return ''
        # Only assign a turn after a stable observation. Never advance it for
        # an unstable animation, a partial redraw or an appended sentence.
        if self.spoken and self.spoken.startswith(k):return ''
        fresh=not self.spoken
        if not fresh and not k.startswith(self.spoken):
            if SequenceMatcher(None,self.confirmed,k).ratio()>.84:return ''
            fresh=True
        cut=0
        if not fresh:
            cut=next((i for i in range(1,len(text)+1) if len(key(text[:i]))>=len(self.spoken)),0)
        tail=text[cut:].lstrip(' ，。！？：；,.!?:;、')
        if age<.135:
            ends=list(re.finditer(r'[，,。！？!?；;](?:[”’」])?',tail))
            if not ends:return ''
            tail=tail[:ends[-1].end()]
        if not key(tail):return ''
        if fresh:
            self.turn+=1
            self.spoken=''
        self.confirmed=k
        self.spoken+=key(tail)
        return tail
