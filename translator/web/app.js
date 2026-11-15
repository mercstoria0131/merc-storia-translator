(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json();
    if (j && j.error) throw new Error(j.error);
    return j;
  };
  const UNIT = "ユニットストーリー", MEMO = "メモリアルストーリー", EVENT = "イベントストーリー";
  const PART_ZH = { "メインストーリー 第二部": "主線 第二部", "メインストーリー 第一部": "主線 第一部", "メインストーリー 第一部オリジン": "第一部 起源", "イベントストーリー": "活動故事", "ユニットストーリー": "夥伴故事", "メモリアルストーリー": "回憶故事", "その他": "其他" };

  let CH = [], part = localStorage.getItem("mt_part") || "メインストーリー 第二部";
  // 遊戲故事選單的分類資料（/api/menu）：chapters {章節 id: [type, 活動分類]}、events 活動分類、units 角色
  let MENU = null, VIS = [];
  const lsJson = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } };
  let evf = +localStorage.getItem("mt_evf") || 0;                 // 活動故事的分類（0＝全部）
  let usort = +localStorage.getItem("mt_usort") || 0;             // 夥伴的排列方式
  let ufilter = lsJson("mt_ufilter", null);                        // 夥伴的過濾條件（7 類，各是選取值的陣列）
  if (!Array.isArray(ufilter) || ufilter.length !== 7) ufilter = [[], [], [], [], [], [], []];
  const selected = new Set(JSON.parse(localStorage.getItem("mt_sel") || "[]"));
  let settings = {};

  // ------------------------------------------------------------ 章節樹
  async function loadChapters() {
    CH = await api("/api/chapters");
    if (!MENU) { try { MENU = await api("/api/menu"); } catch (e) { MENU = { chapters: {}, events: [], units: [] }; } }
    // 分頁和遊戲一樣：「その他」裡的夥伴故事、回憶故事各自一頁（章節 type 2＝ユニット、6＝メモリアル）
    CH.forEach((c) => { const t = (MENU.chapters[c.id] || [])[0]; c.cat = c.part === "その他" && t === 2 ? UNIT : c.part === "その他" && t === 6 ? MEMO : c.part; });
    showPart();
  }
  // 切換分頁只重畫，不重新向伺服器要資料（章節狀態在工作結束時才會變）
  function showPart() {
    const ORDER = ["メインストーリー 第二部", "メインストーリー 第一部", "メインストーリー 第一部オリジン", EVENT, UNIT, MEMO, "その他"];
    const parts = [...new Set(CH.map((c) => c.cat))].sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b));
    if (!parts.includes(part)) part = parts[0];
    $("#parts").innerHTML = parts.map((p) => '<button data-p="' + esc(p) + '" class="' + (p === part ? "on" : "") + '">' + esc(PART_ZH[p] || p) + "</button>").join("");
    renderBar();
    renderTree();
    fillReviewSelect();
  }
  // ------------------------------------------------------------ 過濾器與排列方式（和遊戲的故事選單相同）
  // 夥伴的排列方式：主鍵之後接共用的次序「稀有度高 → 屬性 → id 大」；名稱用日文的字典順序
  const SORTS = ["預設順序", "名稱（升冪）", "名稱（降冪）", "稀有度（高→低）", "稀有度（低→高）", "屬性", "武器種類", "出身", "年齡（大→小）", "年齡（小→大）"];
  const coll = new Intl.Collator("ja");
  const basic = (a, b) => (b.r - a.r) || (a.a - b.a) || (b.id - a.id);
  const SORTERS = [null,
    (a, b) => coll.compare(a.name, b.name) || basic(a, b), (a, b) => coll.compare(b.name, a.name) || basic(a, b),
    (a, b) => basic(a, b), (a, b) => (a.r - b.r) || basic(a, b), (a, b) => (a.a - b.a) || basic(a, b),
    (a, b) => (a.w - b.w) || basic(a, b), (a, b) => (a.c - b.c) || basic(a, b),
    (a, b) => (b.g - a.g) || basic(a, b), (a, b) => (a.g - b.g) || basic(a, b)];
  // 過濾的 7 類；值＝角色資料裡各分類的值。同一類內符合任一個、各類都要符合
  const seq = (n) => Array.from({ length: n }, (_, i) => i + 1);
  const FCATS = [
    { name: "名稱", items: ["ア", "カ", "サ", "タ", "ナ", "ハ", "マ", "ヤ", "ラ", "ワ", "其他"].map((l, i) => [i + 1, l]) },
    { name: "性別", items: [[1, "男性"], [2, "女性"], [3, "其他"]] },
    { name: "稀有", items: seq(5).map((i) => [i * 10, "★" + i]) },
    { name: "屬性", items: [[1, "炎"], [2, "水"], [3, "風"], [4, "光"], [5, "闇"]] },
    { name: "武器", items: [[1, "斬擊"], [2, "突擊"], [3, "打擊"], [4, "弓矢"], [5, "魔法"], [6, "銃彈"], [7, "回復"]] },
    { name: "射程", items: [[1, "前衛"], [2, "中衛"], [3, "後衛"]] },
    { name: "出身", items: ["王國", "妖精", "機械", "和", "空", "西部", "電氣", "魔法", "恐龍", "沙漠", "死者", "少數民族", "動物", "常夏", "植物", "科學", "甜點"].map((l, i) => [i + 1, l]).concat([[19, "雪"], [42, "雫"], [99, "其他"]]) },
  ];
  const passes = (u) => ufilter.every((sel, i) => !sel.length || sel.includes(u.f[i]));
  const filtered = () => ufilter.some((a) => a.length);
  // 目前分頁要顯示的項目：章節，或（夥伴故事）每個角色一組
  function visible() {
    if (part === UNIT && MENU && MENU.units.length) {
      const by = {};
      CH.filter((c) => c.cat === UNIT).forEach((c) => c.stories.forEach((s) => { by[s.storyId] = s; }));
      const us = MENU.units.filter(passes);
      if (SORTERS[usort]) us.sort(SORTERS[usort]);
      // 名字前加上稱號：「[稱號]名字」，和夥伴故事的標題相同
      const out = us.map((u) => ({ id: "u" + u.id, name: (u.p ? "[" + u.p + "]" : "") + u.name,
        name_zh: u.zh ? (u.p ? "[" + (u.pz || u.p) + "]" : "") + u.zh : "", star: Math.round(u.r / 10), stories: u.stories.map((i) => by[i]).filter(Boolean) })).filter((g) => g.stories.length);
      if (!filtered()) {
        // 不在任何角色底下的夥伴故事（遊戲的角色清單看不到）另外列一組，免得漏翻
        const seen = new Set(MENU.units.flatMap((u) => u.stories));
        const rest = Object.values(by).filter((s) => !seen.has(s.storyId));
        if (rest.length) out.push({ id: "urest", name: "その他", name_zh: "其他（不在角色清單裡）", stories: rest });
      }
      return out;
    }
    let cs = CH.filter((c) => c.cat === part);
    if (part === EVENT && evf) cs = cs.filter((c) => (MENU.chapters[c.id] || [])[1] === evf);
    return cs;
  }
  function renderBar() {
    const bar = $("#fbar");
    if (part === EVENT && MENU && MENU.events.length) {
      const all = CH.filter((c) => c.cat === EVENT), cnt = (v) => all.filter((c) => (MENU.chapters[c.id] || [])[1] === v).length;
      bar.innerHTML = '<label>分類 <select id="evSel"><option value="0">全部活動（' + all.length + "）</option>" +
        MENU.events.map((e) => '<option value="' + e[0] + '"' + (e[0] === evf ? " selected" : "") + ">" + esc(e[2] || e[1]) + "（" + cnt(e[0]) + "）</option>").join("") + "</select></label>";
    } else if (part === UNIT && MENU && MENU.units.length) {
      bar.innerHTML = '<div class="frow"><label>排列 <select id="uSort">' + SORTS.map((l, i) => '<option value="' + i + '"' + (i === usort ? " selected" : "") + ">" + l + "</option>").join("") +
        '</select></label><button type="button" id="uFilterBtn" class="btn small' + (filtered() ? " primary" : "") + '">過濾器</button><span id="uCount" class="muted"></span></div>' +
        '<div id="uFilter"' + (localStorage.getItem("mt_ufopen") === "1" ? "" : " hidden") + ">" + FCATS.map((c, ci) => '<div class="fcat"><span class="fl">' + c.name + "</span><span class=\"fi\">" +
          c.items.map((it) => '<button type="button" class="fchip' + (ufilter[ci].includes(it[0]) ? " on" : "") + '" data-c="' + ci + '" data-v="' + it[0] + '">' + it[1] + "</button>").join("") + "</span></div>").join("") +
        '<div class="frow"><button type="button" id="uReset" class="btn small">重設</button><span class="muted">同一類可複選（符合任一個）；不同類要同時符合。</span></div></div>';
      countUnits();
    } else bar.innerHTML = "";
    bar.hidden = !bar.innerHTML;
  }
  function countUnits() { const el = $("#uCount"); if (el) el.textContent = "顯示 " + MENU.units.filter(passes).length + " / " + MENU.units.length + " 位"; }
  $("#fbar").addEventListener("change", (e) => {
    if (e.target.id === "evSel") { evf = +e.target.value; localStorage.setItem("mt_evf", evf); }
    else if (e.target.id === "uSort") { usort = +e.target.value; localStorage.setItem("mt_usort", usort); }
    else return;
    renderTree(); fillReviewSelect();
  });
  $("#fbar").addEventListener("click", (e) => {
    const t = e.target;
    if (t.id === "uFilterBtn") { const f = $("#uFilter"); f.hidden = !f.hidden; localStorage.setItem("mt_ufopen", f.hidden ? "0" : "1"); return; }
    if (t.id === "uReset") ufilter = [[], [], [], [], [], [], []];
    else if (t.classList.contains("fchip")) { const a = ufilter[+t.dataset.c], v = +t.dataset.v, i = a.indexOf(v); if (i < 0) a.push(v); else a.splice(i, 1); }
    else return;
    localStorage.setItem("mt_ufilter", JSON.stringify(ufilter));
    $$(".fchip").forEach((b) => b.classList.toggle("on", ufilter[+b.dataset.c].includes(+b.dataset.v)));
    $("#uFilterBtn").classList.toggle("primary", filtered());
    countUnits(); renderTree(); fillReviewSelect();
  });

  function renderTree() {
    const open = new Set($$("details.ch[open]").map((d) => d.dataset.id));
    const cs = VIS = visible();
    $("#tree").innerHTML = (cs.length ? "" : '<p class="muted" style="padding:8px">沒有符合條件的項目。</p>') + cs.map((c) => {
      const ids = c.stories.map((s) => s.storyId);
      const n = ids.filter((i) => selected.has(i)).length;
      const zh = c.stories.filter((s) => s.zh).length;
      return '<details class="ch" data-id="' + c.id + '"' + (open.has(String(c.id)) ? " open" : "") + '><summary><input type="checkbox" class="cc" data-id="' + c.id + '"' + (n && n === ids.length ? " checked" : "") + '><span class="nm"' + (c.name_zh ? ' title="' + esc(c.name) + '"' : "") + '>' + (c.star ? '<span class="st">' + "★".repeat(c.star) + "</span> " : "") + esc(c.name_zh ? c.name_zh.replace("主線故事 ", "") : c.name.replace("メインストーリー ", "")) + '</span><span class="cnt">譯 ' + zh + "/" + ids.length + "</span></summary>" +
        c.stories.map((s) => '<div class="ep" data-sid="' + s.storyId + '"><input type="checkbox" class="ec" data-sid="' + s.storyId + '"' + (selected.has(s.storyId) ? " checked" : "") + '><span class="t" title="' + esc(s.title) + '">' + esc(s.subTitle) + "　" + esc(s.title_zh || s.title) + "</span>" +
          (s.warnings ? '<span class="chip warn">' + s.warnings + "警告</span>" : "") + (s.zh ? '<span class="chip zh">中文</span>' : "") + (s.html ? '<span class="chip html">HTML</span>' : "") + "</div>").join("") + "</details>";
    }).join("");
    $$(".cc").forEach((cb) => { const c = VIS.find((x) => x.id == cb.dataset.id); const n = c.stories.filter((s) => selected.has(s.storyId)).length; cb.indeterminate = n > 0 && n < c.stories.length; });
    updateSel();
  }
  function updateSel() {
    localStorage.setItem("mt_sel", JSON.stringify([...selected]));
    $("#selCount").textContent = "已選 " + selected.size + " 話";
    const ids = [...selected];
    ["#bGloss", "#bTrans", "#bExport"].forEach((b) => ($(b).disabled = !ids.length));
    if (!ids.length) { $("#est").textContent = "請在左側勾選要翻譯的章節或話數。"; return; }
    clearTimeout(updateSel.t);
    updateSel.t = setTimeout(async () => {
      try {
        const e = await api("/api/estimate?ids=" + ids.join(","));
        const base = "已選 <b>" + ids.length + "</b> 話，約 " + e.lines.toLocaleString() + " 句、" + e.chars.toLocaleString() + " 個日文字。";
        if (e.provider === "anthropic") {
          const m = (settings.models || {})[settings.model] || {};
          $("#est").innerHTML = base + "使用 " + esc(m.label || settings.model) + " 估計費用約 <b>US$" + e.usd + "</b>（實際依 token 計算，僅供參考）。";
        } else {
          $("#est").innerHTML = base + "使用 <b>" + esc(e.engine) + "</b>（自架服務，不計 API 費用），預估約 " + Math.round(e.input_tokens / 1000) + "k 輸入／" + Math.round(e.output_tokens / 1000) + "k 輸出 tokens。";
        }
      } catch (err) { $("#est").textContent = "估算失敗：" + err.message; }
    }, 250);
  }
  $("#parts").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; part = b.dataset.p; localStorage.setItem("mt_part", part); $("#tree").scrollTop = 0; showPart(); });
  $("#tree").addEventListener("change", (e) => {
    const t = e.target;
    if (t.classList.contains("cc")) {
      const c = VIS.find((x) => x.id == t.dataset.id);
      c.stories.forEach((s) => (t.checked ? selected.add(s.storyId) : selected.delete(s.storyId)));
    } else if (t.classList.contains("ec")) {
      const id = +t.dataset.sid; t.checked ? selected.add(id) : selected.delete(id);
    }
    renderTree();
  });
  $("#tree").addEventListener("click", (e) => {
    if (e.target.closest("input")) return;
    const ep = e.target.closest(".ep");
    if (ep) { $("#rStory").value = ep.dataset.sid; showTab("review"); loadReview(); }
  });
  $("#selAll").addEventListener("change", (e) => {
    VIS.forEach((c) => c.stories.forEach((s) => (e.target.checked ? selected.add(s.storyId) : selected.delete(s.storyId))));    // 只作用在目前顯示（過濾後）的項目
    renderTree();
  });

  // ------------------------------------------------------------ 分頁
  function showTab(name) {
    $$(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
    $$(".tab").forEach((t) => t.classList.toggle("on", t.id === "tab-" + name));
    if (name === "gloss") loadGlossary();
  }
  $(".tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) showTab(b.dataset.tab); });

  // ------------------------------------------------------------ 工作
  const jobLog = {};
  async function startJob(path, body) {
    try {
      const j = await api(path, body);
      showTab("jobs");
      if ($("#jobs .muted")) $("#jobs").innerHTML = "";
      const el = document.createElement("div"); el.className = "job"; el.id = "job-" + j.id;
      el.innerHTML = '<div class="hd"><span class="ttl">' + esc(j.title) + '</span><span class="state running">進行中</span><span class="cost muted"></span><button class="btn small danger">取消</button></div><div class="bar"><i></i></div><pre></pre>';
      $("#jobs").prepend(el);
      $("button", el).onclick = () => api("/api/jobs/" + j.id + "/cancel", {});
      jobLog[j.id] = 0; poll(j.id);
    } catch (e) { alert(e.message); }
  }
  async function poll(id) {
    const el = $("#job-" + id); if (!el) return;
    const j = await api("/api/jobs/" + id + "?since=" + jobLog[id]);
    jobLog[id] = j.logLen;
    const pre = $("pre", el);
    if (j.log.length) { pre.textContent += j.log.join("\n") + "\n"; pre.scrollTop = pre.scrollHeight; }
    const [d, n] = j.progress;
    $(".bar i", el).style.width = n ? (100 * d / n) + "%" : (j.state === "running" ? "30%" : "100%");
    $(".cost", el).textContent = (n ? d + "/" + n + " 話　" : "") + (j.cost ? "US$" + j.cost.toFixed(2) + "　" : "") + j.elapsed + " 秒";
    const st = $(".state", el);
    st.className = "state " + j.state;
    st.textContent = { running: "進行中", done: "完成", error: "錯誤", cancelled: "已取消" }[j.state];
    if (j.restart) restarting[id] = true;
    if (j.state === "running") setTimeout(() => poll(id).catch(() => restarting[id] && waitRestart()), 1200);
    else if (j.restart) waitRestart();
    else { $("button", el).remove(); loadChapters(); if (j.kind !== "export") loadGlossary(); if (j.kind === "update") loadUpdate(); }
  }
  const restarting = {};
  $("#bGloss").onclick = () => !settings.engine_ready ? (alert("翻譯引擎尚未設定完成：" + settings.engine_desc), showTab("settings")) : startJob("/api/glossary/build", { ids: [...selected], refs: settings.refs || "" });
  $("#bTrans").onclick = () => {
    if (!settings.engine_ready) { alert("翻譯引擎尚未設定完成：" + settings.engine_desc + "\n請到「設定」分頁設定。"); showTab("settings"); return; }
    if (!confirm("即將翻譯 " + selected.size + " 話。\n" + $("#est").textContent + "\n\n確定開始？")) return;
    startJob("/api/translate", { ids: [...selected], force: $("#optForce").checked, export: $("#optExport").checked });
  };
  $("#bExport").onclick = () => startJob("/api/export", { ids: [...selected] });

  // ------------------------------------------------------------ 名詞表
  let G = { terms: [] };
  async function loadGlossary() {
    G = await api("/api/glossary");
    const types = [...new Set(G.terms.map((t) => t.type))].sort();
    const cur = $("#gType").value;
    $("#gType").innerHTML = '<option value="">全部類型</option>' + types.map((t) => "<option" + (t === cur ? " selected" : "") + ">" + esc(t) + "</option>").join("");
    fillRuns();
    renderGlossary();
  }
  // 新增批次：同一次工作新增的名詞有相同的 added（工作開始時間）；舊資料沒有記錄
  function runsOf() {
    const n = {};
    G.terms.forEach((t) => { if (t.added) n[t.added] = (n[t.added] || 0) + 1; });
    return Object.keys(n).sort().reverse().map((k) => [k, n[k]]);
  }
  function fillRuns() {
    const cur = $("#gRun").value, runs = runsOf();
    const old = G.terms.filter((t) => !t.added).length;
    $("#gRun").innerHTML = '<option value="">全部（最近一批置頂）</option>' +
      runs.map(([k, n], j) => '<option value="' + esc(k) + '">' + (j ? "" : "最近一批：") + esc(k.slice(0, 16)) + "（" + n + " 筆）</option>").join("") +
      (old ? '<option value="-">未記錄時間（' + old + " 筆）</option>" : "");
    if ([...$("#gRun").options].some((o) => o.value === cur)) $("#gRun").value = cur;
  }
  function renderGlossary() {
    const q = $("#gSearch").value.trim(), ty = $("#gType").value, run = $("#gRun").value;
    const latest = (runsOf()[0] || [])[0];
    let rows = G.terms.map((t, i) => [t, i]).filter(([t]) => (!q || t.src.includes(q) || t.tgt.includes(q) || (t.note || "").includes(q)) && (!ty || t.type === ty) &&
      (!run || (run === "-" ? !t.added : t.added === run)));
    const row = ([t, i]) => '<tr data-i="' + i + '" class="' + (t.locked ? "locked" : "") + (latest && t.added === latest ? " new" : "") + '"><td><input type="text" data-k="src" value="' + esc(t.src) + '"></td><td><input type="text" data-k="tgt" value="' + esc(t.tgt) + '"></td><td><input type="text" data-k="type" value="' + esc(t.type) + '" style="width:5em"></td><td><input type="text" data-k="note" value="' + esc(t.note) + '"></td><td class="muted">' + esc(t.source || "") + '</td><td class="muted nowrap">' + esc((t.added || "").slice(0, 16)) + '</td><td><input type="checkbox" data-k="locked"' + (t.locked ? " checked" : "") + '></td><td><button class="btn small danger" data-del="' + i + '">刪</button></td></tr>';
    const head = (txt) => '<tr class="ghead"><td colspan="8">' + esc(txt) + "</td></tr>";
    if (!run && latest) {
      // 「全部」：最近一批集中在最上面，其餘照原本的順序
      const top = rows.filter(([t]) => t.added === latest), rest = rows.filter(([t]) => t.added !== latest);
      $("#gTable tbody").innerHTML = (top.length ? head("最近一批新增：" + latest.slice(0, 16) + "（" + top.length + " 筆）") + top.map(row).join("") : "") +
        (rest.length ? head("其他名詞（" + rest.length + " 筆）") + rest.map(row).join("") : "");
    } else {
      $("#gTable tbody").innerHTML = rows.map(row).join("");
    }
    const by = {}; G.terms.forEach((t) => (by[t.source || "?"] = (by[t.source || "?"] || 0) + 1));
    $("#gInfo").textContent = "共 " + G.terms.length + " 筆（" + Object.entries(by).map(([k, v]) => k + " " + v).join("、") + "）";
  }
  $("#gTable").addEventListener("input", (e) => {
    const tr = e.target.closest("tr"); if (!tr) return;
    const t = G.terms[+tr.dataset.i], k = e.target.dataset.k;
    if (k === "locked") t.locked = e.target.checked; else t[k] = e.target.value;
    if (k !== "locked" && t.source !== "使用者指定") { t.source = "使用者指定"; t.locked = true; }
    $("#gSave").textContent = "儲存名詞表 *";
  });
  $("#gTable").addEventListener("click", (e) => { const d = e.target.dataset.del; if (d !== undefined) { G.terms.splice(+d, 1); fillRuns(); renderGlossary(); $("#gSave").textContent = "儲存名詞表 *"; } });
  $("#gSearch").addEventListener("input", renderGlossary);
  $("#gType").addEventListener("change", renderGlossary);
  $("#gRun").addEventListener("change", renderGlossary);
  $("#gAdd").onclick = () => { G.terms.unshift({ src: "", tgt: "", type: "人名", note: "", source: "使用者指定", locked: true, added: new Date().toLocaleString("sv").slice(0, 19) }); fillRuns(); $("#gRun").value = ""; $("#gSearch").value = ""; renderGlossary(); $("#gTable input").focus(); };
  $("#gSave").onclick = async () => {
    G.terms = G.terms.filter((t) => t.src.trim());
    const r = await api("/api/glossary", { terms: G.terms });
    $("#gSave").textContent = "儲存名詞表"; $("#gInfo").textContent = "已儲存 " + r.count + " 筆";
  };

  // ------------------------------------------------------------ 校對
  function fillReviewSelect() {
    const cur = $("#rStory").value;
    $("#rStory").innerHTML = (VIS.length ? VIS : visible()).map((c) => '<optgroup label="' + esc(c.name_zh || c.name) + '">' + c.stories.map((s) => '<option value="' + s.storyId + '">' + esc(s.subTitle + " " + (s.title_zh || s.title)) + (s.zh ? " ✓" : "") + "</option>").join("") + "</optgroup>").join("");
    if (cur) $("#rStory").value = cur;
  }
  let R = null;
  async function loadReview() {
    const id = $("#rStory").value; if (!id) return;
    R = await api("/api/story?id=" + id);
    $("#rTitle").value = R.title_zh || "";
    $("#rTitle").placeholder = R.title;
    renderReview();
  }
  function renderReview() {
    const warn = {}; R.warnings.forEach((w, k) => (warn[w.i] = (warn[w.i] || []).concat([[k, w]])));
    const only = $("#rWarnOnly").checked;
    const row = ([k, w]) => '<div class="wi"><span>' + esc(w.type + "：" + w.msg) + '</span><button class="btn tiny ok" data-act="accept" data-k="' + k + '" title="依照這則警告自動修改右邊的譯文並儲存">接受</button><button class="btn tiny" data-act="reject" data-k="' + k + '" title="刪除這則警告，譯文不變">拒絕</button></div>';
    $("#rList").innerHTML = R.lines.filter((l) => !only || warn[l.i]).map((l) => '<div class="line' + (warn[l.i] ? " warn" : "") + '" data-line="' + l.i + '"><div class="no">#' + l.i + '<br><a href="/output/player.html?id=' + R.id + "&at=" + l.i + '" target="_blank" rel="noopener">▶播放</a></div><div><div class="sp">' + esc(l.sp.join("・") || "旁白") + '</div><div class="ja">' + esc(l.ja) + '</div></div><div><textarea data-i="' + l.i + '">' + esc(l.i in edits ? edits[l.i] : l.zh) + "</textarea></div>" + (warn[l.i] ? '<div class="w">' + warn[l.i].map(row).join("") + "</div>" : "") + "</div>").join("");
    $("#rInfo").textContent = R.lines.length + " 句，" + R.lines.filter((l) => l.zh).length + " 句已有譯文，警告 " + R.warnings.length + (R.model ? "（" + R.model + "）" : "");
  }
  const edits = {};
  $("#rList").addEventListener("input", (e) => { if (e.target.dataset.i) { edits[e.target.dataset.i] = e.target.value; $("#rSave").textContent = "儲存修改 *"; } });
  // 警告的「接受」／「拒絕」：接受＝依建議修改該句並儲存；拒絕＝刪除警告（記住，之後重新驗證也不再出現），譯文不變
  $("#rList").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]"); if (!b) return;
    const w = R.warnings[+b.dataset.k]; if (!w) return;
    const box = b.closest(".wi");
    const body = { id: R.id, i: w.i, type: w.type, msg: w.msg, action: b.dataset.act };
    if (w.i in edits) body.text = edits[w.i];
    box.querySelectorAll("button").forEach((x) => (x.disabled = true));
    const note = document.createElement("span"); note.className = "muted"; note.textContent = b.dataset.act === "accept" ? " 修改中…" : " 處理中…"; box.appendChild(note);
    let r;
    try { r = await api("/api/warning", body); } catch (err) {
      note.className = "bad"; note.textContent = " " + err.message;
      box.querySelectorAll("button").forEach((x) => (x.disabled = false)); return;
    }
    const l = R.lines.find((x) => x.i === w.i); if (l) l.zh = r.text;
    delete edits[w.i];
    if (!Object.keys(edits).length) $("#rSave").textContent = "儲存修改";
    R.warnings = r.warnings;
    renderReview();
    const msg = b.dataset.act === "reject" ? "#" + w.i + " 已拒絕警告（譯文未變）"
      : "#" + w.i + " 已依警告修改並儲存（" + r.how + "）" + (r.resolved ? "" : "，但這則警告仍在，請手動檢查");
    $("#rInfo").textContent += "　" + msg + "（播放器開啟這一話時會自動更新）";
  });
  $("#rStory").addEventListener("change", loadReview);
  $("#rWarnOnly").addEventListener("change", () => R && renderReview());
  $("#rSave").onclick = async () => {
    const r = await api("/api/story", { id: R.id, title_zh: $("#rTitle").value, lines: edits });
    for (const k in edits) delete edits[k];
    $("#rSave").textContent = "儲存修改";
    await loadReview();
    $("#rInfo").textContent += "　已儲存（播放器開啟這一話時會自動更新）";
  };

  // ------------------------------------------------------------ 設定
  let prov = "anthropic";
  function showProv(p) {
    prov = p;
    $$("#sProv label").forEach((l) => l.classList.toggle("on", l.dataset.p === p));
    $$(".psec").forEach((d) => d.classList.toggle("on", d.dataset.p === p || (d.dataset.p === "local" && p !== "anthropic")));
    $("#connInfo").textContent = ""; $("#connInfo").className = "muted";
  }
  function fillModels(sel, models, current) {
    const ids = models.map((m) => m.id);
    if (current && !ids.includes(current)) models = [{ id: current, label: current + "（目前設定）" }].concat(models);
    sel.innerHTML = (models.length ? "" : '<option value="">（請先取得模型清單）</option>') + models.map((m) => '<option value="' + esc(m.id) + '">' + esc(m.label) + "</option>").join("");
    if (current) sel.value = current;
  }
  async function listModels(p) {
    const url = p === "ollama" ? $("#oUrl").value.trim() : $("#vUrl").value.trim();
    const key = p === "ollama" ? $("#oKey").value.trim() : $("#vKey").value.trim();
    const info = $("#connInfo");
    info.className = "muted"; info.textContent = "連線中…";
    const r = await api("/api/models?provider=" + p + "&url=" + encodeURIComponent(url) + (key ? "&key=" + encodeURIComponent(key) : ""));
    if (!r.ok) { info.className = "bad"; info.textContent = "連線失敗：" + r.error; return; }
    const sel = p === "ollama" ? $("#oModel") : $("#vModel");
    fillModels(sel, r.models, sel.value || (p === "ollama" ? settings.ollama_model : settings.vllm_model));
    info.className = "ok"; info.textContent = "連線成功（" + r.ms + " ms），找到 " + r.models.length + " 個模型。";
  }
  $("#setForm").addEventListener("click", (e) => { const b = e.target.closest("[data-list]"); if (b) listModels(b.dataset.list); });
  $("#sProv").addEventListener("change", (e) => { if (e.target.name === "prov") showProv(e.target.value); });

  async function loadSettings() {
    settings = await api("/api/settings");
    const p = $("#keyPill");
    p.textContent = "翻譯引擎：" + settings.engine_desc + (settings.provider === "anthropic" && settings.api_key_hint ? " " + settings.api_key_hint : "");
    p.className = "pill " + (settings.engine_ready ? "ok" : "bad");
    $("#sProv").innerHTML = Object.entries(settings.providers).map(([k, v]) => '<label data-p="' + k + '"><input type="radio" name="prov" value="' + k + '"' + (k === settings.provider ? " checked" : "") + "> " + esc(v) + "</label>").join("");
    showProv(settings.provider);
    $("#sModel").innerHTML = Object.entries(settings.models).map(([k, v]) => '<option value="' + k + '">' + esc(v.label) + "</option>").join("");
    $("#sModel").value = settings.model; $("#sEffort").value = settings.effort; $("#sWorkers").value = settings.workers;
    $("#oUrl").value = settings.ollama_url || ""; $("#vUrl").value = settings.vllm_url || "";
    $("#oKey").placeholder = settings.ollama_key_set ? "（已設定，留空不變）" : "（未設定）";
    $("#vKey").placeholder = settings.vllm_key_set ? "（已設定，留空不變）" : "（未設定）";
    fillModels($("#oModel"), [], settings.ollama_model); fillModels($("#vModel"), [], settings.vllm_model);
    $("#oManual").value = ""; $("#vManual").value = "";
    $("#oCtx").value = settings.num_ctx; $("#oThink").value = settings.ollama_think || "off"; $("#sTemp").value = settings.temperature; $("#sBatch").value = settings.batch_lines || 0;
    $("#sGame").value = settings.game_dir; $("#sRefs").value = settings.refs || ""; $("#sRules").value = settings.extra_rules || "";
  }
  $("#keyPill").onclick = () => showTab("settings");
  $("#setForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { provider: prov, model: $("#sModel").value, effort: $("#sEffort").value, workers: +$("#sWorkers").value || 3,
      game_dir: $("#sGame").value, refs: $("#sRefs").value, extra_rules: $("#sRules").value,
      ollama_url: $("#oUrl").value.trim(), ollama_model: $("#oManual").value.trim() || $("#oModel").value,
      vllm_url: $("#vUrl").value.trim(), vllm_model: $("#vManual").value.trim() || $("#vModel").value,
      num_ctx: +$("#oCtx").value || 16384, ollama_think: $("#oThink").value, temperature: parseFloat($("#sTemp").value) || 0.3, batch_lines: +$("#sBatch").value || 0 };
    if ($("#sKey").value.trim()) body.api_key = $("#sKey").value.trim();
    if ($("#oKey").value.trim()) body.ollama_key = $("#oKey").value.trim();
    if ($("#vKey").value.trim()) body.vllm_key = $("#vKey").value.trim();
    await api("/api/settings", body);
    ["#sKey", "#oKey", "#vKey"].forEach((k) => ($(k).value = ""));
    await loadSettings(); updateSel();
    $("#sInfo").textContent = "已儲存。目前引擎：" + settings.engine_desc;
  });

  // ------------------------------------------------------------ 自動更新（程式與劇本分開）
  const KIND = { program: "程式", scripts: "劇本" };
  let UPD = null;
  const ver = (v) => (v && v.sha ? (v.date || "日期不明") + "（" + v.sha.slice(0, 7) + "）" : "未知");
  const fmtTime = (t) => new Date(t * 1000).toLocaleString("zh-TW", { hour12: false });
  async function loadUpdate(fn) {
    try { UPD = await (fn ? fn() : api("/api/update")); } catch (e) { if (fn) alert(e.message); return; }
    renderUpdate();
    // 檢查中，或剛啟動、自動檢查還沒跑完：稍後再讀一次
    if (UPD.checking || (!UPD.checked_at && !UPD.error && (UPD.enabled.program || UPD.enabled.scripts))) setTimeout(() => loadUpdate(), 3000);
  }
  function renderUpdate() {
    const u = UPD, kinds = ["program", "scripts"].filter((k) => u[k].notify);
    const bar = $("#updBar");
    bar.hidden = !kinds.length;
    bar.innerHTML = kinds.map((k) => "<span>" + KIND[k] + "有新版本 " + ver(u[k].latest) + (u[k].items.length ? "（" + u[k].items.length + " 項更新）" : "") +
      ' <button class="btn tiny" data-upd="' + k + '">查看更新</button></span>').join("");
    $('.tabs button[data-tab="settings"]').classList.toggle("dot", kinds.length > 0);
    const row = (k) => {
      const r = u[k];
      let st = "";
      if (r.available) st = '<b class="new">有新版本：' + ver(r.latest) + "</b>" + (r.skipped ? '<span class="muted">（已略過）</span>' : "") +
        ' <button type="button" class="btn tiny" data-upd="' + k + '">查看更新</button>';
      else if (u.checked_at) st = '<span class="okc">已是最新</span>';
      if (r.rollback) st += ' <button type="button" class="btn tiny" data-rb="' + k + '">還原上一版</button>';
      return '<div class="vrow"><span class="vk">' + KIND[k] + "版本</span><span>" + ver(r.current) + "</span>" + st + "</div>";
    };
    $("#updBox").innerHTML = "<legend>版本與更新</legend>" + row("program") + row("scripts") +
      '<div class="vrow">' + ["program", "scripts"].map((k) => '<label class="chk"><input type="checkbox" data-en="' + k + '"' + (u.enabled[k] ? " checked" : "") + "> 自動檢查" + KIND[k] + "更新</label>").join("") + "</div>" +
      '<div class="vrow"><button type="button" class="btn small" id="updCheck"' + (u.checking || u.busy ? " disabled" : "") + ">" + (u.checking ? "檢查中…" : "立即檢查") + "</button>" +
      '<span class="muted">' + (u.checked_at ? "上次檢查：" + fmtTime(u.checked_at) : "尚未檢查") + "</span>" + (u.error ? '<span class="bad">' + esc(u.error) + "</span>" : "") + "</div>" +
      (u.mode === "git" ? '<p class="muted">這個資料夾是用 git 下載的：有新版本時請用 <code>git pull</code> 更新。</p>' : "") +
      (u.mode === "unknown" ? '<p class="muted">無法判斷目前的版本（不是從 GitHub 下載的 ZIP）：更新時會以 GitHub 上的檔案為準，被取代的檔案會先備份。</p>' : "") +
      '<p class="muted">開啟自動檢查時，啟動時和之後每天會檢查一次 GitHub 上的新版本（只讀取公開的專案資料，不會送出任何個人資料）。更新前會備份被取代的檔案，可以還原上一版。</p>';
  }
  function openUpdate(k) {
    const r = UPD[k], d = $("#updDlg");
    let h = "<h3>" + KIND[k] + "更新</h3><p>目前版本 " + ver(r.current) + " → 最新版本 <b>" + ver(r.latest) + "</b></p>";
    if (r.items.length) h += '<div class="items">' + r.items.map((c) => '<div class="it"><div class="ih"><span class="d">' + esc(c.date) + "</span>" + esc(c.title) +
      '<span class="muted">' + c.sha.slice(0, 7) + "</span></div>" + (c.items.length ? "<ul>" + c.items.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ul>" : "") + "</div>").join("") + "</div>";
    if (k === "scripts" && r.summary) {
      const s = r.summary, T = s.titles || {};
      const name = (i) => esc(i) + (T[i] ? "「" + esc(T[i]) + "」" : "");
      const parts = [];
      if (s.added.length) parts.push("新增 " + s.added.length + " 話");
      if (s.modified.length) parts.push("修正 " + s.modified.length + " 話");
      if (s.deleted.length) parts.push("移除 " + s.deleted.length + " 話");
      if (s.glossary) parts.push("名詞表更新");
      if (s.chapters) parts.push("章節標題更新");
      if (parts.length) h += "<p><b>" + parts.join("、") + "</b></p>";
      if (s.added.length || s.modified.length) h += "<details><summary>查看更新的各話</summary>" + (s.added.length ? "<p>新增：" + s.added.map(name).join("、") + "</p>" : "") +
        (s.modified.length ? "<p>修正：" + s.modified.map(name).join("、") + "</p>" : "") + "</details>";
      if (r.conflicts.length) h += '<div class="conf"><p>下列劇本你自己修改過（或自己翻譯過），預設<b>保留你的版本</b>；勾選的會換成新版（你的版本會備份）：</p>' +
        '<label><input type="checkbox" id="confAll"> 全部換成新版</label>' + r.conflicts.map((p) => {
          const id = p.replace(/^work\/zh\//, "").replace(/\.json$/, "");
          return '<label><input type="checkbox" data-take="' + esc(p) + '"> ' + (/^\d+$/.test(id) ? name(+id) : esc(p)) + "</label>";
        }).join("") + "</div>";
    }
    if (k === "program") {
      h += '<p class="muted">更新完成後翻譯器會自動重新啟動。</p>';
      if (r.local_changed && r.local_changed.length) h += '<p class="bad">下列程式檔你修改過，更新時會被取代（舊檔會備份）：' + r.local_changed.map(esc).join("、") + "</p>";
    }
    if (r.unknown_base) h += '<p class="muted">無法判斷目前的版本：會以 GitHub 上的檔案為準更新，被取代的檔案會先備份。</p>';
    $(".body", d).innerHTML = h;
    $(".btns", d).innerHTML = (UPD.mode === "git" ? '<span class="muted">請用 git pull 更新</span>' : '<button class="btn primary" data-act="apply">更新' + KIND[k] + "</button>") +
      (r.skipped ? "" : '<button class="btn" data-act="skip">略過這個版本</button>') + '<button class="btn" data-act="close">關閉</button>';
    d.dataset.kind = k;
    d.showModal();
  }
  $("#updDlg").addEventListener("click", async (e) => {
    const d = $("#updDlg"), k = d.dataset.kind;
    if (e.target.id === "confAll") { $$("[data-take]", d).forEach((c) => (c.checked = e.target.checked)); return; }
    const b = e.target.closest("[data-act]");
    if (!b) return;
    if (b.dataset.act === "close") d.close();
    else if (b.dataset.act === "skip") { await loadUpdate(() => api("/api/update/skip", { kind: k })); d.close(); }
    else if (b.dataset.act === "apply") {
      const take = $$("[data-take]:checked", d).map((c) => c.dataset.take);
      d.close();
      startJob("/api/update/apply", { kind: k, take });
    }
  });
  document.addEventListener("click", (e) => {
    const u = e.target.closest("[data-upd]");
    if (u) { openUpdate(u.dataset.upd); return; }
    const rb = e.target.closest("[data-rb]");
    if (rb) {
      const k = rb.dataset.rb, r = UPD[k].rollback;
      if (confirm("把" + KIND[k] + "還原到 " + r.time + " 更新前的版本 " + ver(r.from) + "？" + (k === "program" ? "\n完成後翻譯器會自動重新啟動。" : ""))) startJob("/api/update/rollback", { kind: k });
      return;
    }
    if (e.target.id === "updCheck") { e.target.disabled = true; e.target.textContent = "檢查中…"; loadUpdate(() => api("/api/update/check", {})); }
  });
  $("#updBox").addEventListener("change", (e) => {
    const k = e.target.dataset.en;
    if (k) loadUpdate(() => api("/api/update/enabled", { [k]: e.target.checked }));
  });
  async function waitRestart() {
    if ($(".restarting")) return;
    const ov = document.createElement("div");
    ov.className = "restarting"; ov.textContent = "翻譯器重新啟動中…";
    document.body.append(ov);
    await new Promise((r) => setTimeout(r, 3000));
    for (let i = 0; i < 180; i++) {
      try { await api("/api/update"); location.reload(); return; } catch (e) { /* 還在重新啟動 */ }
      await new Promise((r) => setTimeout(r, 1000));
    }
    ov.textContent = "翻譯器沒有自動重新啟動，請關閉視窗後重新執行啟動器。";
  }

  loadSettings().then(loadChapters);
  loadUpdate();
  setTimeout(() => loadUpdate(), 8000);      // 啟動時的自動檢查在伺服器啟動幾秒後才開始
  setInterval(() => { if (!$("#updDlg").open) loadUpdate(); }, 10 * 60 * 1000);
  if (location.hash === "#settings") showTab("settings");
})();
