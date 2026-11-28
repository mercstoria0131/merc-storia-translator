"""把指定的故事匯出成可離線播放的 HTML 播放器資料。

output/
  index.html, player.html, player/   (前端，由 tools/player_src 複製)
  assets/bg/*.jpg  assets/chara/*.webp  assets/bgm/*.mp3  assets/se/*.mp3  assets/ui/*.png
  data/<storyId>.js                  (每話腳本，JS 包裝，file:// 也能載入)
  data/catalog.js                    (章節目錄)

用法：python build_player.py [--files] <storyId|chapter:<id>> ...
（預設只產生劇本資料，背景／立繪／聲音／影片由伺服器播放時即時解碼；加 --files 才把素材也匯出成檔案）
"""
import json
import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from game_data import GameData  # noqa: E402
import merc_format as mf  # noqa: E402

OUT = os.path.join(ROOT, "output")
JA_DIR = os.path.join(ROOT, "data", "ja")
ZH_DIR = os.path.join(ROOT, "work", "zh")
GLOSSARY = os.path.join(ROOT, "work", "glossary.json")

# 立繪圖集格位（各類立繪的身體框大小與表情格位置）
ACTRESS_LAYOUT = {
    "Default": {"body": [2, 2, 700, 788], "face": 150, "slots": {}},
    "Navi": {"body": [2, 2, 400, 500], "face": 200, "slots": {}},
}
_order = ["喜", "喜d", "怒", "怒d", "哀", "哀d", "驚", "驚d", "呆", "照", "眠", "真剣"]
for i, e in enumerate(_order):
    ACTRESS_LAYOUT["Default"]["slots"][e] = [702 + 153 * (i % 2), 153 * (i // 2)]
for i, e in enumerate(["固有1", "固有2", "固有3", "固有4"]):
    ACTRESS_LAYOUT["Default"]["slots"][e] = [153 * i, 790]
_navi = {"喜": (0, 0), "喜d": (1, 0), "怒": (0, 1), "怒d": (1, 1), "哀": (0, 2), "哀d": (1, 2),
         "驚": (0, 3), "驚d": (1, 3), "呆": (2, 0), "照": (2, 1), "眠": (2, 2), "真剣": (2, 3)}
for e, (c, r) in _navi.items():
    ACTRESS_LAYOUT["Navi"]["slots"][e] = [415 + 203 * c, 2 + 203 * r]
for i, e in enumerate(["固有1", "固有2", "固有3", "固有4"]):
    ACTRESS_LAYOUT["Navi"]["slots"][e] = [2 + 203 * (i % 2), 618 + 203 * (i // 2)]
# Scout：整張 Unit/LargeNoStage 圖當身體（匯出時已縮成 700×788），沒有表情格
ACTRESS_LAYOUT["Scout"] = {"body": [0, 0, 700, 788], "face": 150, "slots": {}}
# 表情臉疊上去的位置：劇本的 facePosition 是從圖集的哪一點算起（逐張比對表情格與身體的臉得到）。
# Default 從圖集左上角 (0,0) 算起，比身體框 (2,2) 少 2 px；Navi 從身體框算起
ACTRESS_LAYOUT["Default"]["fo"] = [0, 0]
ACTRESS_LAYOUT["Navi"]["fo"] = [2, 2]
ACTRESS_LAYOUT["Scout"]["fo"] = [0, 0]


# 活動故事的分類（數值＝章節的 eventStoryFilter，順序與遊戲的下拉清單相同）
EVENT_FILTERS = [(1, "王国"), (2, "妖精の国"), (3, "機械の国"), (4, "和の国"), (5, "空の国"), (6, "西部の国"),
                 (7, "エレキの国"), (8, "魔法の国"), (9, "恐竜の国"), (10, "砂漠の国"), (11, "死者の国"),
                 (12, "少数民族の国"), (13, "動物の国"), (14, "常夏の国"), (15, "植物の国"), (16, "科学の国"),
                 (17, "お菓子の国"), (19, "雪の国"), (32, "小篇"), (37, "特別篇"), (38, "外伝"), (50, "幻憶"),
                 (90, "コラボ"), (99, "その他")]

# 選單的角色卡片：104×148；用 --files 匯出成檔案時合併成每張 120 個（10 欄 × 12 列）的大圖
UNIT_W, UNIT_H, UNIT_COLS, UNIT_SHEET = 104, 148, 10, 120


class Builder:
    def __init__(self, game=None, log=print, media="memory"):
        """media="memory"（預設）：背景、立繪、BGM、音效、影片不匯出到硬碟，只在劇本資料記下需要哪些素材（pre），
        播放時由伺服器即時解碼（translator/media.py）；media="files"：照舊全部匯出成檔案（可離線複製到別處）。"""
        self.g = game or GameData()
        self.log = log
        self.media = media
        self.lock = threading.Lock()
        self.done = set()
        for d in (("bg", "chara", "bgm", "se", "ui", "movie") if media == "files" else ("ui",)):
            os.makedirs(os.path.join(OUT, "assets", d), exist_ok=True)
        os.makedirs(os.path.join(OUT, "data"), exist_ok=True)
        self.missing = []

    # ---------------------------------------------------------- frontend
    def install_frontend(self):
        src = os.path.join(HERE, "player_src")
        for name in os.listdir(src):
            s = os.path.join(src, name)
            d = os.path.join(OUT, name)
            if os.path.isdir(s):
                shutil.copytree(s, d, dirs_exist_ok=True)
            elif not name.startswith("._"):
                shutil.copy2(s, d)
        ui = os.path.join(OUT, "assets", "ui")
        if not os.path.exists(os.path.join(ui, "bg_message_fs.png")):
            self.g.export_story_ui(ui)
        with open(os.path.join(OUT, "data", "layout.js"), "w", encoding="utf-8") as f:
            f.write("window.ACTRESS_LAYOUT=" + json.dumps(ACTRESS_LAYOUT, ensure_ascii=False) + ";\n")

    def install_menu_assets(self, menu, workers=6):
        """故事選單（index.html）的素材。按鈕、外框等介面圖片產生到 output/assets/menu（和 assets/ui 一樣）；
        角色卡片、活動標題圖、載入漫畫預設由伺服器即時產生、只放在記憶體（translator/media.py），
        只有 --files 時才匯出成檔案（角色卡片合併成幾張大圖 units_<n>.webp，每張 UNIT_SHEET 個，UNIT_COLS 欄）。"""
        d = os.path.join(OUT, "assets", "menu")
        if not os.path.exists(os.path.join(d, "sprites.css")) or \
                os.path.getmtime(os.path.join(d, "sprites.css")) < os.path.getmtime(os.path.join(HERE, "game_data.py")):
            self.g.export_menu_ui(d)
        if self.media != "files":
            return
        jobs = []
        for sub, items, ext, fn in (
                ("event", sorted({c["img"] for c in menu["chapters"] if c["img"]}), "jpg", self.g.export_event_title),
                ("comic", [c["id"] for c in menu["comics"]], "webp", self.g.export_loading_comic)):
            sd = os.path.join(d, sub)
            os.makedirs(sd, exist_ok=True)
            have = set(os.listdir(sd))
            jobs += [(fn, i, os.path.join(sd, "%d.%s" % (i, ext))) for i in items if "%d.%s" % (i, ext) not in have]
        ids = [u["id"] for u in menu["units"]]
        manifest = os.path.join(d, "units.json")
        try:
            with open(manifest, encoding="utf-8") as f:
                sheets_ok = json.load(f) == ids
        except (OSError, ValueError):
            sheets_ok = False
        if not jobs and sheets_ok:
            return
        self.log("匯出故事選單的圖片（只有第一次需要，約一分鐘）…")

        def one(j):
            fn, i, path = j
            try:
                if not fn(i, path + ".part"):
                    self.missing.append("menu:%s" % os.path.basename(path))
                else:
                    os.replace(path + ".part", path)
            except Exception as e:  # noqa: BLE001
                self.missing.append("menu:%s" % os.path.basename(path))
                self.log("  選單圖片匯出失敗 %s: %s" % (os.path.basename(path), e))

        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(one, jobs))
            if not sheets_ok:
                from PIL import Image
                cards = list(ex.map(self.g.unit_card, ids))
                for n in range(0, len(ids), UNIT_SHEET):
                    part = cards[n:n + UNIT_SHEET]
                    sheet = Image.new("RGBA", (UNIT_COLS * UNIT_W, -(-len(part) // UNIT_COLS) * UNIT_H), (0, 0, 0, 0))
                    for k, im in enumerate(part):
                        if im is None:
                            self.missing.append("menu:unit %d" % ids[n + k])
                            continue
                        sheet.paste(im, ((k % UNIT_COLS) * UNIT_W, (k // UNIT_COLS) * UNIT_H))
                    path = os.path.join(d, "units_%d.webp" % (n // UNIT_SHEET))
                    sheet.save(path + ".part", "WEBP", quality=90, method=4)
                    os.replace(path + ".part", path)
                with open(manifest, "w", encoding="utf-8") as f:
                    json.dump(ids, f)

    # ---------------------------------------------------------- assets
    def _once(self, key, fn):
        with self.lock:
            if key in self.done:
                return
            self.done.add(key)
        try:
            if not fn():
                self.missing.append(key)
        except Exception as e:  # noqa: BLE001
            self.missing.append(key)
            self.log("  素材匯出失敗 %s: %s" % (key, e))

    def asset_bg(self, name):
        p = os.path.join(OUT, "assets", "bg", name + ".jpg")
        if not os.path.exists(p):
            self._once("bg:" + name, lambda: self.g.export_background(name, p))

    def asset_unit(self, uid):
        p = os.path.join(OUT, "assets", "chara", "u%d.webp" % uid)
        if not os.path.exists(p):
            self._once("unit:%d" % uid, lambda: self.g.export_unit_actress(uid, p))

    def asset_chara(self, tid):
        p = os.path.join(OUT, "assets", "chara", "%d.webp" % tid)
        if not os.path.exists(p):
            self._once("chara:%d" % tid, lambda: self.g.export_actress(tid, p))

    def asset_movie(self, name):
        p = os.path.join(OUT, "assets", "movie", name)
        if not os.path.exists(p):
            self.log("  解出影片 %s（檔案較大，需要一點時間）" % name)
            self._once("movie:" + name, lambda: self.g.export_movie(name, p))

    def asset_timeline(self, name):
        """Timeline 演出（tools/timeline.py）→ assets/timeline/<名稱>/tl.js；回傳需要的音效與 BGM。"""
        d = os.path.join(OUT, "assets", "timeline", name)
        meta = os.path.join(d, "meta.json")
        if not os.path.exists(os.path.join(d, "tl.js")) or not os.path.exists(meta):
            def run():
                from timeline import export_timeline
                self.log("  匯出 Timeline 演出 %s" % name)
                _data, warn = export_timeline(self.g, name, d)
                return True
            self._once("timeline:" + name, run)
        try:
            with open(meta, encoding="utf-8") as f:
                return json.load(f)
        except OSError:
            return {"se": [], "bgm": []}

    def asset_common_texture(self, name):
        """劇本的 CommonTexture（Common/<名稱>.png）→ assets/ct/<檔名>.png。"""
        p = os.path.join(OUT, "assets", "ct", name.split("/")[-1] + ".png")
        if os.path.exists(p):
            return

        def run():
            import UnityPy
            path = self.g.bundle_path("Common", "Assets/ExternalResources/Common/%s.png" % name)
            if not path:
                self.log("  ! 找不到圖片 %s" % name)
                return False
            for o in UnityPy.load(path).objects:
                if o.type.name == "Texture2D":
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    o.read().image.save(p)
                    return True
            return False
        self._once("ct:" + name, run)

    def asset_prefab(self, name):
        """劇本的 RawPrefab 粒子特效（tools/timeline.py export_prefab）→ assets/prefab/<名稱>/tl.js。"""
        d = os.path.join(OUT, "assets", "prefab", name)
        js = os.path.join(d, "tl.js")
        if not os.path.exists(js) or os.path.getmtime(js) < os.path.getmtime(os.path.join(HERE, "timeline.py")):
            def run():
                from timeline import export_prefab
                self.log("  匯出粒子特效 %s" % name)
                _data, warn = export_prefab(self.g, name, d)
                for w in warn:
                    self.log("    ! " + w)
                return True
            self._once("prefab:" + name, run)

    def asset_ss(self, name):
        """SpriteStudio 特效（tools/spritestudio.py）→ assets/ss/<名稱>/ss.js＋tex0.png。"""
        d = os.path.join(OUT, "assets", "ss", name)
        js = os.path.join(d, "ss.js")
        # 抄錄的文字或匯出器更新過就重新匯出
        src = max(os.path.getmtime(os.path.join(HERE, f)) for f in ("spritestudio.py", "spritestudio_texts.json"))
        if not os.path.exists(js) or os.path.getmtime(js) < src:
            def run():
                from spritestudio import export_effect
                self.log("  匯出 SpriteStudio 特效 %s" % name)
                _data, warn = export_effect(self.g, name, d)
                for w in warn:
                    self.log("    ! " + w)
                return True
            self._once("ss:" + name, run)

    def asset_sound(self, kind, name):
        p = os.path.join(OUT, "assets", kind, name + ".mp3")
        if not os.path.exists(p):
            self._once(kind + ":" + name, lambda: self.g.export_sound(name, p))

    # ---------------------------------------------------------- story
    def compile_story(self, sid, meta, zh, glossary_names):
        ja = json.load(open(os.path.join(JA_DIR, "%d.json" % sid), encoding="utf-8"))
        pos_table = self.g.master()["actressPosition"]
        zh_lines = (zh or {}).get("lines", {})
        need_bg, need_tex, need_bgm, need_se, need_movie, need_unit = set(), set(), set(), set(), set(), set()
        need_tl, need_raw, need_ct = set(), set(), set()
        tl_tr = {}       # 演出名稱 → 全部譯文（跨場景共用）
        need_ss, ss_tr = set(), {}   # SpriteStudio 特效名稱；特效名稱 → 圖上台詞的譯文
        from game_data import movie_texts
        movie_cues = movie_texts()   # 影片名稱 → 台詞（時間、位置）
        scenes = []
        for i, s in enumerate(ja["scenes"]):
            bg = self.g.background_key(s["background"], s["timezone"])
            if bg:
                need_bg.add(bg)
            # sp：名字牌顯示的名字（displayName）；spk：原本的角色 key，用來決定名字牌靠哪個角色
            sc = {"bg": bg, "text": s["text"] or "", "sp": mf.scene_speakers(s), "spk": s["speakers"] or [],
                  "win": s["windowType"], "size": s["textSize"], "fx": s["effect"]}
            z = zh_lines.get(str(i))
            if z:
                sc["text_zh"] = z.get("text", "")
            sc["sp_zh"] = [glossary_names.get(x, x) for x in sc["sp"]]
            if s["bgm"]:
                b = s["bgm"]
                sc["bgm"] = {"name": b["name"], "mute": b["mute"], "fi": b["fadeIn"], "fo": b["fadeOut"]}
                if b["name"]:
                    need_bgm.add(b["name"])
            ses = []
            for x in s["soundEffects"] or []:
                if x["name"]:
                    need_se.add(x["name"])
                ses.append({"name": x["name"], "type": x["type"], "n": x["playTimes"],
                            "iv": x["interval"], "delay": x["delay"], "fi": x["fadeIn"], "fo": x["fadeOut"]})
            if ses:
                sc["se"] = ses
            ep = s["effectParam"] or {}
            if s["effect"] != "None":
                sc["ep"] = {k: ep.get(k) for k in ("fadeOut", "fadeIn", "fadeWait", "color", "duration",
                                                   "delay", "move", "scrollStartDelay", "movieAssetName")}
            if s["effect"] == "Heal":
                need_ss.add("effect_iyashi")      # 癒術效果（StoryHealEffectView）播放的 SpriteStudio 特效
            if s["effect"] == "Movie" and ep.get("movieAssetName"):
                need_movie.add(ep["movieAssetName"])
            if s["textAnimation"]:
                sc["ta"] = s["textAnimation"]
            # 背景特效：模糊／明暗／懷舊色／縮放移動，數值沿用到下次指定
            be = s.get("backgroundEffect")
            if be:
                sc["be"] = {k: be[k] for k in ("z", "autoSkip", "blur", "bright", "sepia", "animation")
                            if be.get(k) is not None and be.get(k) is not False}
            if s["forceShowAllText"]:
                sc["all"] = True
            # 特效名稱（assetsKeys 與 assetParams 一一對應）：由 SpriteStudio 播放器重現的特效不再用 CSS 近似
            ak, ap = s["assetsKeys"] or [], s.get("assetParams") or []
            from timeline import RAW_PREFABS
            if len(ak) == len(ap):
                import spritestudio
                ak = [k for k, a in zip(ak, ap)
                      if not (a.get("assetType") == "EffectSpriteStudio"
                              and spritestudio.supported(a.get("assetName"), a.get("animationName")))
                      and not (a.get("assetType") == "RawPrefab" and a.get("assetName") in RAW_PREFABS)
                      and a.get("assetType") != "CommonTexture"]
            # RawPrefab 粒子特效：位置、縮放；深度（position.z）大於 0 畫在角色後面
            raw = [{"name": a["assetName"], "pos": (a.get("position") or [0, 0, 0])[:2],
                    "sc": (a.get("scale") or [1, 1])[:2], "z": (a.get("position") or [0, 0, 0])[2]}
                   for a in ap if a.get("assetType") == "RawPrefab" and a.get("assetName") in RAW_PREFABS]
            if raw:
                sc["raw"] = raw
                need_raw.update(r["name"] for r in raw)
            # CommonTexture：一張圖片（例如插入的特寫）；scale 是顯示大小（單位），position 是中心，z > 0 畫在角色後面
            ct = [{"name": a["assetName"].split("/")[-1], "pos": (a.get("position") or [0, 0, 0])[:2],
                   "sc": (a.get("scale") or [1, 1])[:2], "z": ((a.get("position") or []) + [0, 0, 0])[2]}
                  for a in ap if a.get("assetType") == "CommonTexture" and a.get("assetName")]
            if ct:
                sc["ct"] = ct
                for a in ap:
                    if a.get("assetType") == "CommonTexture" and a.get("assetName"):
                        need_ct.add(a["assetName"])
            keys = [k for k in ak if k]
            if keys:
                sc["fxa"] = keys
            chars = {}
            for slot in ("left", "center", "right"):
                c = s[slot]
                if not c or not c["textureId"]:
                    continue
                scout = c["type"] == "Scout"      # 夥伴角色：圖在 Unit 類別，不是 Story/StoryActress
                # 劇本資料偶有標成 Default、但 StoryActress 沒有這張圖、只有同編號夥伴全身圖的情形
                # （3303 的シユエン，textureId 1661；同一角色在 2581 標為 Scout）：改用夥伴全身圖
                if not scout and not self.g.has("Story", "Assets/ExternalResources/Story/StoryActress/%d.png" % c["textureId"]) \
                        and self.g.has("Unit", "Assets/ExternalResources/Unit/LargeNoStage/%d.png" % c["textureId"]):
                    scout = True
                if scout:
                    need_unit.add(c["textureId"])
                else:
                    need_tex.add(c["textureId"])
                if c["faceTextureId"] and not scout:
                    need_tex.add(c["faceTextureId"])
                # 臉的位置表只對應 StoryActress；Scout 沒有表情格，感情圖示放在頭部附近
                fp = [290, 170, 0] if scout else pos_table.get(c["textureId"], {}).get("face", [0, 0, 0])
                ap = c["appearance"] or {}
                chars[slot] = {"tex": "u%d" % c["textureId"] if scout else c["textureId"],
                               "ftex": 0 if scout else (c["faceTextureId"] or 0),
                               "type": c["type"], "key": c["key"], "expr": c["expression"],
                               "emo": c["emotion"], "on": c["active"], "fp": fp[:2],
                               "off": c["offset"][:2], "sc": c["scale"][:2],
                               "ap": ap.get("type") if ap.get("type") not in (None, "None") else None}
                # 感情圖示：位置＝臉的中心＋表的 emotion × 2＋每種感情的偏移（y 向上），
                # 換算成立繪框左上角為原點的 px；Scout 沒有臉的位置，以立繪中心為準
                emo = c["emotion"]
                import spritestudio
                if emo in spritestudio.EMOTIONS:
                    en, _d, _c, (ox, oy) = spritestudio.EMOTIONS[emo]
                    ev = pos_table.get(c["textureId"], {}).get("emotion", [0, 0, 0])
                    if scout:
                        cx, cy = 350, 394
                    else:
                        bw, bh, fs = (400, 500, 200) if c["type"] == "Navi" else (700, 788, 150)
                        cx, cy = fp[0] + fs / 2, fp[1] + fs / 2
                    chars[slot]["ep"] = [round(cx + 2 * ev[0] + ox, 1), round(cy - 2 * ev[1] - oy, 1)]
                    chars[slot]["en"] = "emotion_" + en
                    chars[slot]["ea"] = spritestudio.effect(self.g, "emotion_" + en).initial
                    if emo in ("汗1", "怒", "喜", "眠", "ぐるぐる"):
                        chars[slot]["el"] = True        # 原版無限循環到換感情為止；其他播一次就隱藏
                    need_ss.add("emotion_" + en)
            sc["ch"] = chars
            # Timeline 演出：名稱＋台詞對照（原文 → 譯文），譯文索引見 pipeline.timeline_line_index
            n = 0
            if s.get("timelines"):
                tls = []
                for tl in s["timelines"]:
                    tr = {}
                    for txt in tl.get("texts") or []:
                        z = zh_lines.get(str(10000 * (i + 1) + n))
                        if z and z.get("text"):
                            tr[txt] = z["text"]
                        n += 1
                    tls.append({"name": tl["name"], "tr": tr})
                    tl_tr.setdefault(tl["name"], {}).update(tr)
                    need_tl.add(tl["name"])
                if tls:
                    sc["tl"] = tls
                    if s.get("waitTarget"):
                        sc["wt"] = True     # 這個場景要開始／繼續播放演出（其他引用同一演出的場景只顯示訊息框）
            # SpriteStudio 特效（畫成圖片的台詞）：譯文索引接在 Timeline 台詞之後
            if s.get("ssfx"):
                lst = []
                for e in s["ssfx"]:
                    tr = {}
                    for txt in e.get("texts") or []:
                        z = zh_lines.get(str(10000 * (i + 1) + n))
                        if z and z.get("text"):
                            tr[txt] = z["text"]
                        n += 1
                    ss_tr.setdefault(e["name"], {}).update(tr)
                    need_ss.add(e["name"])
                    # 深度（position.z）：大於 0 畫在角色後面（例如ぱっぱかぱん的放射光），其餘畫在角色前面（集中線等）
                    # 同一場景可以同時有多個特效（例如霧＋受擊），以 spriteStudioName 區分（同一特效也可能放好幾個）
                    it = {"name": e["name"], "anim": e["anim"], "pos": e["pos"], "sc": e["scale"],
                          "n": e["times"], "delay": e["delay"], "z": e.get("z", 0)}
                    if e.get("key") and e["key"] != e["name"]:
                        it["k"] = e["key"]
                    # 同一特效接續播放的規則：forcePlay＝同一段動畫也重播；frameReset＝換動畫時從第 0 格開始
                    # wait：這個場景是 waitTarget，動畫送出 enable_tap_for_story 之前不能點擊前進
                    for k, o in (("force", "fp"), ("reset", "fr"), ("wait", "wait")):
                        if e.get(k):
                            it[o] = True
                    lst.append(it)
                    try:      # 動畫指令（UserData）播放的音效
                        import spritestudio
                        need_se.update(spritestudio.effect(self.g, e["name"]).sounds())
                    except (KeyError, OSError):
                        pass
                sc["ss"] = lst
            # 影片裡的台詞（tools/movie_texts.json）：時間、位置＋譯文；譯文索引接在 ssfx 之後
            if s.get("mv"):
                cues = []
                for c in movie_cues.get(s["mv"]["name"]) or []:
                    z = zh_lines.get(str(10000 * (i + 1) + n))
                    n += 1
                    cue = {k: c[k] for k in ("t", "kind", "center", "rect", "bg", "fs", "lh", "nrect", "nbg") if k in c}
                    cue["ja"] = c["text"]
                    if z and z.get("text"):
                        cue["zh"] = z["text"]
                    if c.get("name"):
                        cue["n"] = c["name"]
                        cue["n_zh"] = glossary_names.get(c["name"], c["name"])
                    cues.append(cue)
                sc["mv"] = cues
            scenes.append(sc)
        if self.media == "files":
            for b in need_bg:
                self.asset_bg(b)
            for t in need_tex:
                self.asset_chara(t)
            for u in need_unit:
                self.asset_unit(u)
        for sc in scenes:
            for t in sc.get("tl") or []:
                t["tr"] = tl_tr.get(t["name"], {})
        for name in need_ss:
            self.asset_ss(name)
        for name in need_ct:
            self.asset_common_texture(name)
        for name in need_raw:
            self.asset_prefab(name)
        for name in need_tl:
            meta_tl = self.asset_timeline(name)
            need_se.update(meta_tl.get("se", []))
            need_bgm.update(meta_tl.get("bgm", []))
        if self.media == "files":
            for b in need_bgm:
                self.asset_sound("bgm", b)
            for x in need_se:
                self.asset_sound("se", x)
            for m in need_movie:
                self.asset_movie(m)
        # 這一話用到的素材（相對於 output/assets/）：點選故事時伺服器據此先解碼進記憶體
        pre = (["bg/%s.jpg" % b for b in sorted(need_bg)] + ["chara/%d.webp" % t for t in sorted(need_tex)]
               + ["chara/u%d.webp" % u for u in sorted(need_unit)] + ["bgm/%s.mp3" % b for b in sorted(need_bgm)]
               + ["se/%s.mp3" % x for x in sorted(need_se)] + ["movie/%s" % m for m in sorted(need_movie)])
        doc = {"id": sid, "chapter": meta["chapter"], "title": meta["title"], "subTitle": meta["subTitle"],
               "title_zh": (zh or {}).get("title", ""), "prev": meta.get("prev"), "next": meta.get("next"),
               "translated": bool(zh), "scenes": scenes, "pre": pre}
        if ss_tr:
            doc["ss_tr"] = ss_tr     # 特效名稱 → {圖上的日文: 譯文}
        with open(os.path.join(OUT, "data", "%d.js" % sid), "w", encoding="utf-8") as f:
            f.write("MERC.load(" + json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + ");\n")

    def build(self, story_ids, chapters, workers=4, catalog_all=None):
        """story_ids: 要匯出的故事；chapters: GameData.chapter_list() 的結果（提供標題與上下話）。"""
        self.install_frontend()
        try:
            self.asset_ss("response")   # 點擊畫面時的水波紋
        except Exception as e:          # 找不到素材時播放器不顯示水波紋，不影響故事
            self.log("  ! 點擊水波紋匯出失敗：%s" % e)
        gl = load_glossary()
        names = {t["src"]: t["tgt"] for t in gl.get("terms", []) if t.get("tgt")}
        meta = {}
        for c in chapters:
            sts = c["stories"]
            for i, s in enumerate(sts):
                meta[s["storyId"]] = {"chapter": {"id": c["id"], "name": c["name"],
                                                  "name_zh": chapter_name_zh(c["name"], names)},
                                      "title": s["title"], "subTitle": s["subTitle"],
                                      "prev": sts[i - 1]["storyId"] if i > 0 else None,
                                      "next": sts[i + 1]["storyId"] if i + 1 < len(sts) else None}

        def one(sid):
            zh_path = os.path.join(ZH_DIR, "%d.json" % sid)
            zh = json.load(open(zh_path, encoding="utf-8")) if os.path.exists(zh_path) else None
            self.compile_story(sid, meta[sid], zh, names)
            self.log("  已匯出播放器資料 %d" % sid)

        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(one, story_ids))
        self.write_catalog(chapters, names, self.media == "memory" if catalog_all is None else catalog_all)
        return self.missing

    def _zh_titles(self):
        """各話的中文標題 {storyId: 標題}。譯文檔有幾千個，逐一開啟很慢，所以依修改時間快取在 output/data/titles.json。"""
        cache_path = os.path.join(OUT, "data", "titles.json")
        try:
            with open(cache_path, encoding="utf-8") as f:
                cache = json.load(f)
        except (OSError, ValueError):
            cache = {}
        out, new, dirty = {}, {}, False
        try:
            entries = list(os.scandir(ZH_DIR))
        except OSError:
            entries = []
        for e in entries:
            if not e.name.endswith(".json") or e.name.startswith("._") or not e.name[:-5].isdigit():
                continue
            sid, mt = e.name[:-5], e.stat().st_mtime
            c = cache.get(sid)
            if not c or c[0] != mt:
                try:
                    with open(e.path, encoding="utf-8") as f:
                        c = [mt, json.load(f).get("title", "")]
                except (OSError, ValueError):
                    continue
                dirty = True
            new[sid] = c
            out[int(sid)] = c[1]
        if dirty or len(new) != len(cache):
            tmp = cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(new, f, ensure_ascii=False)
            os.replace(tmp, cache_path)
        return out

    def write_catalog(self, chapters, names, all_stories=False):
        """all_stories：列出全部故事（劇本資料在第一次開啟時才建立）；否則只列已匯出的。"""
        titles = self._zh_titles()
        exported = {n[:-3] for n in os.listdir(os.path.join(OUT, "data")) if n.endswith(".js") and n[:-3].isdigit()}
        cat = []
        for c in chapters:
            sts = [s for s in c["stories"] if all_stories or str(s["storyId"]) in exported]
            if not sts:
                continue
            items = [{"id": s["storyId"], "title": s["title"], "title_zh": titles.get(s["storyId"], ""),
                      "sub": s["subTitle"]} for s in sts]
            cat.append({"id": c["id"], "part": c["part"], "name": c["name"],
                        "name_zh": chapter_name_zh(c["name"], names), "stories": items})
        with open(os.path.join(OUT, "data", "catalog.js"), "w", encoding="utf-8") as f:
            f.write("window.MERC_CATALOG=" + json.dumps(cat, ensure_ascii=False) + ";\n")
        self.write_menu(names, titles, exported, all_stories)

    def write_menu(self, names, titles, exported, all_stories=False):
        """故事選單的資料 output/data/menu.js：遊戲「ストーリー」畫面的全部章節、角色與載入漫畫，
        加上中文名稱（zh）與是否能開啟（ok：all_stories 時全部可以，劇本資料在開啟時才建立）。"""
        menu = self.g.menu_master()
        self.install_menu_assets(menu)
        table = load_chapter_names()
        chapters = []
        for c in menu["chapters"]:
            chapters.append({
                "id": c["id"], "name": c["name"], "zh": chapter_name_zh(c["name"], names, table), "type": c["type"],
                "label": c["label"], "lzh": label_zh(c["label"], names), "main": c["main"], "event": c["event"],
                "order": c["order"], "img": c["img"],
                "stories": [{"id": s["id"], "title": s["title"], "zh": titles.get(s["id"], ""), "sub": s["sub"],
                             "label": s["label"], "lzh": label_zh(s["label"], names),
                             "ok": 1 if all_stories or str(s["id"]) in exported else 0} for s in c["stories"]]})
        units = [{"id": u["id"], "name": u["name"], "zh": names.get(u["name"], ""), "c": u["country"],
                  "r": u["rarity"], "a": u["attr"], "w": u["weapon"], "g": u["age"], "f": u["f"],
                  "groups": u["groups"]} for u in menu["units"]]
        zh_fix = {"外伝": "外傳", "コラボ": "合作", "その他": "其他"}
        events = [[v, ja, names.get(ja) or zh_fix.get(ja, "")] for v, ja in EVENT_FILTERS]
        self.asset_ss("prologue")       # 「プロローグ」按鈕播放的序章動畫
        doc = {"chapters": chapters, "units": units, "comics": menu["comics"], "eventFilters": events,
               "prologue": os.path.exists(os.path.join(OUT, "assets", "ss", "prologue", "ss.js")),
               "paths": {"event": "assets/event/", "comic": "assets/comic/", "unit": "assets/unit/"}}
        if self.media == "files":     # 匯出成檔案：角色卡片是合併的大圖
            doc["paths"] = {"event": "assets/menu/event/", "comic": "assets/menu/comic/"}
            doc["sheet"] = {"w": UNIT_W, "h": UNIT_H, "cols": UNIT_COLS, "per": UNIT_SHEET}
        tmp = os.path.join(OUT, "data", "menu.js.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("window.MERC_MENU=" + json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + ";\n")
        os.replace(tmp, os.path.join(OUT, "data", "menu.js"))


def load_glossary():
    if os.path.exists(GLOSSARY):
        return json.load(open(GLOSSARY, encoding="utf-8"))
    return {"src_lang": "ja", "tgt_lang": "zh", "terms": []}


_NUM = {"一": "一", "二": "二"}


CHAPTERS_ZH = os.path.join(ROOT, "work", "chapters_zh.json")
FIXED_CHAPTER_ZH = {"ユニットストーリー": "夥伴故事", "メモリアルストーリー": "回憶故事"}


def load_chapter_names():
    """活動故事等的章節名稱譯名 {日文: 中文}（work/chapters_zh.json，翻譯時自動補上，也可手動修改）。"""
    try:
        with open(CHAPTERS_ZH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_chapter_names(m):
    tmp = CHAPTERS_ZH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CHAPTERS_ZH)


def chapter_name_zh(name, names=None, table=None):
    """章節名稱的中文；還沒翻譯時回傳空字串。"""
    table = load_chapter_names() if table is None else table
    if name in table:
        return table[name]
    if name in FIXED_CHAPTER_ZH:
        return FIXED_CHAPTER_ZH[name]
    if name.startswith("メインストーリー"):
        return name.replace("メインストーリー", "主線故事").replace("第一部オリジン", "第一部 起源")
    return (names or {}).get(name, "")


_LABEL_WORDS = [("アドベントカレンダー", "降臨節月曆"), ("ホワイトデー", "白色情人節"), ("バレンタイン", "情人節"),
                ("ハロウィン", "萬聖節"), ("クリスマス", "聖誕節"), ("お正月", "新年"), ("猫の日", "貓之日"),
                ("年始", "年初"), ("ありがとう！", "感謝！"), ("周年カウントダウン", "週年倒數"), ("周年", "週年"),
                ("万ダウンロード", "萬次下載"), ("リリース", "上線"), ("カ国合同演習", "國聯合演習"),
                ("コラボ", "合作"), ("外伝", "外傳"), ("前編", "前篇"), ("後編", "後篇"), ("番外編", "番外篇"),
                ("後日譚", "後日談"), ("編", "篇")]


def label_zh(label, names=None):
    """選單上紅色小標籤（章節或故事的 eventName，例如「砂漠の国1st」「魔法の国・前編」「2021年元旦」）的中文。
    名詞表有整句就直接用；否則把開頭的國名換成名詞表的譯名，再換掉固定用語。換不了的部分保留原文。"""
    if not label:
        return ""
    names = names or {}
    if label in names:
        return names[label]
    out = label
    for src in sorted((k for k in names if len(k) >= 2 and label.startswith(k)), key=len, reverse=True)[:1]:
        out = names[src] + label[len(src):]
    for a, b in _LABEL_WORDS:
        out = out.replace(a, b)
    if out == label or any("\u3041" <= ch <= "\u30fa" for ch in out):
        return ""               # 沒換到，或還留著假名（只換到一半）：顯示原文
    return out


def translate_chapter_name(name, names):
    return chapter_name_zh(name, names) or name


if __name__ == "__main__":
    g = GameData()
    chapters = g.chapter_list()
    ids = []
    media = "memory"
    for a in sys.argv[1:]:
        if a == "--files":       # 素材也匯出成檔案（可把 output/ 整包帶到沒有遊戲檔的地方離線看）
            media = "files"
        elif a.startswith("chapter:"):
            cid = int(a.split(":")[1])
            ids += [s["storyId"] for c in chapters if c["id"] == cid for s in c["stories"]]
        else:
            ids.append(int(a))
    b = Builder(g, media=media)
    miss = b.build(ids, chapters)
    print("missing:", miss)
