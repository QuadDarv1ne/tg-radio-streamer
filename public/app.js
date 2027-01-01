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
  // Чистые URL (/metrics) и file:// (metrics.html) должны подсвечивать один
  // и тот же пункт меню — сравниваем без расширения .html.
  const norm = (p) => (p || "").replace(/\.html$/, "") || "index";
  const here = norm(location.pathname.split("/").pop());
  document.querySelectorAll(".site-menu a[href]").forEach((a) => {
    const target = norm(a.getAttribute("href").split("/").pop());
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
      // «Сейчас в эфире»: живой источник из /api/status (нужен токен на /api/*)
      try {
        const api = window.TGRadioApi;
        const res = await api.status();
        const nowItem = document.getElementById("st-now-item");
        if (res.ok && res.data && nowItem) {
          const np = res.data.now_playing || {};
          nowItem.hidden = !np.title;
          setItem("st-now", np.kind === "playlist" ? `🎵 ${np.title}` : `📻 ${np.title}`, "is-ok");
        }
      } catch (_) {
        /* нет токена — блок просто скрыт */
      }
    })();
  }

  // ---------- каталог станций (stations.html) ----------
  const grid = document.getElementById("stations-grid");
  if (grid && Array.isArray(window.RADIO_STATIONS)) {
    initStations();
  }

  function initStations() {
    const search = document.getElementById("station-search");
    const note = document.getElementById("stations-empty");
    const card = document.getElementById("onair-card");
    const targetSelect = document.getElementById("onair-target");
    const favOnly = document.getElementById("onair-fav-only");
    const state = document.getElementById("onair-state");
    const tokenHint = document.getElementById("stations-token-hint");
    const api = window.TGRadioApi;

    // id станции → данные из /api/stations (избранное); каталог без API работает как раньше
    const byId = new Map();
    let filter = "";
    let busy = false;

    const setState = (text, cls) => {
      if (!state) return;
      state.textContent = text || "";
      state.className = "onair-state" + (cls ? " " + cls : "");
    };

    const currentTarget = () => (targetSelect && targetSelect.value ? targetSelect.value : "");

    const onAir = async (station) => {
      const target = currentTarget();
      if (!target) {
        setState("выберите цель", "is-bad");
        return;
      }
      if (busy) return;
      const ok = window.confirm(`Включить «${station.title}» в эфир цели «${target}»?`);
      if (!ok) return;
      busy = true;
      setState(`включаем «${station.title}»…`);
      const res = await api.setStation(target, station.id);
      busy = false;
      if (res.ok) {
        setState(`«${station.title}» — в эфире цели «${target}»`, "is-ok");
        refreshTargets();
      } else {
        setState(res.error || "не получилось", "is-bad");
      }
    };

    const onFavorite = async (station, button) => {
      if (busy) return;
      busy = true;
      button.disabled = true;
      const res = await api.toggleFavorite(station.id);
      busy = false;
      button.disabled = false;
      if (res.ok) {
        const fav = Array.isArray(res.data && res.data.favorites) ? res.data.favorites : [];
        const marked = fav.includes(station.id);
        station.favorite = marked;
        button.textContent = marked ? "★" : "☆";
        button.setAttribute("aria-pressed", String(marked));
        button.classList.toggle("is-on", marked);
        setState(marked ? `«${station.title}» в избранном` : `«${station.title}» убрана из избранного`);
      } else {
        setState(res.error || "не получилось", "is-bad");
      }
    };

    const render = () => {
      const q = filter.trim().toLowerCase();
      grid.replaceChildren();
      let shown = 0;
      for (const st of window.RADIO_STATIONS) {
        const info = byId.get(st.id) || {};
        const favorite = info.favorite != null ? info.favorite : Boolean(st.favorite);
        if (favOnly && favOnly.checked && !favorite) continue;
        const line = `${st.title} ${st.genre}`.toLowerCase();
        if (q && !line.includes(q)) continue;
        shown += 1;

        const entry = document.createElement("article");
        entry.className = "station";

        const head = document.createElement("div");
        head.className = "station-head";
        const name = document.createElement("div");
        name.className = "station-name";
        name.textContent = st.title;
        head.append(name);

        if (api && api.hasToken()) {
          const star = document.createElement("button");
          star.type = "button";
          star.className = "star-btn" + (favorite ? " is-on" : "");
          star.textContent = favorite ? "★" : "☆";
          star.title = favorite ? "Убрать из избранного" : "В избранное";
          star.setAttribute("aria-pressed", String(favorite));
          star.addEventListener("click", () => onFavorite(st, star));
          head.append(star);
        }
        entry.append(head);

        const genre = document.createElement("div");
        genre.className = "station-genre";
        genre.textContent = st.genre;
        entry.append(genre);

        if (st.nativeAac) {
          const tags = document.createElement("div");
          tags.className = "station-tags";
          const tag = document.createElement("span");
          tag.className = "tag is-aac";
          tag.textContent = "AAC без перекодирования";
          tags.append(tag);
          entry.append(tags);
        }

        if (api && api.hasToken()) {
          const actions = document.createElement("div");
          actions.className = "station-actions";
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "btn is-small";
          btn.textContent = "В эфир";
          btn.addEventListener("click", () => onAir(st));
          actions.append(btn);
          entry.append(actions);
        }
        grid.append(entry);
      }
      if (note) note.hidden = shown > 0;
    };

    const refreshTargets = async () => {
      if (!targetSelect || !api) return;
      const res = await api.status();
      if (!res.ok) {
        setState(res.error || "цели недоступны", "is-bad");
        return;
      }
      const targets = Array.isArray(res.data.targets) ? res.data.targets : [];
      const names = targets.map((t) => String(t.name || "")).filter(Boolean);
      const previous = targetSelect.value;
      targetSelect.replaceChildren();
      for (const name of names) {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        targetSelect.append(opt);
      }
      if (previous && names.includes(previous)) targetSelect.value = previous;
      setState(names.length ? "" : "цели не настроены", names.length ? null : "is-bad");
    };

    const loadCatalog = async () => {
      if (!api || !api.hasToken()) {
        if (tokenHint) tokenHint.hidden = false;
        if (card) card.hidden = true;
        render();
        return;
      }
      if (tokenHint) tokenHint.hidden = true;
      const res = await api.stations();
      if (res.ok && Array.isArray(res.data.stations)) {
        byId.clear();
        for (const st of res.data.stations) byId.set(st.id, st);
      }
      if (card) card.hidden = false;
      render();
      await refreshTargets();
    };

    if (search) search.addEventListener("input", () => { filter = search.value; render(); });
    if (favOnly) favOnly.addEventListener("change", render);
    if (targetSelect) targetSelect.addEventListener("change", () => setState(""));

    render();
    loadCatalog();
    initPlaylistsAndQuality(api);
  }

  // ---------- плейлисты и качество звука (stations.html, нужен токен) ----------
  function initPlaylistsAndQuality(api) {
    const plCard = document.getElementById("playlists-card");
    const plList = document.getElementById("playlists-list");
    const plState = document.getElementById("playlists-state");
    const nowLine = document.getElementById("now-playing-line");
    const qCard = document.getElementById("quality-card");
    const qBitrate = document.getElementById("q-bitrate");
    const qLoudnorm = document.getElementById("q-loudnorm");
    const qState = document.getElementById("quality-state");
    if (!plCard || !qCard || !api) return;

    // objectURL текущих обложек плейлистов — освобождаем при каждой перезагрузке списка
    const playlistCoverUrls = [];

    const setPlState = (text, cls) => {
      if (!plState) return;
      plState.textContent = text || "";
      plState.className = "onair-state" + (cls ? " " + cls : "");
    };
    const setQState = (text, cls) => {
      if (!qState) return;
      qState.textContent = text || "";
      qState.className = "onair-state" + (cls ? " " + cls : "");
    };
    const setNowLine = (np) => {
      if (!nowLine) return;
      if (!np || !np.title) {
        nowLine.textContent = "";
        return;
      }
      nowLine.textContent = np.kind === "playlist" ? `🎵 Сейчас в эфире: ${np.title}` : `📻 Сейчас в эфире: ${np.title}`;
    };

    const loadPlaylists = async () => {
      const res = await api.playlists();
      if (!res.ok) {
        if (res.status === 401) return; // нет токена — блоки скрыты
        setPlState(res.error || "плейлисты недоступны", "is-bad");
        return;
      }
      const data = res.data || {};
      setNowLine(data.now_playing);
      const pls = Array.isArray(data.playlists) ? data.playlists : [];
      plCard.hidden = false;
      if (plList) {
        // предыдущие objectURL обложек освобождаем (иначе течёт память при перезагрузках)
        for (const url of playlistCoverUrls) URL.revokeObjectURL(url);
        playlistCoverUrls.length = 0;
        plList.replaceChildren();
        for (const pl of pls) {
          const entry = document.createElement("article");
          entry.className = "station";
          const head = document.createElement("div");
          head.className = "station-head";
          const name = document.createElement("div");
          name.className = "station-name";
          name.textContent = `🎵 ${pl.title || pl.id}`;
          head.append(name);
          entry.append(head);
          if (pl.cover && window.TGRadioApi.hasToken()) {
            const img = document.createElement("img");
            img.className = "playlist-cover";
            img.alt = "";
            img.loading = "lazy";
            entry.append(img);
            api.playlistCoverBlob(pl.id).then((blob) => {
              if (!blob) return;
              const url = URL.createObjectURL(blob);
              playlistCoverUrls.push(url);
              img.src = url;
            });
          }
          const genre = document.createElement("div");
          genre.className = "station-genre";
          const count = Array.isArray(pl.tracks) ? pl.tracks.length : 0;
          genre.textContent = `треков: ${count}`;
          entry.append(genre);
          const actions = document.createElement("div");
          actions.className = "station-actions";
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "btn is-small";
          const current = String(data.current || "");
          const isCurrent = current === `playlist:${pl.id}`;
          btn.textContent = isCurrent ? "играет" : "В эфир";
          if (isCurrent) btn.disabled = true;
          btn.addEventListener("click", async () => {
            if (!window.confirm(`Включить плейлист «${pl.title || pl.id}» как общий источник?`)) return;
            setPlState(`включаем «${pl.title || pl.id}»…`);
            const r2 = await api.setPlaylist(pl.id);
            if (r2.ok) {
              setPlState(`«${pl.title || pl.id}» — в эфире`, "is-ok");
              loadPlaylists();
            } else {
              setPlState(r2.error || "не получилось", "is-bad");
            }
          });
          actions.append(btn);
          entry.append(actions);
          plList.append(entry);
        }
        if (!pls.length) {
          const p = document.createElement("p");
          p.className = "card-note";
          p.textContent = "Плейлистов пока нет — положите mp3 и playlist.json в data/playlists/<id>/ на сервере.";
          plList.append(p);
        }
      }
    };

    const loadQuality = async () => {
      const res = await api.getSettings();
      if (!res.ok) {
        if (res.status !== 401) setQState(res.error || "настройки недоступны", "is-bad");
        return;
      }
      qCard.hidden = false;
      const s = res.data.settings || {};
      if (qBitrate) qBitrate.value = String(s.audio_aac_bitrate || "192k");
      if (qLoudnorm) qLoudnorm.checked = Boolean(s.audio_loudnorm);
    };

    const saveQuality = async (applyToStreams) => {
      const patch = {
        audio_aac_bitrate: qBitrate ? qBitrate.value : null,
        audio_loudnorm: qLoudnorm ? qLoudnorm.checked : null,
        apply_to_streams: Boolean(applyToStreams),
      };
      setQState(applyToStreams ? "применяем к эфирам…" : "сохраняем…");
      const res = await api.updateSettings(patch);
      if (res.ok) {
        setQState(applyToStreams ? "✅ применено — эфиры перезапускаются" : "✅ сохранено", "is-ok");
      } else {
        setQState(res.error || "не получилось", "is-bad");
      }
    };

    if (qBitrate) qBitrate.addEventListener("change", () => saveQuality(false));
    if (qLoudnorm) qLoudnorm.addEventListener("change", () => saveQuality(false));
    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "btn is-small";
    applyBtn.textContent = "Применить к эфирам";
    applyBtn.addEventListener("click", () => saveQuality(true));
    const qActions = document.createElement("div");
    qActions.className = "card-actions";
    qActions.append(applyBtn);
    (qCard.querySelector(".card-head") || qCard).append(qActions);

    if (api.hasToken()) {
      loadPlaylists();
      loadQuality();
    } else {
      const check = setInterval(() => {
        if (api.hasToken()) {
          clearInterval(check);
          loadPlaylists();
          loadQuality();
        }
      }, 3000);
    }
  }
})();
