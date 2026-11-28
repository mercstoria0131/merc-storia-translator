"""遊戲資料存取層：讀取 Steam 版（或 Android 版解出的）AssetBundle，
提供章節清單、劇本解碼、素材匯出（背景 / 立繪 / BGM / 音效 / UI）。

依賴：UnityPy、pycryptodome、Pillow、soundfile（皆在 ~/.venvs/merc-storia）。
"""
import glob
import io
import json
import os
import threading

import fmod_guard  # noqa: F401  必須在 UnityPy 之前（Windows ARM64 載不到 FMOD 時，圖片仍可解碼）
import UnityPy

import merc_format as mf
from addressables_catalog import Catalog

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

GAME_FOLDER = "メルクストーリア - 癒術士と心の旋律 -"
BUNDLE_ROOT = "jp_co_happyelements/メルストM/AssetBundle"      # 底下是 <Unity 版本>/StandaloneWindows64
EMBED_SUB = "メルストM_Data/StreamingAssets/aa"
# 遊戲下載的資料：舊版放在遊戲安裝目錄底下，新版放在 %USERPROFILE%\AppData\LocalLow 底下（同樣是 BUNDLE_ROOT 的結構）
LOCALLOW = os.path.join(os.path.expanduser("~"), "AppData", "LocalLow")


def _steam_libraries():
    """常見的 Steam 資料庫位置（Windows 會再讀 libraryfolders.vdf 找其他磁碟上的資料庫）。"""
    import re
    libs = []
    for steam in [os.path.expandvars(r"%ProgramFiles(x86)%\Steam"), os.path.expandvars(r"%ProgramFiles%\Steam"),
                  r"C:\Program Files (x86)\Steam", os.path.expanduser("~/Library/Application Support/Steam"),
                  os.path.expanduser("~/.steam/steam"), os.path.expanduser("~/.local/share/Steam")]:
        if not os.path.isdir(steam):
            continue
        libs.append(steam)
        vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
        if os.path.exists(vdf):
            for m in re.finditer(r'"path"\s+"([^"]+)"', open(vdf, encoding="utf-8", errors="replace").read()):
                libs.append(m.group(1).replace("\\\\", "\\"))
    for d in "DEFGH":   # 其他磁碟上自建的 SteamLibrary
        libs.append(d + r":\SteamLibrary")
    libs += glob.glob("/Volumes/*/SteamLibrary")   # macOS：外接磁碟或與 Parallels 共用的資料庫
    return libs


def _bundle_roots(game_dir):
    """可能放遊戲下載資料（AssetBundle）的位置，新舊版路徑都列入。"""
    roots = []
    if game_dir:
        roots += [os.path.join(game_dir, BUNDLE_ROOT),                 # 舊版：遊戲安裝目錄底下
                  os.path.join(game_dir, "AssetBundle"),               # 設定直接指到 LocalLow\jp_co_happyelements\メルストM
                  os.path.join(game_dir, "メルストM", "AssetBundle")]   # 設定指到 LocalLow\jp_co_happyelements
    roots.append(os.path.join(LOCALLOW, BUNDLE_ROOT))                    # 新版：%USERPROFILE%\AppData\LocalLow
    roots += glob.glob(os.path.join(LOCALLOW, "*", "メルストM", "AssetBundle"))
    return roots


def bundle_dir(game_dir):
    """AssetBundle 目錄；Unity 版本號會隨遊戲更新改變。新舊版位置都有資料時，取最近更新的一份。"""
    cands = []
    for root in _bundle_roots(game_dir):
        for d in glob.glob(os.path.join(root, "*", "StandaloneWindows64")):
            if d not in cands and glob.glob(os.path.join(d, "*", "catalog_*.bin")):
                cands.append(d)
    if not cands:
        return ""
    return max(cands, key=lambda d: max(os.path.getmtime(c) for c in glob.glob(os.path.join(d, "*", "catalog_*.bin"))))


def find_game_dir():
    """自動尋找遊戲安裝位置（且找得到遊戲下載的資料）；找不到時回傳空字串（請在「設定」分頁手動指定）。"""
    for lib in _steam_libraries():
        d = os.path.join(lib, "steamapps", "common", GAME_FOLDER)
        if (os.path.isdir(os.path.join(d, EMBED_SUB)) or os.path.isdir(os.path.join(d, BUNDLE_ROOT))) and bundle_dir(d):
            return d
    return ""


DEFAULT_GAME_DIR = find_game_dir()

# 立繪圖集中各表情的格位（1024x1024 圖集；身體 0,0,700,788；臉 150x150）
FACE_SLOTS = {}
_right = ["喜", "喜d", "怒", "怒d", "哀", "哀d", "驚", "驚d", "呆", "照", "眠", "真剣"]
for _i, _name in enumerate(_right):
    FACE_SLOTS[_name] = (702 + 153 * (_i % 2), 153 * (_i // 2))
for _i, _name in enumerate(["固有1", "固有2", "固有3", "固有4"]):
    FACE_SLOTS[_name] = (153 * _i, 790)


MOVIE_TEXTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "movie_texts.json")


def movie_texts():
    """movie_texts.json：影片名稱 → 台詞列表 [{t: [開始, 結束], kind: box|bubble, name, text, ...}]。"""
    try:
        with open(MOVIE_TEXTS_PATH, encoding="utf-8") as f:
            return {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    except FileNotFoundError:
        return {}


class GameData:
    def __init__(self, game_dir=None):
        self.game_dir = game_dir or DEFAULT_GAME_DIR
        if not self.game_dir:
            raise FileNotFoundError("找不到遊戲安裝位置，請在「設定」分頁指定 Steam 版遊戲資料夾。")
        self.bdir = bundle_dir(self.game_dir)
        if not self.bdir:
            raise FileNotFoundError("找不到遊戲下載的資料（AssetBundle）。舊版遊戲放在安裝目錄底下的 " + BUNDLE_ROOT
                                    + "，新版放在 " + os.path.join(LOCALLOW, BUNDLE_ROOT)
                                    + "；請先開啟遊戲並下載完資料。")
        # 遊戲內建資料在安裝目錄；設定若指到 LocalLow，就改用自動找到的安裝目錄
        inst = self.game_dir if os.path.isdir(os.path.join(self.game_dir, EMBED_SUB)) else (find_game_dir() or self.game_dir)
        self.edir = os.path.join(inst, EMBED_SUB)
        self._cat = {}
        self._lock = threading.Lock()
        self._master = None

    # ------------------------------------------------------------ catalog
    def catalog(self, category):
        with self._lock:
            if category not in self._cat:
                if category == "_embedded":
                    path = os.path.join(self.edir, "catalog.bin")
                else:
                    path = glob.glob(os.path.join(self.bdir, category, "catalog_*.bin"))[0]
                self._cat[category] = Catalog(path).asset_to_bundle()
            return self._cat[category]

    def catalog_deps(self, category):
        """{asset key: [bundle 檔名（自身＋依賴）]}"""
        with self._lock:
            k = "deps:" + category
            if k not in self._cat:
                path = glob.glob(os.path.join(self.bdir, category, "catalog_*.bin"))[0]
                self._cat[k] = Catalog(path).asset_deps()
            return self._cat[k]

    def bundle_path(self, category, key):
        m = self.catalog(category)
        if key not in m or not m[key][1]:
            return None
        if category == "_embedded":
            return os.path.join(self.edir, "StandaloneWindows64", m[key][1])
        return os.path.join(self.bdir, category, m[key][1])

    def has(self, category, key):
        return key in self.catalog(category)

    def _textasset(self, category, key):
        env = UnityPy.load(self.bundle_path(category, key))
        for o in env.objects:
            if o.type.name == "TextAsset":
                return mf.decrypt(mf.textasset_bytes(o)[1])
        raise KeyError(key)

    # ------------------------------------------------------------ master
    def master(self):
        if self._master is None:
            base = "Assets/ExternalResources/MasterData/"
            self._master = {
                "chapters": mf.parse_chapter_master(self._textasset("MasterData", base + "ChapterMasterData.bytes")),
                "stories": mf.parse_story_master(self._textasset("MasterData", base + "StoryMasterData.bytes")),
            }
            pos = mf.Reader(self._textasset(
                "StoryMasterData", "Assets/ExternalResources/StoryMasterData/ActressPositionYamlData.bytes"))
            assert pos.u8() == 1
            table = {}
            for _ in range(pos.i32()):
                k = pos.i32()
                assert pos.u8() == 4
                table[k] = {"id": pos.i32(), "body": pos.vec3(), "face": pos.vec3(), "emotion": pos.vec3()}
            self._master["actressPosition"] = table
        return self._master

    def chapter_list(self):
        """回傳 [{id,name,part,order,stories:[{storyId,title,subTitle}]}]，依遊戲內順序。"""
        m = self.master()
        by = {}
        for s in m["stories"]:
            by.setdefault(s["chapterId"], []).append(s)
        out = []
        for c in m["chapters"]:
            name = c["name"]
            if "第二部" in name:
                part = "メインストーリー 第二部"
            elif "第一部オリジン" in name:
                part = "メインストーリー 第一部オリジン"
            elif "第一部" in name:
                part = "メインストーリー 第一部"
            elif c["type"] == 4:
                part = "イベントストーリー"
            else:
                part = "その他"
            sts = sorted(by.get(c["id"], []), key=lambda s: (s["order"], s["storyId"]))
            out.append({"id": c["id"], "name": name, "part": part, "order": c["order"],
                        "stories": [{"storyId": s["storyId"], "title": s["title"], "subTitle": s["subTitle"]}
                                    for s in sts
                                    if self.has("StoryMasterData", self.story_key(s["storyId"]))]})
        out.sort(key=lambda c: (c["part"], c["order"]))
        return out

    # ------------------------------------------------------------ 故事選單（遊戲的「ストーリー」畫面）
    def menu_master(self):
        """故事選單用的主資料：全部章節（含分類、標籤）、可看夥伴故事的角色、載入漫畫。

        規則和遊戲的故事選單相同：
        ・章節的 type：1＝第一部オリジン、2＝ユニット、4＝イベント、5＝第二部、6＝メモリアル、7＝第一部
        ・角色清單＝角色資料依 id 排序，只留有出場故事、且所屬章節裡找得到故事的角色
        ・角色頁依章節分組，順序為 ユニット→第一部→第二部→イベント→第一部オリジン，組內依故事的 order
        """
        if getattr(self, "_menu", None) is not None:
            return self._menu
        m = self.master()
        base = "Assets/ExternalResources/MasterData/"
        units = mf.parse_unit_master(self._textasset("MasterData", base + "UnitMasterData.bytes"))
        story_unit = mf.parse_story_unit(self._textasset("MasterData", base + "StoryUnitYamlData.bytes"))
        comics = mf.parse_loading_comic_master(self._textasset("MasterData", base + "LoadingComicMasterData.bytes"))
        common = self.catalog("Common")
        by_ch = {}
        for s in m["stories"]:
            if self.has("StoryMasterData", self.story_key(s["storyId"])):
                by_ch.setdefault(s["chapterId"], []).append(s)
        for sts in by_ch.values():
            sts.sort(key=lambda s: (s["order"], s["storyId"]))
        chapters, ch_type = [], {}
        for c in m["chapters"]:
            ch_type[c["id"]] = c["type"]
            img = "Assets/ExternalResources/Common/Gallery/EventTitle/large_%d.png" % c["eventId"]
            chapters.append({"id": c["id"], "name": c["name"], "type": c["type"], "label": c["eventName"],
                             "order": c["order"], "main": c["mainStoryFilter"], "event": c["eventStoryFilter"],
                             "img": c["eventId"] if c["eventId"] and img in common else 0,
                             "stories": [{"id": s["storyId"], "title": s["title"], "sub": s["subTitle"],
                                          "label": s["eventName"]} for s in by_ch.get(c["id"], [])]})
        group_order = {2: 0, 7: 1, 5: 2, 4: 3, 1: 4}
        out_units = []
        for u in sorted(units, key=lambda u: u["id"]):
            e = story_unit.get(u["id"])
            if not e:
                continue
            mine = set(e["stories"])
            groups = []
            for cid in e["chapters"]:
                ids = [s["storyId"] for s in by_ch.get(cid, []) if s["storyId"] in mine]
                if ids and ch_type.get(cid) in group_order:
                    groups.append((group_order[ch_type[cid]], len(groups), cid, ids))
            if not groups:
                continue
            groups.sort()
            out_units.append({"id": u["id"], "name": u["name"], "prefix": u["prefix"], "country": u["country"],
                              "rarity": u["rarity"], "attr": u["attr"], "weapon": u["weapon"], "age": u["ageOrder"],
                              "f": [u["nameF"], u["genderF"], u["rarityF"], u["attrF"], u["weaponF"], u["reachF"],
                                    u["countryF"]],
                              "groups": [[g[2], g[3]] for g in groups]})
        self._menu = {"chapters": chapters, "units": out_units,
                      "comics": [c for c in comics
                                 if "Assets/ExternalResources/Common/LoadingComic/%d.png" % c["id"] in common]}
        return self._menu

    # 選單用到的介面圖片（遊戲內建的共用圖集）
    MENU_SPRITES = (
        ["bg-basic_fs_128", "bg-controller", "frame_wide1", "title_label_9s", "btn-controler_basic",
         "btn-controler_selected", "btn-close 1", "btn-filter_off", "btn-filter_on", "btn-sort", "btn-overlay",
         "9s_basiclist", "9s_mainbar", "9s_listbevel", "9s_list-toucchable",
         "9s_btnLarge_basic", "9s_btnLarge-basic_pushed", "9s_btnDefault-basic", "9s_btnDefault-basic_pushed",
         "9s_btnDefault-green", "9s_btnDefault-green_pushed", "9s_btnSmall-basic", "9s_btnSmall-basic_pushed",
         "9s_selectSmall-basic", "9s_selectSmall-basic_pushed",
         "9s_scrollbarTop_horizon", "9s_scrollbarTop_vertical", "9s_scrollbarUnder_horizon",
         "9s_scrollbarUnder_vertical"]
        + ["icon-filter_name_%02d" % i for i in range(1, 12)]
        + ["icon-filter_sex%d" % i for i in range(1, 4)] + ["icon-filter_rarity%d" % i for i in range(1, 6)]
        + ["icon-filter_attr%d" % i for i in range(1, 6)] + ["icon-filter_weapon%d" % i for i in range(1, 8)]
        + ["icon-filter_reach%d" % i for i in range(1, 4)]
        + ["icon-filter_country%02d" % i for i in list(range(1, 18)) + [19, 20, 42]])

    def export_menu_ui(self, out_dir):
        """匯出故事選單的 UI 圖與 sprites.css（九宮格圖的 border-image 設定，border 取自 Sprite.m_Border）。"""
        os.makedirs(out_dir, exist_ok=True)
        emb = "Assets/EmbeddedResources/"
        want = set(self.MENU_SPRITES)
        css = ["/* 由 tools/game_data.py 的 export_menu_ui 產生，請勿手動修改 */"]

        def nine(sp, fn):
            b, cls = sp.m_Border, fn[:-4]      # x＝左、y＝下、z＝右、w＝上
            if not (b.x or b.y or b.z or b.w):
                return
            le, bo, ri, to = int(b.x), int(b.y), int(b.z), int(b.w)
            # 兩邊的邊框加起來就是整張圖時（例如捲軸底圖），中間沒有可以拉伸的像素：各讓出 1px
            if le + ri >= sp.m_Rect.width:
                le, ri = le - 1, ri - 1
            if to + bo >= sp.m_Rect.height:
                to, bo = to - 1, bo - 1
            w = "%dpx %dpx %dpx %dpx" % (to, ri, bo, le)
            img = "border-image:url(%s) %d %d %d %d fill;border-width:%s" % (fn, to, ri, bo, le, w)
            css.append(".s9-%s::before{%s}" % (cls, img))
            css.append(".s9p-%s:active::before{%s}" % (cls, img))

        for atlas in ("CommonUI", "CommonSystem"):      # 背景與兩側布幕在 CommonSystem
            env = UnityPy.load(self.bundle_path("_embedded", emb + "Texture/Common/%s/%s.spriteatlasv2" % (atlas, atlas)))
            for o in env.objects:
                if o.type.name == "Sprite":
                    sp = o.read()
                    if sp.m_Name in want:
                        fn = sp.m_Name.replace(" ", "_") + ".png"
                        sp.image.save(os.path.join(out_dir, fn))
                        nine(sp, fn)
                        want.discard(sp.m_Name)
        if want:
            raise KeyError("選單圖片找不到：" + ", ".join(sorted(want)))
        # 稀有度的星星（Font/Rarity：Rarity_0＝金色、Rarity_1＝技能進化後的虹色）
        env = UnityPy.load(self.bundle_path("_embedded", emb + "Font/Rarity/Rarity.png"))
        for o in env.objects:
            if o.type.name == "Sprite":
                sp = o.read()
                sp.image.save(os.path.join(out_dir, {"Rarity_0": "star.png", "Rarity_1": "star2.png"}[sp.m_Name]))
        # 載入漫畫的卷軸底圖（左右是卷軸邊，中間拉伸）
        env = UnityPy.load(self.bundle_path("_embedded", emb + "Texture/Story/bg-loading_comic_window.png"))
        for o in env.objects:
            if o.type.name == "Sprite":
                sp = o.read()
                sp.image.save(os.path.join(out_dir, "bg-loading_comic_window.png"))
                nine(sp, "bg-loading_comic_window.png")
        # 角色清單翻頁的箭頭（SpriteStudio 的 carouselVector 貼圖，取大的那個箭頭）
        env = UnityPy.load(self.bundle_path(
            "_embedded", emb + "SpriteStudio/Common/carouselVector/Texture/carouselVector.png"))
        for o in env.objects:
            if o.type.name == "Texture2D":
                img = o.read().image.convert("RGBA")
                big = img.crop((img.width * 3 // 8, 0, img.width, img.height))
                big.crop(big.getbbox()).save(os.path.join(out_dir, "arrow.png"))
        with open(os.path.join(out_dir, "sprites.css"), "w", encoding="utf-8") as f:
            f.write("\n".join(css) + "\n")

    def unit_card(self, unit_id):
        """角色清單的卡片圖（Unit/Btn，104×148；外框、屬性與武器圖示已經畫在圖上）。沒有就回傳 None。"""
        tex = self._first("Unit", "Assets/ExternalResources/Unit/Btn/%d.png" % unit_id, "Texture2D")
        return None if tex is None else tex.image.convert("RGBA")

    def export_event_title(self, event_id, out_path):
        """活動標題圖（Common/Gallery/EventTitle/large_<eventId>，380×380），角色頁的活動章節會顯示。"""
        tex = self._first("Common", "Assets/ExternalResources/Common/Gallery/EventTitle/large_%d.png" % event_id,
                          "Texture2D")
        if tex is None:
            return False
        tex.image.convert("RGB").save(out_path, "JPEG", quality=88, optimize=True)
        return True

    def export_loading_comic(self, comic_id, out_path):
        """載入漫畫（Common/LoadingComic/<id>，720×520）。"""
        tex = self._first("Common", "Assets/ExternalResources/Common/LoadingComic/%d.png" % comic_id, "Texture2D")
        if tex is None:
            return False
        tex.image.convert("RGBA").save(out_path, "WEBP", quality=90, method=4)     # 格子之間是透明的，露出卷軸底圖
        return True

    @staticmethod
    def story_key(story_id):
        return "Assets/ExternalResources/StoryMasterData/StoryYamlData_%s.bytes" % story_id

    def story(self, story_id):
        """一話的完整劇本。StoryMasterData 的 children（例如 2111 → ["2111_3"]）是同一話的後續段落，
        原版在本體播完後依序接著播（中間缺號的段落是戰鬥，沒有劇本），所以這裡把場景接在後面。"""
        d = mf.parse_story(self._textasset("StoryMasterData", self.story_key(story_id)))
        rec = next((s for s in self.master()["stories"] if s["storyId"] == int(story_id)), None)
        parts = [{"key": str(story_id), "start": 0}]
        for child in (rec or {}).get("children") or []:
            c = mf.parse_story(self._textasset("StoryMasterData", self.story_key(child)))
            parts.append({"key": child, "start": len(d["scenes"])})
            d["scenes"].extend(c["scenes"])
        if len(parts) > 1:
            d["parts"] = parts
        # Timeline 演出（assetType == "Timeline"）：附上名稱與裡面的台詞，供翻譯與播放器使用
        # 同一個演出可能跨多個場景（例如 4283）：台詞只放在第一個引用它的場景，避免重複翻譯
        seen = set()
        for sc in d["scenes"]:
            names = [a["assetName"] for a in (sc.get("assetParams") or [])
                     if a.get("assetType") == "Timeline" and a.get("assetName")]
            if names:
                from timeline import timeline_texts
                sc["timelines"] = []
                for n in names:
                    short = n[len("StoryTimeline_"):] if n.startswith("StoryTimeline_") else n
                    texts = []
                    if short not in seen:
                        seen.add(short)
                        try:
                            texts = timeline_texts(self, short)
                        except KeyError:
                            texts = []
                    sc["timelines"].append({"name": short, "texts": texts})
        # SpriteStudio 特效裡畫成圖片的台詞（tools/spritestudio_texts.json 列出的特效）：
        # 附上動畫名稱與這個動畫顯示的台詞；同一句只放在第一個顯示它的場景
        import spritestudio
        seen = set()
        for sc in d["scenes"]:
            for a in sc.get("assetParams") or []:
                n = a.get("assetName")
                if a.get("assetType") != "EffectSpriteStudio" or not spritestudio.supported(n, a.get("animationName")):
                    continue
                # spriteStudioName 指定資料夾裡的 prefab；劇本指定的動畫不存在時，原版播放 prefab 的初始動畫
                fid = spritestudio.effect_id(n, a.get("spriteStudioName"))
                try:
                    ef = spritestudio.effect(self, fid)
                except (KeyError, OSError):
                    continue
                anim = a.get("animationName")
                if anim not in ef.anims:
                    anim = ef.initial
                try:
                    texts = ef.anim_texts(anim)
                except (KeyError, OSError):
                    continue
                new = [t for t in texts if (fid, t) not in seen]
                seen.update((fid, t) for t in new)
                sc.setdefault("ssfx", []).append({
                    "name": fid, "anim": anim, "texts": new,
                    "pos": (a.get("position") or [0, 0])[:2], "scale": (a.get("scale") or [1, 1])[:2],
                    "times": a.get("playTimes", 1), "delay": a.get("delay", 0),
                    "key": a.get("spriteStudioName") or n, "z": ((a.get("position") or []) + [0, 0, 0])[2],
                    "force": bool(a.get("forcePlay")), "reset": bool(a.get("frameReset")),
                    "wait": bool(sc.get("waitTarget")) and sc.get("waitTarget") in (a.get("spriteStudioName"), n)})
        # 影片裡的日文台詞（tools/movie_texts.json，依影片畫面抄錄）：附在播放影片的場景，譯文索引接在 ssfx 之後
        mt = movie_texts()
        seen = set()
        for sc in d["scenes"]:
            name = (sc.get("effectParam") or {}).get("movieAssetName") if sc.get("effect") == "Movie" else None
            if name in mt and name not in seen:
                seen.add(name)
                sc["mv"] = {"name": name, "texts": [c["text"] for c in mt[name]],
                            "names": [c.get("name") or "" for c in mt[name]]}
        return d

    # ------------------------------------------------------------ assets
    def _first(self, category, key, typ):
        path = self.bundle_path(category, key)
        if not path:
            return None
        env = UnityPy.load(path)
        for o in env.objects:
            if o.type.name == typ:
                return o.read()
        return None

    def background_key(self, bg, timezone):
        """背景鍵值：<id>_<時段>，缺少時改用其他時段；still_ / gt 系列直接使用。"""
        base = "Assets/ExternalResources/Story/StoryBackground/"
        cands = []
        if bg:
            if timezone:
                cands.append("%s_%d" % (bg, timezone))
            cands.append(bg)
            cands += ["%s_%d" % (bg, t) for t in (2, 1, 3, 4)]
        for c in cands:
            if self.has("Story", base + c + ".png"):
                return c
        return None

    def export_background(self, name, out_path):
        tex = self._first("Story", "Assets/ExternalResources/Story/StoryBackground/%s.png" % name, "Texture2D")
        if tex is None:
            return False
        tex.image.convert("RGB").save(out_path, "JPEG", quality=88, optimize=True)
        return True

    def export_actress(self, texture_id, out_path):
        tex = self._first("Story", "Assets/ExternalResources/Story/StoryActress/%d.png" % texture_id, "Texture2D")
        if tex is None:
            return None
        img = tex.image.convert("RGBA")
        img.save(out_path, "WEBP", quality=90, method=4)
        return img.size

    def export_unit_actress(self, unit_id, out_path):
        """Scout 類角色（可招募的夥伴）：故事裡用的是 Unit/LargeNoStage（無背景全身圖 800×900），
        畫在 700×788 的身體框裡。"""
        tex = self._first("Unit", "Assets/ExternalResources/Unit/LargeNoStage/%d.png" % unit_id, "Texture2D")
        if tex is None:
            return None
        from PIL import Image
        img = tex.image.convert("RGBA").resize((700, 788), Image.LANCZOS)
        img.save(out_path, "WEBP", quality=90, method=4)
        return img.size

    def export_sound(self, name, out_path):
        clip = self._first("Sound", "Assets/ExternalResources/Sound/%s.mp3" % name, "AudioClip")
        if clip is None:
            return False
        import soundfile as sf
        for _n, wav in clip.samples.items():
            data, sr = sf.read(io.BytesIO(wav))
            sf.write(out_path, data, sr, format="MP3", subtype="MPEG_LAYER_III", compression_level=0.6)
            return True
        return False

    def export_movie(self, name, out_path):
        """劇本 Movie 效果的影片：Common 類別的 VideoClip，原始 MP4 原封不動存在 bundle 附帶的 .resource 檔。"""
        path = self.bundle_path("Common", "Assets/ExternalResources/Common/Movie/%s" % name)
        if not path or not os.path.exists(path):
            return False
        env = UnityPy.load(path)
        for o in env.objects:
            if o.type.name != "VideoClip":
                continue
            r = o.read().m_ExternalResources
            res = env.file.files[r.m_Source.split("/")[-1]]
            raw = res.bytes if hasattr(res, "bytes") else res.read()
            data = memoryview(raw)[r.m_Offset:r.m_Offset + r.m_Size]   # 不複製，大影片可達 250 MB
            if bytes(data[4:8]) != b"ftyp":
                raise ValueError("影片資料不是 MP4：" + name)
            tmp = out_path + ".part"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, out_path)
            return True
        return False

    def movie_view(self, name):
        """影片內容（MP4）的 memoryview，不複製資料；回傳 (view, env)，env 要一起保留才不會被回收。"""
        path = self.bundle_path("Common", "Assets/ExternalResources/Common/Movie/%s" % name)
        if not path or not os.path.exists(path):
            return None, None
        env = UnityPy.load(path)
        for o in env.objects:
            if o.type.name != "VideoClip":
                continue
            r = o.read().m_ExternalResources
            res = env.file.files[r.m_Source.split("/")[-1]]
            raw = res.bytes if hasattr(res, "bytes") else res.read()
            view = memoryview(raw)[r.m_Offset:r.m_Offset + r.m_Size]
            if bytes(view[4:8]) != b"ftyp":
                raise ValueError("影片資料不是 MP4：" + name)
            return view, env
        return None, None

    def export_story_ui(self, out_dir):
        """匯出 StoryUI 圖集中的 UI 精靈圖（訊息框、按鈕…）。"""
        os.makedirs(out_dir, exist_ok=True)
        key = "Assets/EmbeddedResources/Texture/Story/StoryUI/StoryUI.spriteatlasv2"
        env = UnityPy.load(self.bundle_path("_embedded", key))
        names = []
        for o in env.objects:
            if o.type.name == "Sprite":
                d = o.read()
                d.image.save(os.path.join(out_dir, d.m_Name + ".png"))
                names.append(d.m_Name)
        return names
