"""Ringside test suite: drives the real app in headless Chromium with a fake K.O. II.

The fake device replaces Web MIDI: everything the app sends is recorded with
its timestamp (window.__sent), and window.__in([...]) delivers MIDI bytes to
the app as if they came from the K.O. II.

Setup (once):
    pip install playwright && python3 -m playwright install chromium
Run (from the repo root):
    python3 tests/test_ringside.py            # all tests
    python3 tests/test_ringside.py timing     # tests whose name contains "timing"
"""
import asyncio, json, os, socket, subprocess, sys, time, traceback
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixture.pak"

FAKE_MIDI = """
window.__sent=[];
const inp={name:'EP-133 K.O. II',_h:null,set onmidimessage(f){this._h=f},get onmidimessage(){return this._h}};
const out={name:'EP-133 K.O. II',send(d,t){window.__sent.push([Array.from(d),t||performance.now()])}};
window.__in=b=>{if(inp._h)inp._h({data:new Uint8Array(b)})};
navigator.requestMIDIAccess=async()=>({inputs:new Map([['i',inp]]),outputs:new Map([['o',out]]),onstatechange:null});
"""


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class App:
    """One fresh browser context (empty storage) with the fake K.O. II."""
    def __init__(self, browser, url, pre=None):
        self.browser, self.url, self.pre, self.errors = browser, url, pre, []

    async def __aenter__(self):
        self.ctx = await self.browser.new_context(viewport={"width": 390, "height": 844})
        await self.ctx.add_init_script(FAKE_MIDI)
        if self.pre:
            await self.ctx.add_init_script(self.pre)
        self.pg = await self.ctx.new_page()
        self.pg.on("pageerror", lambda e: self.errors.append(str(e)))
        await self.pg.goto(self.url)
        await self.pg.wait_for_timeout(300)
        return self

    async def __aexit__(self, *a):
        assert not self.errors, f"page errors: {self.errors}"
        await self.ctx.close()

    async def connect(self):
        await self.pg.click("#conn"); await self.pg.wait_for_timeout(150)

    async def saved(self):
        """Current project and settings as saved in localStorage."""
        await self.pg.wait_for_timeout(400)
        return await self.pg.evaluate("""(()=>{const m=JSON.parse(localStorage.getItem('ringside.v2'));
            return {m,p:JSON.parse(localStorage.getItem('ringside.v2.p.'+m.S.cur))}})()""")

    async def note_ons(self):
        """[[channel (1-16), note, ms after the first note-on], ...]"""
        return await self.pg.evaluate("""(()=>{const on=__sent.filter(m=>(m[0][0]&0xF0)==0x90&&m[0][2]>0).sort((a,b)=>a[1]-b[1]);
            if(!on.length)return[];const t0=on[0][1];return on.map(m=>[(m[0][0]&15)+1,m[0][1],Math.round((m[1]-t0)*10)/10])})()""")


def seeded(project):
    """Init script that installs one project before the app loads (first load only)."""
    return ("if(!localStorage.getItem('ringside.v2')){const P=" + json.dumps(project) +
            ";P.id='ptest';localStorage.setItem('ringside.v2',JSON.stringify({S:{cur:'ptest'},list:[{id:'ptest',name:P.name}]}));"
            "localStorage.setItem('ringside.v2.p.ptest',JSON.stringify(P))}")


def grp(pats=None, ch=None):
    return {"pats": pats or {}, "ch": ch or [0] * 12, "names": [""] * 12}


# ---------------------------------------------------------------- tests

async def test_fresh_start_demo(b, url):
    async with App(b, url) as a:
        st = await a.saved()
        assert st["p"]["name"] == "Demo beat"
        assert len(st["p"]["groups"][0]["pats"]["1"]["ev"]) == 13


async def test_v1_migration(b, url):
    v1 = {"S": {"bpm": 95, "swing": 10, "drumCh": 1, "keysCh": [2, 3], "chain": [0, 1, 0], "chainOn": True, "slot": 1}, "bank": []}
    for i in range(8):
        d = [[[0] * 64 for _ in range(12)] for _ in range(4)]
        if i == 0: d[0][3][0] = 110; d[3][9][4] = 90
        if i == 1: d[1][5][20] = 100
        v1["bank"].append({"len": 32 if i == 1 else 16, "d": d, "k": [[{"s": 0, "p": 48, "l": 2, "v": 100}], []] if i == 0 else [[], []]})
    pre = "localStorage.getItem('ringside.v2')||localStorage.setItem('ringside.v1'," + json.dumps(json.dumps(v1)) + ")"
    async with App(b, url, pre) as a:
        P = (await a.saved())["p"]
        assert P["bpm"] == 95 and P["swing"] == 10 and len(P["scenes"]) == 8
        assert P["song"] == [0, 1, 0] and P["songOn"] and P["sc"] == 1
        assert P["groups"][1]["pats"]["2"] == {"bars": 2, "ev": [[480, 5, 60, 100, 24]], "auto": []}
        D = P["groups"][3]
        assert D["ch"][10] == 2 and D["ch"][11] == 3, "Keys tracks move to free group D pads with their channels"
        assert [0, 10, 48, 100, 48] in D["pats"]["1"]["ev"]
        assert await a.pg.evaluate("!!localStorage.getItem('ringside.v1')"), "v1 data must be left in place"


async def test_playback_timing(b, url):
    proj = {"name": "T", "bpm": 120, "swing": 0, "groups": [
        grp({"1": {"bars": 1, "ev": [[0, 3, 60, 100, 24], [30, 4, 60, 100, 24], [400, 5, 60, 100, 24]]}}),  # tick 400 is past the end
        grp({"1": {"bars": 2, "ev": [[384, 0, 60, 100, 24]]}}),
        grp({"1": {"bars": 1, "ev": [[96, 9, 64, 90, 48]]}}, ch=[0] * 9 + [5, 0, 0]),
        grp()], "scenes": [{"p": [1, 1, 1, 0], "ts": [4, 4]}], "sc": 0, "song": [], "songOn": False}
    async with App(b, url, seeded(proj)) as a:
        await a.connect(); await a.pg.evaluate("__sent.length=0")
        await a.pg.click("#play"); await a.pg.wait_for_timeout(4300); await a.pg.click("#play")
        on = await a.note_ons()
        def has(ch, n, ms): return any(x[0] == ch and x[1] == n and abs(x[2] - ms) < 1 for x in on)
        assert has(1, 39, 0), "group A pad 1 on the downbeat"
        assert has(1, 40, 156.2), "off-grid note keeps its exact tick (step 1 + 6 ticks = 156.25 ms)"
        assert has(5, 64, 500), "pitched note goes out on the pad's own channel"
        assert has(1, 48, 2000), "group B's 2-bar pattern plays its bar-2 note"
        assert has(1, 39, 2000), "group A's 1-bar pattern loops inside the 2-bar scene"
        assert not any(x[1] == 41 for x in on), "notes past a pattern's end stay silent"


async def test_import_backup(b, url):
    subprocess.run([sys.executable, str(ROOT / "tests" / "make_fixture.py")], check=True, capture_output=True)
    async with App(b, url) as a:
        await a.pg.click("#gear"); await a.pg.set_input_files("#pakFile", str(FIXTURE)); await a.pg.wait_for_timeout(1500)
        listing = await a.pg.inner_text("#impList")
        assert "firmware 2.0.5" in listing and "Project 1 · 140 BPM" in listing
        assert await a.pg.is_checked('#impList input[data-i="0"]') and not await a.pg.is_checked('#impList input[data-i="1"]'), "only projects with notes are pre-ticked"
        await a.pg.click("#impGo"); await a.pg.wait_for_timeout(500)
        P = (await a.saved())["p"]
        A = P["groups"][0]
        assert P["bpm"] == 140
        assert A["pats"]["1"]["bars"] == 2
        assert sorted(A["pats"]["1"]["ev"]) == sorted([[0, 0, 60, 100, 24], [30, 3, 60, 100, 24], [384, 1, 60, 127, 24], [96, 9, 67, 100, 48]]), "pad numbering p10/p07/p11/p01 -> lanes 0/3/1/9"
        assert len(A["pats"]["1"]["auto"]) == 1, "fader automation is kept"
        assert A["names"][0] == "test kick" and A["names"][3] == "test snare"
        assert [s["p"] for s in P["scenes"]] == [[1, 0, 0, 0], [0, 0, 0, 0], [1, 2, 0, 0]], "scene slots keep K.O. II numbering; byte 3 is not a count"
        assert P["scenes"][2]["ts"] == [6, 4] and P["song"] == [0, 2, 0]
        strip = await a.pg.evaluate("[...document.querySelectorAll('#scenes button[data-i]')].map(b=>b.textContent)")
        assert strip == ["1", "3"], "empty scene slots are hidden"
        await a.pg.click('#scenes button[data-i="2"]'); await a.pg.click('#tabs button[data-t="1"]')
        assert "1 note sits past the end" in await a.pg.text_content("#hint")


async def test_recording(b, url):
    async with App(b, url) as a:
        await a.connect()
        await a.pg.click('#tabs button[data-t="1"]')
        await a.pg.click("#rec"); await a.pg.wait_for_timeout(150)
        assert "wait" in await a.pg.get_attribute("#rec", "class"), "first-hit mode waits"
        await a.pg.evaluate("__in([0x90,50,100])"); await a.pg.wait_for_timeout(380)
        await a.pg.evaluate("__in([0x80,50,0]);__in([0x90,52,90])"); await a.pg.wait_for_timeout(60); await a.pg.evaluate("__in([0x80,52,0])")
        ev = (await a.saved())["p"]["groups"][1]["pats"]["1"]["ev"]
        assert ev[0][:4] == [0, 2, 60, 100], "first hit lands on step 1"
        assert ev[1][:4] == [72, 4, 60, 90], "next hit quantised to step 4"
        # piano roll: K.O. II keys-mode notes land on the chosen pad with pitch
        await a.pg.click("#play")                            # stop (ends the first take)
        await a.pg.click("#mode"); await a.pg.select_option("#padSel", "6"); await a.pg.select_option("#rmode", "now")
        await a.pg.click("#rec"); await a.pg.wait_for_timeout(250)
        await a.pg.evaluate("__in([0x90,67,100])"); await a.pg.wait_for_timeout(260); await a.pg.evaluate("__in([0x80,67,0])")
        await a.pg.click("#play")
        ev = (await a.saved())["p"]["groups"][1]["pats"]["1"]["ev"]
        assert any(e[1] == 6 and e[2] == 67 for e in ev), "pitched note recorded on pad 4"


async def test_count_in_and_replace(b, url):
    async with App(b, url) as a:
        await a.connect()
        await a.pg.click('#tabs button[data-t="1"]'); await a.pg.select_option("#rmode", "count1")
        await a.pg.click("#rec"); await a.pg.wait_for_timeout(700)
        await a.pg.evaluate("__in([0x90,55,100])")          # during the count: ignored
        await a.pg.wait_for_timeout(1700)
        await a.pg.evaluate("__in([0x90,57,100])")          # after the count
        await a.pg.click("#play")
        ev = (await a.saved())["p"]["groups"][1]["pats"]["1"]["ev"]
        assert not any(e[1] == 7 for e in ev) and any(e[1] == 9 for e in ev)
    async with App(b, url) as a:
        await a.connect()
        await a.pg.select_option("#rmode", "now"); await a.pg.click("#odub")
        await a.pg.click("#rec"); await a.pg.wait_for_timeout(1200)
        await a.pg.evaluate("__in([0x90,37,100])"); await a.pg.wait_for_timeout(1300); await a.pg.click("#play")
        ev = (await a.saved())["p"]["groups"][0]["pats"]["1"]["ev"]
        assert [e[1] for e in ev] == [1], "Replace cleared the demo beat but kept the new hit"


async def test_editing(b, url):
    async with App(b, url) as a:
        c = a.pg.locator('.c[data-l="0"][data-s="2"]')
        await c.click(); ev = (await a.saved())["p"]["groups"][0]["pats"]["1"]["ev"]
        assert [48, 0, 60, 100, 24] in ev
        await c.click(); ev = (await a.saved())["p"]["groups"][0]["pats"]["1"]["ev"]
        assert not any(e[1] == 0 for e in ev)
        await a.pg.click("#bDbl"); A1 = (await a.saved())["p"]["groups"][0]["pats"]["1"]
        assert A1["bars"] == 2 and len(A1["ev"]) == 26
        await a.pg.click("#scAdd"); P = (await a.saved())["p"]
        assert P["sc"] == 1 and P["scenes"][1]["p"][0] == 2 and "2" in P["groups"][0]["pats"], "new scene gets copies (commit)"
        await a.pg.click("#pNext"); assert "Pattern 03" in await a.pg.text_content("#pNum")
        await a.pg.click("#undo"); assert "Pattern 02" in await a.pg.text_content("#pNum")


async def test_backup_round_trip(b, url):
    async with App(b, url) as a:
        await a.pg.click("#gear"); await a.pg.click("#cpy"); await a.pg.wait_for_timeout(200)
        dumped = await a.pg.input_value("#paste") or await a.pg.evaluate("navigator.clipboard.readText()")
        assert len(json.loads(dumped)["projects"]) == 1
        await a.pg.fill("#paste", dumped); await a.pg.click("#load")
        assert len((await a.saved())["m"]["list"]) == 2, "loading a backup adds projects"


async def test_idle_clock(b, url):
    async with App(b, url) as a:
        await a.connect(); await a.pg.click("#gear"); await a.pg.select_option("#sync", "out")
        await a.pg.wait_for_timeout(400)
        assert await a.pg.evaluate("__sent.filter(m=>m[0][0]==0xF8).length") == 0, "no clock while stopped unless enabled"
        await a.pg.check("#idle"); await a.pg.click("#shx"); await a.pg.wait_for_timeout(600)
        await a.pg.click("#play"); await a.pg.wait_for_timeout(600); await a.pg.click("#play"); await a.pg.wait_for_timeout(300)
        r = await a.pg.evaluate("""(()=>{const s=__sent.slice().sort((a,b)=>a[1]-b[1]);const fa=s.find(m=>m[0][0]==0xFA);
            const t=s.filter(m=>m[0][0]==0xF8).map(m=>m[1]);const iv=t.slice(1).map((x,i)=>x-t[i]);
            return {min:Math.min(...iv),max:Math.max(...iv),off:t.find(x=>x>=fa[1])-fa[1]}})()""")
        assert abs(r["min"] - 20.83) < 0.05 and abs(r["max"] - 20.83) < 0.05, f"clock must stay even: {r}"
        assert abs(r["off"]) < 0.01, "Start lands on the running clock's grid"


async def test_offline(b, url):
    ctx = await b.new_context(); pg = await ctx.new_page()
    await pg.goto(url); await pg.evaluate("navigator.serviceWorker.ready.then(()=>1)"); await pg.wait_for_timeout(800)
    await ctx.set_offline(True)
    await pg.reload(); assert await pg.title() == "Ringside sequencer"
    await pg.goto(url + "guide.html"); assert await pg.title() == "Ringside guide"
    await ctx.close()


# ---------------------------------------------------------------- runner

async def main(filter_):
    port = int(os.environ.get("RINGSIDE_PORT") or free_port())
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port)], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    url = f"http://localhost:{port}/"
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and (not filter_ or filter_ in n)]
    failed = 0
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch()
            for name, fn in tests:
                t0 = time.time()
                try:
                    await fn(b, url); print(f"PASS {name} ({time.time()-t0:.1f}s)")
                except Exception as e:
                    failed += 1; where = traceback.extract_tb(e.__traceback__)[-1]
                    print(f"FAIL {name} (line {where.lineno}: {where.line}): {e!r}")
            await b.close()
    finally:
        srv.terminate()
    print(f"\n{len(tests)-failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")) else 0)
