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
import base64, asyncio, json, os, socket, subprocess, sys, time, traceback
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
    def __init__(self, browser, url, pre=None, touch=False):
        self.browser, self.url, self.pre, self.touch, self.errors = browser, url, pre, touch, []

    async def __aenter__(self):
        self.ctx = await self.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=self.touch, is_mobile=self.touch)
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
        assert sorted(A["pats"]["1"]["ev"]) == sorted([[0, 0, 60, 100, 24], [30, 3, 36, 100, 24], [384, 1, 60, 127, 24], [96, 9, 67, 100, 48]]), "pad numbering p10/p07/p11/p01 -> lanes 0/3/1/9"
        assert len(A["pats"]["1"]["auto"]) == 1, "fader automation is kept"
        B2 = P["groups"][1]["pats"]["2"]
        assert B2["bars"] == 1 and B2["ev"] == [[0, 4, 60, 100, 24], [96, 5, 62, 90, 12], [800, 4, 60, 100, 24]], f"firmware 2.6.1 pattern: 7-byte notes around a 6-byte fader record: {B2}"
        assert B2["auto"] == [[48, 0, 1, 2, 225, 111]], "2.6.1 fader record kept as it was in the file"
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


# ---------------------------------------------------------------- song arrangement

def pat(bars, *notes):
    """notes: (tick, lane) pairs, played on group pads at normal velocity"""
    return {"bars": bars, "ev": [[t, l, 60, 100, 24] for t, l in notes]}


def song_proj(scenes, song, a_pats, b_pats=None, bpm=240, swing=0):
    return {"name": "Song", "bpm": bpm, "swing": swing, "groups": [grp(a_pats), grp(b_pats or {}), grp(), grp()],
            "scenes": scenes, "sc": 0, "song": song, "songOn": True}


def sc(a, b=0, ts=(4, 4)):
    return {"p": [a, b, 0, 0], "ts": list(ts)}


# four 1-bar scenes; scene k plays group A pattern k+1, one note on lane 3+k (MIDI note 39+k) on the downbeat
FOUR = dict(scenes=[sc(k + 1) for k in range(4)], a_pats={str(k + 1): pat(1, (0, 3 + k)) for k in range(4)})


async def import_fixture(a):
    subprocess.run([sys.executable, str(ROOT / "tests" / "make_fixture.py")], check=True, capture_output=True)
    await a.pg.click("#gear"); await a.pg.set_input_files("#pakFile", str(FIXTURE)); await a.pg.wait_for_timeout(1200)
    await a.pg.click("#impGo"); await a.pg.wait_for_timeout(400)


async def open_arr(a):
    await a.pg.click("#arrBtn"); await a.pg.wait_for_timeout(100)


async def tap_cell(a, c, g):
    """tap a grid cell, then wait out the double-tap window"""
    await a.pg.click(f'.ac[data-c="{c}"][data-g="{g}"]'); await a.pg.wait_for_timeout(420)


async def cells(a, g):
    return await a.pg.evaluate(f"[...document.querySelectorAll('.ac[data-g=\"{g}\"]')].map(e=>e.firstChild.textContent)")


async def hold_drag(a, frm, to):
    """long-press frm (~300 ms), then drag to `to` and let go (mouse pointer)"""
    await a.pg.locator(frm).scroll_into_view_if_needed()
    b1 = await a.pg.locator(frm).bounding_box(); b2 = await a.pg.locator(to).bounding_box()
    await a.pg.mouse.move(b1["x"] + b1["width"] / 2, b1["y"] + b1["height"] / 2); await a.pg.mouse.down()
    await a.pg.wait_for_timeout(400)
    await a.pg.mouse.move(b2["x"] + b2["width"] / 2, b2["y"] + b2["height"] / 2, steps=8); await a.pg.mouse.up()
    await a.pg.wait_for_timeout(100)


async def song_state(a):
    P = (await a.saved())["p"]
    return P["song"], P["scenes"], P


def check_notes(on, expected, upto):
    """every expected (note, ms) is there within 1 ms, and nothing else sounds before `upto` ms"""
    got = sorted((n, t) for _, n, t in on if t < upto)
    for n, t in expected:
        assert any(x == n and abs(y - t) < 1 for x, y in got), f"note {n} at {t} ms missing; got {got}"
    assert len(got) == len(expected), f"expected {sorted(expected)}, got {got}"


async def at(a, t0, sec):
    """wait until `sec` seconds after the wall time t0"""
    await a.pg.wait_for_timeout(max(0, (t0 + sec - time.time()) * 1000))


async def test_arrange_grid_from_fixture(b, url):
    async with App(b, url) as a:
        await import_fixture(a); await open_arr(a)
        heads = await a.pg.evaluate("[...document.querySelectorAll('.ah[data-c]')].map(e=>[e.querySelector('b').textContent,(e.querySelector('.ts')||{}).textContent||'',e.querySelector('small').textContent])")
        assert heads == [["1", "", "S1 · 2b"], ["2", "6/4", "S3 · 2b"], ["3", "", "S1 · 2b"]], heads
        assert await cells(a, 0) == ["1", "1", "1"] and await cells(a, 1) == ["·", "2", "·"]
        ticks = await a.pg.evaluate("[0,1].map(g=>document.querySelectorAll(`.ac[data-c=\"1\"][data-g=\"${g}\"] i`).length)")
        assert ticks == [0, 1], "group B's 1-bar pattern loops once inside the 2-bar 6/4 column"


async def test_arrange_paint_forks_shared_scene(b, url):
    async with App(b, url) as a:
        await import_fixture(a); await open_arr(a)
        await tap_cell(a, 0, 1)                      # scene 1 is used by positions 1 and 3
        song, scenes, P = await song_state(a)
        assert song == [1, 2, 0], "position 1 moves to the lowest free scene slot (2)"
        assert scenes[1] == {"p": [1, 1, 0, 0], "ts": [4, 4]} and scenes[0]["p"] == [1, 0, 0, 0], "position 3 is unchanged"
        assert P["groups"][1]["pats"]["1"] == {"bars": 1, "ev": [], "auto": []}, "painting a number with no pattern creates an empty 1-bar one"
        assert await cells(a, 1) == ["1", "2", "·"]


async def test_arrange_paint_back_reuses_scene(b, url):
    async with App(b, url) as a:
        await import_fixture(a); await open_arr(a)
        await tap_cell(a, 0, 1)
        await tap_cell(a, 0, 1); assert not await a.pg.is_hidden("#pick"), "tapping a filled cell opens the picker"
        await a.pg.click("#pkNone")
        song, scenes, _ = await song_state(a)
        assert song == [0, 2, 0] and len(scenes) == 3, "same content points back at the original scene; no new slot"
        assert scenes[1]["p"] == [1, 1, 0, 0], "scenes are never deleted automatically"


async def test_arrange_paint_single_use_in_place(b, url):
    async with App(b, url) as a:
        await import_fixture(a); await open_arr(a)
        await tap_cell(a, 1, 2)                      # scene 3 is used only by position 2
        song, scenes, P = await song_state(a)
        assert song == [0, 2, 0] and len(scenes) == 3 and scenes[2] == {"p": [1, 2, 1, 0], "ts": [6, 4]}, "edited in place, slot kept"
        assert "1" in P["groups"][2]["pats"]


async def test_arrange_duplicate_move_delete(b, url):
    async with App(b, url, seeded(song_proj(song=[0, 1, 2, 3], **FOUR))) as a:
        await open_arr(a)
        await hold_drag(a, '.ah[data-c="1"]', '.ah[data-c="2"]')
        assert "Positions 2–3 selected" in await a.pg.text_content("#arrInfo")
        await a.pg.click("#selDup"); song, scenes, _ = await song_state(a)
        assert song == [0, 1, 2, 1, 2, 3] and len(scenes) == 4, "duplicate adds positions, not scenes"
        await a.pg.click("#selR"); assert (await song_state(a))[0] == [0, 1, 2, 3, 1, 2]
        await a.pg.click("#selL"); assert (await song_state(a))[0] == [0, 1, 2, 1, 2, 3]
        await a.pg.click("#selDel"); assert (await song_state(a))[0] == [0, 1, 2, 3]
        await a.pg.click("#arrUndo"); assert (await song_state(a))[0] == [0, 1, 2, 1, 2, 3], "each action is one undo step"
        await a.pg.click("#arrAdd"); song, scenes, _ = await song_state(a)
        assert song == [0, 1, 2, 1, 2, 3, 3] and len(scenes) == 4, "+ repeats the last column's scene"


async def test_arrange_gestures(b, url):
    proj = song_proj(scenes=[sc(1), sc(2)], song=[0, 1, 1, 1], a_pats={"1": pat(1, (0, 3)), "2": pat(2, (0, 4))})
    async with App(b, url, seeded(proj)) as a:
        await open_arr(a)
        await hold_drag(a, '.ac[data-c="0"][data-g="0"]', '.ac[data-c="3"][data-g="0"]')
        song, scenes, _ = await song_state(a)
        assert song == [0, 0, 0, 0] and len(scenes) == 2, "drag-fill reuses the identical scene"
        await a.pg.click("#arrUndo"); assert (await song_state(a))[0] == [0, 1, 1, 1], "one drag is one undo step"
        await tap_cell(a, 0, 0); await a.pg.click("#pkCopy")
        song, scenes, P = await song_state(a)
        assert P["groups"][0]["pats"]["3"]["ev"] == P["groups"][0]["pats"]["1"]["ev"] and scenes[0]["p"][0] == 3, "copy as new number"
        await a.pg.dblclick('.ac[data-c="1"][data-g="1"]'); await a.pg.wait_for_timeout(400)
        st = await a.saved()
        assert st["p"]["sc"] == st["p"]["song"][1] and st["m"]["S"]["tr"] == 1, "double-tap opens that scene and group in the editor"


async def test_arrange_limits(b, url):
    async with App(b, url, seeded(song_proj(song=[0] * 98, **FOUR))) as a:
        await open_arr(a)
        await hold_drag(a, '.ah[data-c="0"]', '.ah[data-c="1"]')
        await a.pg.click("#selDup")
        assert len((await song_state(a))[0]) == 98, "no partial insert past 99 positions"
        assert "99 positions" in await a.pg.text_content("#msg")
        await a.pg.click("#arrAdd"); await a.pg.click("#arrAdd")
        assert len((await song_state(a))[0]) == 99
    full = song_proj(scenes=[sc(k + 1) for k in range(99)], song=[0, 0], a_pats={"1": pat(1, (0, 3))})
    async with App(b, url, seeded(full)) as a:
        await open_arr(a)
        await tap_cell(a, 0, 1)
        song, scenes, P = await song_state(a)
        assert song == [0, 0] and len(scenes) == 99 and scenes[0]["p"] == [1, 0, 0, 0] and P["groups"][1]["pats"] == {}, "nothing changes"
        assert "99 scenes" in await a.pg.text_content("#msg")
        assert await a.pg.is_disabled("#arrUndo"), "a refused edit leaves no undo step"


async def test_arrange_song_timing(b, url):
    # 3/4 column (1 bar) then a 4/4 column of 2 bars where group A's 1-bar pattern loops; 240 BPM: a 16th = 62.5 ms, swing 20% = 12.5 ms
    proj = song_proj(scenes=[sc(1, 0, (3, 4)), sc(1, 2)], song=[0, 1], swing=20,
                     a_pats={"1": pat(1, (0, 3), (72, 4), (312, 5))}, b_pats={"2": pat(2, (384, 0), (408, 1))})
    async with App(b, url, seeded(proj)) as a:
        await a.connect(); await a.pg.evaluate("__sent.length=0")
        await a.pg.click("#play"); await a.pg.wait_for_timeout(3300); await a.pg.click("#play")
        check_notes(await a.note_ons(), [
            (39, 0), (40, 200),                          # 3/4 column: step 13 doesn't exist, so note 41 is silent
            (39, 750), (40, 950), (41, 1575),            # 4/4 column, swung odd steps
            (39, 1750), (40, 1950), (41, 2575),          # group A loops in bar 2
            (48, 1750), (49, 1825),                      # group B's bar 2
            (39, 2750), (40, 2950)], 3150)               # the song loops


async def test_arrange_play_from_and_cue(b, url):
    async with App(b, url, seeded(song_proj(song=[0, 1, 2], **FOUR))) as a:
        await a.connect(); await open_arr(a); await a.pg.evaluate("__sent.length=0")
        await a.pg.click('.ah[data-c="1"]'); await a.pg.click("#selPlay"); t0 = time.time()
        await at(a, t0, 1.3)
        await a.pg.click("#selPlay")                 # cue position 2 again while position 3 plays
        assert "cue" in await a.pg.get_attribute('.ah[data-c="1"]', "class")
        await at(a, t0, 4.35); await a.pg.click("#play")
        check_notes(await a.note_ons(), [(40, 0), (41, 1000), (40, 2000), (41, 3000), (39, 4000)], 4300)


async def test_arrange_empty_column(b, url):
    proj = song_proj(scenes=[sc(1), {"p": [0, 0, 0, 0], "ts": [3, 4]}], song=[0, 1, 0], a_pats={"1": pat(1, (0, 3))})
    async with App(b, url, seeded(proj)) as a:
        await a.connect(); await open_arr(a); await a.pg.evaluate("__sent.length=0")
        assert "1b" in await a.pg.text_content('.ah[data-c="1"]')
        await a.pg.click("#play"); await a.pg.wait_for_timeout(2300); await a.pg.click("#play")
        check_notes(await a.note_ons(), [(39, 0), (39, 1750)], 2100)   # one silent 3/4 bar = 750 ms


async def test_arrange_delete_while_playing(b, url):
    async with App(b, url, seeded(song_proj(song=[0, 1, 2, 3], **FOUR))) as a:
        await a.connect(); await open_arr(a); await a.pg.evaluate("__sent.length=0")
        await a.pg.click("#play"); t0 = time.time()
        await at(a, t0, 1.3)                         # position 2 playing: delete an earlier position
        await a.pg.click('.ah[data-c="0"]'); await a.pg.click("#selDel")
        await at(a, t0, 2.3)                         # scene 3 playing: delete the playing position
        await a.pg.click('.ah[data-c="1"]'); await a.pg.click("#selDel")
        assert (await song_state(a))[0] == [1, 3]
        await at(a, t0, 4.35); await a.pg.click("#play")
        check_notes(await a.note_ons(), [(39, 0), (40, 1000), (41, 2000), (42, 3000), (40, 4000)], 4300)


async def test_arrange_missing_pattern(b, url):
    proj = song_proj(scenes=[sc(5, 1)], song=[0], a_pats={}, b_pats={"1": pat(1, (0, 0))})
    async with App(b, url, seeded(proj)) as a:
        await a.connect(); await open_arr(a); await a.pg.evaluate("__sent.length=0")
        assert "miss" in await a.pg.get_attribute('.ac[data-c="0"][data-g="0"]', "class")
        await a.pg.click("#play"); await a.pg.wait_for_timeout(1300); await a.pg.click("#play")
        check_notes(await a.note_ons(), [(48, 0), (48, 1000)], 1200)


async def test_arrange_backup_round_trip(b, url):
    proj = song_proj(scenes=[sc(1), sc(0), sc(2, 1, (3, 4))], song=[0, 2, 0, 2, 2], a_pats=FOUR["a_pats"])
    async with App(b, url, seeded(proj)) as a:
        await a.pg.click("#gear"); await a.pg.click("#cpy"); await a.pg.wait_for_timeout(200)
        dumped = await a.pg.input_value("#paste") or await a.pg.evaluate("navigator.clipboard.readText()")
        await a.pg.fill("#paste", dumped); await a.pg.click("#load")
        song, scenes, _ = await song_state(a)
        assert song == proj["song"] and scenes == proj["scenes"]


async def test_arrange_scene_tap_in_song(b, url):
    async with App(b, url, seeded(song_proj(song=[0, 1], **FOUR))) as a:
        await a.connect(); await a.pg.evaluate("__sent.length=0")
        await a.pg.click("#play"); t0 = time.time()
        await at(a, t0, 0.3); await a.pg.click('#scenes button[data-i="2"]')
        assert "pend" in await a.pg.get_attribute('#scenes button[data-i="2"]', "class")
        await at(a, t0, 3.35); await a.pg.click("#play")
        check_notes(await a.note_ons(), [(39, 0), (41, 1000), (40, 2000), (39, 3000)], 3300)


async def test_arrange_phone_layout(b, url):
    async with App(b, url, seeded(song_proj(song=[k % 4 for k in range(40)], **FOUR))) as a:
        await open_arr(a)
        for _ in range(3):
            r = await a.pg.evaluate("""(()=>{const w=document.getElementById('arw');return{page:document.documentElement.scrollWidth,
                inner:innerWidth,sw:w.scrollWidth,cw:w.clientWidth}})()""")
            assert r["page"] <= r["inner"] and r["sw"] > r["cw"], f"no page scroll, the grid scrolls: {r}"
            await a.pg.click("#arrZoom")
        await a.pg.click('.ah[data-c="0"]')
        tops = await a.pg.evaluate("[...document.querySelectorAll('#selBar button, #arrZoom, #arrUndo, #songClr')].map(e=>[e.parentNode.id||e.parentNode.className,e.offsetTop])")
        rows = {}
        for parent, top in tops: rows.setdefault(parent, set()).add(top)
        assert all(len(v) == 1 for v in rows.values()), f"buttons stay on one line: {tops}"


async def touch_drag(a, x, y, dx, hold=0):
    """one finger through Chrome's real touch input: down, optionally hold, slide dx pixels, lift"""
    cdp = await a.ctx.new_cdp_session(a.pg)
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    if hold: await a.pg.wait_for_timeout(hold)
    for i in range(1, 11):
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + dx * i / 10, "y": y}]})
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    await a.pg.wait_for_timeout(300)


async def test_arrange_touch(b, url):
    async with App(b, url, seeded(song_proj(song=[k % 4 for k in range(40)], **FOUR)), touch=True) as a:
        await open_arr(a)
        c = await a.pg.locator('.ac[data-c="0"][data-g="0"]').bounding_box(); y = c["y"] + c["height"] / 2
        await touch_drag(a, 300, y, -200)
        assert await a.pg.evaluate("arw.scrollLeft") > 100, "a one-finger swipe scrolls the grid inside its box"
        assert await a.pg.evaluate("scrollX") == 0 and (await song_state(a))[0][:4] == [0, 1, 2, 3], "no page scroll, nothing painted"
        await a.pg.evaluate("arw.scrollLeft=0"); await a.pg.wait_for_timeout(100)
        await touch_drag(a, c["x"] + 20, y, 165, hold=450)
        assert await a.pg.evaluate("arw.scrollLeft") == 0, "after a hold, dragging fills instead of scrolling"
        assert (await song_state(a))[0][:5] == [0, 0, 0, 0, 0]
        await a.pg.tap('.ac[data-c="1"][data-g="1"]'); await a.pg.wait_for_timeout(400)
        song, scenes, _ = await song_state(a)
        assert scenes[song[1]]["p"][1] == 1, "a tap on an empty cell paints"


# ---------------------------------------------------------------- your own samples

# logs every sample voice started or stopped by Ringside (nodes it tags with ringPad = group*12 + lane)
SAMPLE_SPY = """
window.__smp=[];window.__cut=[];
const _st=AudioBufferSourceNode.prototype.start,_sp=AudioBufferSourceNode.prototype.stop;
AudioBufferSourceNode.prototype.start=function(w,...r){if(this.ringPad!=null)__smp.push({pad:this.ringPad,when:w,rate:this.playbackRate.value,len:this.buffer.length,off:r[0],dur:r[1],gain:this.__gn&&this.__gn.gain.value});return _st.call(this,w,...r)};
const _cn=AudioBufferSourceNode.prototype.connect;AudioBufferSourceNode.prototype.connect=function(d,...r){this.__gn=d;return _cn.call(this,d,...r)};
AudioBufferSourceNode.prototype.stop=function(w){if(this.ringPad!=null)__cut.push({pad:this.ringPad,when:w});return _sp.call(this,w)};
"""
STORED = """new Promise(r=>{const q=indexedDB.open('ringside.sounds',1);q.onupgradeneeded=()=>q.result.createObjectStore('wav');
  q.onsuccess=()=>{const g=q.result.transaction('wav').objectStore('wav').getAllKeys();g.onsuccess=()=>r(g.result)}})"""


async def import_with_sounds(a):
    subprocess.run([sys.executable, str(ROOT / "tests" / "make_fixture.py")], check=True, capture_output=True)
    await a.pg.click("#gear"); await a.pg.set_input_files("#pakFile", str(FIXTURE)); await a.pg.wait_for_timeout(800)
    assert await a.pg.is_checked("#impSnd"), "loading the sounds is ticked by default"
    await a.pg.click("#impGo"); await a.pg.wait_for_timeout(800)


async def snd_info(a):
    await a.pg.click("#gear"); t = await a.pg.text_content("#sndInfo"); await a.pg.click("#shx"); return t


async def test_sounds_import(b, url):
    async with App(b, url) as a:
        await import_with_sounds(a)
        m = await a.pg.text_content("#msg")
        assert "Loaded 2 sounds" in m and "1 pad uses a sound that wasn’t in there" in m and "Could not read: 004 empty.wav" in m, m
        P = (await a.saved())["p"]
        A, B = P["groups"][0], P["groups"][1]
        assert A["slots"] == [1, 0, 5, 2, 4, 0, 0, 0, 0, 2, 0, 0] and B["slots"][3] == 2, "slots stored per pad (lanes, not pNN)"
        assert A["snd"][0].startswith("001|test kick|") and A["snd"][3] == A["snd"][9] == B["snd"][3] and A["snd"][3].startswith("002|test snare|")
        assert A["snd"][4] == "" and A["padRaw"][0], "unreadable file keeps the built-in sound; raw pad record kept"
        keys = sorted(await a.pg.evaluate(STORED))
        assert [k.split("|")[0] for k in keys] == ["001", "002"], f"only used, readable sounds are stored: {keys}"
        assert "4 of 6 pads loaded" in await snd_info(a)
        dots = await a.pg.evaluate("[...document.querySelectorAll('.ed .lb.smp')].map(e=>+e.dataset.l).sort((x,y)=>x-y)")
        assert dots == [0, 3, 9], "a dot marks pads with a real sample"


async def test_sounds_reads_only_what_it_needs(b, url):
    spy = """window.__read=[];const _ab=Blob.prototype.arrayBuffer,_sm=Blob.prototype.stream;
      Blob.prototype.arrayBuffer=function(){__read.push(this.size);return _ab.call(this)};
      Blob.prototype.stream=function(){__read.push(this.size);return _sm.call(this)};"""
    async with App(b, url, spy) as a:
        await import_with_sounds(a)
        size = FIXTURE.stat().st_size
        reads = await a.pg.evaluate("__read")
        assert max(reads) < 70000 and sum(reads) < size / 2, f"the backup is read in slices, never whole, and the unused 185 KB sample is skipped: {size} {reads}"


async def test_sounds_playback(b, url):
    async with App(b, url, SAMPLE_SPY) as a:
        await import_with_sounds(a); await a.connect()
        await a.pg.evaluate("__sent.length=0;__smp.length=0")
        await a.pg.click("#play"); await a.pg.wait_for_timeout(2000); await a.pg.click("#play")
        on = [x for x in await a.note_ons() if x[2] < 1900]   # bar 2 starts at 1714 ms (140 BPM)
        smp = await a.pg.evaluate("__smp")
        assert [x["pad"] for x in smp] == [0, 3, 9], f"pads with samples play them: {smp}"
        midi = {36: 0, 39: 3, 45: 9}                  # group A notes of lanes 0, 3 and 9
        t_midi = {midi[n]: t for _, n, t in on if n in midi}
        w0 = smp[0]["when"]
        for x in smp:
            assert abs((x["when"] - w0) * 1000 - t_midi[x["pad"]]) < 1, f"sample in time with MIDI: {x} {t_midi}"
        assert abs(smp[2]["rate"] - 2 ** (7 / 12)) < 1e-4 and smp[0]["rate"] == 1, "pitched note (+7) plays the sample faster"
        assert smp[0]["off"] == 0 and abs(smp[0]["dur"] - 2343 / 46875) < 1e-4, f"2.6.1 pad (start 0, end = frame count) plays the whole sample: {smp[0]}"
        assert smp[1]["rate"] == 1, "a pad with root note 36 plays its recorded note 36 at the sample's own pitch"
        assert any(n == 37 for _, n, _ in on), "pads without samples still play (built-in sound)"


async def test_sounds_retrigger_and_voice_cap(b, url):
    names = ["test kick"] * 12
    groups = [{"pats": {"1": {"bars": 1, "ev": [[0, l, 60, 100, 24] for l in range(12)] + ([[24, 11, 60, 100, 24]] if g == 3 else [])}},
               "ch": [0] * 12, "names": names} for g in range(4)]
    proj = {"name": "Old", "bpm": 120, "swing": 0, "groups": groups, "scenes": [{"p": [1, 1, 1, 1], "ts": [4, 4]}], "sc": 0, "song": [], "songOn": False}
    tmp = Path(subprocess.run(["mktemp", "-d"], capture_output=True, text=True).stdout.strip())
    sys.path.insert(0, str(ROOT / "tests")); import make_fixture
    (tmp / "KO2" / "sounds").mkdir(parents=True)
    (tmp / "KO2" / "sounds" / "001 test kick.wav").write_bytes(make_fixture.wav(16, secs=0.5, extra=True))   # still sounding at the next hit
    (tmp / "KO2" / "sounds" / "002 test snare.wav").write_bytes(make_fixture.wav(24))
    (tmp / "KO2" / "notes.txt").write_text("not a sound")
    async with App(b, url, seeded(proj) + SAMPLE_SPY) as a:
        await a.pg.click("#gear"); await a.pg.click("#sndLoad")
        assert await a.pg.is_visible("#sndDirBtn")
        await a.pg.set_input_files("#sndDir", str(tmp / "KO2")); await a.pg.wait_for_timeout(800)
        assert "Loaded 1 sound for this project" in await a.pg.text_content("#msg"), "pads saved without slots match by name"
        assert "48 of 48 pads loaded" in await a.pg.text_content("#sndInfo")
        await a.pg.click("#shx"); await a.connect(); await a.pg.evaluate("__smp.length=0;__cut.length=0")
        await a.pg.click("#play"); await a.pg.wait_for_timeout(300); await a.pg.click("#play")
        smp, cut = await a.pg.evaluate("__smp"), await a.pg.evaluate("__cut")
        first = [x for x in smp if abs(x["when"] - smp[0]["when"]) < 1e-6]
        assert len(first) == 48, sorted(set(round(x["when"],6) for x in smp))
        stolen = sorted(x["pad"] for x in cut if abs(x["when"] - (smp[0]["when"] + .006)) < 1e-6)
        assert stolen == list(range(24)), f"48 hits at once: the 24 oldest voices are stolen: {stolen}"
        re = [x for x in smp if x["pad"] == 47]
        assert len(re) == 2 and any(c["pad"] == 47 and abs(c["when"] - (re[1]["when"] + .006)) < 1e-6 for c in cut), "a new hit cuts the same pad's last voice"


async def test_sounds_whole_sample_forms(b, url):
    """firmware 2.6.1 writes start 0 / end = frame count, 2.0.5 writes FFFFFFFF; an end of 0 is treated as the whole sample, never silence"""
    sys.path.insert(0, str(ROOT / "tests")); import make_fixture
    rec = lambda **k: base64.b64encode(make_fixture.pad_record(1, **k)).decode()
    raw = [rec(start=0, end=23437), rec(start=0xFFFFFFFF, end=0xFFFFFFFF), rec(start=0, end=0)] + [""] * 9
    A = {"pats": {"1": {"bars": 1, "ev": []}}, "ch": [0] * 12, "names": [""] * 12,
         "slots": [1] * 3 + [0] * 9, "snd": [""] * 12, "padRaw": raw}
    proj = {"name": "Forms", "bpm": 120, "swing": 0, "groups": [A, {}, {}, {}], "scenes": [{"p": [1, 0, 0, 0], "ts": [4, 4]}], "sc": 0, "song": [], "songOn": False}
    tmp = Path(subprocess.run(["mktemp", "-d"], capture_output=True, text=True).stdout.strip())
    (tmp / "001 test kick.wav").write_bytes(make_fixture.wav(16, secs=0.5))   # 23437 frames
    async with App(b, url, seeded(proj) + SAMPLE_SPY) as a:
        await a.pg.click("#gear"); await a.pg.click("#sndLoad"); await a.pg.set_input_files("#sndDir", str(tmp)); await a.pg.wait_for_timeout(800)
        await a.pg.click("#shx"); await a.connect()
        await a.pg.click("#play"); await a.pg.click("#play")
        await a.pg.evaluate("__smp.length=0;const t=performance.now()+150;for(let l=0;l<3;l++)padNote(0,l,60,100,t+l*5,100)")
        smp = await a.pg.evaluate("__smp")
        assert len(smp) == 3, smp
        for x in smp:
            assert x["off"] == 0 and x["dur"] > 0.49, f"pad {x['pad']}: the whole sample plays, not silence: {x}"


async def test_sounds_pad_settings(b, url):
    """the pad record's root note, trim, volume, pitch and play mode shape phone playback and the editor"""
    sys.path.insert(0, str(ROOT / "tests")); import make_fixture
    rec = lambda **k: base64.b64encode(make_fixture.pad_record(1, **k)).decode()
    raw = [rec(root=36), rec(start=4688, end=9375, vol=50), rec(mode=1), rec(mode=2), rec(tune=-2)] + [""] * 7
    A = {"pats": {"1": {"bars": 1, "ev": []}}, "ch": [0] * 12, "names": [""] * 12,
         "slots": [1] * 5 + [0] * 7, "snd": [""] * 12, "padRaw": raw}
    proj = {"name": "Pads", "bpm": 120, "swing": 0, "groups": [A, {}, {}, {}], "scenes": [{"p": [1, 0, 0, 0], "ts": [4, 4]}], "sc": 0, "song": [], "songOn": False}
    tmp = Path(subprocess.run(["mktemp", "-d"], capture_output=True, text=True).stdout.strip())
    (tmp / "001 test kick.wav").write_bytes(make_fixture.wav(16, secs=0.5))
    async with App(b, url, seeded(proj) + SAMPLE_SPY) as a:
        await a.pg.click("#gear"); await a.pg.click("#sndLoad"); await a.pg.set_input_files("#sndDir", str(tmp)); await a.pg.wait_for_timeout(800)
        assert "5 of 5 pads loaded" in await a.pg.text_content("#sndInfo")
        await a.pg.click("#shx"); await a.connect()
        await a.pg.click("#play"); await a.pg.click("#play")            # starts the phone's audio
        await a.pg.evaluate("""__smp.length=0;__cut.length=0;const t=performance.now()+150;
            padNote(0,0,36,100,t,100);padNote(0,0,48,100,t+10,100);padNote(0,1,60,100,t,100);
            padNote(0,2,60,100,t,200);padNote(0,2,64,100,t,200);padNote(0,2,60,100,t+50,200);
            padNote(0,3,60,100,t,300);padNote(0,3,62,100,t+20,300);padNote(0,4,60,100,t,100)""")
        smp, cut = await a.pg.evaluate("__smp"), await a.pg.evaluate("__cut")
        by = lambda p: [x for x in smp if x["pad"] == p]
        cuts = lambda p: [c["when"] for c in cut if c["pad"] == p]
        assert [x["rate"] for x in by(0)] == [1, 2], "root 36: note 36 is the sample's own pitch, 48 is an octave up"
        t1 = by(1)[0]
        assert abs(t1["off"] - 0.1) < 1e-4 and abs(t1["dur"] - 0.1) < 1e-4, f"trim start/end (frames of the 46875 Hz file): {t1}"
        assert abs(t1["gain"] - .8 * 100 / 127 * .5) < 1e-6, "pad volume 50 halves the level"
        assert by(0)[0]["dur"] > 0.49 and not cuts(1), "whole sample when untrimmed; one-shot is not stopped by its note length"
        k = by(2); T = k[0]["when"]
        assert len(k) == 3 and k[0]["when"] == k[1]["when"], "key mode: a chord sounds"
        assert any(abs(c - (k[2]["when"] + .006)) < 1e-6 for c in cuts(2)), "key mode: the same note again cuts the first one"
        assert any(abs(c - (T + .2 + .041)) < 1e-6 for c in cuts(2)), f"key mode: the other note stops at its length with a short fade: {cuts(2)} {T}"
        l = by(3)
        assert any(abs(c - (l[1]["when"] + .006)) < 1e-6 for c in cuts(3)), "legato: one voice per pad, a new note cuts the last"
        assert abs(by(4)[0]["rate"] - 2 ** (-2 / 12)) < 1e-6, "pad pitch -2 lowers the sample"
        # editor: new steps and incoming pad hits use the root; root notes aren't marked as pitched
        await a.pg.click('.ed .c[data-l="0"][data-s="5"]')
        ev = (await a.saved())["p"]["groups"][0]["pats"]["1"]["ev"]
        assert [e[2] for e in ev if e[1] == 0] == [36], f"a new step on a root-36 pad stores note 36: {ev}"
        assert " pt" not in await a.pg.get_attribute('.ed .c[data-l="0"][data-s="5"]', "class"), "a root note isn't shown as pitched"
        assert await a.pg.evaluate("route(1,36)") == {"g": 0, "lane": 0, "n": 36}, "a hit from the K.O. II records the pad's root"
        await a.pg.click("#mode"); await a.pg.select_option("#padSel", "0")
        assert await a.pg.evaluate("document.querySelector('.ed .lb.rt').dataset.p") == "36", "the piano roll marks the pad's root"
        await a.pg.click("#mode")
        # pads view: a key-mode pad stops when the finger lifts
        await a.pg.click("#view"); await a.pg.evaluate("__cut.length=0")
        btn = a.pg.locator('#pads .pad[data-l="2"]')
        await btn.dispatch_event("pointerdown", {"pointerId": 7, "bubbles": True}); await a.pg.wait_for_timeout(300)
        assert await a.pg.evaluate("__smp.filter(x=>x.pad===2).length") == 4 and not await a.pg.evaluate("__cut.filter(c=>c.pad===2).length"), "held: keeps sounding"
        await btn.dispatch_event("pointerup", {"pointerId": 7, "bubbles": True}); await a.pg.wait_for_timeout(50)
        assert await a.pg.evaluate("__cut.filter(c=>c.pad===2).length") == 1, "released: it fades out"


async def test_sounds_persist_and_forget(b, url):
    async with App(b, url) as a:
        await import_with_sounds(a)
        await a.pg.reload(); await a.pg.wait_for_timeout(800)
        assert "4 of 6 pads loaded" in await snd_info(a), "sounds come back from the phone's storage after a restart"
        await a.pg.click("#gear"); await a.pg.click("#sndForget"); await a.pg.wait_for_timeout(500)
        assert await a.pg.evaluate(STORED) == [], "Forget deletes sounds no other project uses"
        assert "none loaded" in await a.pg.text_content("#sndInfo")
        assert (await a.saved())["p"]["groups"][0]["slots"][0] == 1, "slots stay, so sounds can be loaded again"


async def test_sounds_load_from_backup_for_open_project(b, url):
    spy = "BaseAudioContext.prototype.decodeAudioData=function(){return Promise.reject(new DOMException('no','EncodingError'))};"
    async with App(b, url, spy) as a:
        subprocess.run([sys.executable, str(ROOT / "tests" / "make_fixture.py")], check=True, capture_output=True)
        await a.pg.click("#gear"); await a.pg.set_input_files("#pakFile", str(FIXTURE)); await a.pg.wait_for_timeout(800)
        await a.pg.uncheck("#impSnd"); await a.pg.click("#impGo"); await a.pg.wait_for_timeout(500)
        assert "none loaded for these 6 pads" in await snd_info(a)
        await a.pg.click("#gear"); await a.pg.click("#sndLoad"); await a.pg.set_input_files("#sndPak", str(FIXTURE)); await a.pg.wait_for_timeout(800)
        assert "4 of 6 pads loaded" in await a.pg.text_content("#sndInfo"), "Ringside's own WAV reader decodes 16-bit (extra chunk) and 24-bit files"


async def test_sounds_backup_has_no_audio(b, url):
    async with App(b, url) as a:
        await import_with_sounds(a)
        await a.pg.click("#gear"); await a.pg.click("#cpy"); await a.pg.wait_for_timeout(200)
        dumped = await a.pg.input_value("#paste") or await a.pg.evaluate("navigator.clipboard.readText()")
        j = json.loads(dumped)
        assert len(dumped) < 30000 and "RIFF" not in dumped and "UklGR" not in dumped, "no audio in JSON backups"
        await a.pg.fill("#paste", dumped); await a.pg.click("#load"); await a.pg.wait_for_timeout(400)
        ko = await a.pg.evaluate("""JSON.parse(localStorage.getItem('ringside.v2')).list.filter(x=>x.name.startsWith('K.O. II P1'))
            .map(x=>JSON.parse(localStorage.getItem('ringside.v2.p.'+x.id)).groups[0])""")
        assert len(ko) == 2, "the restored copy sits next to the original"
        assert ko[1]["slots"] == [1, 0, 5, 2, 4, 0, 0, 0, 0, 2, 0, 0] and ko[1]["snd"] == ko[0]["snd"] and ko[1]["padRaw"] == ko[0]["padRaw"]


async def test_sounds_setup_layout(b, url):
    async with App(b, url) as a:
        await a.pg.click("#gear"); await a.pg.click("#sndLoad")
        r = await a.pg.evaluate("""(()=>{const t=id=>document.getElementById(id).getBoundingClientRect().top;
            return{page:document.documentElement.scrollWidth,inner:innerWidth,sheet:document.querySelector('.sh').scrollWidth<=document.querySelector('.sh').clientWidth,
            row1:t('sndLoad')===t('sndForget'),row2:t('sndPakBtn')===t('sndDirBtn')}})()""")
        assert r["page"] <= r["inner"] and r["sheet"] and r["row1"] and r["row2"], r
        await a.pg.click("#sndLoad"); assert await a.pg.is_hidden("#sndDirBtn")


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
