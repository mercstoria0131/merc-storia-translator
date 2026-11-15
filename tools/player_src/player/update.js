/* 有新版本時，在故事選單的「設定」按鈕加上紅點，設定視窗裡提示到翻譯器更新（版本資訊由翻譯器提供）。 */
(function () {
  "use strict";
  fetch("/api/update").then((r) => (r.ok ? r.json() : null)).then((u) => {
    if (!u || u.error) return;
    const names = { program: "程式", scripts: "劇本" };
    const ks = ["program", "scripts"].filter((k) => u[k] && u[k].notify);
    if (!ks.length) return;
    const st = document.createElement("style");
    st.textContent = "#btnSet.upd::after{content:'';position:absolute;right:-4px;top:-4px;width:14px;height:14px;border-radius:50%;background:#d8452a;border:2px solid #fff3d6}" +
      ".updnote{margin:0 0 10px;padding:8px 10px;border-radius:8px;background:#f6d27a;color:#5a3b22}.updnote a{color:#7a2a14}";
    document.head.append(st);
    const b = document.getElementById("btnSet");
    if (b) b.classList.add("upd");
    const f = document.querySelector("#dlg form");
    if (f) {
      const p = document.createElement("p");
      p.className = "updnote";
      p.innerHTML = ks.map((k) => names[k]).join("和") + '有新版本，請到<a href="/#settings" target="_blank" rel="noopener">翻譯器的「設定」</a>更新。';
      f.prepend(p);
    }
  }).catch(() => { /* 沒有連上翻譯器時不提示 */ });
})();
