"""SpriteStudio 6 特效動畫匯出器（故事場景 assetParams 的 EffectSpriteStudio）。

遊戲把 SpriteStudio/Effect/<名稱>/ 的 DataAnimation（da_<名稱>）與 DataCellMap（dc_<名稱>）載入後，
依場景指定的 animationName 播放。這裡把動畫「烘焙」成逐格的繪製清單，輸出
output/assets/ss/<名稱>/ss.js（資料）與 tex0.png、tex1.png…（貼圖），由 player/spritestudio.js 用 Canvas 重現。

格式（SS6 for Unity，PackAttribute StandardCPE）：每個屬性只存「數值改變的那一格」，
TableCode 的低 15 位元是格數、高位元是 TableValue 的索引；兩個變化點之間維持前一個值。
Status.Flags：0x20000000＝隱藏、0x10000000／0x08000000＝左右／上下翻轉。
StatusParts：0x10000000＝這個動畫沒有用到此零件、0x08000000＝不受遮罩影響（例如全畫面底色）。
遮罩零件（Feature 6／7）：遮罩範圍內「受遮罩影響」的零件不顯示，用來做文字由左到右出現的效果。
網格零件（Feature 13，由骨架彎曲）：以未變形的四邊形繪製（近似）。
貼圖：DataAnimation 的 TableMaterial 每個 CellMap 佔 20 個材質（混色方式 × 遮罩），第一個材質的 _MainTex
就是這個 CellMap 的貼圖。零件的 OperationBlendTarget：0＝一般、1＝加算。
PartsColor（零件顏色）：Operation 0＝混合、1＝加算、2＝減算、3＝乘算；VertexColor.a 是混合比例、RateAlpha 乘到不透明度。

只處理 tools/spritestudio_texts.json 列出的特效（裡面是畫成圖片的日文台詞），其他特效仍用 CSS 近似。
座標：SpriteStudio 1 px × 場景 scale × 2 ＝ 播放器 1 px（畫面 1136 × 640，原點在中央，y 向上）。
"""
import json
import math
import os

import UnityPy

FEATURE_NORMAL = (2, 3, 13)
FEATURE_MASK = (6, 7)
FEATURE_INSTANCE = 4
INST_VALID, INST_PINGPONG = 0x40000000, 0x00000001
ST_HIDE, ST_FLIPX, ST_FLIPY = 0x20000000, 0x10000000, 0x08000000
SP_UNUSED, SP_NOMASK = 0x10000000, 0x08000000
MATERIALS_PER_CELLMAP = 20

_TEXTS = None
_TEXTS_MTIME = None
TEXTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spritestudio_texts.json")


def effect_texts():
    """spritestudio_texts.json：{特效名稱: {cell 名稱: {text, color, ...}, "_anims": [...]}}（依貼圖人工抄錄的日文）。
    檔案改過就重新讀（伺服器不必重新啟動）。"""
    global _TEXTS, _TEXTS_MTIME
    try:
        m = os.path.getmtime(TEXTS_PATH)
    except OSError:
        m = None
    if _TEXTS is None or m != _TEXTS_MTIME:
        try:
            with open(TEXTS_PATH, encoding="utf-8") as f:
                _TEXTS = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
        except (OSError, ValueError):
            _TEXTS = {}
        _TEXTS_MTIME = m
    return _TEXTS


def supported(name, anim=None):
    """這個特效（的這個動畫）要不要由播放器重現。_anims 列出時，只重現這些動畫（其他動畫沒有字，維持 CSS 近似）。"""
    t = effect_texts().get(name.partition("@")[0])
    if t is None:
        return False
    only = t.get("_anims")
    return anim is None or not only or str(anim) in only


# 不在 SpriteStudio/Effect 底下的動畫：名稱 → (DataAnimation 的資源路徑, DataAnimation 名稱, DataCellMap 名稱)
# prologue：故事選單「プロローグ」按鈕播放的序章（依序播放 scene1～scene4）
SPECIAL = {
    "prologue": ("Assets/ExternalResources/SpriteStudio/Misc/prologue/DataAnimation/da_base.asset",
                 "da_base", "dc_prologue"),
    # 點擊畫面時的水波紋（動畫 anime_1）；這些資源每個檔案各自一個 bundle，第 5 項列出要一起載入的其他資源
    "response": ("Assets/EmbeddedResources/SpriteStudio/Common/response/DataAnimation/da_response.asset",
                 "da_response", "dc_response", "_embedded",
                 ["Assets/EmbeddedResources/SpriteStudio/Common/response/" + k for k in (
                     "DataCellMap/dc_response.asset", "Texture/response_512.png", "PrefabAnimation/response.prefab")] +
                 ["Assets/EmbeddedResources/SpriteStudio/Common/response/Material/ma_response_512_%s_%s.mat" % (a, b)
                  for a in "MT" for b in ("INITIATOR", "MIX", "ADD", "SUB", "MUL", "MUL_NA", "SCR", "EXC", "INV", "MASK")]),
}
# 角色的感情圖示：BundleAssets/UI/Emotion1、Emotion2 的 SpriteStudio 動畫
# 劇本的感情 → (動畫名稱, 資料夾, CellMap, 圖示位置的偏移（y 向上）)
EMOTIONS = {
    "哀": ("ai", "Emotion1", "dc_emo", (80, 60)), "汗1": ("ase1", "Emotion1", "dc_emo", (100, 80)),
    "汗2": ("ase2", "Emotion1", "dc_emo", (60, 0)), "疑問": ("gimon", "Emotion1", "dc_emo", (-80, 70)),
    "怒": ("ikari", "Emotion1", "dc_emo", (60, 40)), "喜": ("ki", "Emotion1", "dc_emo", (80, 80)),
    "驚1": ("kyo", "Emotion1", "dc_emo", (60, 60)), "驚2": ("kyo2", "Emotion1", "dc_emo", (80, 80)),
    "眠": ("zzz", "Emotion1", "dc_emo", (80, 20)), "ぐるぐる": ("guruguru", "Emotion2", "dc_emotion", (-2, -160)),
    "花": ("hana", "Emotion2", "dc_emotion", (-2, -160)), "ハート": ("hart", "Emotion2", "dc_emotion", (-2, -160)),
    "うきうき": ("ukiuki", "Emotion2", "dc_emotion", (-2, -160)),
}
for _n, _d, _c, _o in EMOTIONS.values():
    SPECIAL["emotion_" + _n] = ("Assets/BundleAssets/UI/%s/DataAnimation/da_%s.asset" % (_d, _n), "da_" + _n, _c, "BundleAssets")


def _key(name, kind):
    sub = {"da": "DataAnimation", "dc": "DataCellMap"}[kind]
    return "Assets/ExternalResources/SpriteStudio/Effect/%s/%s/%s_%s.asset" % (name, sub, kind, name)


def effect_id(folder, prefab=None):
    """特效的識別名稱：資料夾名稱；用到資料夾裡另一個 prefab（劇本的 spriteStudioName）時是「資料夾@prefab」。"""
    return folder if not prefab or prefab == folder else "%s@%s" % (folder, prefab)


class Effect:
    def __init__(self, gd, name):
        self.name = name
        # 劇本的 spriteStudioName 指定特效資料夾裡的哪一個 prefab（PrefabAnimation/<名稱>.prefab），
        # prefab 上的 Root 決定用哪一份 DataAnimation／DataCellMap，以及沒有指定動畫時的初始動畫
        folder, _, prefab = name.partition("@")
        prefab = prefab or folder
        sp = SPECIAL.get(folder) or (_key(folder, "da"), "da_" + folder, "dc_" + folder)
        key, da_name, dc_name = sp[:3]
        cat = sp[3] if len(sp) > 3 else "SpriteStudio"
        path = gd.bundle_path(cat, key)
        if not path:
            raise KeyError(name)
        extra = [gd.bundle_path(cat, k) for k in (sp[4] if len(sp) > 4 else [])]
        env = UnityPy.load(path, *sorted({p for p in extra if p and p != path}))
        self.da = self.dc = None
        objs = {}
        for o in env.objects:
            objs[o.path_id] = o
            if o.type.name == "MonoBehaviour":
                t = o.read_typetree()
                if t.get("m_Name") == da_name:
                    self.da = t
                elif t.get("m_Name") == dc_name:
                    self.dc = t
                    self.dc_pid = o.path_id
        self.initial = None
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            t = o.read_typetree()
            if "DataAnimation" not in t or "TableInformationPlay" not in t or (t.get("InstanceRootParent") or {}).get("m_PathID"):
                continue
            go = objs.get(t["m_GameObject"]["m_PathID"])
            if go is None or go.read_typetree().get("m_Name") != prefab:
                continue
            da, dc = objs.get(t["DataAnimation"]["m_PathID"]), objs.get(t["DataCellMap"]["m_PathID"])
            if da is not None and dc is not None:
                self.da, self.dc, self.dc_pid = da.read_typetree(), dc.read_typetree(), dc.path_id
            ip = t.get("TableInformationPlay") or []
            self.initial = ip[0].get("NameAnimation") if ip else None
            break
        if self.da is None or self.dc is None:
            raise KeyError(name)
        if self.initial not in {a["Name"] for a in self.da["TableAnimation"]}:
            self.initial = self.da["TableAnimation"][0]["Name"] if self.da["TableAnimation"] else None
        self.warn = []
        self.parts = self.da["TableParts"]
        self.objs = objs
        self.all_parts = list(self.parts)       # 本體零件＋巢狀動畫的零件（播放器以編號查遮罩設定）
        self.part_base, self._subs, self._trk, self._cells_used = {}, {}, {}, {}
        self.anims = {a["Name"]: a for a in self.da["TableAnimation"]}
        self.cellmaps = self.dc["TableCellMap"]
        # CellMap → 貼圖（經由材質表）
        self.textures = []
        tex_index = {}
        self.cm_tex = []
        mats = self.da.get("TableMaterial") or []
        for i, cm in enumerate(self.cellmaps):
            tex = None
            pp = mats[i * MATERIALS_PER_CELLMAP] if len(mats) > i * MATERIALS_PER_CELLMAP else None
            mo = objs.get(pp["m_PathID"]) if pp else None
            if mo is not None:
                envs = mo.read_typetree()["m_SavedProperties"]["m_TexEnvs"]
                for k, v in envs:
                    if k == "_MainTex" and v["m_Texture"]["m_PathID"] in objs:
                        tex = objs[v["m_Texture"]["m_PathID"]]
            if tex is None:
                self.warn.append("CellMap %s 找不到貼圖" % cm["Name"])
                self.cm_tex.append(None)
                continue
            if tex.path_id not in tex_index:
                tex_index[tex.path_id] = len(self.textures)
                self.textures.append(tex.read())
            self.cm_tex.append(tex_index[tex.path_id])
        # 所有 CellMap 的 cell 攤平成一個清單；名稱只有一個 CellMap 時用 cell 名稱，否則用「CellMap 名稱/cell 名稱」
        single = len(self.cellmaps) == 1
        self.cells, self.cm_offset = [], []
        for i, cm in enumerate(self.cellmaps):
            self.cm_offset.append(len(self.cells))
            for c in cm["TableCell"]:
                self.cells.append({"cm": i, "cell": c, "key": c["Name"] if single else "%s/%s" % (cm["Name"], c["Name"])})
        self.texts = {k: v for k, v in effect_texts().get(folder, {}).items() if not k.startswith("_")}

    # ------------------------------------------------------------ 屬性
    @staticmethod
    def track(attr):
        if not attr or not attr.get("TableCodeValue"):
            return None
        vals = attr["TableValue"]
        return sorted(((c & 0x7FFF), vals[c >> 15]) for c in attr["TableCodeValue"][0]["TableCode"])

    @staticmethod
    def at(tr, f, default=None):
        if not tr:
            return default
        v = tr[0][1]
        for fr, x in tr:
            if fr > f:
                break
            v = x
        return v

    @staticmethod
    def _color(pc):
        """PartsColor → [運算, r, g, b, 比例, 不透明度倍率]（四個頂點取平均）；沒有作用時回傳 None。"""
        if not pc or not pc.get("Bound"):
            return None
        vc = pc.get("VertexColor") or []
        if not vc:
            return None
        n = len(vc)
        r = sum(c["r"] for c in vc) / n
        g = sum(c["g"] for c in vc) / n
        b = sum(c["b"] for c in vc) / n
        a = sum(c["a"] for c in vc) / n
        ra = pc.get("RateAlpha") or [1.0]
        return [pc.get("Operation", 0), round(r, 3), round(g, 3), round(b, 3), round(a, 3), round(sum(ra) / len(ra), 3)]

    def bake(self, anim_name):
        """逐格繪製清單：[[零件, cell, a, b, c, d, e, f, 不透明度, (混色), (零件顏色), (頂點變形)], ...]
        （依優先度排序；矩陣為 y 向上的世界座標；混色 1＝加算；零件顏色見 _color；頂點變形是四個角的位移）。
        Instance 零件（巢狀動畫）把被引用的動畫依它的播放設定畫在這個零件的位置（零件編號接在本體零件之後）。"""
        a = self.anims[anim_name]
        frames = []
        for f in range(a["CountFrame"]):
            out = []
            self._frame(self.da, a, f, None, 1.0, 0, out, 0)
            out.sort(key=lambda x: x[0])
            frames.append([x[1] for x in out])
        out = {"fps": a["FramePerSecond"], "n": a["CountFrame"], "f": frames}
        ud = self.user_data(anim_name)
        if ud:
            out["ud"] = ud
        return out

    def _tracks(self, da, a):
        """一段動畫每個零件用到的屬性（快取）。"""
        key = (id(da), a["Name"])
        if key in self._trk:
            return self._trk[key]
        parts = da["TableParts"]
        tracks = []
        for p in a["TableParts"]:
            name = parts[len(tracks)]["Name"]
            tracks.append({k: self.track(p.get(k)) for k in ("Status", "Cell", "Position", "Rotation", "Scaling",
                                                             "ScalingLocal", "RateOpacity", "Priority", "PartsColor",
                                                             "SizeForce", "ScalingTexture", "Instance")})
            for k in ("OffsetPivot", "PositionAnchor", "PositionTexture", "RotationTexture", "Effect"):
                if (p.get(k) or {}).get("TableValue"):
                    self.warn.append("%s／%s：未支援的屬性 %s" % (a["Name"], name, k))
            # 頂點變形：四個角（左上、右上、右下、左下）各自的位移，播放器把四邊形拆成以中心為頂點的四個三角形來畫
            vc = self.track(p.get("VertexCorrection"))
            tracks[-1]["VC"] = vc if vc and any(abs(c["x"]) + abs(c["y"]) > 1e-6 for _f, v in vc for c in v["Coordinate"]) else None
        self._trk[key] = tracks
        return tracks

    def _frame(self, da, a, f, m0, op0, prio0, out, depth):
        """算出動畫 a 第 f 格每個零件的繪製項目，加到 out [(排序鍵, 項目)]。
        m0／op0：外層 Instance 零件的世界矩陣與不透明度；prio0：外層的排序鍵（巢狀動畫畫在 Instance 零件的位置）。"""
        parts = da["TableParts"]
        tracks = self._tracks(da, a)
        sp = [p["StatusParts"] for p in a["TableParts"]]
        base = self.part_base.get(id(da), 0)
        world = {}
        for i, part in enumerate(parts):
            tr = tracks[i]
            pos = self.at(tr["Position"], f, {"x": 0.0, "y": 0.0})
            rot = self.at(tr["Rotation"], f, {"z": 0.0})
            scl = self.at(tr["Scaling"], f, {"x": 1.0, "y": 1.0})
            st = (self.at(tr["Status"], f) or {}).get("Flags", ST_HIDE)
            sx = scl["x"] * (-1 if st & ST_FLIPX else 1)
            sy = scl["y"] * (-1 if st & ST_FLIPY else 1)
            r = math.radians(rot.get("z", 0.0))
            cs, sn = math.cos(r), math.sin(r)
            local = (cs * sx, sn * sx, -sn * sy, cs * sy, pos["x"], pos["y"])
            pid = part["IDParent"]
            m = (local if m0 is None else _mul(m0, local)) if pid < 0 else _mul(world[pid], local)
            world[i] = m
            # 不透明度只用零件自己的值，不乘上父零件的（與原版畫面相同）；
            # 外層巢狀動畫零件的不透明度（op0）仍然套用到整段巢狀動畫
            op = self.at(tr["RateOpacity"], f, 1.0) * op0
            feat = part["Feature"]
            if sp[i] & SP_UNUSED or st & ST_HIDE:
                continue
            prio = self.at(tr["Priority"], f, 0)
            key = prio0 + (prio * 1000 + i) / (1000.0 ** (depth + 1)) if depth else prio * 1000 + i
            if feat == FEATURE_INSTANCE:
                self._instance(da, a, part, tr, f, m, op, key, out, depth)
                continue
            if feat not in FEATURE_NORMAL + FEATURE_MASK:
                continue
            cell = self.at(tr["Cell"], f)
            if not cell or cell["IndexCell"] < 0 or cell.get("IndexCellMap", 0) < 0:
                continue
            ci = self.cm_offset[cell.get("IndexCellMap", 0)] + cell["IndexCell"]
            col = self._color(self.at(tr["PartsColor"], f))
            o2 = op * (col[5] if col else 1.0)
            if feat in FEATURE_NORMAL and o2 <= 0:
                continue
            # ScalingLocal：只縮放零件本身，不影響子零件；SizeForce（強制尺寸）換算成同樣的縮放
            lx, ly = 1.0, 1.0
            sl = self.at(tr["ScalingLocal"], f)
            if sl:
                lx, ly = sl["x"], sl["y"]
            sf = self.at(tr["SizeForce"], f)
            if sf:
                rc = self.cells[ci]["cell"]["Rectangle"]
                if sf["x"] > 0 and rc["width"] > 0:
                    lx *= sf["x"] / rc["width"]
                if sf["y"] > 0 and rc["height"] > 0:
                    ly *= sf["y"] / rc["height"]
            dm = _mul(m, (lx, 0, 0, ly, 0, 0)) if (lx, ly) != (1.0, 1.0) else m
            e = [base + i, ci] + [round(x, 4) for x in dm] + [round(o2, 3)]
            blend = part.get("OperationBlendTarget", 0)
            vco = self.at(tr["VC"], f)
            vco = [round(v, 2) for c in vco["Coordinate"] for v in (c["x"], c["y"])] if vco else None
            if vco and not any(vco):
                vco = None
            # ScalingTexture：貼圖座標以 cell 中心縮放（數值越大，顯示的貼圖範圍越小）
            ts = self.at(tr["ScalingTexture"], f)
            ts = [round(ts["x"], 4), round(ts["y"], 4)] if ts and (ts["x"], ts["y"]) != (1.0, 1.0) else None
            extra = [blend if blend not in (-1,) else 0,
                     col[:5] if col and not (col[0] == 0 and col[4] <= 0) else None, vco, ts]
            while extra and not extra[-1]:
                extra.pop()
            e += extra
            out.append((key, e))

    def _instance(self, da, a, part, tr, f, m, op, key, out, depth):
        """Instance 零件：被引用的動畫依最近一個有效的播放設定（開始格、次數、速度、來回播放）算出現在的格數。"""
        sub = self._sub(part)
        if sub is None or depth > 3:
            return
        sda, sa = sub
        n = sa["CountFrame"]
        labels = {lb.get("Name"): lb.get("Frame", 0) for lb in sa.get("TableLabel") or [] if isinstance(lb, dict)}
        lab = lambda name, dflt: dflt if not name or name == "_start" and dflt == 0 else (
            0 if name == "_start" else n - 1 if name == "_end" else labels.get(name, dflt))
        kf, v = 0, None
        for fr, x in tr["Instance"] or []:
            if fr > f:
                break
            kf, v = fr, x
        if v is None or not v["Flags"] & INST_VALID:
            # 沒有有效的播放設定：照 prefab 的初始設定從第 0 格開始無限循環
            kf, v = 0, {"Flags": INST_VALID, "PlayCount": 0, "RateTime": 1.0, "OffsetStart": 0, "OffsetEnd": 0,
                        "LabelStart": "", "LabelEnd": ""}
        s0 = max(0, min(n - 1, lab(v.get("LabelStart"), 0) + (v.get("OffsetStart") or 0)))
        s1 = max(s0, min(n - 1, lab(v.get("LabelEnd"), n - 1) + (v.get("OffsetEnd") or 0)))
        length = s1 - s0 + 1
        t = int((f - kf) * (v.get("RateTime") or 1.0) * sa["FramePerSecond"] / max(1, a["FramePerSecond"]))
        cnt = v.get("PlayCount") or 0
        pingpong = v["Flags"] & INST_PINGPONG
        span = length * (2 if pingpong else 1)
        loops = t // span if span else 0
        if cnt > 0 and loops >= cnt:
            sf = s0 if pingpong else s1
        else:
            k = t % span if span else 0
            sf = s0 + (k if k < length else span - 1 - k)
        self._frame(sda, sa, sf, m, op, key, out, depth + 1)

    def _sub(self, part):
        """Instance 零件引用的動畫（prefab 上的 DataAnimation 與動畫名稱）；必須和本體共用同一個 CellMap。"""
        pid = (part.get("PrefabUnderControl") or {}).get("m_PathID")
        name = part.get("NameAnimationUnderControl")
        if not pid:
            return None
        if pid not in self._subs:
            sda = None
            go = self.objs.get(pid)
            try:
                for c in go.read_typetree()["m_Component"] if go else []:
                    o = self.objs.get(c["component"]["m_PathID"])
                    if o is None or o.type.name != "MonoBehaviour":
                        continue
                    t = o.read_typetree()
                    if "DataAnimation" in t:
                        if t["DataCellMap"]["m_PathID"] != self.dc_pid:
                            self.warn.append("巢狀動畫 %s 使用不同的 CellMap" % part["Name"])
                            break
                        dao = self.objs.get(t["DataAnimation"]["m_PathID"])
                        sda = dao.read_typetree() if dao else None
                        break
            except (KeyError, TypeError):
                sda = None
            if sda is not None:
                self.part_base[id(sda)] = len(self.all_parts)
                self.all_parts += [dict(p, Name=sda["m_Name"] + "/" + p["Name"]) for p in sda["TableParts"]]
            self._subs[pid] = sda
        sda = self._subs[pid]
        if sda is None:
            self.warn.append("找不到巢狀動畫 %s" % part["Name"])
            return None
        sa = next((x for x in sda["TableAnimation"] if x["Name"] == name), None)
        if sa is None:
            self.warn.append("巢狀動畫 %s 沒有動畫 %s" % (part["Name"], name))
            return None
        return sda, sa

    def user_data(self, anim_name):
        """動畫裡的 UserData 指令 [[格, 文字], ...]：遊戲依這些指令跳格、換動畫、播音效、等待點擊、解除故事的等待。"""
        out = []
        for p in self.anims[anim_name]["TableParts"]:
            ud = p.get("UserData") or {}
            vals = ud.get("TableValue") or []
            for cv in ud.get("TableCodeValue") or []:
                for c in cv.get("TableCode") or []:
                    t = (vals[c >> 15].get("Text") or "") if (c >> 15) < len(vals) else ""
                    if t:
                        out.append([c & 0x7FFF, t])
        return sorted(out, key=lambda x: x[0])

    def sounds(self):
        """UserData 指令用到的音效名稱（se#名稱、wait_touch#名稱#…）。"""
        out = set()
        for an in self.anims:
            for _f, t in self.user_data(an):
                a = t.split("#")
                if a[0] in ("se", "wait_touch") and len(a) > 1 and a[1]:
                    out.add(a[1])
        return sorted(out)

    def anim_cells(self, anim_name):
        """這個動畫實際顯示過的 cell 名稱（key；依第一次出現排序）。"""
        if anim_name in self._cells_used:
            return self._cells_used[anim_name]
        seen = []
        for fr in self.bake(anim_name)["f"]:
            for e in fr:
                k = self.cells[e[1]]["key"]
                if k not in seen:
                    seen.append(k)
        self._cells_used[anim_name] = seen
        return seen

    def anim_texts(self, anim_name):
        out = []
        if not self.texts:
            return out
        for c in self.anim_cells(anim_name):
            t = self.texts.get(c)
            if t and t["text"] not in out:
                out.append(t["text"])
        return out

    # ------------------------------------------------------------ 輸出
    def _ink_lines(self, img, box, count, label):
        """區域 box（cell 內座標 [x0, y0, x1, y1]）裡每一行實際有墨跡的範圍 [x0, x1, y0, y1]。"""
        x0b, y0b, x1b, y1b = box
        c = img.crop((x0b, y0b, x1b, y1b))
        px = c.getchannel("A").load()
        w, h = c.size
        rows = [any(px[x, y] > 64 for x in range(w)) for y in range(h)]
        segs, s = [], None
        for y, on in enumerate(rows + [False]):
            if on and s is None:
                s = y
            elif not on and s is not None:
                segs.append((s, y))
                s = None
        segs = [x for x in segs if x[1] - x[0] >= 4]
        if len(segs) != count:
            self.warn.append("%s：圖上有 %d 行字，抄錄的文字有 %d 行" % (label, len(segs), count))
        out = []
        for y0, y1 in segs:
            xs = [x for x in range(w) if any(px[x, y] > 64 for y in range(y0, y1))]
            out.append([xs[0] + x0b, xs[-1] + 1 + x0b, y0 + y0b, y1 + y0b])
        return out

    def export(self, out_dir, anim_names=None):
        os.makedirs(out_dir, exist_ok=True)
        imgs = []
        for i, t in enumerate(self.textures):
            im = t.image.convert("RGBA")
            im.save(os.path.join(out_dir, "tex%d.png" % i), optimize=True)
            imgs.append(im)
        cells = []
        for c in self.cells:
            cl = c["cell"]
            r, pv = cl["Rectangle"], cl["Pivot"]
            ti = self.cm_tex[c["cm"]]
            d = {"n": c["key"], "t": ti if ti is not None else 0,
                 "r": [r["x"], r["y"], r["width"], r["height"]], "p": [pv["x"], pv["y"]]}
            t = self.texts.get(c["key"])
            if t and ti is not None:
                crop = imgs[ti].crop((int(r["x"]), int(r["y"]), int(r["x"] + r["width"]), int(r["y"] + r["height"])))
                if t.get("rot") == 90:          # 貼圖裡順時針轉 90° 存放：轉正後再找行
                    crop = crop.rotate(90, expand=True)
                elif t.get("rot") == 270:       # 逆時針轉 90° 存放
                    crop = crop.rotate(-90, expand=True)
                lines = t["text"].split("\n")
                txt = dict(t)
                if not txt.get("color") or txt["color"] == "auto":
                    txt["color"] = _ink_color(crop)
                if "lines" not in t and t.get("single"):     # 一個大字（含墨點）：整個墨跡範圍當一行
                    bb = crop.getchannel("A").point(lambda v: 255 if v > 64 else 0).getbbox()
                    if bb:
                        txt["lines"] = [[bb[0], bb[2], bb[1], bb[3]]]
                if "lines" not in txt:
                    box = t.get("box") or [0, 0, crop.width, crop.height]
                    txt["lines"] = self._ink_lines(crop, box, len(lines), c["key"])
                d["txt"] = txt
            cells.append(d)
        anims = {}
        for an in anim_names or sorted(self.anims):
            b = self.bake(an)
            sp = [q["StatusParts"] for q in self.anims[an]["TableParts"]]
            b["thru"] = [i for i, v in enumerate(sp) if v & SP_NOMASK]
            anims[an] = b
        parts = [{"n": p["Name"], "mask": p["Feature"] in FEATURE_MASK} for p in self.all_parts]
        data = {"name": self.name, "tex": ["tex%d.png" % i for i in range(len(imgs))],
                "parts": parts, "cells": cells, "anims": anims}
        with open(os.path.join(out_dir, "ss.js"), "w", encoding="utf-8") as f:
            f.write("(window.MERC_SS = window.MERC_SS || {})[%s] = %s;\n" % (
                json.dumps(self.name, ensure_ascii=False), json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
        return data


def _ink_color(img):
    """文字原本的顏色：不透明像素的中位數。"""
    raw = img.convert("RGBA").tobytes()
    px = [raw[i:i + 4] for i in range(0, len(raw), 4) if raw[i + 3] > 200]
    if not px:
        return "#ffffff"
    med = [sorted(p[k] for p in px)[len(px) // 2] for k in range(3)]
    return "#%02x%02x%02x" % tuple(med)


def _mul(p, c):
    a1, b1, c1, d1, e1, f1 = p
    a2, b2, c2, d2, e2, f2 = c
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


_CACHE = {}


def effect(gd, name):
    if name not in _CACHE:
        _CACHE[name] = Effect(gd, name)
    return _CACHE[name]


def export_effect(gd, name, out_dir):
    ex = effect(gd, name)
    only = effect_texts().get(name.partition("@")[0], {}).get("_anims")
    data = ex.export(out_dir, [a for a in only if a in ex.anims] if only else None)
    return data, sorted(set(ex.warn))


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from game_data import GameData
    gd = GameData()
    for nm in sys.argv[2:]:
        data, warn = export_effect(gd, nm, os.path.join(sys.argv[1], nm))
        print(nm, "parts", len(data["parts"]), "cells", len(data["cells"]), "anims", len(data["anims"]))
        for w in warn[:40]:
            print("  !", w)
