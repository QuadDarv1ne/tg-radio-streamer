/* tg-radio-streamer: страница «Метрики».

   Данные: GET /api/status (JSON) и GET /api/metrics (текст Prometheus).
   Токен — в localStorage, задаётся на этой же странице. */
(() => {
  "use strict";

  const api = window.TGRadioApi;
  if (!api) return;

  const $ = (id) => document.getElementById(id);
  const el = {
    tokenInput: $("token-input"),
    tokenReveal: $("token-reveal"),
    tokenSave: $("token-save"),
    tokenClear: $("token-clear"),
    tokenState: $("token-state"),
    streams: $("m-streams"),
    targets: $("m-targets"),
    uptime: $("m-uptime"),
    version: $("m-version"),
    encoder: $("m-encoder"),
    source: $("m-source"),
    note: $("metrics-note"),
    resList: $("res-list"),
    targetsBody: $("targets-body"),
    refresh: $("refresh-btn"),
    auto: $("auto-refresh"),
    copy: $("copy-metrics"),
    showRaw: $("show-raw"),
    raw: $("metrics-raw"),
  };

  const AUTO_MS = 15000;
  let autoTimer = 0;
  let lastRaw = "";

  const setText = (node, value) => {
    if (node) node.textContent = value;
  };

  const setNote = (text, bad) => {
    if (!el.note) return;
    el.note.textContent = text || "";
    el.note.classList.toggle("is-bad", Boolean(bad));
  };

  /* Данные из /api/status у целей только с running-стримами несут mtime-кэш
     last_error после рестартов; здесь важен только факт последнего сбоя. */
  const warnStalled = (targets) => {
    const stalled = targets.filter((t) => t && t.enabled && !t.running);
    if (!stalled.length) return false;
    const names = stalled.map((t) => String(t.name || "?")).join(", ");
    setNote(`включённые цели без эфира: ${names}`, true);
    return true;
  };

  /* ---------- токен ---------- */

  const syncTokenState = () => {
    const has = api.hasToken();
    if (el.tokenInput && document.activeElement !== el.tokenInput) {
      el.tokenInput.value = has ? api.getToken() : "";
    }
    setText(el.tokenState, has ? "токен задан" : "токен не задан");
    if (el.tokenState) el.tokenState.classList.toggle("is-ok", has);
    if (el.tokenState) el.tokenState.classList.toggle("is-bad", !has);
  };

  if (el.tokenSave) {
    el.tokenSave.addEventListener("click", async () => {
      const value = (el.tokenInput && el.tokenInput.value ? el.tokenInput.value : "").trim();
      api.setToken(value);
      syncTokenState();
      if (value) await refresh();
    });
  }

  if (el.tokenClear) {
    el.tokenClear.addEventListener("click", () => {
      api.clearToken();
      if (el.tokenInput) el.tokenInput.value = "";
      syncTokenState();
      setNote("токен убран", false);
    });
  }

  if (el.tokenReveal) {
    el.tokenReveal.addEventListener("click", () => {
      if (!el.tokenInput) return;
      const shown = el.tokenInput.type === "text";
      el.tokenInput.type = shown ? "password" : "text";
      el.tokenReveal.textContent = shown ? "Показать" : "Скрыть";
      el.tokenReveal.setAttribute("aria-pressed", String(!shown));
    });
  }

  /* ---------- сводка и ресурсы ---------- */

  const renderStatus = (data) => {
    const targets = Array.isArray(data.targets) ? data.targets : [];
    const running = targets.filter((t) => t && t.running).length;
    setText(el.streams, `${running}/${targets.length || data.targets_total || "—"}`);
    setText(el.targets, String(data.targets_total != null ? data.targets_total : targets.length));
    setText(el.uptime, api.fmtDuration(data.worker_uptime));
    setText(el.version, data.version || "—");
    setText(el.encoder, data.video_encoder || data.video_mode || "—");
    const src = String(data.source || "");
    setText(el.source, src ? src.replace(/^https?:\/\//, "").slice(0, 40) : "—");

    const res = data.resources || {};
    const cpu = res.cpu || {};
    const mem = res.memory || {};
    const disk = res.disk || {};
    const gpus = Array.isArray(res.gpu) ? res.gpu : [];

    setText($("sp-cpu-val"), api.fmtPercent(cpu.percent));
    setText($("sp-ram-val"), api.fmtPercent(mem.percent));
    setText($("sp-disk-val"), api.fmtPercent(disk.percent));

    const history = api.pushHistory({
      cpu: cpu.percent,
      ram: mem.percent,
      disk: disk.percent,
    });
    const series = (key) => history.map((p) => p[1][key]).filter((v) => v != null);
    api.drawSpark($("sp-cpu"), series("cpu"), "#7aa2f7");
    api.drawSpark($("sp-ram"), series("ram"), "#9ece6a");
    api.drawSpark($("sp-disk"), series("disk"), "#e0af68");

    const rows = [
      ["Ядра CPU", cpu.count != null ? String(cpu.count) : "—"],
      [
        "Память",
        mem.percent != null ? `${api.fmtPercent(mem.percent)} · ${api.fmtBytes(mem.used)} из ${api.fmtBytes(mem.total)}` : "—",
      ],
      [
        "Диск",
        disk.percent != null ? `${api.fmtPercent(disk.percent)} · свободно ${api.fmtBytes(disk.free)}` : "—",
      ],
    ];
    for (const [i, gpu] of gpus.entries()) {
      rows.push([
        `GPU ${i + 1}${gpu.name ? ` · ${gpu.name}` : ""}`,
        `${gpu.util != null ? gpu.util + "%" : "—"} · ${gpu.mem_used_mb != null ? gpu.mem_used_mb : "?"}/${gpu.mem_total_mb != null ? gpu.mem_total_mb : "?"} МБ`,
      ]);
    }

    if (el.resList) {
      el.resList.replaceChildren();
      for (const [label, value] of rows) {
        const dt = document.createElement("dt");
        dt.textContent = label;
        const dd = document.createElement("dd");
        dd.textContent = value;
        el.resList.append(dt, dd);
      }
    }

    renderTargets(targets);
  };

  const renderTargets = (targets) => {
    if (!el.targetsBody) return;
    el.targetsBody.replaceChildren();
    if (!targets.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.className = "empty-cell";
      td.colSpan = 5;
      td.textContent = "Цели не настроены";
      tr.append(td);
      el.targetsBody.append(tr);
      return;
    }
    for (const t of targets) {
      if (!t) continue;
      const tr = document.createElement("tr");
      const cells = [
        String(t.name || "—"),
        t.running ? "в эфире" : t.enabled ? "включена" : "выключена",
        api.fmtDuration(t.uptime),
        String(t.restarts != null ? t.restarts : 0),
        String(t.preset || "—"),
      ];
      cells.forEach((text, i) => {
        const td = document.createElement("td");
        td.textContent = text;
        if (i === 1) td.className = t.running ? "is-ok" : "is-muted";
        tr.append(td);
      });
      el.targetsBody.append(tr);
    }
  };

  /* ---------- текст Prometheus ---------- */

  const renderRaw = (text) => {
    lastRaw = text || "";
    if (!el.raw) return;
    const showComments = el.showRaw && el.showRaw.checked;
    el.raw.value = showComments
      ? lastRaw
      : lastRaw
          .split("\n")
          .filter((line) => line && !line.startsWith("#"))
          .join("\n");
  };

  if (el.showRaw) el.showRaw.addEventListener("change", () => renderRaw(lastRaw));

  if (el.copy) {
    el.copy.addEventListener("click", async () => {
      if (!lastRaw) {
        setNote("нечего копировать — нет данных", true);
        return;
      }
      try {
        await navigator.clipboard.writeText(lastRaw);
        setNote("метрики скопированы", false);
      } catch (_) {
        el.raw.select();
        setNote("выделено — скопируйте вручную", false);
      }
    });
  }

  /* ---------- журнал событий ---------- */

  const EVENT_ICONS = {
    stream_down: "🔴",
    stream_ok: "🟢",
    stream_spawn_fail: "⚠️",
    source_change: "📻",
    key_rotate: "🔁",
    target_add: "➕",
    target_remove: "🗑",
    preset_change: "🎚",
    start_all: "▶️",
    stop_all: "⏹️",
    start_one: "▶️",
    stop_one: "⏹️",
    reload: "🔄",
    fallback: "🛟",
    probe_result: "🔍",
  };

  const fmtAgo = (ts) => {
    const sec = Math.max(0, Math.floor(Date.now() / 1000 - Number(ts)));
    if (!Number.isFinite(sec)) return "";
    if (sec < 60) return "только что";
    if (sec < 3600) return Math.floor(sec / 60) + " мин назад";
    if (sec < 86400) return Math.floor(sec / 3600) + " ч назад";
    return Math.floor(sec / 86400) + " дн назад";
  };

  const renderEvents = (events) => {
    const list = $("events-list");
    if (!list) return;
    if (!Array.isArray(events) || events.length === 0) {
      list.innerHTML = '<li class="empty-cell">Событий пока нет</li>';
      return;
    }
    list.innerHTML = "";
    for (const row of events.slice(0, 20)) {
      const kind = String(row.kind || "");
      const icon = EVENT_ICONS[kind] || "•";
      const li = document.createElement("li");
      li.className = "event-row" + (kind === "stream_down" || kind === "stream_spawn_fail" ? " is-bad" : "");
      const when = new Date(Number(row.ts) * 1000);
      const time = Number.isFinite(when.getTime())
        ? when.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })
        : "";
      const ago = fmtAgo(row.ts);
      const title = String(row.name || "") || (kind === "source_change" ? "воркер" : "");
      const detail = String(row.detail || "");
      li.innerHTML =
        '<span class="event-icon">' + icon + "</span>" +
        '<span class="event-body"><span class="event-title"></span>' +
        '<span class="event-detail"></span></span>' +
        '<span class="event-when" title="' + time + '">' + (ago ? ago : time) + "</span>";
      li.querySelector(".event-title").textContent = title;
      li.querySelector(".event-detail").textContent = detail;
      list.appendChild(li);
    }
  };

  const loadEvents = async () => {
    const res = await api.events(20);
    if (res.ok) renderEvents(res.data.events);
  };

  const eventsRefresh = $("events-refresh");
  if (eventsRefresh) eventsRefresh.addEventListener("click", loadEvents);

  /* ---------- обновление ---------- */

  const refresh = async () => {
    if (!api.hasToken()) {
      syncTokenState();
      setNote("введите токен управления, чтобы получить данные", false);
      return;
    }
    const [statusRes, metricsRes] = await Promise.all([api.status(), api.metrics()]);

    if (!statusRes.ok) {
      setNote(statusRes.error || "данных нет", true);
      if (statusRes.status === 401) syncTokenState();
      return;
    }
    renderStatus(statusRes.data || {});
    if (metricsRes.ok && typeof metricsRes.data === "string") renderRaw(metricsRes.data);
    const warned = warnStalled(Array.isArray(statusRes.data && statusRes.data.targets) ? statusRes.data.targets : []);
    if (!warned) setNote(`обновлено в ${new Date().toLocaleTimeString("ru-RU")}`, false);
    loadEvents();
  };

  const stopAuto = () => {
    if (autoTimer) {
      clearInterval(autoTimer);
      autoTimer = 0;
    }
  };

  const startAuto = () => {
    stopAuto();
    if (el.auto && el.auto.checked) autoTimer = setInterval(() => refresh(), AUTO_MS);
  };

  if (el.refresh) el.refresh.addEventListener("click", refresh);
  if (el.auto) el.auto.addEventListener("change", startAuto);

  // автообновление только на видимой вкладке — не тратим запросы впустую
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") stopAuto();
    else startAuto();
  });

  window.addEventListener("resize", () => {
    const history = api.readHistory();
    const series = (key) => history.map((p) => p[1][key]).filter((v) => v != null);
    api.drawSpark($("sp-cpu"), series("cpu"), "#7aa2f7");
    api.drawSpark($("sp-ram"), series("ram"), "#9ece6a");
    api.drawSpark($("sp-disk"), series("disk"), "#e0af68");
  });

  syncTokenState();
  refresh();
  startAuto();
})();