#!/usr/bin/env python3
"""Location Changer: pick a spot on a map and send it to an iPhone over USB."""
import datetime, json, math, os, subprocess, sys, threading, time, venv, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.expanduser("~/.location-changer")
PY = os.path.join(HOME, "venv", "bin", "python")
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


PAGE = """<!doctype html><meta charset="utf-8"><title>Location Changer</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl.css">
<script src="https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@maplibre/maplibre-gl-leaflet@0.0.22/leaflet-maplibre-gl.js"></script>
<style>
body{margin:0;font:14px -apple-system,BlinkMacSystemFont,sans-serif;color:#1d1d1f}
#map{position:fixed;inset:0}
#panel{position:fixed;z-index:1000;top:14px;left:14px;width:340px;max-height:calc(100vh - 56px);overflow:auto;padding:8px;
 background:rgba(255,255,255,.86);backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);border-radius:18px;box-shadow:0 10px 35px rgba(0,0,0,.18)}
.row{display:flex;gap:8px;padding:6px;flex-wrap:wrap;align-items:center}
button,input,select{font:inherit;padding:8px 12px;border-radius:10px;border:0;background:#eeeef0;color:inherit}
button{cursor:pointer}button:hover{filter:brightness(.95)}button:disabled{opacity:.4}
#go,#play{background:#0a7aff;color:#fff;font-weight:600}
#q{flex:1 0 100%;box-sizing:border-box;order:-1}#saved{flex:1;min-width:0}#msg{padding:8px 10px;white-space:pre-wrap;color:#555;max-height:20vh;overflow:auto}
</style>
<div id="panel"><div class="row"><button id="prep">1. Prepare iPhone</button>
<input id="q" placeholder="Search a place or type lat, lon, then press Enter">
<button id="go">2. Change location</button><button id="reset">Reset</button></div>
<div class="row"><button id="mode">Route mode: off</button>
<select id="speed"><option value="5">Walk 5 km/h</option><option value="15">Bike 15 km/h</option><option value="40">Car 40 km/h</option><option value="90">Highway 90 km/h</option></select>
<input id="kmh" type="number" min="1" max="1000" placeholder="km/h" style="width:70px">
<label><input type="checkbox" id="roads"> Follow roads</label><label><input type="checkbox" id="rep"> Back and forth</label>
<button id="play">Start route</button><button id="pause">Pause</button><button id="resume">Resume</button><button id="undo">Undo point</button><button id="clear">Clear route</button></div>
<div class="row"><button id="save">Save spot</button><select id="saved"></select></div>
<div id="msg">Plug in your iPhone, unlock it and tap Trust.</div></div><div id="map"></div>
<script>
const $=id=>document.getElementById(id);
const map=L.map('map',{zoomControl:false}).setView([13.7563,100.5018],13);
L.control.zoom({position:'topright'}).addTo(map);
const streets=window.maplibregl&&L.maplibreGL
 ?L.maplibreGL({style:'https://tiles.openfreemap.org/styles/liberty',attribution:'OpenFreeMap &copy; OpenMapTiles &copy; OpenStreetMap'}).addTo(map)
 :L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; OpenStreetMap'}).addTo(map);
const satellite=L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,attribution:'Tiles &copy; Esri'});
L.control.layers({'Streets':streets,'Satellite':satellite}).addTo(map);
let pin;
function pick(ll){pin?pin.setLatLng(ll):pin=L.marker(ll).addTo(map);$('msg').textContent='Selected '+ll.lat.toFixed(5)+', '+ll.lng.toFixed(5)}
let routing=false,points=[],line=L.polyline([]).addTo(map),me;
map.on('click',e=>{const ll=e.latlng.wrap();if(routing){points.push(ll);draw()}else pick(ll)});
function draw(){line.setLatLngs(points);$('msg').textContent=points.length+' route point(s)'}
$('mode').onclick=()=>{routing=!routing;$('mode').textContent='Route mode: '+(routing?'on':'off')};
$('undo').onclick=()=>{points.pop();draw()};$('clear').onclick=()=>{points=[];draw()};
$('speed').onchange=()=>$('kmh').value='';
$('play').onclick=async()=>{if(points.length<2){$('msg').textContent='Turn Route mode on and tap at least two points.';return}
 let path=points;
 if($('roads').checked){try{const u='https://router.project-osrm.org/route/v1/driving/'+points.map(p=>p.lng+','+p.lat).join(';')+'?overview=full&geometries=geojson';
   const r=await(await fetch(u)).json();path=r.routes[0].geometry.coordinates.map(c=>L.latLng(c[1],c[0]));line.setLatLngs(path)}
  catch(e){$('msg').textContent='Could not find a road route. Untick Follow roads.';return}}
 send('play',{line:path.map(p=>[p.lat,p.lng]),kmh:+($('kmh').value||$('speed').value),repeat:$('rep').checked})};
$('pause').onclick=()=>send('pause');$('resume').onclick=()=>send('resume');
let spots=[];try{spots=JSON.parse(localStorage.spots||'[]')}catch(e){}
function list(){$('saved').replaceChildren(new Option('Saved spots',''),...spots.map((s,i)=>new Option(s.n,i)))}list();
$('save').onclick=()=>{if(!pin){$('msg').textContent='Tap a spot first (Route mode off).';return}const n=prompt('Name this spot');if(!n)return;const p=pin.getLatLng();spots.push({n,lat:p.lat,lng:p.lng});try{localStorage.spots=JSON.stringify(spots)}catch(e){}list()};
$('saved').onchange=()=>{const s=spots[$('saved').value];if(s){const ll=L.latLng(s.lat,s.lng);map.setView(ll,16);pick(ll)}};
setInterval(async()=>{try{const s=await(await fetch('/status')).json();
 if(!s.at){if(me){me.remove();me=null}return}
 me?me.setLatLng(s.at):me=L.circleMarker(s.at,{radius:8}).addTo(map);
 me.bindTooltip('about '+Math.round(100*s.done/Math.max(1,s.total))+'% of route')}catch(e){}},1000);
$('q').onkeydown=async e=>{if(e.key!=='Enter')return;const v=$('q').value.trim();
 const m=v.match(/^(-?[\\d.]+)\\s*,\\s*(-?[\\d.]+)$/);let ll;
 if(m)ll=L.latLng(+m[1],+m[2]);else{const r=await(await fetch('https://nominatim.openstreetmap.org/search?format=json&limit=1&q='+encodeURIComponent(v))).json();
  if(!r.length){$('msg').textContent='Place not found.';return}ll=L.latLng(+r[0].lat,+r[0].lon)}
 map.setView(ll,15);pick(ll)};
async function send(name,data){const bs=document.querySelectorAll('button');bs.forEach(b=>b.disabled=true);
 $('msg').textContent='Working...';
 try{const r=await(await fetch('/'+name,{method:'POST',headers:{'X-App':'1'},body:JSON.stringify(data||{})})).json();$('msg').textContent=r.message}
 catch(e){$('msg').textContent='The app is not running. Start it again in Terminal.'}
 bs.forEach(b=>b.disabled=false)}
$('prep').onclick=()=>send('prepare');$('reset').onclick=()=>send('reset');
$('go').onclick=()=>{if(!pin){$('msg').textContent='Tap the map first.';return}const p=pin.getLatLng();send('set',{lat:p.lat,lon:p.lng})};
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
