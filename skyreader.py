import sys,os,ctypes as ct,time,queue,json
from pathlib import Path
root=Path(__file__).resolve().parent
os.chdir(root)
if sys.stdout is None:sys.stdout=open(os.devnull,'w')
if sys.stderr is None:sys.stderr=open(os.devnull,'w')
import win32api,win32gui as wg,win32con as wc,win32event
NAME='SkyReader.Local.Bubble.1'
MSG=wc.WM_APP+32
mutex=win32event.CreateMutex(None,False,'Local\\'+NAME)
if win32api.GetLastError()==183:
    h=wg.FindWindow(NAME,None)
    if h:wg.PostMessage(h,MSG,0,wc.WM_LBUTTONUP)
    sys.exit()
try:
    from listener import Listener
    from speech import Player
    from captions import Captions,MODES,saved_mode
    from subtitle_overlay import Overlay
    import tkinter as tk
    import tkinter.font
except Exception as e:
    ct.windll.user32.MessageBoxW(0,str(e),'云读 · 启动失败',16)
    raise
events=queue.Queue()
from tkinter import ttk
voices={'晓晓 · 自然':'xiao','慧慧 · 系统':'hui'}
prefs=root/'settings.json'
try:
    options=json.loads(prefs.read_text(encoding='utf-8'))
    if not isinstance(options,dict):options={}
except Exception:options={}
pinned=bool(options.get('pinned',False))
interrupt=bool(options.get('interrupt',True))
caption_mode=saved_mode(options)
caption_position=options.get('caption_position')
voice=options.get('voice','晓晓 · 自然')
if voice not in voices:voice='晓晓 · 自然'
try:speed=max(.75,min(1.4,float(options.get('speed',1.0))))
except Exception:speed=1.
def save():
    temp=prefs.with_suffix('.tmp')
    try:
        values=dict(voice=voice,speed=speed,pinned=pinned,interrupt=interrupt,caption_mode=caption_mode)
        if caption_position is not None:values['caption_position']=caption_position
        temp.write_text(json.dumps(values,ensure_ascii=False),encoding='utf8')
        os.replace(temp,prefs)
    except OSError:notify('error','偏好设置保存失败')
def notify(k,v):events.put((k,v))
def save_position(point):
    global caption_position
    caption_position=point
    save()
bg='#f2f5fa';ink='#152d49';muted='#526681';accent='#175bce'
app=tk.Tk()
app.withdraw()
app.title('云读  ·  Skydive')
app.configure(bg=bg)
app.resizable(False,False)
dpi=ct.windll.user32.GetDpiForWindow(app.winfo_id())/96
def size(n):return max(1,round(n*dpi))
def font(n,bold=False):return ('Microsoft YaHei UI',-size(n),'bold' if bold else 'normal')
app.iconbitmap(str(root/'sky.ico'))
def label(parent,text,n=13,color=ink,bold=False,**kwargs):
    return tk.Label(parent,text=text,bg=parent.cget('bg'),fg=color,font=font(n,bold),**kwargs)
def button(parent,text,action,primary=False):
    return tk.Button(parent,text=text,command=action,bg=accent if primary else '#e4ebf6',fg='white' if primary else ink,
                     font=font(13,True),relief='flat',borderwidth=0,cursor='hand2',padx=size(12),pady=size(8),
                     activebackground='#d2e1f7',activeforeground=ink)
def row(parent,color=None):
    f=tk.Frame(parent,bg=color or parent.cget('bg'))
    f.pack(fill='x')
    return f
def gap(parent,n):tk.Frame(parent,height=size(n),bg=parent.cget('bg')).pack(fill='x')
def show():
    app.deiconify();app.lift();app.attributes('-topmost',True)
    app.after(170,lambda:app.attributes('-topmost',pinned))
def setpin():
    app.attributes('-topmost',pinned)
    pin.configure(text='已置顶' if pinned else '置顶',bg=accent if pinned else '#e4ebf6',fg='white' if pinned else ink)
def togglepin():
    global pinned
    pinned=not pinned;setpin();save()
def barge_toggle():
    global interrupt
    interrupt=player.barge=bool(mic_option.get())
    if not interrupt:player.stop()
    save()
def hide():app.withdraw()
def set_captions(mode):
    global caption_mode
    if mode==caption_mode:return
    subtitle.set_mode(mode)
    caption_mode=mode
    cap_option.set(mode)
    overlay.hide()
    refresh_mic()
    refresh_hint()
    update_tip()
    save()
def refresh_hint():
    hint={'follow':'Skydive 聆听时显示字幕','independent':'独立字幕持续用麦，收至托盘后仍然开启','off':'关闭字幕不影响回复朗读和开口打断'}
    caphint.configure(text=hint[caption_mode]+'  ·  不保存音频或字幕')
def toggle():
    if monitor.paused.is_set():
        monitor.paused.clear()
        subtitle.paused=False
        pause.configure(text='暂停监听')
    else:
        monitor.paused.set();player.stop()
        subtitle.paused=True;subtitle.stop_input();overlay.hide()
        pause.configure(text='继续监听')
    update_tip()
def replay():
    player.stop()
    if last:player.enqueue(last)
def preview():
    player.stop();player.enqueue('你好，我会为你朗读屏幕上的新回复。')
def finish():
    subtitle.end.set()
    overlay.hide()
    monitor.shutdown.set()
    player.stop()
    try:wg.Shell_NotifyIcon(wg.NIM_DELETE,(hwnd,1))
    except Exception:pass
    wg.DestroyWindow(hwnd)
    app.quit()
def change(value):
    global speed
    speed=player.speed=float(value);rate.configure(text='%.2f ×'%player.speed)
    save()
def selectvoice(e):
    global voice
    voice=combo.get()
    player.stop();player.sid=voices[voice]
    save()
    sound.configure(text='已切换到 '+voice+'，点击试听可听示例')
last=''
body=tk.Frame(app,bg=bg)
body.pack(fill='both',expand=True,padx=size(22),pady=size(18))
head=row(body)
label(head,'云读',24,ink,True).pack(side='left')
label(head,'SKYDIVE  /  本地朗读',12,muted,True).pack(side='left',padx=size(12),pady=size(6),anchor='s')
button(head,'收至托盘',hide).pack(side='right')
pin=button(head,'置顶',togglepin);pin.pack(side='right',padx=size(7))
setpin()
gap(body,12)
status=label(body,'●  正在载入识别模型',14,accent,True)
status.pack(anchor='w')
gap(body,13)
card=tk.Frame(body,bg='white',width=size(426),height=size(158))
card.pack(fill='x');card.pack_propagate(False)
caption=row(card)
label(caption,'Skydive 回复',12,muted,True).pack(side='left',padx=size(15),pady=(size(12),size(5)))
delay=label(caption,'',12,muted)
delay.pack(side='right',padx=size(15),pady=(size(12),size(5)))
content=tk.Text(card,width=1,height=3,wrap='char',bg='white',fg=muted,bd=0,highlightthickness=0,font=font(16),spacing3=size(4))
content.pack(fill='both',expand=True,padx=size(16),pady=(0,size(12)))
def display(s,color):
    content.configure(state='normal',fg=color)
    content.delete('1.0','end');content.insert('1.0',s);content.see('end');content.configure(state='disabled')
display('打开 Skydive，像平时一样提问。\n黑色气泡出现后，这里会显示识别到的文字。',muted)
gap(body,12)
bar=row(body)
label(bar,'微软',13,ink,True).pack(side='left')
combo=ttk.Combobox(bar,values=list(voices),state='readonly',width=11,font=font(13))
combo.set(voice);combo.pack(side='left',padx=size(10));combo.bind('<<ComboboxSelected>>',selectvoice)
rate=label(bar,'%.2f ×'%speed,13,muted,True,width=6);rate.pack(side='right')
slider=tk.Scale(bar,orient='horizontal',from_=0.75,to=1.4,resolution=.01,length=size(160),showvalue=False,bd=0,
    bg=bg,troughcolor='#d5dfee',activebackground=accent,highlightthickness=0,sliderrelief='flat',sliderlength=size(14),width=size(12))
slider.set(speed);slider.pack(side='right',padx=size(10))
gap(body,8)
sound=label(body,'正在载入中文音色…',12,muted,anchor='w',wraplength=size(415),justify='left')
sound.pack(fill='x')
gap(body,14)
controls=row(body)
pause=button(controls,'暂停监听',toggle,True);pause.pack(side='left')
button(controls,'停止朗读',lambda:player.stop()).pack(side='left',padx=size(7))
button(controls,'重播',replay).pack(side='left')
button(controls,'试听',preview).pack(side='left',padx=size(7))
button(controls,'退出',finish).pack(side='right')
gap(body,11)
microw=row(body)
mic_option=tk.BooleanVar(value=interrupt)
tk.Checkbutton(microw,text='开口打断',variable=mic_option,command=barge_toggle,font=font(13,True),
    fg=ink,bg=bg,activebackground=bg,cursor='hand2',bd=0,highlightthickness=0).pack(side='left')
micstate=label(microw,'麦克风已关闭',12,muted)
micstate.pack(side='right')
gap(body,6)
caprow=row(body)
label(caprow,'屏幕实时字幕',13,ink,True).pack(side='left')
capstate=label(caprow,'加载本地字幕…',12,muted)
capstate.pack(side='right')
gap(body,6)
cap_option=tk.StringVar(value=caption_mode)
modes=row(body)
for key,title in MODES.items():
    tk.Radiobutton(modes,text=title,value=key,variable=cap_option,indicatoron=False,
        selectcolor='#cde3ff',bg='white',activebackground='#e4ebf6',fg=ink,
        font=font(13,True),cursor='hand2',relief='flat',offrelief='flat',borderwidth=0,
        highlightthickness=0,pady=size(7),command=lambda k=key:set_captions(k)
        ).pack(side='left',expand=True,fill='x',padx=1)
gap(body,8)
positionrow=row(body)
button(positionrow,'调整字幕位置',lambda:overlay.preview()).pack(side='left')
button(positionrow,'恢复默认位置',lambda:overlay.reset()).pack(side='left',padx=size(7))
gap(body,6)
caphint=label(body,'',12,muted,wraplength=size(420),justify='left')
caphint.pack(anchor='w')
refresh_hint()
app.protocol('WM_DELETE_WINDOW',hide)
app.update_idletasks()
app.geometry('+%d+%d'%(max(0,app.winfo_screenwidth()-app.winfo_reqwidth()-size(42)),
                       max(0,app.winfo_screenheight()-app.winfo_reqheight()-size(100))))
def tray(h,m,w,l):
    if l==wc.WM_LBUTTONUP:notify('show',None)
    if l==wc.WM_RBUTTONUP:
        menu=wg.CreatePopupMenu()
        try:
            wg.AppendMenu(menu,wc.MF_STRING,1,'打开云读')
            wg.AppendMenu(menu,wc.MF_STRING,2,'继续监听' if monitor.paused.is_set() else '暂停监听')
            wg.AppendMenu(menu,wc.MF_SEPARATOR,0,'')
            for i,(key,name) in enumerate(MODES.items(),11):
                flags=wc.MF_STRING|(wc.MF_CHECKED if key==caption_mode else 0)
                wg.AppendMenu(menu,flags,i,name+('（持续用麦）' if key=='independent' else ''))
            for i,name in ((7,'调整字幕位置'),(8,'恢复默认位置'),(0,''),
                           (3,'停止朗读'),(4,'重播上一条'),(6,'取消置顶' if pinned else '置顶'),(5,'退出')):
                wg.AppendMenu(menu,wc.MF_STRING if i else wc.MF_SEPARATOR,i,name)
            x,y=wg.GetCursorPos();wg.SetForegroundWindow(h)
            index=wg.TrackPopupMenu(menu,wc.TPM_RIGHTBUTTON|wc.TPM_RETURNCMD,x,y,0,h,None)
            if index:notify('action',index)
        finally:wg.DestroyMenu(menu)
    return 0
def tray_tip():
    return '云读 · '+('已暂停' if monitor.paused.is_set() else MODES[caption_mode])+(' · 字幕用麦中' if subtitle.live.is_set() else '')
def update_tip():
    try:wg.Shell_NotifyIcon(wg.NIM_MODIFY,(hwnd,1,wg.NIF_TIP,MSG,ico,tray_tip()))
    except Exception:pass
def icon(*args):
    try:wg.Shell_NotifyIcon(wg.NIM_ADD,(hwnd,1,wg.NIF_ICON|wg.NIF_MESSAGE|wg.NIF_TIP,MSG,ico,tray_tip()))
    except Exception:pass
    return 0
cls=wg.WNDCLASS();cls.hInstance=win32api.GetModuleHandle(None);cls.lpszClassName=NAME
cls.lpfnWndProc={MSG:tray,wg.RegisterWindowMessage('TaskbarCreated'):icon,wc.WM_CLOSE:lambda *a:notify('action',5) or 0,
                 0x02B1:lambda h,m,w,l:notify('lock',w) or 0}
hwnd=wg.CreateWindow(wg.RegisterClass(cls),'SkyReader',0,0,0,0,0,0,0,cls.hInstance,None)
ct.windll.wtsapi32.WTSRegisterSessionNotification(hwnd,0)
ico=wg.LoadImage(0,str(root/'sky.ico'),wc.IMAGE_ICON,32,32,wc.LR_LOADFROMFILE)
overlay=Overlay(app,size,caption_position,save_position)
subtitle=Captions(notify,caption_mode)
player=Player(notify,speed,voices[voice])
player.captions=subtitle
player.barge=interrupt
slider.configure(command=change)
monitor=Listener(notify)
icon()
locked=False
duplex_live=False
def refresh_mic():
    text='●  打断检测中' if duplex_live else '●  字幕正在使用麦克风' if subtitle.live.is_set() else '麦克风已关闭'
    micstate.configure(text=text,fg=accent if duplex_live or subtitle.live.is_set() else muted)
def update():
    global last,locked,duplex_live
    wg.PumpWaitingMessages()
    while not events.empty():
        k,v=events.get()
        if k=='lock' and v==7:
            locked=not monitor.paused.is_set()
            if locked:toggle()
            last='';display('',muted)
        elif k=='lock' and v==8 and locked:toggle();locked=False
        elif k=='state':status.configure(text='●  '+v,fg=muted if '暂停' in v else accent)
        elif k=='show':show()
        elif k=='action':
            if 11<=v<=13:
                set_captions(tuple(MODES)[v-11])
                continue
            [show,toggle,player.stop,replay,finish,togglepin,overlay.preview,overlay.reset][v-1]()
            if v==5:return
        elif k=='text' and not monitor.paused.is_set():last=v;display(v,ink)
        elif k=='speak' and not monitor.paused.is_set():player.reply(*v)
        elif k=='latency':delay.configure(text='识别到送播  %d ms'%v)
        elif k=='mic':
            duplex_live=v;refresh_mic()
        elif k=='caption_state':
            capstate.configure(text=v,fg=accent if subtitle.live.is_set() else muted)
            refresh_mic();update_tip()
            if subtitle.live.is_set() and subtitle.wanted:
                overlay.show('独立字幕已开启 · 正在用麦' if caption_mode=='independent' else '字幕已开启',True)
            else:overlay.hide()
        elif k=='subtitle':
            epoch,text=v
            if epoch!=subtitle.epoch:continue
            if text and subtitle.live.is_set() and subtitle.wanted:overlay.show(text)
            else:overlay.hide()
        elif k in ('error','sound'):sound.configure(text=v,fg='#b33728' if k=='error' else muted)
    app.after(18,update)
try:
    app.after(60,update)
    app.mainloop()
finally:
    subtitle.end.set()
    subtitle.thread.join(timeout=1.5)
    monitor.shutdown.set()
    monitor.thread.join(timeout=1.5)
    app.destroy()
