"""Execute E5's actual staged lock/unlock UI, with local HTTP only."""
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import runpy
import tempfile
import threading
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

repo=Path(__file__).resolve().parents[2]
sources=runpy.run_path(str(repo/'devices/common/infoscreen/stage.py'))['sources']()
state=dict(sims=[],time=1795599871,tz_offset=0,clock='',modem={'sim_card':0},wan={},traffic={},wifi={},clients=[],battery={},usb={},system={},sms={'unread':[]},notifications=[],screen=dict(idle=0,awake=True,touch=True,lang='zh',lock_enabled=True,ui_theme='dark',donate_seen=True,ui_motion=False))
posts=[]
class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        path=urlsplit(self.path).path
        if not path.startswith('/api/'):return super().do_GET()
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
        self.wfile.write(json.dumps(state if path=='/api/status' else {}).encode())
    def do_POST(self):
        posts.append(self.path)
        data=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or '{}')
        if self.path=='/api/backlight':state['screen']['awake']=data.get('level',0)>0
        self.send_response(200);self.end_headers();self.wfile.write(b'{"ok":true}')
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    for name,data in sources.items():
        if not name.startswith('www/'):continue
        path=root/name[4:];path.parent.mkdir(parents=True,exist_ok=True);path.write_text(data,encoding='utf8')
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=tmp))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            chrome=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
            browser=p.chromium.launch(**({'executable_path':str(chrome)} if chrome.exists() else {}))
            page=browser.new_page(viewport={'width':320,'height':480},has_touch=True)
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('typeof last!=="undefined" && last!==null')
            page.evaluate('''()=>{
                window.gestureClock=performance.now()+10000;
                Object.defineProperty(performance,'now',{configurable:true,value:()=>gestureClock});
            }''')
            baseline=posts.count('/api/wifi-wake')
            for i in range(2):
                page.evaluate('gestureClock+=10000;T551M.power(true);T551M.power(false)')
                page.wait_for_timeout(500)
                page.evaluate('''()=>{
                    const target=document.querySelector('#mobile-lockscreen');
                    const base=gestureClock;
                    for (const [type,y,delay] of [['start',425,500],['move',300,650],['end',160,800]]) {
                        gestureClock=base+delay;
                        const finger=new Touch({identifier:1,target,clientX:160,clientY:y});
                        target.dispatchEvent(new TouchEvent('touch'+type,{bubbles:true,cancelable:true,
                            touches:type==='end'?[]:[finger],changedTouches:[finger]}));
                    }
                }''')
                page.wait_for_function('!T551M.isLocked()')
                page.wait_for_timeout(100)
                assert posts.count('/api/wifi-wake')==baseline+i+1,posts
                page.evaluate('for(let n=0;n<10;n++)T551M.status(last)')
                page.wait_for_timeout(100)
                assert posts.count('/api/wifi-wake')==baseline+i+1
            baseline=posts.count('/api/wifi-wake')
            page.evaluate('setLocked(true);setLocked(false);setLocked(false)')
            page.evaluate('powerQueue');page.wait_for_timeout(100)
            assert posts.count('/api/wifi-wake')==baseline+1,posts
            assert not errors,errors
            browser.close()
    finally:server.shutdown();server.server_close()
print('PASS E5 real staged UI: swipe unlock and key unlock send one event; repeated state/unlock does not resend')
