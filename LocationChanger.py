#!/usr/bin/env python3
"""Location Changer: pick a spot on a map and send it to an iPhone over USB (Mac or Windows)."""
import datetime, json, math, os, subprocess, sys, threading, time, venv, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.expanduser("~/.location-changer")
PY = os.path.join(HOME, "venv", *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
PORT = 8765
proc, log, lock = None, [], threading.Lock()
route = {"pts": [], "i": 0, "t0": None, "delay": 5.0}  # one point per second


def setup():
    if sys.version_info < (3, 10):
        sys.exit("Please install Python 3.13 from python.org, then run: python3.13 LocationChanger.py")
    ready = os.path.join(HOME, "ready")
    if os.path.exists(ready):
        return
    print("First run: installing the iPhone tool (needs internet, a few minutes)...")
    venv.create(os.path.join(HOME, "venv"), with_pip=True, clear=True)
    subprocess.check_call([PY, "-m", "pip", "install", "pymobiledevice3>=9.30"])
    open(ready, "w").close()


def cmd(*args):
    return [PY, "-m", "pymobiledevice3", *args]


def run(*args, timeout=180):
    try:
        r = subprocess.run(cmd(*args), capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "Timed out. Unlock the iPhone and try again."
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-900:]


def stop_holder():
    global proc
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
    proc = None


def read_output(p):
    while True:
        chunk = os.read(p.stdout.fileno(), 500)
        if not chunk:
            return
        log.append(chunk.decode(errors="replace"))
        del log[:-40]


def metres(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2-la1)/2)**2 + math.cos(la1)*math.cos(la2)*math.sin((lo2-lo1)/2)**2
    return 12742000 * math.asin(math.sqrt(h))


def build_route(line, kmh, repeat):
    """Turn a line on the map into one point per second at the chosen speed."""
    line = [(float(a), float(b)) for a, b in line]
    if len(line) < 2 or not 0 < kmh <= 1000:
        raise ValueError("Add at least two route points and a speed from 1 to 1000 km/h.")
    if not all(-90 <= a <= 90 and -180 <= b <= 180 for a, b in line):
        raise ValueError("A route point is off the map.")
    if repeat:  # there and back, ten times
        line = line + (line[::-1][1:] + line[1:]) * 9 + line[::-1][1:]
    step, out, left = kmh / 3.6, [line[0]], kmh / 3.6
    for a, b in zip(line, line[1:]):
        d, done = metres(a, b), 0.0
        while d - done >= left:
            done += left
            left = step
            f = done / d
            out.append((a[0] + (b[0]-a[0])*f, a[1] + (b[1]-a[1])*f))
            if len(out) > 43200:
                raise ValueError("Route is longer than 12 hours. Go faster or shorten it.")
        left -= d - done
    if out[-1] != line[-1]:
        out.append(line[-1])
    return out


def position():
    if route["t0"] is None:
        return route["i"]
    moved = max(0, int(time.monotonic() - route["t0"] - route["delay"]))
    return min(len(route["pts"]) - 1, route["i"] + moved)


def play_from(i):
    """Replay the saved route from point i."""
    global proc
    stop_holder()
    start = datetime.datetime(2000, 1, 1)
    body = "".join(
        f'<trkpt lat="{a:.7f}" lon="{b:.7f}"><time>{(start + datetime.timedelta(seconds=n)).isoformat()}Z</time></trkpt>'
        for n, (a, b) in enumerate(route["pts"][i:]))
    gpx = os.path.join(HOME, "route.gpx")
    with open(gpx, "w") as f:
        f.write('<?xml version="1.0"?><gpx version="1.1" creator="LocationChanger" '
                f'xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>{body}</trkseg></trk></gpx>')
    log.clear()
    proc = subprocess.Popen(
        cmd("developer", "dvt", "simulate-location", "play", gpx, "--userspace"),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, "PYTHONUNBUFFERED": "1"})
    reader = threading.Thread(target=read_output, args=(proc,), daemon=True)
    reader.start()
    route.update(i=i, t0=time.monotonic())
    time.sleep(min(route["delay"] + 1, 15))
    if proc.poll() is not None:
        reader.join(2)
        route["t0"] = None
        return False, "".join(log).strip()[-900:] or "The route stopped without a message."
    return True, "Moving. Keep the cable in and this app open."


def set_location(lat, lon):
    global proc
    stop_holder()
    began = time.monotonic()
    log.clear()
    proc = subprocess.Popen(
        cmd("developer", "dvt", "simulate-location", "set", "--userspace", "--", str(lat), str(lon)),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, "PYTHONUNBUFFERED": "1"})
    reader = threading.Thread(target=read_output, args=(proc,), daemon=True)
    reader.start()
    for _ in range(120):  # up to 60 s
        text = "".join(log)
        if "ENTER" in text:
            route["delay"] = time.monotonic() - began
            return True, "Location changed. Keep the cable in and this app open."
        if proc.poll() is not None:
            reader.join(2)
            return False, "".join(log).strip()[-900:] or "The tool stopped without a message."
        time.sleep(0.5)
    return True, "Sent, but not confirmed. Check Maps on your iPhone."


def action(name, data):
    if name == "prepare":
        ok, out = run("amfi", "enable-developer-mode")
        if not ok:
            run("amfi", "reveal-developer-mode")
            return False, ("Turn on Developer Mode on the iPhone (Settings > Privacy & Security), "
                           "restart it, then press Prepare again.\n\n" + out)
        ok, out = run("mounter", "auto-mount")
        if not ok and "already" not in out.lower():
            return False, out
        return True, "iPhone is ready. Tap the map, then press Change location."
    if name == "wifi":
        ok, out = run("lockdown", "wifi-connections", "on", timeout=60)
        return ok, "Wi-Fi is on. Keep both on the same network, then you can unplug." if ok else out
    if name == "quit":
        route.update(pts=[], i=0, t0=None)
        stop_holder()
        threading.Timer(0.5, server.shutdown).start()
        return True, "Elsewhere has quit. You can close this tab."
    if name == "set":
        lat, lon = float(data["lat"]), float(data["lon"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return False, "That point is off the map."
        route["t0"] = None
        return set_location(lat, lon)
    if name == "play":
        route.update(pts=build_route(data["line"], float(data["kmh"]), data.get("repeat")), i=0, t0=None)
        ok, out = set_location(*route["pts"][0])  # checks the connection and times it
        return play_from(0) if ok else (ok, out)
    if name == "pause":
        if route["t0"] is None:
            return False, "No route is moving."
        route["i"], route["t0"] = position(), None
        ok, out = set_location(*route["pts"][route["i"]])
        return ok, "Paused here." if ok else out
    if name == "resume":
        if not route["pts"] or route["t0"] is not None:
            return False, "Nothing to resume."
        return play_from(route["i"])
    if name == "reset":
        route.update(pts=[], i=0, t0=None)
        stop_holder()
        ok, out = run("developer", "dvt", "simulate-location", "clear", "--userspace", timeout=60)
        return ok, "Back to your real location." if ok else out + "\nRestarting the iPhone also resets it."
    return False, "Unknown action."


PAGE = r"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Elsewhere</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl.css">
<script src="https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@maplibre/maplibre-gl-leaflet@0.0.22/leaflet-maplibre-gl.js"></script>
<style>
:root{--bg:rgba(250,250,252,.82);--fill:rgba(120,120,128,.14);--text:#1d1d1f;--sub:#6e6e73;--blue:#007aff;--seg:#fff}
@media(prefers-color-scheme:dark){:root{--bg:rgba(30,30,32,.82);--fill:rgba(120,120,128,.28);--text:#f5f5f7;--sub:#a1a1a6;--blue:#0a84ff;--seg:#636366}}
*{box-sizing:border-box}body{margin:0;font:14px -apple-system,BlinkMacSystemFont,sans-serif;color:var(--text)}
#map{position:fixed;inset:0}
#panel{position:fixed;z-index:1000;top:16px;left:16px;width:320px;max-height:calc(100vh - 32px);overflow:auto;padding:16px;
 display:flex;flex-direction:column;gap:12px;background:var(--bg);backdrop-filter:saturate(180%) blur(24px);-webkit-backdrop-filter:saturate(180%) blur(24px);
 border-radius:22px;box-shadow:0 12px 40px rgba(0,0,0,.2)}
h1{margin:0;font-size:22px;letter-spacing:-.02em}
button,input,select{font:inherit;color:inherit;border:0;border-radius:12px;background:var(--fill);padding:10px 12px}
button{cursor:pointer;font-weight:500}button:disabled{opacity:.4}
.primary{background:var(--blue);color:#fff;font-weight:600;padding:13px}
.row{display:flex;gap:8px}.row>*{flex:1;min-width:0}
.col{display:flex;flex-direction:column;gap:10px}[hidden]{display:none!important}
.seg{display:flex;padding:2px;gap:2px;background:var(--fill);border-radius:11px}
.seg button{flex:1;background:none;padding:6px 2px;border-radius:9px;font-size:13px}
.seg button.on{background:var(--seg);box-shadow:0 1px 4px rgba(0,0,0,.18)}
label.sw{display:flex;justify-content:space-between;align-items:center}
.sw input{appearance:none;-webkit-appearance:none;width:44px;height:26px;border-radius:13px;padding:0;position:relative;cursor:pointer;transition:.2s}
.sw input:after{content:"";position:absolute;width:22px;height:22px;top:2px;left:2px;border-radius:50%;background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.3);transition:.2s}
.sw input:checked{background:#34c759}.sw input:checked:after{left:20px}
.sub{color:var(--sub);font-size:13px}
#msg{background:var(--fill);border-radius:12px;padding:10px 12px;font-size:13px;white-space:pre-wrap;max-height:18vh;overflow:auto}
#results{gap:4px;max-height:40vh;overflow:auto}#results button{text-align:left;flex:0 0 auto}#results small{display:block;color:var(--sub);font-weight:400}
details summary{cursor:pointer;color:var(--blue);font-size:13px}details .col{margin-top:10px}
</style>
<div id="panel">
<h1>Elsewhere</h1>
<input id="q" type="search" placeholder="Search, or paste a Google Maps link" autocomplete="off">
<div id="results" class="col" hidden></div>
<div class="seg" id="tabs"><button class="on" data-v="spot">Spot</button><button data-v="route">Route</button></div>
<div class="col" id="spot">
 <div class="sub">Tap the map to choose a spot.</div>
 <button class="primary" id="go">Move here</button>
 <div class="row"><select id="saved"></select><button id="save" style="flex:0 0 auto">Save</button></div>
</div>
<div class="col" id="route" hidden>
 <div class="sub">Tap the map to add points, start first.</div>
 <div class="seg" id="speed"><button class="on" data-v="5">Walk</button><button data-v="15">Bike</button><button data-v="40">Drive</button><button data-v="90">Highway</button></div>
 <input id="kmh" type="number" min="1" max="1000" placeholder="Custom speed (km/h)">
 <label class="sw">Follow roads<input type="checkbox" id="roads" checked></label>
 <label class="sw">Back and forth<input type="checkbox" id="rep"></label>
 <button class="primary" id="play">Start route</button>
 <div class="row"><button id="pause">Pause</button><button id="resume">Resume</button></div>
 <div class="row"><button id="undo">Undo point</button><button id="clear">Clear</button></div>
</div>
<button id="reset">Back to real location</button>
<div id="msg">Plug in your iPhone, unlock it and tap Trust.</div>
<details><summary>iPhone setup</summary><div class="col">
 <button id="prep">Prepare iPhone</button><button id="wifi">Turn on Wi-Fi (cable needed once)</button><button id="quit">Quit Elsewhere</button></div></details>
</div>
<div id="map"></div>
<script>
const $=id=>document.getElementById(id);
const map=L.map('map',{zoomControl:false}).setView([13.7563,100.5018],13);
L.control.zoom({position:'topright'}).addTo(map);
const streets=window.maplibregl&&L.maplibreGL
 ?L.maplibreGL({style:'https://tiles.openfreemap.org/styles/liberty',attribution:'OpenFreeMap &copy; OpenMapTiles &copy; OpenStreetMap'}).addTo(map)
 :L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; OpenStreetMap'}).addTo(map);
const satellite=L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,attribution:'Tiles &copy; Esri'});
L.control.layers({'Streets':streets,'Satellite':satellite}).addTo(map);
let mode='spot',speed=5,pin,me,points=[];
const line=L.polyline([],{weight:5}).addTo(map);
const say=t=>$('msg').textContent=t;
function seg(id,fn){$(id).onclick=e=>{const b=e.target.closest('button');if(!b)return;[...$(id).children].forEach(c=>c.classList.toggle('on',c===b));fn(b.dataset.v)}}
seg('tabs',v=>{mode=v;$('spot').hidden=v!=='spot';$('route').hidden=v!=='route'});
seg('speed',v=>{speed=+v;$('kmh').value=''});
function pick(ll){pin?pin.setLatLng(ll):pin=L.marker(ll).addTo(map);say('Selected '+ll.lat.toFixed(5)+', '+ll.lng.toFixed(5))}
function draw(){line.setLatLngs(points);say(points.length+' route point(s)')}
map.on('click',e=>{const ll=e.latlng.wrap();if(mode==='route'){points.push(ll);draw()}else pick(ll)});
// Coordinates, or the ones inside a full Google Maps link (the place itself first, then the view).
function coords(v){const n='(-?\\d+(?:\\.\\d+)?)';let t=v;try{t=decodeURIComponent(v)}catch(x){}
 const m=t.match(new RegExp('!3d'+n+'!4d'+n))||t.match(new RegExp('[?&](?:q|query|ll|destination)='+n+',\\s*'+n))||t.match(new RegExp('@'+n+','+n))||t.match(new RegExp('^\\s*'+n+'\\s*,\\s*'+n+'\\s*$'));
 if(!m||Math.abs(+m[1])>90||Math.abs(+m[2])>180)return null;return L.latLng(+m[1],+m[2])}
function hide(){$('results').hidden=true;$('results').replaceChildren()}
function choose(ll,name){hide();map.setView(ll,17);if(mode==='route'){points.push(ll);draw()}else{pick(ll);if(name)say('Selected '+name+'\n'+ll.lat.toFixed(6)+', '+ll.lng.toFixed(6))}}
let timer,asked=0;
async function search(v){const id=++asked,c=map.getCenter();
 try{const r=await(await fetch('https://photon.komoot.io/api/?limit=6&lat='+c.lat+'&lon='+c.lng+'&q='+encodeURIComponent(v))).json();
  if(id!==asked)return;hide();
  if(!r.features.length){say('No places found. Try pasting a Google Maps link.');return}
  for(const f of r.features){const p=f.properties,[lon,lat]=f.geometry.coordinates,name=p.name||[p.housenumber,p.street].filter(Boolean).join(' ')||v;
   const b=document.createElement('button'),sm=document.createElement('small');b.textContent=name;
   sm.textContent=[p.street,p.district,p.city,p.country].filter(Boolean).join(', ');b.append(sm);
   b.onclick=()=>choose(L.latLng(lat,lon),name);$('results').append(b)}
  $('results').hidden=false}catch(x){if(id===asked)say('Search failed. Try again.')}}
$('q').oninput=()=>{clearTimeout(timer);asked++;const v=$('q').value.trim();
 const ll=coords(v);if(ll){choose(ll);return}
 if(/^https?:/i.test(v)){hide();say('That link has no coordinates. Open it, then copy the full link from the address bar.');return}
 if(v.length<3){hide();return}
 timer=setTimeout(()=>search(v),400)};
$('q').onkeydown=e=>{if(e.key!=='Enter')return;const first=$('results').querySelector('button');if(first)first.click();else if($('q').value.trim())$('q').oninput()};
async function send(name,data){const bs=document.querySelectorAll('button');bs.forEach(b=>b.disabled=true);
 say('Working… connecting can take a minute.');
 try{const r=await(await fetch('/'+name,{method:'POST',headers:{'X-App':'1'},body:JSON.stringify(data||{})})).json();say(r.message)}
 catch(e){say('Elsewhere is not running. Open the app again.')}
 bs.forEach(b=>b.disabled=false)}
['prep:prepare','wifi:wifi','reset:reset','pause:pause','resume:resume','quit:quit'].forEach(x=>{const[i,n]=x.split(':');$(i).onclick=()=>send(n)});
$('go').onclick=()=>{if(!pin){say('Tap the map first.');return}const p=pin.getLatLng();send('set',{lat:p.lat,lon:p.lng})};
$('undo').onclick=()=>{points.pop();draw()};$('clear').onclick=()=>{points=[];draw()};
$('play').onclick=async()=>{if(points.length<2){say('Tap at least two points on the map.');return}
 let path=points;
 if($('roads').checked){try{const u='https://router.project-osrm.org/route/v1/driving/'+points.map(p=>p.lng+','+p.lat).join(';')+'?overview=full&geometries=geojson';
   const r=await(await fetch(u)).json();path=r.routes[0].geometry.coordinates.map(c=>L.latLng(c[1],c[0]));line.setLatLngs(path)}
  catch(e){say('No road route found. Turn off Follow roads.');return}}
 send('play',{line:path.map(p=>[p.lat,p.lng]),kmh:+($('kmh').value||speed),repeat:$('rep').checked})};
let spots=[];try{spots=JSON.parse(localStorage.spots||'[]')}catch(e){}
function list(){$('saved').replaceChildren(new Option('Saved spots',''),...spots.map((s,i)=>new Option(s.n,i)))}list();
$('save').onclick=()=>{if(!pin){say('Tap a spot first.');return}const n=prompt('Name this spot');if(!n)return;const p=pin.getLatLng();spots.push({n,lat:p.lat,lng:p.lng});try{localStorage.spots=JSON.stringify(spots)}catch(e){}list()};
$('saved').onchange=()=>{const s=spots[$('saved').value];if(s){const ll=L.latLng(s.lat,s.lng);map.setView(ll,16);pick(ll)}};
setInterval(async()=>{try{const s=await(await fetch('/status')).json();
 if(!s.at){if(me){me.remove();me=null}return}
 me?me.setLatLng(s.at):me=L.circleMarker(s.at,{radius:8,color:'#fff',weight:3,fillColor:'#007aff',fillOpacity:1}).addTo(map);
 me.bindTooltip('about '+Math.round(100*s.done/Math.max(1,s.total))+'% of route')}catch(e){}},1000);
</script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def local(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def reply(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        if self.path == "/status":
            pts, i = route["pts"], position() if route["pts"] else 0
            info = {"at": pts[i], "done": i, "total": len(pts) - 1} if pts else {}
            return self.reply(json.dumps(info).encode(), "application/json")
        self.reply(PAGE.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        # The custom header stops other websites from controlling the app.
        if not self.local() or self.headers.get("X-App") != "1":
            return self.send_error(403)
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
            with lock:
                ok, msg = action(self.path.strip("/"), data)
        except Exception as e:
            ok, msg = False, str(e)
        self.reply(json.dumps({"ok": ok, "message": msg}).encode(), "application/json")


if __name__ == "__main__":
    setup()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://localhost:{PORT}"
    print("Open", url, "- press Control+C here to quit.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_holder()
