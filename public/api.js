/* tg-radio-streamer: доступ сайта к API (метрики, статус, станции).

   Токен управления вводится один раз на странице «Метрики» и хранится в
   localStorage. В публичном коде токена нет: без него API отвечает 401.

   При открытии страниц как file:// (без сервера) запросы не падают — просто
   возвращают ok: false с понятным сообщением. */
window.TGRadioApi = (() => {
  "use strict";

  const TOKEN_KEY = "trt_control_token";
  const HISTORY_KEY = "trt_metrics_history";
  const HISTORY_LIMIT = 120; // ~30 минут при обновлении раз в 15 с
  const HISTORY_TTL_MS = 24 * 60 * 60 * 1000;

  const getToken = () => {
    try {
      return localStorage.getItem(TOKEN_KEY) || "";
    } catch (_) {
      return "";
    }
  };

  const setToken = (value) => {
    try {
      if (value) localStorage.setItem(TOKEN_KEY, value);
      else localStorage.removeItem(TOKEN_KEY);
    } catch (_) {
      /* приватный режим — токен живёт только в этой вкладке */
    }
  };

  const clearToken = () => setToken("");

  const hasToken = () => getToken().length > 0;

  /* Запрос к API. Возвращает {ok, status, data, error}: data — JSON или текст. */
  const request = async (path, options = {}) => {
    const method = (options.method || "GET").toUpperCase();
    const headers = { Accept: "application/json" };
    const token = getToken();
    if (token) headers["X-Control-Token"] = token;
    let body;
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }

    let resp;
    try {
      resp = await fetch(path, { method, headers, body });
    } catch (_) {
      return { ok: false, status: 0, data: null, error: "сервер недоступен" };
    }

    const raw = await resp.text();
    let data = raw;
    const type = resp.headers.get("content-type") || "";
    if (type.includes("json")) {
      try {
        data = JSON.parse(raw);
      } catch (_) {
        data = raw;
      }
    }

    if (!resp.ok) {
      const detail = data && typeof data === "object" ? data.detail : null;
      let error = detail || `сервер ответил ${resp.status}`;
      if (resp.status === 401) error = "нужен токен управления — введите его на странице «Метрики»";
      else if (resp.status === 503) error = "API сайта не настроен или воркер не подключён";
      return { ok: false, status: resp.status, data, error: String(error).slice(0, 200) };
    }
    return { ok: true, status: resp.status, data, error: null };
  };

  const status = () => request("/api/status");
  const metrics = (path = "") => request("/api/metrics" + path);
  const events = (count = 20) => request("/api/events?count=" + count);
  const stations = () => request("/api/stations");
  const setStation = (target, stationId) =>
    request("/api/station", { method: "POST", body: { target, station_id: stationId } });
  const toggleFavorite = (stationId) =>
    request("/api/favorite", { method: "POST", body: { station_id: stationId } });
  const playlists = () => request("/api/playlists");
  const setPlaylist = (playlistId) =>
    request("/api/playlist", { method: "POST", body: { playlist_id: playlistId } });

  /* Обложка плейлиста — бинарный ответ, поэтому отдельно от request():
     fetch с токеном → blob (или null, если обложки нет/нет доступа). */
  const playlistCoverBlob = async (playlistId) => {
    const headers = {};
    const token = getToken();
    if (token) headers["X-Control-Token"] = token;
    try {
      const resp = await fetch(`/api/playlist/cover?playlist_id=${encodeURIComponent(playlistId)}`, { headers });
      if (!resp.ok) return null;
      return await resp.blob();
    } catch (_) {
      return null;
    }
  };
  const getSettings = () => request("/api/settings");
  const updateSettings = (patch) => request("/api/settings", { method: "PUT", body: patch });

  /* ---------- форматирование ---------- */

  const fmtBytes = (value) => {
    if (value == null) return "—";
    const units = ["Б", "КБ", "МБ", "ГБ", "ТБ"];
    let n = Number(value);
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
      n /= 1024;
      i += 1;
    }
    return `${i ? n.toFixed(1) : n} ${units[i]}`;
  };

  const fmtDuration = (value) => {
    const s = Math.max(0, Math.floor(Number(value) || 0));
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (d) return `${d}д ${h}ч`;
    if (h) return `${h}ч ${m}м`;
    if (m) return `${m}м`;
    return `${s}с`;
  };

  const fmtPercent = (value) => (value == null ? "—" : `${Number(value).toFixed(1)}%`);

  /* ---------- история метрик (для спарклайнов) ---------- */

  const readHistory = () => {
    try {
      const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
      if (!Array.isArray(raw)) return [];
      const cutoff = Date.now() - HISTORY_TTL_MS;
      return raw.filter((p) => Array.isArray(p) && p.length === 2 && p[0] >= cutoff);
    } catch (_) {
      return [];
    }
  };

  const pushHistory = (sample) => {
    try {
      const points = readHistory();
      points.push([Date.now(), sample]);
      const cutoff = Date.now() - HISTORY_TTL_MS;
      const fresh = points.filter((p) => p[0] >= cutoff).slice(-HISTORY_LIMIT);
      localStorage.setItem(HISTORY_KEY, JSON.stringify(fresh));
      return fresh;
    } catch (_) {
      return [];
    }
  };

  /* Спарклайн на canvas: линия по значениям 0…100, без осей и подписей. */
  const drawSpark = (canvas, points, color) => {
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || 240;
    const h = canvas.clientHeight || 48;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    if (!points || points.length < 2) {
      ctx.strokeStyle = "rgba(255,255,255,0.14)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(0, h - 1);
      ctx.lineTo(w, h - 1);
      ctx.stroke();
      return;
    }

    const step = w / (points.length - 1);
    const y = (v) => h - (Math.max(0, Math.min(100, Number(v) || 0)) / 100) * (h - 4) - 2;

    ctx.beginPath();
    points.forEach(([_, v], i) => {
      const x = i * step;
      if (i === 0) ctx.moveTo(x, y(v));
      else ctx.lineTo(x, y(v));
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.lineJoin = "round";
    ctx.stroke();

    ctx.lineTo(w, h);
    ctx.lineTo(0, h);
    ctx.closePath();
    ctx.globalAlpha = 0.14;
    ctx.fillStyle = color;
    ctx.fill();
    ctx.globalAlpha = 1;
  };

  return {
    getToken,
    setToken,
    clearToken,
    hasToken,
    request,
    status,
    metrics,
    events,
    stations,
    setStation,
    toggleFavorite,
    playlists,
    setPlaylist,
    playlistCoverBlob,
    getSettings,
    updateSettings,
    fmtBytes,
    fmtDuration,
    fmtPercent,
    readHistory,
    pushHistory,
    drawSpark,
  };
})();