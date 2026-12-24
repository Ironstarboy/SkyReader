"""Only an unprotected visible official Skydive overlay can enter the live pipeline."""
import ctypes as c, ctypes.wintypes as w, re, time, asyncio
import numpy as np
import win32gui as gui, win32process, win32api, win32con as wc
from winrt.windows.graphics.capture.interop import create_for_window
from winrt.windows.graphics.capture import Direct3D11CaptureFramePool as Pool
from winrt.windows.graphics.directx import DirectXPixelFormat as Pix
from winrt.windows.graphics.directx.direct3d11.interop import create_direct3d11_device
from winrt.windows.graphics.imaging import SoftwareBitmap
from winrt.windows.storage.streams import Buffer

user=c.windll.user32
kernel=c.windll.kernel32
dwm=c.windll.dwmapi
user.SetProcessDpiAwarenessContext(c.c_void_p(-4))
kernel.OpenProcess.restype=c.c_void_p
pattern=re.compile(r'[a-z]:\\Program Files\\WindowsApps\\OpenAI\.Codex_[\d.]+_x64__2p2nqsd0c76g0\\app\\resources\\skydive\\Skydive\.exe',re.I)
def eligible(h):
    if (not gui.IsWindow(h) or not gui.IsWindowVisible(h) or gui.IsIconic(h)
        or gui.GetClassName(h)!='OpenAI.Skydive.Overlay'):return False
    affinity=w.DWORD()
    cloaked=w.DWORD()
    if not user.GetWindowDisplayAffinity(h,c.byref(affinity)) or affinity.value:return False
    if dwm.DwmGetWindowAttribute(h,14,c.byref(cloaked),4) or cloaked.value:return False
    x,y,r,b=gui.GetWindowRect(h)
    mon=win32api.MonitorFromWindow(h,0)
    if not mon:return False
    l,t,m,n=win32api.GetMonitorInfo(mon)['Monitor']
    if r-x < .9*(m-l) or b-y < .9*(n-t):return False
    pid=win32process.GetWindowThreadProcessId(h)[1]
    proc=kernel.OpenProcess(0x1000,0,pid)
    if not proc:return False
    try:
        path=c.create_unicode_buffer(2048)
        size=w.DWORD(2048)
        return bool(kernel.QueryFullProcessImageNameW(c.c_void_p(proc),0,path,c.byref(size)) and pattern.fullmatch(path.value))
    finally:kernel.CloseHandle(c.c_void_p(proc))

def windows():
    result=[]
    def visit(h,_):
        try:
            if eligible(h):result.append(h)
        except Exception:pass
        return True
    gui.EnumWindows(visit,None)
    return result

class Props(c.Structure):
    _fields_=[('flags',w.DWORD),('dest',w.RECT),('src',w.RECT),('opacity',c.c_ubyte),('visible',w.BOOL),('client',w.BOOL)]

class Mirror:
    """DWM window thumbnail for Windows 10 layered DirectComposition windows."""
    atom=None
    def __init__(self,h):
        x,y,r,b=gui.GetWindowRect(h)
        width,height=r-x,b-y
        if not Mirror.atom:
            cls=gui.WNDCLASS()
            cls.hInstance=win32api.GetModuleHandle(None)
            cls.lpszClassName='SkyReaderPrivateCanvas'
            cls.lpfnWndProc=gui.DefWindowProc
            cls.hbrBackground=gui.CreateSolidBrush(0x808080)
            Mirror.atom=gui.RegisterClass(cls)
        self.h=gui.CreateWindowEx(0x08000000 | wc.WS_EX_TOOLWINDOW,Mirror.atom,'SkyReader',wc.WS_POPUP,
            user.GetSystemMetrics(76)-width-80,0,width,height,0,0,win32api.GetModuleHandle(None),None)
        self.thumb=c.c_void_p()
        try:
            gui.SetWindowPos(self.h,1,0,0,0,0,0x53)
            gui.UpdateWindow(self.h)
            rc=dwm.DwmRegisterThumbnail(self.h,h,c.byref(self.thumb))
            if rc:raise RuntimeError('DWM register %08x'%(rc&0xffffffff))
            p=Props(1|4|8,w.RECT(0,0,width,height),w.RECT(),255,1,0)
            rc=dwm.DwmUpdateThumbnailProperties(self.thumb,c.byref(p))
            if rc:raise RuntimeError('DWM update %08x'%(rc&0xffffffff))
            dwm.DwmFlush()
        except Exception:
            self.close()
            raise
    def capture_item(self):
        # Windows 10 rejects a tool window when creating a capture item.
        # Keep the canvas a tool window whenever it is shown to the shell.
        flags=gui.GetWindowLong(self.h,wc.GWL_EXSTYLE)
        try:
            gui.SetWindowLong(self.h,wc.GWL_EXSTYLE,(flags & ~wc.WS_EX_TOOLWINDOW) | wc.WS_EX_APPWINDOW)
            return create_for_window(self.h)
        finally:
            gui.SetWindowLong(self.h,wc.GWL_EXSTYLE,flags)
    def close(self):
        if self.thumb.value:dwm.DwmUnregisterThumbnail(self.thumb)
        if self.h:gui.DestroyWindow(self.h)
        self.h=None
        self.thumb=c.c_void_p()

class Capture:
    def __init__(self,h,device,force_mirror=False):
        self.h=h
        self.mirror=self.pool=self.session=None
        try:
            try:
                if force_mirror:raise ValueError()
                self.item=create_for_window(h)
            except (ValueError,OSError) as e:
                if not force_mirror and getattr(e,'winerror',None) not in (-2147024809,87,0x80070057):raise
                self.mirror=Mirror(h)
                self.item=self.mirror.capture_item()
            self.size=self.item.size
            if not self.size.width or not self.size.height:
                from winrt.windows.graphics import SizeInt32
                l,t,r,b=gui.GetWindowRect(h)
                self.size=SizeInt32(r-l,b-t)
            self.pool=Pool.create_free_threaded(device,Pix.B8_G8_R8_A8_UINT_NORMALIZED,2,self.size)
            self.session=self.pool.create_capture_session(self.item)
            self.session.is_cursor_capture_enabled=False
            self.session.start_capture()
            self.buf=Buffer(self.size.width*self.size.height*4)
        except Exception:
            self.close()
            raise
    async def read(self):
        gui.PumpWaitingMessages()
        frame=self.pool.try_get_next_frame()
        if not frame:return
        try:
            bmp=await SoftwareBitmap.create_copy_from_surface_async(frame.surface)
            try:
                bmp.copy_to_buffer(self.buf)
                return np.frombuffer(self.buf,dtype=np.uint8).reshape(bmp.pixel_height,bmp.pixel_width,4).copy()
            finally:bmp.close()
        finally:frame.close()
    def close(self):
        for obj in (self.session,self.pool,self.mirror):
            if obj:obj.close()
        self.session=self.pool=self.mirror=None
if __name__=='__main__':
    async def probe():
        print('match',windows())
        d=create_direct3d11_device()
        for h in windows():
            cap=Capture(h,d)
            try:
                print('mirror',bool(cap.mirror),cap.size)
                for i in range(12):
                    await asyncio.sleep(.1)
                    img=await cap.read()
                    if img is not None:print(img.shape,img.min(),img.max(),np.median(img[::40,::40,0]));break
            finally:cap.close()
    asyncio.run(probe())
