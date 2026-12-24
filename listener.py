import asyncio, time, threading
import win32gui as gui
from surface import Capture, create_direct3d11_device, windows, eligible
from bubble import Reader, Stream

class Listener:
    def __init__(self,notify):
        self.notify=notify
        self.paused=threading.Event()
        self.shutdown=threading.Event()
        self.last_state=None
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def state(self,label):
        if label!=self.last_state:
            self.notify('state',label)
            self.last_state=label
    def run(self):
        try:asyncio.run(self.watch())
        except Exception as e:self.notify('error','监听启动失败 '+str(e))
    async def watch(self):
        reader=Reader()
        tracker=Stream()
        device=create_direct3d11_device()
        active={}
        previous={}
        began=0.
        next_scan=0
        try:
            while not self.shutdown.is_set():
                gui.PumpWaitingMessages()
                now=time.monotonic()
                if self.paused.is_set():
                    for cap in active.values():cap.close()
                    active.clear()
                    previous.clear()
                    self.state('已暂停')
                    await asyncio.sleep(.15)
                    continue
                try:
                    if now>=next_scan:
                        matches=windows()
                        next_scan=now+(.40 if active else .08)
                        for h in set(active)-set(matches):
                            active.pop(h).close()
                            previous.pop(h,None)
                        for h in matches:
                            if h not in active:
                                active[h]=Capture(h,device)
                                previous[h]=''
                    self.state('已连接 · 等待新回复' if active else '等待 Skydive 回复浮层')
                    for h,cap in list(active.items()):
                        if not eligible(h):
                            active.pop(h).close()
                            previous.pop(h,None)
                            continue
                        im=await cap.read()
                        if im is not None and not self.paused.is_set():
                            previous[h]=reader.read(im)
                    current=''.join(dict.fromkeys(previous.values()))
                    if current!=tracker.last and current:
                        self.notify('text',current)
                        if not began:began=now
                    if not current:began=0.
                    part=tracker.feed(current)
                    if part and not self.paused.is_set():
                        self.notify('speak',(part,began or now,tracker.turn))
                        began=0.
                    await asyncio.sleep(max(.005,.046-(time.monotonic()-now)) if active else .085)
                except Exception as e:
                    self.state('捕获失败 · 稍后重试')
                    self.notify('error',str(e))
                    for cap in active.values():cap.close()
                    active.clear()
                    previous.clear()
                    await asyncio.sleep(1.4)
        finally:
            for cap in active.values():cap.close()
