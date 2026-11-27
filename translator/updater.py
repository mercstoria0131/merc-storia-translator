"""自動更新：比對 GitHub 上的最新版本，分成「程式」與「劇本」兩部分，各自檢查、更新與還原。

- 劇本＝work/zh/（各話譯文）、work/glossary.json（名詞表）、work/chapters_zh.json（章節標題）；其餘納入版本控制的檔案都算程式。
- 版本以「日期（commit hash 前 7 碼）」表示。從 GitHub 下載 ZIP 時，VERSION 檔會自動填入當時的 commit；
  用 git clone 的資料夾則讀 .git 的 HEAD（只提示有新版，更新請用 git pull）。
- 本機狀態存在 work/.update/state.json：目前程式與劇本各自對應的 commit，以及當時每個檔案的內容指紋（git blob SHA），
  用來判斷哪些檔案有更新、哪些劇本是自己改過的（自己改過的劇本預設保留，不會被覆蓋）。
- 更新前會把要被取代或刪除的檔案備份到 work/.update/backup/，可以還原上一版。
- 只連線到 GitHub（api.github.com、raw.githubusercontent.com、codeload.github.com），不送出任何使用者資料。
"""
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REPO = "mercstoria0131/merc-storia-translator"
BRANCH = "main"
API = "https://api.github.com/repos/" + REPO
RAW = "https://raw.githubusercontent.com/" + REPO + "/"
ZIP = "https://codeload.github.com/" + REPO + "/zip/"
UA = "merc-storia-translator-updater"

KINDS = ("program", "scripts")
SCRIPT_PATHS = ("work/zh/", "work/glossary.json", "work/chapters_zh.json")
SKIP = {"VERSION"}               # 只有下載 ZIP 時才會填入版本，內容和 repository 裡的不同，不參與比對
CHECK_INTERVAL = 24 * 3600       # 執行期間每天檢查一次
RETRY_INTERVAL = 3600            # 連不上 GitHub 時，一小時後再試
RAW_LIMIT = 40                   # 要下載的檔案超過這個數量時，改成下載整包 ZIP
KEEP_BACKUPS = 3                 # 每種更新保留最近幾次備份
FRESH = 600                      # 套用更新時，檢查結果在這段時間內就不重新檢查


def kind_of(path):
    return "scripts" if path.startswith(SCRIPT_PATHS[0]) or path in SCRIPT_PATHS[1:] else "program"


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def short(sha):
    return (sha or "")[:7]


def local_date(iso):
    """GitHub 的 ISO 時間（UTC）→ 本機日期 YYYY-MM-DD。"""
    try:
        return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    except (ValueError, AttributeError):
        return ""


_TRAILER = re.compile(r"^[A-Za-z][A-Za-z-]*:\s.*<[^>]*@[^>]*>\s*$")


def parse_message(msg):
    """commit 訊息 → (標題, 條列項目)。標題去掉「程式：」「劇本：」前綴，略過 Co-Authored-By 之類的結尾行。"""
    lines = (msg or "").strip().splitlines()
    if not lines:
        return "", []
    title = re.sub(r"^(程式|劇本)\s*[：:]\s*", "", lines[0].strip())
    items = []
    for ln in lines[1:]:
        s = ln.strip()
        if not s or _TRAILER.match(s):
            continue
        bullet = re.match(r"^[-*・·•]\s*", s)
        if not bullet and ln[:1].isspace() and items:      # 上一個項目的續行
            items[-1] += s
            continue
        items.append(s[bullet.end():] if bullet else s)
    return title, items


class UpdateError(Exception):
    pass


def _retry(fn, *args, tries=8, wait=0.4):
    """Windows：防毒軟體或索引服務剛好在讀檔時會短暫「存取被拒」，稍等再試；唯讀屬性也先清掉。"""
    for k in range(tries):
        try:
            return fn(*args)
        except PermissionError:
            if k == tries - 1:
                raise
            for a in args:
                try:
                    if isinstance(a, str) and os.path.exists(a):
                        os.chmod(a, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
            time.sleep(wait)


def swap_files(root, items):
    """把一批檔案一起換上（items：[(相對路徑, 新內容 bytes 或 None＝刪除)]），全部成功或全部不動。
    先寫好暫存檔，再把舊檔全部移開；任何一個移不開（例如檔案被其他程式開著）就全部復原並回報是哪個檔案。"""
    plan = [(p, os.path.join(root, *p.split("/")), data) for p, data in items]
    tmps, moved, placed = [], [], []
    try:
        for p, dst, data in plan:
            if data is None:
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".upd-tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            tmps.append(tmp)
        for p, dst, data in plan:
            if os.path.exists(dst):
                try:
                    _retry(os.replace, dst, dst + ".upd-old")
                except PermissionError:
                    raise UpdateError("無法更新「%s」：這個檔案正被其他程式使用（例如用 PDF 閱讀器或編輯器開著）。"
                                      "請關閉它，再按一次更新。這次沒有更動任何檔案。" % p)
                moved.append(dst)
        for p, dst, data in plan:
            if data is not None:
                _retry(os.replace, dst + ".upd-tmp", dst)
                placed.append(dst)
    except BaseException:
        for dst in placed:              # 復原：拿掉已換上的新檔，舊檔放回原位
            try:
                os.remove(dst)
            except OSError:
                pass
        for dst in moved:
            try:
                _retry(os.replace, dst + ".upd-old", dst)
            except OSError:
                pass
        for tmp in tmps:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    for dst in moved:                   # 舊檔：成功後才刪；刪不掉就留著，下次啟動再清
        try:
            _retry(os.remove, dst + ".upd-old", tries=3)
        except OSError:
            pass


def clean_leftovers(root):
    """清掉上次更新中斷留下的暫存檔（*.upd-tmp、*.upd-old）；舊檔還在而正式檔不見時放回原位。"""
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "data", "output", "__pycache__", ".update")]
        for fn in files:
            path = os.path.join(dirpath, fn)
            try:
                if fn.endswith(".upd-tmp"):
                    os.remove(path)
                elif fn.endswith(".upd-old"):
                    orig = path[:-len(".upd-old")]
                    if os.path.exists(orig):
                        os.remove(path)
                    else:
                        os.replace(path, orig)
            except OSError:
                pass


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


_CTX = None


def _open(url, timeout=30, accept=None):
    global _CTX
    if _CTX is None:
        _CTX = _ssl_context()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept or "*/*"})
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_CTX)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429) and e.headers.get("X-RateLimit-Remaining") == "0":
            reset = e.headers.get("X-RateLimit-Reset")
            when = time.strftime("%H:%M", time.localtime(int(reset))) if reset and reset.isdigit() else "稍後"
            raise UpdateError("GitHub 的查詢次數暫時用完，請在 %s 之後再試" % when) from None
        if e.code == 404:
            raise UpdateError("GitHub 上找不到需要的資料（%s）" % urllib.parse.urlparse(url).path) from None
        raise UpdateError("GitHub 回應錯誤 %d" % e.code) from None
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError("無法連線到 GitHub（%s）" % getattr(e, "reason", e)) from None


def _get_json(url):
    with _open(url, accept="application/vnd.github+json") as r:
        return json.loads(r.read().decode("utf-8"))


def _get_bytes(url, timeout=60):
    with _open(url, timeout=timeout) as r:
        return r.read()


def remote_tree(sha):
    """某個 commit 的所有檔案 {路徑: blob SHA}。"""
    d = _get_json(API + "/git/trees/%s?recursive=1" % sha)
    if d.get("truncated"):
        raise UpdateError("GitHub 回傳的檔案清單不完整")
    return {e["path"]: e["sha"] for e in d.get("tree", []) if e.get("type") == "blob" and e["path"] not in SKIP}


def commit_list(path=None, n=100):
    url = API + "/commits?sha=%s&per_page=%d" % (BRANCH, n)
    if path:
        url += "&path=" + urllib.parse.quote(path.rstrip("/"))
    return [{"sha": c["sha"], "date": local_date(c["commit"]["committer"]["date"]), "message": c["commit"]["message"]}
            for c in _get_json(url)]


class Updater:
    def __init__(self, root, log=print):
        self.root = root
        self.log = log
        self.dir = os.path.join(root, "work", ".update")
        self.state_path = os.path.join(self.dir, "state.json")
        self.backup_dir = os.path.join(self.dir, "backup")
        self.lock = threading.RLock()
        self.checking = False
        self.busy = None            # 正在套用更新或還原時："program"／"scripts"
        self._remote = None         # 最近一次檢查取得的 {head, commits, script_shas, tree}
        self._hcache = {}
        self.state = self._load_state()
        self._init_version()
        try:
            clean_leftovers(root)       # 上次更新中斷（例如檔案被占用）留下的暫存檔
        except OSError:
            pass

    # ------------------------------------------------------------ 本機狀態
    def _load_state(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_state(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False)
        os.replace(tmp, self.state_path)

    def _read_version_file(self):
        """VERSION：從 GitHub 下載 ZIP 時內容是「<commit> <日期>」；沒有被填入時回傳 None。"""
        try:
            with open(os.path.join(self.root, "VERSION"), encoding="utf-8") as f:
                parts = f.read().split()
        except OSError:
            return None
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-f]{40}", parts[0]):
            return {"sha": parts[0], "date": parts[1]}
        return None

    def _git_head(self):
        g = os.path.join(self.root, ".git")
        try:
            head = open(os.path.join(g, "HEAD"), encoding="utf-8").read().strip()
            if not head.startswith("ref: "):
                return head
            ref = head[5:]
            p = os.path.join(g, *ref.split("/"))
            if os.path.exists(p):
                return open(p, encoding="utf-8").read().strip()
            for ln in open(os.path.join(g, "packed-refs"), encoding="utf-8"):
                if ln.rstrip().endswith(" " + ref):
                    return ln.split()[0]
        except OSError:
            pass
        return None

    def _git_date(self, sha):
        """commit 日期（只讀得到還沒打包的 commit；讀不到時回傳空字串）。"""
        try:
            import zlib
            with open(os.path.join(self.root, ".git", "objects", sha[:2], sha[2:]), "rb") as f:
                raw = zlib.decompress(f.read()).decode("utf-8", "replace")
            m = re.search(r"^committer .* (\d+) [+-]\d{4}$", raw, re.M)
            return time.strftime("%Y-%m-%d", time.localtime(int(m.group(1)))) if m else ""
        except (OSError, ValueError, ImportError):
            return ""

    def _init_version(self):
        st = self.state
        if os.path.isdir(os.path.join(self.root, ".git")):
            self.mode = "git"
            head = self._git_head()
            if head and (st.get("mode") != "git" or st.get("origin") != head):
                prev = st.get("git_dates", {})
                date = prev.get(head) or self._git_date(head)
                st.clear()
                st.update({"mode": "git", "origin": head, "baseline": None, "git_dates": prev,
                           "installed": {k: {"sha": head, "date": date} for k in KINDS}})
            return
        v = self._read_version_file()
        if v:
            self.mode = "zip"
            if st.get("mode") != "zip" or st.get("origin") != v["sha"]:
                # 第一次執行，或使用者解壓縮了新的 ZIP：以 VERSION 為準重新開始
                keep = {k: st.get(k) for k in ("checked_at", "skipped") if st.get(k)}
                st.clear()
                st.update({"mode": "zip", "origin": v["sha"], "baseline": None,
                           "installed": {k: dict(v) for k in KINDS}}, **keep)
                self._save_state()
        else:
            self.mode = "unknown" if st.get("mode") != "zip" else "zip"   # 更新過一次後就知道版本了
            if self.mode == "unknown":
                st.setdefault("mode", "unknown")
                st.setdefault("installed", {k: None for k in KINDS})

    # ------------------------------------------------------------ 檢查
    def due(self):
        """距離上次檢查是否已滿一天（失敗時一小時後再試）。"""
        st = self.state
        last_ok = st.get("checked_at") or 0
        last_try = st.get("tried_at") or 0
        now = time.time()
        return now - last_ok >= CHECK_INTERVAL and now - last_try >= (RETRY_INTERVAL if st.get("error") else 0)

    def check(self):
        with self.lock:
            if self.busy or self.checking:
                return
            self.checking = True
        try:
            self._check()
        finally:
            self.checking = False

    def _check(self):
        try:
            self.state["tried_at"] = time.time()
            commits = commit_list()
            if not commits:
                raise UpdateError("GitHub 上沒有任何版本")
            script_shas = set()
            for p in SCRIPT_PATHS:
                script_shas.update(c["sha"] for c in commit_list(p))
            head = commits[0]["sha"]
            tree = remote_tree(head)
            with self.lock:
                self._remote = {"head": head, "commits": commits, "script_shas": script_shas, "tree": tree,
                                "time": time.time()}
                if self.mode != "unknown" and self.state.get("baseline") is None:
                    origin = self.state["origin"]
                    try:
                        base = tree if origin == head else remote_tree(origin)
                        self.state["baseline"] = {k: {p: s for p, s in base.items() if kind_of(p) == k} for k in KINDS}
                        self.state["ahead"] = False
                    except UpdateError:
                        if self.mode == "git":
                            self.state["ahead"] = True     # 本機的 commit 還沒推上 GitHub：本機比較新，不提示更新
                        else:
                            self.mode = self.state["mode"] = "unknown"    # GitHub 上已經沒有這個版本：改用本機檔案比對
                if self.mode == "git":
                    d = next((c["date"] for c in commits if c["sha"] == self.state["origin"]), "")
                    if d:
                        self.state.setdefault("git_dates", {})[self.state["origin"]] = d
                        for k in KINDS:
                            self.state["installed"][k]["date"] = d
                self.state["checked_at"] = time.time()
                self.state["error"] = None
                self.state["result"] = self._evaluate()
                self._save_state()
            self.log("已檢查更新：%s" % "、".join(
                "%s%s" % ({"program": "程式", "scripts": "劇本"}[k], "有新版本" if self.state["result"][k]["available"] else "已是最新")
                for k in KINDS))
        except UpdateError as e:
            self.state["error"] = str(e)
            self._save_state()
            self.log("檢查更新失敗：%s" % e)

    def _local_sha(self, rel):
        p = os.path.join(self.root, *rel.split("/"))
        try:
            st = os.stat(p)
        except OSError:
            return None
        c = self._hcache.get(rel)
        if c and c[0] == st.st_mtime and c[1] == st.st_size:
            return c[2]
        with open(p, "rb") as f:
            sha = blob_sha(f.read())
        self._hcache[rel] = (st.st_mtime, st.st_size, sha)
        return sha

    def _changes(self, kind):
        """[(路徑, 本機基準 SHA, GitHub 最新 SHA)]：GitHub 上和目前版本不同的檔案。"""
        tree = self._remote["tree"]
        remote = {p: s for p, s in tree.items() if kind_of(p) == kind}
        base = (self.state.get("baseline") or {}).get(kind)
        if base is None:      # 不知道目前版本：直接和本機檔案比對（只能找出新增與修改）
            return [(p, self._local_sha(p), s) for p, s in sorted(remote.items()) if self._local_sha(p) != s]
        return [(p, base.get(p), remote.get(p)) for p in sorted(set(base) | set(remote)) if base.get(p) != remote.get(p)]

    def _evaluate(self):
        r = self._remote
        commits, sshas = r["commits"], r["script_shas"]
        idx = {c["sha"]: i for i, c in enumerate(commits)}
        out = {}
        for k in KINDS:
            mine = [c for c in commits if (c["sha"] in sshas) == (k == "scripts")]
            inst = (self.state.get("installed") or {}).get(k)
            pos = idx.get(inst["sha"]) if inst else None
            newer = [c for c in mine if pos is None or idx[c["sha"]] < pos]
            cur = next((c for c in mine if pos is not None and idx[c["sha"]] >= pos), None)
            current = {"sha": cur["sha"], "date": cur["date"]} if cur else (dict(inst) if inst else None)
            changes = [] if self.state.get("ahead") else self._changes(k)
            latest = mine[0] if mine else commits[0]
            res = {"available": bool(changes), "current": current,
                   "latest": {"sha": latest["sha"], "date": latest["date"]},
                   "items": [dict(zip(("title", "items"), parse_message(c["message"])), sha=c["sha"], date=c["date"])
                             for c in (newer if pos is not None else mine)[:30]] if changes else [],
                   "files": len(changes)}
            unknown = (self.state.get("baseline") or {}).get(k) is None
            if k == "scripts":
                summ = {"added": [], "modified": [], "deleted": [], "glossary": False, "chapters": False}
                conflicts = []
                for p, base, new in changes:
                    if p.startswith("work/zh/"):
                        sid = os.path.splitext(p[len("work/zh/"):])[0]
                        summ["deleted" if new is None else "added" if base is None and self._local_sha(p) is None
                             else "modified"].append(int(sid) if sid.isdigit() else sid)
                    elif p == "work/glossary.json":
                        summ["glossary"] = True
                    elif p == "work/chapters_zh.json":
                        summ["chapters"] = True
                    loc = self._local_sha(p)
                    if not unknown and loc is not None and loc != base and loc != new:
                        conflicts.append(p)          # 自己改過（或自己翻譯）的劇本
                res["summary"] = summ
                res["conflicts"] = conflicts
            else:
                res["local_changed"] = [p for p, base, new in changes
                                        if not unknown and self._local_sha(p) not in (None, base, new)]
            res["unknown_base"] = unknown
            out[k] = res
        return out

    # ------------------------------------------------------------ 狀態（給網頁）
    def status(self, enabled):
        st = self.state
        res = st.get("result") or {}
        out = {"mode": self.mode, "enabled": enabled, "checking": self.checking, "busy": self.busy,
               "checked_at": st.get("checked_at"), "error": st.get("error"), "repo": "https://github.com/" + REPO}
        for k in KINDS:
            r = dict(res.get(k) or {})
            if not r:
                inst = (st.get("installed") or {}).get(k)
                r = {"available": False, "current": inst, "latest": None, "items": []}
            r["skipped"] = bool(r.get("latest") and (st.get("skipped") or {}).get(k) == r["latest"]["sha"])
            r["notify"] = bool(enabled.get(k) and r.get("available") and not r["skipped"])
            bk = self._last_backup(k)
            r["rollback"] = bk and {"time": bk[1].get("time"), "from": bk[1].get("shown") or bk[1].get("installed"),
                                    "to": bk[1].get("to")}
            out[k] = r
        return out

    def skip(self, kind):
        r = (self.state.get("result") or {}).get(kind)
        if r and r.get("latest"):
            self.state.setdefault("skipped", {})[kind] = r["latest"]["sha"]
            self._save_state()

    # ------------------------------------------------------------ 套用更新
    def apply(self, kind, take=(), log=print, progress=None, cancel=None):
        """更新程式或劇本。take：自己改過、但這次仍要換成新版的劇本路徑（其餘自己改過的保留）。
        回傳 {"written": n, "deleted": n, "kept": [...], "requirements": bool}。"""
        if self.mode == "git":
            raise UpdateError("這個資料夾是用 git 下載的，請用 git pull 更新")
        with self.lock:
            if self.busy:
                raise UpdateError("另一項更新正在進行")
            self.busy = kind
        try:
            if not self._remote or time.time() - self._remote["time"] > FRESH:
                log("重新檢查 GitHub 上的最新版本…")
                self._check()
                if self.state.get("error"):
                    raise UpdateError(self.state["error"])
            head, tree = self._remote["head"], self._remote["tree"]
            unknown = (self.state.get("baseline") or {}).get(kind) is None
            take = set(take)
            downloads, deletes, kept = [], [], []
            for p, base, new in self._changes(kind):
                loc = self._local_sha(p)
                if loc == new:
                    continue
                if kind == "scripts" and not unknown and loc is not None and loc != base and p not in take:
                    kept.append(p)
                    continue
                (deletes if new is None else downloads).append((p, new))
            log("需要下載 %d 個檔案、刪除 %d 個檔案%s" % (
                len(downloads), len(deletes), "，保留 %d 個自己修改過的劇本" % len(kept) if kept else ""))
            data = self._download(head, downloads, log, progress, cancel)
            if cancel and cancel.is_set():
                raise InterruptedError
            # 先備份，再寫入
            stamp = time.strftime("%Y%m%d-%H%M%S")
            bdir = os.path.join(self.backup_dir, "%s-%s" % (stamp, kind))
            manifest = {"kind": kind, "time": time.strftime("%Y-%m-%d %H:%M"), "paths": {},
                        "installed": (self.state.get("installed") or {}).get(kind),
                        "baseline": (self.state.get("baseline") or {}).get(kind),
                        "shown": ((self.state.get("result") or {}).get(kind) or {}).get("current"),   # 畫面上顯示的版本
                        "to": {"sha": head, "date": self._date_of(head)}}
            for p, _ in downloads + deletes:
                src = os.path.join(self.root, *p.split("/"))
                existed = os.path.exists(src)
                manifest["paths"][p] = existed
                if existed:
                    dst = os.path.join(bdir, "files", *p.split("/"))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
            os.makedirs(bdir, exist_ok=True)
            with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False)
            # 全部換上或全部不動（檔案被其他程式開著時回報是哪個檔案）；沒換成就不留這份備份
            try:
                swap_files(self.root, [(p, data[p]) for p, _ in downloads]
                           + [(p, None) for p, _ in deletes if os.path.exists(os.path.join(self.root, *p.split("/")))])
            except BaseException:
                shutil.rmtree(bdir, ignore_errors=True)
                raise
            with self.lock:
                st = self.state
                st.setdefault("installed", {})[kind] = {"sha": head, "date": self._date_of(head)}
                if st.get("baseline") is None:
                    st["baseline"] = {k: None for k in KINDS}
                st["baseline"][kind] = {p: s for p, s in tree.items() if kind_of(p) == kind}
                if self.mode == "unknown" and all(st["baseline"].get(k) is not None for k in KINDS):
                    self.mode = st["mode"] = "zip"
                    st["origin"] = (self._read_version_file() or {}).get("sha")
                st["result"] = self._evaluate()
                self._save_state()
            self._prune_backups(kind)
            log("已更新 %d 個檔案、刪除 %d 個檔案" % (len(downloads), len(deletes)))
            return {"written": len(downloads), "deleted": len(deletes), "kept": kept,
                    "requirements": any(p.startswith("requirements") for p, _ in downloads)}
        finally:
            self.busy = None

    def _date_of(self, sha):
        for c in (self._remote or {}).get("commits", []):
            if c["sha"] == sha:
                return c["date"]
        return ""

    def _download(self, head, files, log, progress, cancel):
        """下載並驗證內容指紋；全部正確才回傳 {路徑: 內容}。"""
        data = {}
        if not files:
            return data
        if len(files) > RAW_LIMIT:
            log("檔案較多，下載整包壓縮檔…")
            os.makedirs(self.dir, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.dir) as tmp:
                with _open(ZIP + head, timeout=120) as r:
                    got = 0
                    while True:
                        if cancel and cancel.is_set():
                            raise InterruptedError
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        tmp.write(chunk)
                        got += len(chunk)
                        if progress:
                            progress(got >> 20, 0)
                tmp.seek(0)
                with zipfile.ZipFile(tmp) as z:
                    names = z.namelist()
                    prefix = names[0].split("/")[0] + "/" if names else ""
                    for i, (p, sha) in enumerate(files):
                        try:
                            data[p] = z.read(prefix + p)
                        except KeyError:
                            raise UpdateError("壓縮檔裡找不到 %s" % p) from None
                        if progress:
                            progress(i + 1, len(files))
        else:
            for i, (p, sha) in enumerate(files):
                if cancel and cancel.is_set():
                    raise InterruptedError
                data[p] = _get_bytes(RAW + head + "/" + urllib.parse.quote(p))
                if progress:
                    progress(i + 1, len(files))
        bad = [p for p, sha in files if blob_sha(data[p]) != sha]
        if bad:
            raise UpdateError("下載的檔案內容不正確（%s），已取消更新，沒有改動任何檔案" % "、".join(bad[:3]))
        log("已下載並驗證 %d 個檔案" % len(files))
        return data

    # ------------------------------------------------------------ 還原
    def _backups(self, kind):
        try:
            names = sorted((n for n in os.listdir(self.backup_dir) if n.endswith("-" + kind)), reverse=True)
        except OSError:
            return []
        return [os.path.join(self.backup_dir, n) for n in names
                if os.path.exists(os.path.join(self.backup_dir, n, "manifest.json"))]

    def _last_backup(self, kind):
        for d in self._backups(kind):
            try:
                with open(os.path.join(d, "manifest.json"), encoding="utf-8") as f:
                    return d, json.load(f)
            except (OSError, ValueError):
                continue
        return None

    def _prune_backups(self, kind):
        for d in self._backups(kind)[KEEP_BACKUPS:]:
            shutil.rmtree(d, ignore_errors=True)

    def rollback(self, kind, log=print):
        if self.mode == "git":
            raise UpdateError("這個資料夾是用 git 下載的，請用 git 還原")
        with self.lock:
            if self.busy:
                raise UpdateError("另一項更新正在進行")
            self.busy = kind
        try:
            bk = self._last_backup(kind)
            if not bk:
                raise UpdateError("沒有可以還原的備份")
            d, m = bk
            items = []
            for p, existed in m["paths"].items():
                if existed:
                    with open(os.path.join(d, "files", *p.split("/")), "rb") as f:
                        items.append((p, f.read()))
                elif os.path.exists(os.path.join(self.root, *p.split("/"))):
                    items.append((p, None))
            swap_files(self.root, items)
            with self.lock:
                self.state.setdefault("installed", {})[kind] = m.get("installed")
                if not self.state.get("baseline"):
                    self.state["baseline"] = {k: None for k in KINDS}
                self.state["baseline"][kind] = m.get("baseline")
                self.state["result"] = self._evaluate() if self._remote else None
                self._save_state()
            shutil.rmtree(d, ignore_errors=True)
            if not self._remote:        # 重新啟動過，手上沒有 GitHub 的資料：重新檢查，讓畫面顯示正確的版本與更新
                self._check()
            log("已還原 %d 個檔案（備份時間 %s）" % (len(m["paths"]), m.get("time")))
            return {"restored": len(m["paths"]),
                    "requirements": any(p.startswith("requirements") for p in m["paths"])}
        finally:
            self.busy = None
