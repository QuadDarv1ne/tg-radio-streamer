/* tg-radio-streamer: общая логика сайта.
   - меню: popover на узких экранах, inline на широких (measure по строке шапки);
   - aria-current="page" по имени файла;
   - статус воркера c /health на главной. */
(() => {
  "use strict";

  // ---------- меню ----------
  const header = document.querySelector(".site-header");
  const menuButton = document.querySelector(".menu-button");
  const menu = document.querySelector(".site-menu");

  if (header && menuButton && menu) {
    const inner = header.querySelector(".header-inner");
    let raf = 0;

    const applyLayout = () => {
      raf = 0;
      if (!inner) return;
      header.classList.add("is-measuring");
      header.classList.add("is-wide");
      const fits = inner.scrollWidth <= inner.clientWidth;
      header.classList.toggle("is-wide", fits);
      // popover только в узком layout; removeAttribute закрывает открытое меню
      if (fits) menu.removeAttribute("popover");
      else menu.setAttribute("popover", "auto");
      header.classList.remove("is-measuring");
    };

    const schedule = () => {
      if (!raf) raf = requestAnimationFrame(applyLayout);
    };

    // CSS anchor positioning поддержан? Тогда позицию popover задаёт CSS
    // (styles.css, @supports anchor-name) — JS-фолбэк не нужен и не должен
    // её перекрывать. Проверяем по anchor-name (Baseline), а не по
    // position-area (Limited) — иначе теряем нативное позиционирование.
    const supportsAnchor =
      typeof CSS !== "undefined" &&
      typeof CSS.supports === "function" &&
      CSS.supports("anchor-name: --a");

    // Фолбэк: ставим popover под кнопку вручную (top/right по кнопке).
    const placeMenu = () => {
      if (supportsAnchor) return;
      if (!header.classList.contains("is-wide") && menu.matches(":popover-open")) {
        const r = menuButton.getBoundingClientRect();
        menu.style.top = `${Math.round(r.bottom + 6)}px`;
        menu.style.right = `${Math.round(Math.max(8, window.innerWidth - r.right))}px`;
      }
    };
    menu.addEventListener("toggle", (e) => {
      if (e.newState === "open" && !supportsAnchor) {
        menu.style.top = "";
        menu.style.right = "";
        requestAnimationFrame(placeMenu);
      }
    });
    window.addEventListener("resize", placeMenu);

    applyLayout();
    const ro = new ResizeObserver(schedule);
    ro.observe(header);
    if (inner) ro.observe(inner);
  }

  // ---------- текущая страница ----------
  const here = location.pathname.split("/").pop() || "index.html";
  document.querySelectorAll(".site-menu a[href]").forEach((a) => {
    const target = a.getAttribute("href").split("/").pop() || "index.html";
    if (target === here) a.setAttribute("aria-current", "page");
  });

  // ---------- статус воркера и ресурсы (index.html) ----------
  const statusBox = document.getElementById("worker-status");
  if (statusBox) {
    const setItem = (id, text, cls) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = text;
      el.classList.remove("is-ok", "is-bad", "is-warn");
      if (cls) el.classList.add(cls);
    };
    const fmtBytes = (v) => {
      if (v == null) return "—";
      const units = ["Б", "КБ", "МБ", "ГБ", "ТБ"];
      let n = Number(v);
      let i = 0;
      while (n >= 1024 && i < units.length - 1) {
        n /= 1024;
        i += 1;
      }
      return `${i ? n.toFixed(1) : n} ${units[i]}`;
    };
    const fmtDuration = (v) => {
      const s = Math.max(0, Math.floor(Number(v) || 0));
      const d = Math.floor(s / 86400);
      const h = Math.floor((s % 86400) / 3600);
      const m = Math.floor((s % 3600) / 60);
      if (d) return `${d}д ${h}ч`;
      if (h) return `${h}ч ${m}м`;
      if (m) return `${m}м`;
      return `${s}с`;
    };
    const renderResources = (res) => {
      const r = res || {};
      const cpu = r.cpu || {};
      setItem(
        "st-cpu",
        cpu.percent != null ? `${cpu.percent}%${cpu.count ? ` · ${cpu.count} ядер` : ""}` : "—"
      );
      const mem = r.memory || {};
      setItem(
        "st-ram",
        mem.percent != null ? `${mem.percent}% (${fmtBytes(mem.used)}/${fmtBytes(mem.total)})` : "—"
      );
      const disk = r.disk || {};
      setItem(
        "st-disk",
        disk.percent != null ? `${disk.percent}% · свободно ${fmtBytes(disk.free)}` : "—"
      );
      const gpus = r.gpu || [];
      const gpuItem = document.getElementById("st-gpu-item");
      if (gpuItem) gpuItem.hidden = gpus.length === 0;
      setItem(
        "st-gpu",
        gpus.map((g) => `${g.util}% · ${g.mem_used_mb}/${g.mem_total_mb} МБ`).join(", ") || "—"
      );
    };
    (async () => {
      try {
        const r = await fetch("/health");
        const d = await r.json();
        const w = d.worker;
        setItem("st-bot", "работает", "is-ok");
        if (!w) {
          setItem("st-worker", "не подключён", "is-warn");
          return;
        }
        if (w.ok) {
          const streams =
            w.running_streams != null && w.targets_total != null
              ? `${w.running_streams}/${w.targets_total}`
              : "—";
          setItem("st-worker", "в эфире", "is-ok");
          setItem("st-streams", streams, streams === "—" ? null : "is-ok");
          setItem("st-uptime", fmtDuration(w.worker_uptime));
          setItem("st-version", w.version || "—");
          renderResources(w.resources);
        } else {
          setItem("st-worker", w.message ? w.message.slice(0, 60) : "недоступен", "is-bad");
        }
      } catch (_) {
        // статика без /health (локальный просмотр файла)
        setItem("st-bot", "работает", "is-ok");
        setItem("st-worker", "нет данных", "is-warn");
      }
    })();
  }

  // ---------- каталог станций (stations.html) ----------
  const grid = document.getElementById("stations-grid");
  if (grid && Array.isArray(window.RADIO_STATIONS)) {
    const search = document.getElementById("station-search");
    const note = document.getElementById("stations-empty");
    const render = (filter) => {
      const q = (filter || "").trim().toLowerCase();
      grid.replaceChildren();
      let shown = 0;
      for (const st of window.RADIO_STATIONS) {
        const line = `${st.title} ${st.genre}`.toLowerCase();
        if (q && !line.includes(q)) continue;
        shown += 1;
        const card = document.createElement("article");
        card.className = "station";
        const name = document.createElement("div");
        name.className = "station-name";
        name.textContent = st.title;
        const genre = document.createElement("div");
        genre.className = "station-genre";
        genre.textContent = st.genre;
        card.append(name, genre);
        if (st.nativeAac) {
          const tags = document.createElement("div");
          tags.className = "station-tags";
          const tag = document.createElement("span");
          tag.className = "tag is-aac";
          tag.textContent = "AAC без перекодирования";
          tags.append(tag);
          card.append(tags);
        }
        grid.append(card);
      }
      if (note) note.hidden = shown > 0;
    };
    if (search) {
      search.addEventListener("input", () => render(search.value));
    }
    render("");
  }
})();
