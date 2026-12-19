"""Prueba interactiva Windows: usa el ratón solo sobre la ventana de prueba."""
import ctypes as c
from ctypes import wintypes as wt
from pathlib import Path
import sys, tempfile, time, traceback, threading
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visionai.gui_web import app

u = c.windll.user32
closed = threading.Event()
results = []

def rect(h):
    r = wt.RECT()
    assert u.GetWindowRect(h, c.byref(r))
    return r.left, r.top, r.right, r.bottom

def check():
    win = api._window
    assert win is not None
    old = wt.POINT()
    u.GetCursorPos(c.byref(old))
    try:
        win.events.loaded.wait(4)
        time.sleep(1)
        h = win.native.Handle.ToInt64()
        print('HWND', h, 'API', api._hwnd(), flush=True)
        for dx, dy in [(1,1),(-1,1),(1,-1),(-1,-1)]:
            a,b,d,e = rect(h)
            x,y = (d-6 if dx>0 else a+5),(e-6 if dy>0 else b+5)
            u.SetCursorPos(x,y)
            time.sleep(.18)
            target = u.WindowFromPoint(wt.POINT(x,y))
            print('screen',u.GetSystemMetrics(0),u.GetSystemMetrics(1),rect(h),x,y,target,u.GetAncestor(target,2),flush=True)
            assert u.GetAncestor(target,2)==h, 'Esquina tapada o fuera de pantalla'
            print('target',target,'style',hex(u.GetWindowLongW(h,-16)),flush=True)
            u.mouse_event(2,0,0,0,0)
            try:
                time.sleep(.18)
                for i in range(1,9):
                    u.SetCursorPos(x+dx*i*3,y+dy*i*3)
                    time.sleep(.035)
            finally:
                u.mouse_event(4,0,0,0,0)
            time.sleep(.2)
            after=rect(h)
            print('drag', (a,b,d,e),after,flush=True)
            results.append(after==(a+min(dx,0)*24,b+min(dy,0)*24,d+max(dx,0)*24,e+max(dy,0)*24))
        x,y = win.evaluate_js('''(() => {
          const r = document.querySelector(".cap.close").getBoundingClientRect();
          return [(r.left+r.width/2)*devicePixelRatio,(r.top+r.height/2)*devicePixelRatio];
        })()''')
        a,b,_,_ = rect(h)
        pt = wt.POINT(a+round(x),b+round(y))
        u.SetCursorPos(pt.x,pt.y)
        time.sleep(.1)
        assert u.GetAncestor(u.WindowFromPoint(pt),2)==h
        u.mouse_event(2,0,0,0,0)
        u.mouse_event(4,0,0,0,0)
        results.append(closed.wait(3))
        print('X closed', results[-1],flush=True)
    except Exception:
        traceback.print_exc()
        results.append(False)
    finally:
        u.SetCursorPos(old.x,old.y)
        if not closed.is_set():
            win.destroy()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        api=app.Api(Path(tmp)/'test.db',tmp)
        from unittest.mock import patch
        start=app.webview.start
        create=app.webview.create_window
        def window(*args, **kw):
            kw.update(x=120,y=120,on_top=True)
            w=create(*args,**kw)
            assert w is not None
            w.events.closed += closed.set
            return w
        with (patch.object(app, 'Api', return_value=api),
              patch.object(app.webview, 'create_window', side_effect=window),
              patch.object(app.webview, 'start', side_effect=lambda **kw:start(check,**kw))):
            assert app.main()==0
        assert len(results)==5 and all(results),results
