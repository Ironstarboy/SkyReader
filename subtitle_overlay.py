"""A click-through, no-activate local caption strip; independent of the tray's panel."""
import tkinter as tk
from tkinter import font
import win32gui as gui, win32api, win32con as wc
import time
class Overlay:
    def __init__(self,app,scale,position=None,on_move=None):
        self.app=app
        self.s=scale
        self.position=tuple(position) if (isinstance(position,(tuple,list)) and len(position)==2
            and all(type(i) is int and abs(i)<1000000 for i in position)) else None
        self.on_move=on_move
        self.drag=None
        self.pending=None
        win=self.win=tk.Toplevel(app)
        win.withdraw()
        win.overrideredirect(True)
        self.key='#fe01ef'
        win.configure(bg=self.key)
        win.attributes('-transparentcolor',self.key)
        win.attributes('-topmost',True)
        self.canvas=tk.Canvas(win,bg=self.key,bd=0,highlightthickness=0)
        self.canvas.pack()
        # The caption remains click-through. Only the grip owns a hit target.
        grip=self.grip=tk.Toplevel(app)
        grip.withdraw()
        grip.overrideredirect(True)
        grip.attributes('-topmost',True)
        grip.attributes('-alpha',.96)
        side=self.side=scale(26)
        pad=self.pad=tk.Canvas(grip,width=side,height=side,bg='#1c3b51',
            bd=0,highlightthickness=0,cursor='fleur')
        pad.pack()
        for x in (10,16):
            for y in (7,13,19):
                px,py,r=scale(x),scale(y),scale(1.6)
                pad.create_oval(px-r,py-r,px+r,py+r,fill='#83edd1',outline='')
        pad.bind('<Enter>',lambda e:pad.configure(bg='#2c5769'))
        pad.bind('<Leave>',lambda e:pad.configure(bg='#1c3b51'))
        pad.bind('<ButtonPress-1>',self.begin_drag)
        pad.bind('<B1-Motion>',self.drag_to)
        pad.bind('<ButtonRelease-1>',self.end_drag)
        self.face=font.Font(family='Microsoft YaHei UI',size=-scale(22),weight='bold')
        self.tag=font.Font(family='Microsoft YaHei UI',size=-scale(13),weight='bold')
        self.visible=False
        self.stamp=0
        self.win.update_idletasks()
        self.hwnd=gui.GetParent(self.win.winfo_id())
        self.grip_hwnd=gui.GetParent(grip.winfo_id())
        self.style()
        self.app.after(80,self.tick)
    def style(self):
        for h in (self.hwnd,self.grip_hwnd):
            flags=gui.GetWindowLong(h,wc.GWL_EXSTYLE)
            flags |= 0x08000000 | wc.WS_EX_LAYERED | wc.WS_EX_TOOLWINDOW
            if h==self.hwnd:flags |= wc.WS_EX_TRANSPARENT
            else:flags &= ~wc.WS_EX_TRANSPARENT
            gui.SetWindowLong(h,wc.GWL_EXSTYLE,flags)
    def place_grip(self,x,y):
        x+=self.s(14)
        y+=self.s(8)
        if not self.visible:
            self.grip.geometry(f'{self.side}x{self.side}+{x}+{y}')
            self.grip.deiconify()
            self.grip.update_idletasks()
            self.style()
        gui.SetWindowPos(self.grip_hwnd,wc.HWND_TOPMOST,x,y,self.side,self.side,
                         wc.SWP_NOACTIVATE|wc.SWP_SHOWWINDOW)
    def opacity(self,alpha):
        for win in (self.win,self.grip):win.attributes('-alpha',alpha)
    @staticmethod
    def work_area(point):
        monitor=win32api.MonitorFromPoint(point,wc.MONITOR_DEFAULTTONEAREST)
        return win32api.GetMonitorInfo(monitor)['Work']
    @staticmethod
    def fit(x,y,width,height,area):
        l,t,r,b=area
        return max(l,min(x,r-width)),max(t,min(y,b-height))
    def begin_drag(self,event):
        if not self.visible:return
        l,t,r,b=gui.GetWindowRect(self.hwnd)
        self.drag=(event.x_root-l,event.y_root-t,r-l,b-t)
        self.opacity(.96)
        self.pad.grab_set()
        return 'break'
    def drag_to(self,event):
        if not self.drag:return
        dx,dy,w,h=self.drag
        area=self.work_area((event.x_root,event.y_root))
        x,y=self.fit(event.x_root-dx,event.y_root-dy,w,h,area)
        gui.SetWindowPos(self.hwnd,wc.HWND_TOPMOST,x,y,0,0,wc.SWP_NOACTIVATE|wc.SWP_NOSIZE)
        self.place_grip(x,y)
        return 'break'
    def end_drag(self,event):
        if not self.drag:return
        self.drag_to(event)
        self.position=gui.GetWindowRect(self.hwnd)[:2]
        self.pad.grab_release()
        self.drag=None
        if self.on_move:self.on_move(self.position)
        self.stamp=time.monotonic()
        if self.pending:
            text,notice=self.pending
            self.pending=None
            self.show(text,notice)
        return 'break'
    def preview(self):
        self.show('按住左上角的六个点，拖动到想放的位置',True)
        self.life=12.
    def reset(self):
        self.position=None
        if self.on_move:self.on_move(None)
        self.show('已恢复默认位置',True)
    def hide(self):
        if self.visible:
            if self.drag:self.pad.grab_release()
            self.drag=self.pending=None
            self.grip.withdraw()
            self.win.withdraw()
            self.visible=False
            self.canvas.delete('all')
    def tick(self):
        if self.visible:
            mx,my=win32api.GetCursorPos()
            l,t,r,b=gui.GetWindowRect(self.grip_hwnd)
            if self.drag or (l<=mx<r and t<=my<b):
                self.stamp=time.monotonic()
                if self.win.attributes('-alpha')<.95:self.opacity(.96)
            elapsed=time.monotonic()-self.stamp
            if elapsed>self.life:self.hide()
            elif elapsed>self.life-.32:
                self.opacity(max(.02,.96*(self.life-elapsed)/.32))
        self.app.after(60,self.tick)
    def show(self,text,notice=False):
        if not text:
            self.hide();return
        if self.drag:
            self.pending=(text,notice)
            return
        scale=self.s
        area=self.work_area(self.position or (0,0))
        left,top,right,bottom=area
        screen=right-left
        limit=min(scale(690),max(scale(260),screen//2-scale(168)))
        text=text.replace('\n',' ').strip()[-140:]
        # The two newest lines remain readable without covering the Skydive controls.
        rows=['']
        for ch in text:
            if self.face.measure(rows[-1]+ch)>limit:rows.append('')
            rows[-1]+=ch
        if len(rows)>2:
            rows=rows[-2:]
            rows[0]='…'+rows[0][1:]
        width=max(scale(216),max(self.face.measure(line) for line in rows)+scale(44))
        lineht=self.face.metrics('linespace')+scale(3)
        height=scale(52)+lineht*len(rows)
        x=left+scale(20)
        y=top+scale(20)
        if x+width>left+screen//2-scale(80):y+=scale(150)
        if self.position is not None:x,y=self.position
        x,y=self.fit(x,y,width,height,area)
        canvas=self.canvas
        canvas.delete('all')
        canvas.configure(width=width,height=height)
        r=scale(16)
        canvas.create_polygon(r,0,width-r,0,width,0,width,r,width,height-r,width,height,
            width-r,height,r,height,0,height,0,height-r,0,r,0,0,smooth=True,splinesteps=20,
            fill='#102238',outline='#294763',width=1)
        color='#73e6c8'
        canvas.create_text(scale(49),scale(21),anchor='w',text='我  ·  本地实时字幕',fill=color,font=self.tag)
        for i,line in enumerate(rows):
            canvas.create_text(scale(21),scale(36)+i*lineht,text=line,anchor='nw',font=self.face,fill='#ffffff')
        # Explicit + prefix keeps negative virtual coordinates absolute in Tk.
        self.win.geometry(f'{width}x{height}+{x}+{y}')
        self.opacity(.96)
        if not self.visible:
            self.style()
            self.win.deiconify()
            self.win.update_idletasks()
            self.style()
        gui.SetWindowPos(self.hwnd,wc.HWND_TOPMOST,x,y,width,height,wc.SWP_NOACTIVATE|wc.SWP_SHOWWINDOW)
        self.place_grip(x,y)
        self.visible=True
        self.stamp=time.monotonic()
        self.life=1.5 if notice else 4.3
