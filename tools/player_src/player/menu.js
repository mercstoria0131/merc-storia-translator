/* メルクストーリア 故事選單：和遊戲「ストーリー」畫面相同的配置與功能。
   資料：data/menu.js（tools/build_player.py 的 write_menu 產生）。 */
(function () {
  "use strict";
  const M = window.MERC_MENU;
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const store = {
    get(k, d) { try { const v = localStorage.getItem("merc_" + k); return v === null ? d : v; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("merc_" + k, v); } catch (e) { /* ignore */ } },
  };

  // 字型設定（選單的「設定」）：rocknroll＝與原版相同（預設），huninn＝以粉圓為主
  const applyFont = (f) => document.documentElement.classList.toggle("f-huninn", f === "huninn");
  applyFont(store.get("font", "rocknroll"));

  // ------------------------------------------------------------------ 版面縮放
  const frame = $("#frame");
  function fit() { frame.style.transform = "scale(" + Math.min(innerWidth / 1136, innerHeight / 640) + ")"; }
  addEventListener("resize", fit); fit();
  // 點擊畫面時的水波紋（和故事播放器相同）
  if (window.MercSS) window.MercSS.ripple($("#stage"), "assets/ss/response/");

  if (!M) {
    $("#list .inner").innerHTML = '<div class="empty">尚未匯出任何故事。請先用翻譯器匯出章節（更新播放資料）。</div>';
    return;
  }

  // ------------------------------------------------------------------ 語言：ja＝日文原文，其餘顯示中文（沒有譯名時顯示原文）
  let lang = store.get("lang", "zh");
  const JA = () => lang === "ja";
  const L = (ja, zh) => (JA() ? ja : zh);
  const nameOf = (o, ja) => (JA() ? ja : o.zh || ja);        // o.zh：中文名稱
  const other = (o, ja) => (JA() ? o.zh || "" : o.zh ? ja : "");   // 滑鼠停留時顯示另一種語言

  // 五個分頁
  const CATS = [
    { k: "main", ja: "メイン\nストーリー", zh: "主線\n故事" },
    { k: "event", ja: "イベント\nストーリー", zh: "活動\n故事" },
    { k: "unit", ja: "ユニット\nストーリー", zh: "夥伴\n故事" },
    { k: "comic", ja: "ローディング\nマンガ", zh: "載入\n漫畫" },
    { k: "memorial", ja: "メモリアル\nストーリー", zh: "回憶\n故事" },
  ];
  // 主線的部（下拉清單的順序）；數值＝章節的 mainStoryFilter
  const MAIN = [{ v: 7, ja: "第一部", zh: "第一部" }, { v: 5, ja: "第二部", zh: "第二部" }, { v: 1, ja: "第一部オリジン", zh: "第一部 起源" }];
  const EVENT = [{ v: 0, ja: "すべてのイベント", zh: "全部活動" }].concat((M.eventFilters || []).map((e) => ({ v: e[0], ja: e[1], zh: e[2] || e[1] })));
  // 夥伴的排列方式（10 種）
  const SORT = [
    { ja: "デフォルト順", zh: "預設順序" }, { ja: "名前昇順", zh: "名稱（升冪）" }, { ja: "名前降順", zh: "名稱（降冪）" },
    { ja: "レアリティ高い順", zh: "稀有度（高→低）" }, { ja: "レアリティ低い順", zh: "稀有度（低→高）" }, { ja: "属性順", zh: "屬性" },
    { ja: "武器種別順", zh: "武器種類" }, { ja: "出身順", zh: "出身" }, { ja: "年齢高い順", zh: "年齡（大→小）" }, { ja: "年齢若い順", zh: "年齡（小→大）" },
  ];
  // 過濾視窗的配置（v＝角色資料裡各分類的值）
  const seq = (n, f) => Array.from({ length: n }, (_, i) => f(i + 1));
  const two = (n) => (n < 10 ? "0" : "") + n;
  const FILTER = [
    { ja: "名 前", zh: "名 稱", x: 0, y: 0, w: 842, h: 72, cols: 11, items: seq(11, (i) => [i, "name_" + two(i)]) },
    { ja: "性 別", zh: "性 別", x: 0, y: 78, w: 418, h: 72, cols: 5, items: seq(3, (i) => [i, "sex" + i]) },
    { ja: "レ ア", zh: "稀 有", x: 0, y: 156, w: 418, h: 72, cols: 5, items: seq(5, (i) => [i * 10, "rarity" + i]) },
    { ja: "属 性", zh: "屬 性", x: 0, y: 234, w: 418, h: 72, cols: 5, items: seq(5, (i) => [i, "attr" + i]) },
    { ja: "武器種", zh: "武 器", x: 0, y: 312, w: 418, h: 140, cols: 5, items: seq(7, (i) => [i, "weapon" + i]) },
    { ja: "リーチ", zh: "射 程", x: 424, y: 78, w: 418, h: 72, cols: 5, items: seq(3, (i) => [i, "reach" + i]) },
    { ja: "出身国", zh: "出身國", x: 424, y: 154, w: 418, h: 270, cols: 5, items: seq(17, (i) => [i, "country" + two(i)]).concat([[19, "country19"], [42, "country42"], [99, "country20"]]) },
  ];

  // 選單圖片的位置（活動標題圖、載入漫畫、角色卡片）
  const PATH = Object.assign({ event: "assets/menu/event/", comic: "assets/menu/comic/", unit: "assets/unit/" }, M.paths || {});

  // ------------------------------------------------------------------ 資料索引
  const chById = {}, storyById = {};
  M.chapters.forEach((c) => { chById[c.id] = c; c.stories.forEach((s) => { storyById[s.id] = s; s.ch = c; }); });
  M.units.forEach((u, i) => { u.i = i; });
  const unitById = {};
  M.units.forEach((u) => { unitById[u.id] = u; });

  // ------------------------------------------------------------------ 狀態（遊戲也會記住上次的分頁、過濾與排列方式）
  const S = { cat: "main", main: 5, event: 0, sort: 0, filter: [[], [], [], [], [], [], []], page: 0, view: null, sc: {} };
  try { Object.assign(S, JSON.parse(store.get("menu", "{}"))); } catch (e) { /* ignore */ }
  if (!CATS.some((c) => c.k === S.cat)) S.cat = "main";
  if (!Array.isArray(S.filter) || S.filter.length !== 7) S.filter = [[], [], [], [], [], [], []];
  if (!S.sc || typeof S.sc !== "object") S.sc = {};
  const save = () => store.set("menu", JSON.stringify(S));

  // ------------------------------------------------------------------ 文字太長時橫向壓縮（和遊戲一樣自動縮字）
  function fitAll(root) {
    $$(".fit", root).forEach((el) => {
      el.style.transform = "";
      const box = el.parentElement.clientWidth, w = el.offsetWidth;
      if (w > box && box > 0) el.style.transform = "scaleX(" + (box / w).toFixed(4) + ")";
    });
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => fitAll(document));

  let toastTimer = 0;
  function toast(msg) {
    const t = $("#toast"); t.textContent = msg; t.classList.add("on");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("on"), 2200);
  }

  // ------------------------------------------------------------------ 直向清單與捲軸
  // 捲軸：把手長度依內容比例
  function bindBar(vp, bar) {
    const h = $("i", bar);
    function sync() {
      const max = vp.scrollHeight - vp.clientHeight;
      bar.classList.toggle("off", max <= 1);
      if (max <= 1) return;
      const len = Math.max(40, bar.clientHeight * vp.clientHeight / vp.scrollHeight);
      h.style.height = len + "px";
      h.style.top = (bar.clientHeight - len) * (vp.scrollTop / max) + "px";
    }
    vp.addEventListener("scroll", sync);
    let drag = null;
    h.addEventListener("pointerdown", (e) => { drag = { y: e.clientY, top: vp.scrollTop }; h.setPointerCapture(e.pointerId); e.preventDefault(); });
    h.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const scale = frame.getBoundingClientRect().height / 640;
      const room = bar.clientHeight - h.offsetHeight;
      if (room > 0) vp.scrollTop = drag.top + ((e.clientY - drag.y) / scale) * (vp.scrollHeight - vp.clientHeight) / room;
    });
    h.addEventListener("pointerup", () => { drag = null; });
    return sync;
  }
  const listEl = $("#list"), listVp = $("#list .vp"), listIn = $("#list .inner");
  const syncList = bindBar(listVp, $("#list .vbar"));
  let listKey = "";
  let scTimer = 0;
  listVp.addEventListener("scroll", () => {
    clearTimeout(scTimer);
    scTimer = setTimeout(() => {
      if (!listKey) return;
      S.sc[listKey] = Math.round(listVp.scrollTop);
      const ks = Object.keys(S.sc);
      if (ks.length > 30) delete S.sc[ks[0]];
      save();
    }, 150);
  });
  function setList(key, html) {
    listKey = "";
    listIn.innerHTML = html || '<div class="empty">' + L("ストーリーがありません。", "沒有故事。") + "</div>";
    fitAll(listIn);
    listVp.scrollTop = S.sc[key] || 0;
    listKey = key;
    syncList();
  }

  const ITEM = 'class="item s9-9s_btnLarge_basic s9p-9s_btnLarge-basic_pushed';
  const lab = (o) => (o.label ? '<span class="lab">[' + esc(JA() ? o.label : o.lzh || o.label) + "]</span>" : "");
  // 章節：左上紅字是活動代號，中間是章節名稱
  function chapterItem(c) {
    return "<button " + ITEM + (c.label ? " haslab" : "") + '" data-ch="' + c.id + '" title="' + esc(other(c, c.name)) + '">' + lab(c) +
      '<span class="nm ow"><span class="fit c">' + esc(nameOf(c, c.name)) + "</span></span></button>";
  }
  // 各話：話數在 x=40、標題在 x=165
  function storyItem(s) {
    return "<button " + ITEM + (s.label ? " haslab" : "") + (s.ok ? "" : " dim") + '" data-story="' + s.id + '" title="' + esc(other(s, s.title)) + '">' + lab(s) +
      '<span class="sub ow">' + esc(subOf(s.sub)) + '</span><span class="ttl ow"><span class="fit">' + esc(nameOf(s, s.title)) + "</span></span></button>";
  }
  // メモリアル：活動代號＋置中的標題
  function memorialItem(s) {
    return "<button " + ITEM + (s.label ? " haslab" : "") + (s.ok ? "" : " dim") + '" data-story="' + s.id + '" title="' + esc(other(s, s.title)) + '">' + lab(s) +
      '<span class="nm ow"><span class="fit c">' + esc(nameOf(s, s.title)) + "</span></span></button>";
  }
  const SUB_ZH = [["前編", "前篇"], ["後編", "後篇"], ["番外編", "番外篇"], ["後日譚", "後日談"]];
  function subOf(sub) {
    if (JA() || !sub) return sub || "";
    return SUB_ZH.reduce((t, p) => t.replace(p[0], p[1]), sub);
  }

  // ------------------------------------------------------------------ 各分頁的清單
  const mainChapters = () => M.chapters.filter((c) => c.main === S.main && c.stories.length);
  const eventAll = () => M.chapters.filter((c) => c.type === 4 && c.stories.length).sort((a, b) => a.order - b.order);
  const eventChapters = () => eventAll().filter((c) => !S.event || c.event === S.event);
  const memorial = () => M.chapters.filter((c) => c.type === 6).flatMap((c) => c.stories);

  // 角色清單：過濾（同一類內任一符合、各類都要符合）→ 排列
  // 排列方式：主鍵之後接共用的次序（稀有度高→屬性→id 大），和遊戲相同
  const coll = new Intl.Collator("ja");
  const basic = (a, b) => (b.r - a.r) || (a.a - b.a) || (b.id - a.id);
  const SORTERS = [
    null,
    (a, b) => coll.compare(a.name, b.name) || basic(a, b),
    (a, b) => coll.compare(b.name, a.name) || basic(a, b),
    (a, b) => basic(a, b),
    (a, b) => (a.r - b.r) || basic(a, b),
    (a, b) => (a.a - b.a) || basic(a, b),
    (a, b) => (a.w - b.w) || basic(a, b),
    (a, b) => (a.c - b.c) || basic(a, b),
    (a, b) => (b.g - a.g) || basic(a, b),
    (a, b) => (a.g - b.g) || basic(a, b),
  ];
  const passes = (u, f) => f.every((sel, i) => !sel.length || sel.includes(u.f[i]));
  function unitList() {
    const list = M.units.filter((u) => passes(u, S.filter));    // M.units 已依 id 排（デフォルト順）
    if (SORTERS[S.sort]) list.sort(SORTERS[S.sort]);
    return list;
  }
  const filtered = () => S.filter.some((a) => a.length);

  // ------------------------------------------------------------------ 角色格（一頁 6×2，橫向翻頁）
  const unitsEl = $("#units"), track = $("#units .track"), hbar = $("#units .hbar"), hbarI = $("#units .hbar i");
  const PER = 12, PW = 764;
  let UL = [], pages = 1;
  // 卡片圖：M.sheet 有值時是合併的大圖（assets/menu/units_<n>.webp），否則每位一張（M.paths.unit/<id>.webp）
  function cardBg(u) {
    const sh = M.sheet;
    if (!sh) return "background-image:url(" + PATH.unit + u.id + ".webp)";
    const n = u.i % sh.per;
    return "background-image:url(assets/menu/units_" + Math.floor(u.i / sh.per) + ".webp);background-position:-" + (n % sh.cols) * sh.w + "px -" + Math.floor(n / sh.cols) * sh.h + "px";
  }
  function cardHtml(u, k) {
    const x = (k % 6) * 124, y = Math.floor(k / 6) * 168;
    return '<button class="card" data-unit="' + u.id + '" style="left:' + x + "px;top:" + y + "px;" + cardBg(u) + '" title="' + esc(other(u, u.name)) + '"><span class="stars">' + "<i></i>".repeat(Math.round(u.r / 10)) +
      '</span><span class="nm"><span class="fit r">' + esc(nameOf(u, u.name)) + "</span></span></button>";
  }
  function drawPages() {
    // 只畫目前頁與前後各一頁
    const keep = new Set([S.page - 1, S.page, S.page + 1].filter((p) => p >= 0 && p < pages));
    $$(".page", track).forEach((el) => { if (!keep.has(+el.dataset.p)) el.remove(); else keep.delete(+el.dataset.p); });
    keep.forEach((p) => {
      const el = document.createElement("div");
      el.className = "page"; el.dataset.p = p; el.style.left = p * PW + 20 + "px";
      el.innerHTML = UL.slice(p * PER, p * PER + PER).map(cardHtml).join("");
      track.appendChild(el);
      fitAll(el);
    });
  }
  function showPage(anim) {
    S.page = Math.max(0, Math.min(pages - 1, S.page));
    drawPages();
    track.classList.toggle("anim", !!anim);
    track.style.transform = "translateX(" + -S.page * PW + "px)";
    $("#unitPrev").hidden = S.page <= 0;
    $("#unitNext").hidden = S.page >= pages - 1;
    hbar.hidden = pages <= 1;
    if (pages > 1) {
      const w = Math.max(20, PW / pages);
      hbarI.style.width = w + "px";
      hbarI.style.left = (PW - w) * S.page / (pages - 1) + "px";
    }
    save();
  }
  function renderUnits() {
    UL = unitList();
    pages = Math.max(1, Math.ceil(UL.length / PER));
    track.innerHTML = "";
    const none = $("#units .none");
    none.hidden = UL.length > 0;
    none.textContent = L("該当するユニットがいません。", "沒有符合條件的夥伴。");
    showPage(false);
  }
  const turn = (d) => { const p = Math.max(0, Math.min(pages - 1, S.page + d)); if (p !== S.page) { S.page = p; showPage(true); } };
  $("#unitPrev").addEventListener("click", () => turn(-1));
  $("#unitNext").addEventListener("click", () => turn(1));
  // 拖曳翻頁
  let drag = null, dragged = false;
  const stageScale = () => frame.getBoundingClientRect().width / 1136;
  $("#units .vp").addEventListener("pointerdown", (e) => { drag = { x: e.clientX, id: e.pointerId }; dragged = false; });
  addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = (e.clientX - drag.x) / stageScale();
    if (Math.abs(dx) > 6) dragged = true;
    if (dragged) { track.classList.remove("anim"); track.style.transform = "translateX(" + (-S.page * PW + dx) + "px)"; }
  });
  addEventListener("pointerup", (e) => {
    if (!drag) return;
    const dx = (e.clientX - drag.x) / stageScale();
    drag = null;
    if (!dragged) return;
    if (dx < -70) S.page++; else if (dx > 70) S.page--;
    showPage(true);
  });
  let wheelAt = 0;
  unitsEl.addEventListener("wheel", (e) => {
    e.preventDefault();
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    if (Math.abs(d) < 8 || Date.now() - wheelAt < 260) return;
    wheelAt = Date.now(); turn(d > 0 ? 1 : -1);
  }, { passive: false });
  // 下方的滑桿
  let hdrag = null;
  function barTo(clientX) {
    const r = hbar.getBoundingClientRect(), w = hbarI.offsetWidth * (r.width / PW);
    const t = Math.max(0, Math.min(1, (clientX - r.left - w / 2) / Math.max(1, r.width - w)));
    const p = Math.round(t * (pages - 1));
    if (p !== S.page) { S.page = p; showPage(true); }
  }
  hbar.addEventListener("pointerdown", (e) => { hdrag = true; hbar.setPointerCapture(e.pointerId); barTo(e.clientX); e.preventDefault(); });
  hbar.addEventListener("pointermove", (e) => { if (hdrag) barTo(e.clientX); });
  hbar.addEventListener("pointerup", () => { hdrag = null; });
  track.addEventListener("click", (e) => {
    const c = e.target.closest(".card");
    if (!c || dragged) return;
    S.view = { t: "unit", id: +c.dataset.unit }; save(); render();
  });

  // 角色頁：依章節分組，每組一條標題列；活動章節多一張活動標題圖
  function unitPage(u) {
    return u.groups.map((g) => {
      const c = chById[g[0]];
      if (!c) return "";
      return '<div class="bar ob s9-9s_mainbar" title="' + esc(other(c, c.name)) + '"><span class="fit c">' + esc(nameOf(c, c.name)) + "</span></div>" +
        (c.img ? '<div class="thumb" style="background-image:url(' + PATH.event + c.img + '.jpg)"></div>' : "") +
        g[1].map((id) => storyById[id]).filter(Boolean).map(storyItem).join("");
    }).join("");
  }

  // ------------------------------------------------------------------ 畫面
  const show = (id, on) => { $(id).hidden = !on; };
  function render() {
    document.body.classList.toggle("ja", JA());
    $("#side").innerHTML = CATS.map((c, i) => '<button class="ow' + (c.k === S.cat ? " on" : "") + '" data-cat="' + c.k + '" style="top:' + (90 + 88 * i) + 'px">' + esc(L(c.ja, c.zh)) + "</button>").join("");
    $("#title .main").textContent = L("ストーリー", "故事");
    $("#btnBack").textContent = L("もどる", "返回");
    $("#btnPrologue").textContent = L("プロローグ", "序章");
    $("#btnSet").textContent = L("設定", "設定");
    const v = S.view, cat = S.cat;
    const inCh = v && v.t === "ch" && chById[v.id], inUnit = cat === "unit" && v && v.t === "unit" && unitById[v.id];
    const grid = cat === "unit" && !inUnit;
    show("#btnBack", !!(inCh || inUnit));
    show("#btnPrologue", cat === "main" && !!M.prologue);
    show("#btnSelect", (cat === "main" || cat === "event") && !inCh);
    show("#btnSort", grid); show("#btnFilter", grid);
    $("#btnFilter").classList.toggle("on", filtered());
    unitsEl.hidden = !grid; listEl.hidden = grid;
    if (cat === "main" || cat === "event") {
      const opt = cat === "main" ? MAIN.find((m) => m.v === S.main) || MAIN[1] : EVENT.find((m) => m.v === S.event) || EVENT[0];
      $("#btnSelect").innerHTML = '<span class="fit c">' + esc(L(opt.ja, opt.zh)) + "</span>";
      if (inCh) setList("ch:" + v.id, chById[v.id].stories.map(storyItem).join(""));
      else if (cat === "main") setList("main:" + S.main, mainChapters().map(chapterItem).join(""));
      else setList("event:" + S.event, eventChapters().map(chapterItem).join(""));
    } else if (cat === "unit") {
      if (inUnit) setList("unit:" + v.id, unitPage(unitById[v.id]));
      else renderUnits();
    } else if (cat === "comic") {
      setList("comic", M.comics.map((c) => "<button " + ITEM + '" data-comic="' + c.id + '"><span class="nm ow"><span class="fit c">' + esc(c.name) + "</span></span></button>").join(""));
    } else {
      setList("memorial", memorial().map(memorialItem).join(""));
    }
    fitAll($("#header"));
  }

  $("#side").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || b.dataset.cat === S.cat && !S.view) return;
    S.cat = b.dataset.cat; S.view = null; save(); render();      // 切換分頁時回到該分頁的第一層
  });
  $("#btnBack").addEventListener("click", () => { S.view = null; save(); render(); });
  listIn.addEventListener("click", (e) => {
    const b = e.target.closest(".item");
    if (!b) return;
    if (b.dataset.ch) { S.view = { t: "ch", id: +b.dataset.ch }; delete S.sc["ch:" + b.dataset.ch]; save(); render(); }
    else if (b.dataset.comic) openComic(+b.dataset.comic);
    else if (b.dataset.story) {
      S.sc[listKey] = Math.round(listVp.scrollTop); save();
      if (b.classList.contains("dim") && location.protocol === "file:") { toast("這一話還沒有匯出播放資料，請先用翻譯器匯出。"); return; }
      location.href = "player.html?id=" + b.dataset.story;
    }
  });

  // ------------------------------------------------------------------ 視窗
  const modals = $("#modals");
  function modal(cls, html) {
    const el = document.createElement("div");
    el.className = "modal " + cls;
    el.innerHTML = '<div class="shade"></div>' + html;
    modals.appendChild(el);
    return el;
  }
  const closeTop = () => { const m = modals.lastElementChild; if (m) { if (m.onclose) m.onclose(); m.remove(); } return !!m; };

  // 選擇清單：主線的部、活動的分類、排列方式
  function openSelect(title, opts, cur, pick) {
    const el = modal("sel", '<div class="win s9-9s_basiclist"><div class="mbar ob s9-9s_mainbar">' + esc(title) + '</div><div class="box s9-9s_listbevel"><div class="vp"><div class="inner">' +
      opts.map((o, i) => '<button class="opt ow s9-9s_list-toucchable' + (o.v === cur ? " on" : "") + '" data-i="' + i + '"><span class="fit c">' + esc(o.label) + "</span></button>").join("") +
      '</div></div><div class="vbar s9-9s_scrollbarUnder_vertical"><i class="s9-9s_scrollbarTop_vertical"></i></div></div><button class="close" aria-label="close"></button></div>');
    const vp = $(".vp", el), on = $(".opt.on", el);
    fitAll(el);
    if (on) vp.scrollTop = on.offsetTop - (vp.clientHeight - on.offsetHeight) / 2;     // 開啟時捲到目前選取的項目
    bindBar(vp, $(".vbar", el))();
    el.addEventListener("click", (e) => {
      const b = e.target.closest(".opt");
      if (b) { el.remove(); pick(opts[+b.dataset.i].v); } else if (e.target.closest(".close") || e.target.classList.contains("shade")) el.remove();
    });
  }
  const ken = (n) => " (" + n + L("件", " 件") + ")";
  $("#btnSelect").addEventListener("click", () => {
    if (S.cat === "main") {
      openSelect(L("絞り込み", "篩選"), MAIN.map((m) => ({ v: m.v, label: L(m.ja, m.zh) + ken(M.chapters.filter((c) => c.main === m.v && c.stories.length).length) })), S.main,
        (v) => { S.main = v; S.view = null; save(); render(); });
    } else {
      const all = eventAll();
      openSelect(L("絞り込み", "篩選"), EVENT.map((m) => ({ v: m.v, label: L(m.ja, m.zh) + ken(m.v ? all.filter((c) => c.event === m.v).length : all.length) })), S.event,
        (v) => { S.event = v; S.view = null; save(); render(); });
    }
  });
  $("#btnSort").addEventListener("click", () => {
    openSelect(L("並べ替え", "排序"), SORT.map((s, i) => ({ v: i, label: L(s.ja, s.zh) })), S.sort, (v) => { S.sort = v; S.page = 0; save(); render(); });
  });

  // 過濾視窗：先改暫存的條件，按「絞り込む」才套用；右下顯示符合的筆數
  $("#btnFilter").addEventListener("click", () => {
    const tmp = S.filter.map((a) => a.slice());
    const rows = FILTER.map((r, ri) => {
      const lines = Math.ceil(r.items.length / r.cols);
      const icons = r.items.map((it, k) => {
        const x = 90 + 64 * (k % r.cols), y = r.h / 2 - 32 - (lines - 1) * 32 + 64 * Math.floor(k / r.cols);
        return '<button class="ic' + (tmp[ri].includes(it[0]) ? " on" : "") + '" data-r="' + ri + '" data-v="' + it[0] + '" style="left:' + x + "px;top:" + y + "px;background-image:url(assets/menu/icon-filter_" + it[1] + '.png)"></button>';
      }).join("");
      const ly = r.h / 2 - 25 - (lines - 1) * 32;
      return '<div class="row s9-9s_listbevel" style="left:' + r.x + "px;top:" + r.y + "px;width:" + r.w + "px;height:" + r.h + 'px"><span class="lb" style="top:' + ly + 'px">' + esc(L(r.ja, r.zh)) + "</span>" + icons + "</div>";
    }).join("");
    const el = modal("flt", '<div class="win s9-9s_basiclist"><div class="mbar ob s9-9s_mainbar">' + L("絞り込み", "篩選") + '</div><div class="rows">' + rows + "</div>" +
      '<button class="big reset ow s9-9s_btnDefault-basic s9p-9s_btnDefault-basic_pushed">' + L("リセット", "重設") + "</button>" +
      '<button class="big apply ow s9-9s_btnDefault-green s9p-9s_btnDefault-green_pushed">' + L("絞り込む", "套用") + "</button>" +
      '<div class="count"></div><button class="close" aria-label="close"></button></div>');
    const count = () => { $(".count", el).textContent = L("表示件数：", "顯示筆數：") + M.units.filter((u) => passes(u, tmp)).length + "/" + M.units.length; };
    count();
    el.addEventListener("click", (e) => {
      const ic = e.target.closest(".ic");
      if (ic) {
        const a = tmp[+ic.dataset.r], v = +ic.dataset.v, i = a.indexOf(v);
        if (i < 0) a.push(v); else a.splice(i, 1);
        ic.classList.toggle("on", i < 0); count();
      } else if (e.target.closest(".reset")) {
        tmp.forEach((a) => { a.length = 0; }); $$(".ic", el).forEach((x) => x.classList.remove("on")); count();
      } else if (e.target.closest(".apply")) {
        S.filter = tmp; S.page = 0; save(); el.remove(); render();
      } else if (e.target.closest(".close") || e.target.classList.contains("shade")) el.remove();
    });
  });

  // 載入漫畫：點任何地方關閉
  function openComic(id) {
    const el = modal("comic", '<div class="scroll s9-bg-loading_comic_window"></div><img alt="" src="' + PATH.comic + id + '.webp">');
    el.addEventListener("click", () => el.remove());
  }

  // 序章：SpriteStudio 動畫 prologue 的 scene1～scene4 依序播放，右上「とじる」關閉
  // 字幕是畫在圖上的日文；中文模式用 spritestudio_texts.json 裡的譯文重畫
  $("#btnPrologue").addEventListener("click", async () => {
    if (!window.MercSS) return;
    const el = modal("prologue", '<canvas width="1136" height="640"></canvas><button class="pclose sbtn ow s9-9s_btnSmall-basic s9p-9s_btnSmall-basic_pushed">' + L("とじる", "關閉") + "</button>");
    const pl = new window.MercSS.SSPlayer($("canvas", el)), base = "assets/ss/prologue/";
    let alive = true;
    el.onclose = () => { alive = false; pl.stop(); };
    $(".pclose", el).addEventListener("click", () => { el.onclose(); el.remove(); });
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    try {
      const d = await window.MercSS.load("prologue", base);
      const tr = {};
      d.cells.forEach((c) => { if (c.txt && c.txt.zh) tr[c.txt.text] = c.txt.zh; });
      for (const anim of ["scene1", "scene2", "scene3", "scene4"]) {
        if (!alive) return;
        // 這個動畫的座標已經是畫面像素（背景 550×320 放大 2.1 倍），不像故事特效要再乘 2
        // fr：每一段都從第 0 格開始（同一個動畫檔換動畫時，播放器預設沿用上一段的格數）
        await pl.play({ name: "prologue", anim, n: 1, sc: [0.5, 0.5], fr: true }, { base, tr, lang });
        while (alive && pl.remaining() > 0) await sleep(100);
      }
    } catch (e) { toast("序章動畫載入失敗"); }
    if (alive) { el.onclose(); el.remove(); }
  });

  // ------------------------------------------------------------------ 設定（播放器自己的功能）
  const dlg = $("#dlg");
  $("#btnSet").addEventListener("click", () => {
    $("#slang").value = lang;
    $("#pname").value = store.get("player_name", ""); $("#bgmv").value = store.get("bgm_vol", "0.6");
    $("#sev").value = store.get("se_vol", "0.8"); $("#tspd").value = store.get("text_speed", "28");
    $("#sfont").value = store.get("font", "rocknroll");
    dlg.showModal();
  });
  dlg.addEventListener("close", () => {
    if ($("#pname").value.trim()) store.set("player_name", $("#pname").value.trim());
    store.set("bgm_vol", $("#bgmv").value); store.set("se_vol", $("#sev").value); store.set("text_speed", $("#tspd").value);
    lang = $("#slang").value; store.set("lang", lang);
    store.set("font", $("#sfont").value); applyFont($("#sfont").value);
    render();
  });

  addEventListener("keydown", (e) => {
    if (dlg.open) return;
    if (e.key === "Escape") { if (!closeTop() && S.view) { S.view = null; save(); render(); } }
    else if (!modals.children.length && !unitsEl.hidden) { if (e.key === "ArrowRight") turn(1); else if (e.key === "ArrowLeft") turn(-1); }
  });

  render();
  window.MERC_MENU_API = { S, unitList, render };     // 測試用
})();
