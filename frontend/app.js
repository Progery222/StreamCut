async function extractErrorMessage(res, fallback) {
  const text = await res.text().catch(() => "");
  if (text) {
    try {
      const data = JSON.parse(text);
      if (data && data.detail) return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      return `HTTP ${res.status}: ${text.slice(0, 200)}`;
    }
  }
  return `${fallback} (HTTP ${res.status})`;
}

const API_BASE = "/api";

function resolveAssetUrl(url) {
  if (!url) return "";
  if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("file://")) return url;
  return `${API_BASE.replace("/api", "")}${url}`;
}

let currentJobId = null;
let pollingInterval = null;
let startTime = null;
let authMode = "login";
let currentBatchId = null;
let batchPollingInterval = null;
let currentOutputMode = "shorts";
let postsRendered = false;
let currentMaxShorts = null;

const _PLATFORM_META = {
  threads: { label: "Threads 🧵", order: 0 },
  x: { label: "X ✖", order: 1 },
};

// === Auth ===

function getToken() {
  return localStorage.getItem("token");
}

function authHeaders() {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function checkAuth() {
  const token = getToken();
  if (!token) {
    // Гостевой режим — работаем без авторизации
    hideAuthModal();
    document.getElementById("user-name").textContent = "Гость";
    document.getElementById("user-info").style.display = "flex";
    return;
  }
  try {
    const res = await fetch(`${API_BASE}/auth/me`, { headers: authHeaders() });
    if (!res.ok) throw new Error();
    const data = await res.json();
    hideAuthModal();
    document.getElementById("user-name").textContent = data.username;
    document.getElementById("user-info").style.display = "flex";
    loadConnections();
    loadHistory();
    loadPresets();
  } catch {
    localStorage.removeItem("token");
    hideAuthModal();
    document.getElementById("user-name").textContent = "Гость";
    document.getElementById("user-info").style.display = "flex";
  }
}

function showAuthModal() {
  document.getElementById("auth-modal").classList.remove("hidden");
  document.getElementById("user-info").style.display = "none";
}

function hideAuthModal() {
  document.getElementById("auth-modal").classList.add("hidden");
}

function toggleAuthMode() {
  authMode = authMode === "login" ? "register" : "login";
  document.getElementById("auth-modal-title").textContent =
    authMode === "login" ? "Вход в StreamCUT" : "Регистрация";
  document.getElementById("auth-submit-btn").textContent =
    authMode === "login" ? "Войти" : "Создать аккаунт";
  document.getElementById("auth-toggle-text").textContent =
    authMode === "login" ? "Нет аккаунта?" : "Уже есть аккаунт?";
  document.getElementById("auth-toggle-link").textContent =
    authMode === "login" ? "Создать" : "Войти";
  document.getElementById("auth-error").textContent = "";
}

async function authSubmit() {
  const username = document.getElementById("auth-username").value.trim();
  const password = document.getElementById("auth-password").value;
  const errEl = document.getElementById("auth-error");
  errEl.textContent = "";
  if (!username || !password) { errEl.textContent = "Заполните все поля"; return; }

  try {
    if (authMode === "register") {
      const res = await fetch(`${API_BASE}/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) throw new Error(await extractErrorMessage(res, "Ошибка"));
    }
    const form = new URLSearchParams();
    form.append("username", username);
    form.append("password", password);
    const res = await fetch(`${API_BASE}/auth/login`, { method: "POST", body: form });
    if (!res.ok) throw new Error(await extractErrorMessage(res, "Ошибка входа"));
    const data = await res.json();
    localStorage.setItem("token", data.access_token);
    await checkAuth();
  } catch (e) { errEl.textContent = e.message; }
}

function logout() {
  localStorage.removeItem("token");
  showAuthModal();
}

// === Publishing ===

async function loadConnections() {
  try {
    const res = await fetch(`${API_BASE}/auth/connections`, { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    for (const platform of ["youtube", "tiktok"]) {
      const checkbox = document.getElementById(`publish-${platform}`);
      const link = document.getElementById(`connect-${platform}`);
      if (data[platform]) {
        checkbox.disabled = false;
        link.textContent = "Подключено";
        link.style.color = "var(--success)";
        link.onclick = null;
      }
    }
  } catch {}
}

function connectPlatform(platform) {
  window.open(`${API_BASE}/auth/${platform}/connect`, "_blank");
}

function getPublishTargets() {
  const targets = [];
  for (const platform of ["youtube", "tiktok"]) {
    const cb = document.getElementById(`publish-${platform}`);
    if (cb && cb.checked && !cb.disabled) targets.push(platform);
  }
  return targets.length > 0 ? targets : null;
}

// === SRT Upload ===

let srtTimecodes = null;

function handleSrtUpload(input) {
  const file = input.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = (e) => {
    srtTimecodes = parseSrt(e.target.result);
    document.getElementById("srt-label").textContent = `${file.name} (${srtTimecodes.length} клипов)`;
    document.getElementById("srt-label").style.color = "var(--success)";
  };
  reader.readAsText(file);
}

function parseSrt(text) {
  const blocks = text.trim().split(/\n\n+/);
  const timecodes = [];
  for (const block of blocks) {
    const lines = block.split("\n");
    if (lines.length < 2) continue;
    const timeMatch = lines[1]?.match(/(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})/);
    if (!timeMatch) continue;
    const start = +timeMatch[1]*3600 + +timeMatch[2]*60 + +timeMatch[3] + +timeMatch[4]/1000;
    const end = +timeMatch[5]*3600 + +timeMatch[6]*60 + +timeMatch[7] + +timeMatch[8]/1000;
    const title = lines.slice(2).join(" ").trim() || `Клип ${timecodes.length + 1}`;
    timecodes.push({ start, end, title });
  }
  return timecodes;
}

// === Video Preview ===

let previewTimeout = null;

function setupPreview() {
  const input = document.getElementById("url-input");
  input.addEventListener("input", () => {
    clearTimeout(previewTimeout);
    const urls = getUrls();
    if (urls.length === 1) {
      previewTimeout = setTimeout(() => loadPreview(urls[0]), 800);
    } else {
      document.getElementById("video-preview").style.display = "none";
    }
  });
}

async function loadPreview(url) {
  if (!url || url.length < 10) {
    document.getElementById("video-preview").style.display = "none";
    return;
  }
  try {
    const res = await fetch(`${API_BASE}/video-info?url=${encodeURIComponent(url)}`);
    if (!res.ok) return;
    const info = await res.json();
    if (info.thumbnail) {
      document.getElementById("preview-thumb").src = info.thumbnail;
      document.getElementById("preview-title").textContent = info.title || "";
      const dur = info.duration ? formatDuration(info.duration) : "";
      const by = info.uploader || "";
      document.getElementById("preview-meta").textContent = [by, dur].filter(Boolean).join(" · ");
      document.getElementById("video-preview").style.display = "flex";
    }
  } catch {}
}

function downloadVideo() {
  const urls = getUrls();
  const url = urls[0];
  if (!url) return;
  const btn = document.getElementById("btn-download-video");
  btn.classList.add("loading");
  btn.querySelector("span").textContent = "Скачивание...";

  window.open(`${API_BASE}/download-video?url=${encodeURIComponent(url)}`, "_blank");

  setTimeout(() => {
    btn.classList.remove("loading");
    btn.querySelector("span").textContent = "Скачать";
  }, 5000);
}

// === History ===

async function loadHistory() {
  try {
    const res = await fetch(`${API_BASE}/jobs`, { headers: authHeaders() });
    if (!res.ok) return;
    const jobs = await res.json();
    const done = jobs.filter(j => j.status === "done" && j.shorts?.length);
    if (done.length === 0) return;
    document.getElementById("history-section").style.display = "block";
    const list = document.getElementById("history-list");
    list.innerHTML = done.map(j => `
      <div class="history-item">
        <div class="history-info">
          <span class="history-title">${j.shorts.length} шортс · ${j.message}</span>
        </div>
        <a href="#" onclick="downloadZip('${j.job_id}', ${j.shorts.length}); return false" class="link-sm" style="margin-left:auto">ZIP</a>
      </div>
    `).join("");
  } catch {}
}

function toggleHistory() {
  const list = document.getElementById("history-list");
  const chevron = document.getElementById("history-chevron");
  const isOpen = list.style.display !== "none";
  list.style.display = isOpen ? "none" : "block";
  chevron.classList.toggle("open", !isOpen);
}

// === Smart URL Input ===

function getUrls() {
  return document.getElementById("url-input").value
    .split("\n").map(u => u.trim()).filter(u => u.length > 5);
}

function autoResizeInput() {
  const el = document.getElementById("url-input");
  el.style.height = "auto";
  el.style.height = el.scrollHeight + "px";

  const urls = getUrls();
  const wrap = document.getElementById("url-input-wrap");
  const bar = document.getElementById("url-count-bar");
  const label = document.getElementById("submit-label");

  if (urls.length > 1) {
    wrap.classList.add("multi");
    bar.style.display = "flex";
    document.getElementById("url-count-badge").textContent = `${urls.length} видео`;
    label.textContent = "Обработать все";
  } else {
    wrap.classList.remove("multi");
    bar.style.display = "none";
    label.textContent = "Создать";
  }
}

function handleSubmit() {
  const urls = getUrls();
  if (urls.length === 0) return;
  if (urls.length === 1) {
    startProcessing();
  } else {
    startBatchProcessing(urls);
  }
}

// === Batch Processing ===

async function startBatchProcessing(urls) {
  const btn = document.getElementById("submit-btn");
  btn.disabled = true;
  startTime = Date.now();

  document.getElementById("input-section").style.display = "none";
  document.getElementById("batch-progress-section").style.display = "block";
  document.getElementById("results-section").style.display = "none";
  document.getElementById("error-section").style.display = "none";

  try {
    const response = await fetch(`${API_BASE}/batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        urls,
        language: document.getElementById("language").value,
        max_shorts: parseInt(document.getElementById("max-shorts").value, 10),
        caption_style: document.getElementById("caption-style").value,
        reframe_mode: document.getElementById("reframe-mode").value,
        add_music: document.getElementById("add-music").value,
        footage_layout: document.getElementById("footage-layout").value,
        footage_category: document.getElementById("footage-category").value || null,
        caption_position: document.getElementById("caption-position").value,
        add_watermark: document.getElementById("add-watermark").checked,
        output_mode: collectSettings().output_mode,
        publish_targets: getPublishTargets(),
        min_duration: 15,
        max_duration: 60,
      }),
    });
    if (!response.ok) {
      throw new Error(await extractErrorMessage(response, "Ошибка создания batch"));
    }
    const batch = await response.json();
    currentBatchId = batch.batch_id;
    document.getElementById("batch-stop-btn").disabled = false;
    renderBatchJobs(batch.jobs);
    startBatchPolling(currentBatchId);
  } catch (err) {
    showError(err.message);
    btn.disabled = false;
  }
}

function startBatchPolling(batchId) {
  if (batchPollingInterval) clearInterval(batchPollingInterval);
  batchPollingInterval = setInterval(async () => {
    try {
      const res = await fetch(`${API_BASE}/batch/${batchId}`, { headers: authHeaders() });
      if (!res.ok) return;
      const data = await res.json();
      updateBatchProgress(data);
      if (data.completed === data.total) {
        clearInterval(batchPollingInterval);
        showBatchResults(data.jobs);
      }
    } catch (e) { console.error("Batch poll error:", e); }
  }, 2000);
}

function updateBatchProgress(data) {
  const pct = Math.round((data.completed / data.total) * 100);
  document.getElementById("batch-progress-fill").style.width = `${pct}%`;
  document.getElementById("batch-progress-percent").textContent = `${pct}%`;

  const elapsed = Math.round((Date.now() - startTime) / 1000);
  document.getElementById("batch-progress-status").textContent =
    `Готово ${data.completed}/${data.total} · ${formatElapsed(elapsed)}`;

  renderBatchJobs(data.jobs);
}

function renderBatchJobs(jobs) {
  const list = document.getElementById("batch-jobs-list");
  list.innerHTML = "";
  jobs.forEach((job, i) => {
    const statusIcon = job.status === "done" ? "&#10003;"
      : job.status === "error" ? "&#10007;"
      : job.progress > 0 ? `${job.progress}%` : "&#8226;";
    const statusClass = job.status === "done" ? "done"
      : job.status === "error" ? "error" : "active";
    const el = document.createElement("div");
    el.className = `batch-job-item ${statusClass}`;
    el.innerHTML = `
      <span class="batch-job-icon">${statusIcon}</span>
      <span class="batch-job-label">${escapeHtml(job.message)}</span>
      <span class="batch-job-pct">${job.progress}%</span>
    `;
    list.appendChild(el);
  });
}

function showBatchResults(jobs) {
  document.getElementById("batch-progress-section").style.display = "none";
  document.getElementById("results-section").style.display = "block";

  const videoTab = document.querySelector('.tab-btn[data-tab="video"]');
  const postsTab = document.querySelector('.tab-btn[data-tab="posts"]');
  const hasPosts = jobs.some(job => job.posts && job.posts.length > 0);
  if (videoTab) videoTab.classList.remove("hidden");
  if (postsTab) postsTab.classList.toggle("hidden", !hasPosts);
  switchResultTab(hasPosts ? "posts" : "video");

  const allShorts = [];
  const errors = [];
  jobs.forEach(job => {
    if (job.shorts) allShorts.push(...job.shorts.map(s => ({ ...s, job_id: job.job_id })));
    if (job.status === "error") errors.push(job.error || "Ошибка");
  });

  const elapsed = Math.round((Date.now() - startTime) / 1000);
  const errText = errors.length > 0 ? ` (${errors.length} ошибок)` : "";
  document.getElementById("results-title").textContent =
    `${allShorts.length} шортс${allShorts.length > 1 ? (allShorts.length < 5 ? 'а' : 'ов') : ''} из ${jobs.length} видео за ${formatElapsed(elapsed)}${errText}`;

  const grid = document.getElementById("shorts-grid");
  grid.innerHTML = "";

  allShorts.forEach((short) => {
    const size = formatSize(short.file_size);
    const dur = formatDuration(short.duration);
    const videoUrl = resolveAssetUrl(short.url);
    const card = document.createElement("div");
    card.className = "short-card";
    card.innerHTML = `
      <div class="short-video-wrap">
        <video class="short-video" src="${videoUrl}" controls preload="metadata"></video>
        <span class="short-score">${short.score}/10</span>
      </div>
      <div class="short-info">
        <div class="short-title">${escapeHtml(short.title)}</div>
        <div class="short-desc">${escapeHtml(short.description)}</div>
        <div class="short-meta">
          <span>${dur}</span>
          <span>${size}</span>
        </div>
        <button type="button" class="short-download">Скачать (MP4 + описание)</button>
      </div>`;
    card.querySelector(".short-download").addEventListener("click", (event) => {
      downloadShortZip(event.currentTarget, short.job_id, short.index, short.filename);
    });
    grid.appendChild(card);
  });

  const wrap = document.getElementById("results-section");
  wrap.querySelectorAll(".results-actions").forEach(e => e.remove());
  const actions = document.createElement("div");
  actions.className = "results-actions";
  actions.style.cssText = "display:flex;gap:12px;margin-top:1.5rem;flex-wrap:wrap;";
  const doneJobs = jobs.filter(j => j.status === "done" && j.shorts?.length);
  const zipButtons = doneJobs.map(j =>
    `<button class="btn-primary" onclick="downloadZip('${j.job_id}', ${j.shorts.length})">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
      ZIP${doneJobs.length > 1 ? ` · ${j.shorts.length} шортс` : ""}
    </button>`
  ).join("");
  actions.innerHTML = `${zipButtons}<button class="btn-secondary" onclick="resetUI()">Новая обработка</button>`;
  wrap.appendChild(actions);
}

// === Processing ===

async function startProcessing() {
  const urls = getUrls();
  const url = urls[0];
  if (!url) return;

  const btn = document.getElementById("submit-btn");
  btn.disabled = true;
  startTime = Date.now();
  postsRendered = false;
  currentMaxShorts = parseInt(document.getElementById("max-shorts").value, 10);

  document.getElementById("input-section").style.display = "none";
  document.getElementById("progress-section").style.display = "block";
  document.getElementById("results-section").style.display = "none";
  document.getElementById("error-section").style.display = "none";

  renderSteps([
    { id: "download", label: "Скачивание видео", status: "pending" },
    { id: "transcribe", label: "Транскрипция аудио", status: "pending" },
    { id: "analyze", label: "AI-анализ моментов", status: "pending" },
    { id: "cut", label: "Нарезка шортсов", status: "pending" },
    { id: "reframe", label: "AI рефрейминг", status: "pending" },
    { id: "render", label: "Рендеринг субтитров", status: "pending" },
    { id: "publish", label: "Публикация", status: "pending" },
  ]);

  currentOutputMode = document.querySelector('input[name="output-mode"]:checked')?.value || "shorts";

  try {
    const response = await fetch(`${API_BASE}/jobs`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        url,
        language: document.getElementById("language").value,
        max_shorts: currentMaxShorts,
        caption_style: document.getElementById("caption-style").value,
        reframe_mode: document.getElementById("reframe-mode").value,
        add_music: document.getElementById("add-music").value,
        footage_layout: document.getElementById("footage-layout").value,
        footage_category: document.getElementById("footage-category").value || null,
        caption_position: document.getElementById("caption-position").value,
        add_watermark: document.getElementById("add-watermark").checked,
        output_mode: currentOutputMode,
        srt_timecodes: srtTimecodes,
        publish_targets: getPublishTargets(),
        min_duration: 15,
        max_duration: 60,
      }),
    });
    if (!response.ok) {
      throw new Error(await extractErrorMessage(response, "Ошибка создания задачи"));
    }
    const job = await response.json();
    currentJobId = job.job_id;
    document.getElementById("stop-btn").disabled = false;
    startPolling(currentJobId);
  } catch (err) {
    showError(err.message);
    btn.disabled = false;
  }
}

function startPolling(jobId) {
  if (pollingInterval) clearInterval(pollingInterval);
  pollingInterval = setInterval(async () => {
    try {
      const res = await fetch(`${API_BASE}/jobs/${jobId}`, { headers: authHeaders() });
      if (!res.ok) return;
      const job = await res.json();
      updateProgress(job);
      if (job.posts && job.posts.length > 0 && !postsRendered) {
        postsRendered = true;
        showResults(job);
        if (job.status !== "done") {
          const badge = document.getElementById("posts-badge");
          if (badge) {
            badge.textContent = job.posts.length;
            badge.style.display = "inline-flex";
          }
        }
      }
      if (job.status === "done") { clearInterval(pollingInterval); showResults(job); }
      else if (job.status === "error") { clearInterval(pollingInterval); showError(job.error || "Неизвестная ошибка"); }
    } catch (e) { console.error("Poll error:", e); }
  }, 1500);
}

function updateProgress(job) {
  const fill = document.getElementById("progress-fill");
  const percent = document.getElementById("progress-percent");
  const status = document.getElementById("progress-status");
  fill.style.width = `${job.progress}%`;
  percent.textContent = `${job.progress}%`;

  const elapsed = Math.round((Date.now() - startTime) / 1000);
  const names = {
    pending: "В очереди", downloading: "Скачиваем видео",
    transcribing: "Транскрипция", analyzing: "AI анализ",
    cutting: "Нарезка", rendering: "Рендеринг", publishing: "Публикация", done: "Готово!",
  };
  let eta = "";
  if (job.progress > 5 && job.progress < 100) {
    const totalEst = Math.round(elapsed / (job.progress / 100));
    const remaining = Math.max(0, totalEst - elapsed);
    eta = ` · ~${formatElapsed(remaining)} осталось`;
  }
  status.textContent = `${names[job.status] || job.status} · ${formatElapsed(elapsed)}${eta}`;
  if (job.steps) renderSteps(job.steps);
}

function renderSteps(steps) {
  const container = document.getElementById("steps-list");
  const existing = container.children.length > 0;
  if (!existing) {
    container.innerHTML = "";
    steps.forEach((step) => {
      const el = document.createElement("div");
      el.className = `step-item ${step.status}`;
      el.dataset.id = step.id;
      el.innerHTML = `
        <div class="step-icon">${getStepIcon(step.status)}</div>
        <div class="step-content">
          <div class="step-label">${step.label}</div>
          ${step.detail ? `<div class="step-detail">${step.detail}</div>` : ""}
        </div>`;
      container.appendChild(el);
    });
  } else {
    steps.forEach((step) => {
      const el = container.querySelector(`[data-id="${step.id}"]`);
      if (!el) return;
      const prev = el.className.replace("step-item ", "").trim();
      if (prev !== step.status) {
        el.className = `step-item ${step.status}`;
        el.querySelector(".step-icon").innerHTML = getStepIcon(step.status);
      }
      let detail = step.detail;
      if (step.id === "analyze" && detail && detail.startsWith("Найдено:")) {
        if (currentMaxShorts === 0) {
          detail = detail + " моментов";
        } else {
          detail = null;
        }
      }
      const detailEl = el.querySelector(".step-detail");
      if (detail) {
        if (detailEl) detailEl.textContent = detail;
        else {
          const d = document.createElement("div");
          d.className = "step-detail";
          d.textContent = detail;
          el.querySelector(".step-content").appendChild(d);
        }
      } else if (detailEl) detailEl.remove();
    });
  }
}

function getStepIcon(status) {
  switch (status) {
    case "done": return "&#10003;";
    case "active": return '<div class="spinner"></div>';
    case "error": return "&#10007;";
    default: return "&#8226;";
  }
}

// === Results ===

function showResults(data) {
  document.getElementById("progress-section").style.display = "none";
  document.getElementById("results-section").style.display = "block";

  const shorts = data.shorts || [];
  const posts = data.posts || [];
  const mode = data.output_mode || currentOutputMode;
  const elapsed = Math.round((Date.now() - startTime) / 1000);

  const videoTab = document.querySelector('.tab-btn[data-tab="video"]');
  const postsTab = document.querySelector('.tab-btn[data-tab="posts"]');

  if (mode === "shorts") {
    if (videoTab) videoTab.classList.remove("hidden");
    if (postsTab) postsTab.classList.add("hidden");
    switchResultTab("video");
    document.getElementById("results-title").textContent =
      `${shorts.length} шортс${shorts.length > 1 ? (shorts.length < 5 ? 'а' : 'ов') : ''} за ${formatElapsed(elapsed)}`;
  } else if (mode === "posts") {
    if (videoTab) videoTab.classList.add("hidden");
    if (postsTab) postsTab.classList.remove("hidden");
    switchResultTab("posts");
    document.getElementById("results-title").textContent =
      `${posts.length} пост${posts.length > 1 ? (posts.length < 5 ? 'а' : 'ов') : ''} за ${formatElapsed(elapsed)}`;
  } else {
    if (videoTab) videoTab.classList.remove("hidden");
    if (postsTab) postsTab.classList.remove("hidden");
    if (posts.length > 0 && shorts.length === 0) {
      switchResultTab("posts");
    } else {
      switchResultTab("video");
    }
    const parts = [];
    if (shorts.length > 0) {
      parts.push(`${shorts.length} шортс${shorts.length > 1 ? (shorts.length < 5 ? 'а' : 'ов') : ''}`);
    }
    if (posts.length > 0) {
      parts.push(`${posts.length} пост${posts.length > 1 ? (posts.length < 5 ? 'а' : 'ов') : ''}`);
    }
    document.getElementById("results-title").textContent =
      parts.join(" · ") + ` за ${formatElapsed(elapsed)}`;
  }

  if (shorts.length > 0) {
    const grid = document.getElementById("shorts-grid");
    grid.innerHTML = "";
    shorts.forEach((short) => {
      const size = formatSize(short.file_size);
      const dur = formatDuration(short.duration);
      const videoUrl = resolveAssetUrl(short.url);

      const card = document.createElement("div");
      card.className = "short-card";
      card.innerHTML = `
        <div class="short-video-wrap">
          <video class="short-video" src="${videoUrl}" controls preload="metadata"></video>
          <span class="short-score">${short.score}/10</span>
        </div>
        <div class="short-info">
          <div class="short-title">${escapeHtml(short.title)}</div>
          <div class="short-desc">${escapeHtml(short.description)}</div>
          <div class="short-meta">
            <span>${dur}</span>
            <span>${size}</span>
          </div>
          <button type="button" class="short-download">Скачать (MP4 + описание)</button>
        </div>`;
      card.querySelector(".short-download").addEventListener("click", (event) => {
        // Captured from the rendered `data`, not the global currentJobId at click time —
        // that global can move on to a different job between render and click.
        downloadShortZip(event.currentTarget, data.job_id, short.index, short.filename);
      });
      grid.appendChild(card);
    });
  }

  if (posts.length > 0) {
    _renderPosts(posts);
  }

  const wrap = document.getElementById("results-section");
  wrap.querySelectorAll(".results-actions").forEach(e => e.remove());

  const actions = document.createElement("div");
  actions.className = "results-actions";
  actions.style.cssText = "display:flex;gap:12px;margin-top:1.5rem;flex-wrap:wrap;";

  let buttons = "";
  if (shorts.length > 0) {
    buttons += `
      <button class="btn-primary" onclick="downloadZip('${currentJobId}', ${shorts.length})">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
        Скачать все ZIP
      </button>`;
  }
  if (posts.length > 0) {
    buttons += `
      <button class="btn-primary" onclick="downloadPostsTxt('${currentJobId}')">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
        Скачать посты TXT
      </button>`;
  }
  buttons += `<button class="btn-secondary" onclick="resetUI()">Новое видео</button>`;
  actions.innerHTML = buttons;
  wrap.appendChild(actions);
}

function _renderPosts(posts) {
  const grid = document.getElementById("posts-grid");
  grid.innerHTML = "";

  const groups = {};
  posts.forEach((post, i) => {
    const platform = post.platform || "text";
    if (!groups[platform]) groups[platform] = [];
    groups[platform].push({ post, index: i });
  });

  const platforms = Object.keys(groups).sort(
    (a, b) => (_PLATFORM_META[a]?.order ?? 99) - (_PLATFORM_META[b]?.order ?? 99)
  );

  // Tab bar
  const tabBar = document.createElement("div");
  tabBar.className = "posts-tab-bar";

  platforms.forEach((platform, idx) => {
    const items = groups[platform];
    const btn = document.createElement("button");
    btn.className = "posts-tab" + (idx === 0 ? " active" : "");
    btn.dataset.platform = platform;
    btn.onclick = () => switchPlatformTab(platform);
    btn.innerHTML = `${escapeHtml(_PLATFORM_META[platform]?.label || platform)} <span class="posts-tab-count">${items.length}</span>`;
    tabBar.appendChild(btn);
  });

  grid.appendChild(tabBar);

  // Sections
  platforms.forEach((platform, idx) => {
    const items = groups[platform];
    const section = document.createElement("div");
    section.className = "posts-section" + (idx === 0 ? " active" : "");
    section.dataset.platform = platform;

    const bar = document.createElement("div");
    bar.className = "posts-section-bar";
    bar.innerHTML = `
      <input type="text" class="section-footer-input" placeholder="Добавить текст ко всем постам секции..." maxlength="200" />
      <button class="btn-sm" onclick="applySectionText('${platform}')">Добавить</button>
      <span class="section-feedback"></span>
    `;

    const sectionGrid = document.createElement("div");
    sectionGrid.className = "posts-tile-grid";

    items.forEach(({ post, index }) => {
      const card = document.createElement("div");
      card.className = "post-card";
      card.style.animationDelay = `${index * 0.05}s`;
      card.dataset.index = index;
      const typeLabel = {
        meaningful: "Осмысленный",
        trigger: "Триггер",
        bite: "Байт",
      }[post.type] || post.type;
      const hasHook = !!post.hook;
      const contentHtml = hasHook
        ? `<div class="post-hook">${escapeHtml(post.hook)}</div><div class="post-body">${escapeHtml(post.body || "")}</div>`
        : `<div class="post-content">${escapeHtml(post.content)}</div>`;
      const charCount = post.char_count || (hasHook ? (post.hook.length + (post.body || "").length) : post.content.length);
      card.innerHTML = `
        <div class="post-type">${escapeHtml(typeLabel)}</div>
        ${contentHtml}
        <div class="post-meta">
          <span class="post-platform">${escapeHtml(post.platform || "text")}</span>
          <span class="post-chars">${charCount} симв.</span>
        </div>
        <div class="post-actions">
          <button class="btn-sm" onclick="copyPostText(${index})">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
            Копировать
          </button>
        </div>`;
      sectionGrid.appendChild(card);
    });

    section.appendChild(bar);
    section.appendChild(sectionGrid);
    grid.appendChild(section);
  });

  window._lastPosts = posts;
  posts.forEach(p => {
    if (p._originalContent === undefined) {
      p._originalContent = p.hook ? `${p.hook}\n\n${p.body || ""}` : p.content;
    }
    if (p._originalBody === undefined && p.body !== undefined) {
      p._originalBody = p.body;
    }
  });
}

function switchPlatformTab(platform) {
  document.querySelectorAll(".posts-tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.platform === platform);
  });
  document.querySelectorAll(".posts-section").forEach((section) => {
    section.classList.toggle("active", section.dataset.platform === platform);
  });
}

function copyPostText(index) {
  const posts = window._lastPosts;
  if (!posts || !posts[index]) return;
  const post = posts[index];
  const text = post.hook ? `${post.hook}\n\n${post.body || ""}` : post.content;

  function markCopied() {
    const card = document.querySelector(`.post-card[data-index="${index}"]`);
    if (!card) return;
    const btn = card.querySelector(".post-actions .btn-sm");
    if (btn) {
      const original = btn.innerHTML;
      btn.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg> Скопировано`;
      setTimeout(() => { btn.innerHTML = original; }, 1500);
    }
  }

  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(markCopied).catch(() => fallbackCopy(text, markCopied));
  } else {
    fallbackCopy(text, markCopied);
  }
}

function fallbackCopy(text, onDone) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  try {
    document.execCommand("copy");
    onDone();
  } catch (e) {
    console.error("Copy failed:", e);
  }
  document.body.removeChild(ta);
}

function applySectionText(platform, text) {
  if (!window._lastPosts) return;

  if (text === undefined) {
    const section = document.querySelector(`.posts-section[data-platform="${platform}"]`);
    if (!section) return;
    text = section.querySelector(".section-footer-input")?.value.trim();
  }

  if (!text) return;

  window._lastPosts.forEach((post) => {
    if ((post.platform || "text") === platform) {
      if (post._originalContent === undefined) post._originalContent = post.content;
      if (post._originalBody === undefined && post.body !== undefined) post._originalBody = post.body;

      if (post.hook && post.body !== undefined) {
        post.body = (post._originalBody || "") + "\n\n" + text;
        post.content = post.hook + "\n\n" + post.body;
      } else {
        post.content = post._originalContent + "\n\n" + text;
      }
    }
  });

  const section = document.querySelector(`.posts-section[data-platform="${platform}"]`);
  if (section) {
    section.querySelectorAll(".post-card").forEach((card) => {
      const idx = parseInt(card.dataset.index);
      const post = window._lastPosts[idx];
      if (!post) return;
      if (post.hook && post.body !== undefined) {
        const bodyEl = card.querySelector(".post-body");
        if (bodyEl) bodyEl.textContent = post.body;
      } else {
        const contentEl = card.querySelector(".post-content") || card.querySelector(".post-body");
        if (contentEl) contentEl.textContent = post.content;
      }
      card.querySelector(".post-chars").textContent = `${post.content.length} симв.`;
    });
  }

  showSectionFeedback(platform);
}

function showSectionFeedback(platform) {
  const section = document.querySelector(`.posts-section[data-platform="${platform}"]`);
  if (!section) return;
  const badge = section.querySelector(".section-feedback");
  if (!badge) return;
  badge.textContent = "Добавлено!";
  badge.style.opacity = "1";
  setTimeout(() => { badge.style.opacity = "0"; }, 2000);
}

async function downloadPostsTxt(jobId) {
  try {
    const res = await fetch(`${API_BASE}/jobs/${jobId}/posts-txt`, { headers: authHeaders() });
    if (!res.ok) throw new Error("Ошибка скачивания");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `posts-${jobId.slice(0, 8)}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (e) { alert(e.message); }
}

function switchResultTab(tab) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tab);
  });
  document.getElementById("tab-video").style.display = tab === "video" ? "block" : "none";
  document.getElementById("tab-posts").style.display = tab === "posts" ? "block" : "none";
  document.getElementById("tab-history").style.display = tab === "history" ? "block" : "none";

  if (tab === "history") {
    document.getElementById("results-section").style.display = "block";
    document.getElementById("results-title").textContent = "История коллекций";
    document.getElementById("collection-detail").style.display = "none";
document.getElementById("tab-history-list").style.display = "block";
    loadPostHistory();
  }
}

let historySearchTimeout = null;

async function loadPostHistory(search) {
  try {
    const url = new URL(`${API_BASE}/posts`, window.location.origin);
    if (search) url.searchParams.set("search", search);
    url.searchParams.set("limit", "50");
    const res = await fetch(url.pathname + url.search, { headers: authHeaders() });
    if (!res.ok) return;
    const collections = await res.json();
    renderCollections(collections);
  } catch (e) {
    console.error("loadPostHistory error:", e);
  }
}

function renderCollections(collections) {
  const list = document.getElementById("tab-history-list");
  if (!collections || collections.length === 0) {
    list.innerHTML = `<div class="history-empty">Нет сохраненных коллекций</div>`;
    return;
  }
  list.innerHTML = collections.map((c) => {
    const date = c.created_at ? new Date(c.created_at).toLocaleDateString("ru-RU") : "";
    const platforms = (c.platforms || []).map((p) => `<span class="collection-platform">${escapeHtml(p)}</span>`).join("");
    return `
      <div class="collection-card" onclick="loadCollectionDetail('${c.id}')">
        <div class="collection-title">${escapeHtml(c.video_title || "Без названия")}</div>
        <div class="collection-meta">
          <span>${date}</span>
          <span class="collection-count">${c.post_count} пост${c.post_count > 1 ? (c.post_count < 5 ? "а" : "ов") : ""}</span>
          ${platforms}
        </div>
        <div class="collection-actions" onclick="event.stopPropagation()">
          <button class="btn-sm" onclick="downloadCollection('${c.id}')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
            Скачать
          </button>
          <button class="btn-sm btn-danger" onclick="deleteCollection('${c.id}')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
            Удалить
          </button>
        </div>
      </div>
    `;
  }).join("");
}

async function loadCollectionDetail(id) {
  try {
    const res = await fetch(`${API_BASE}/posts/${id}`, { headers: authHeaders() });
    if (!res.ok) throw new Error("Ошибка загрузки");
    const data = await res.json();

    const detail = document.getElementById("collection-detail");
    const list = document.getElementById("tab-history-list");
    list.style.display = "none";
    detail.style.display = "block";

    const date = data.created_at ? new Date(data.created_at).toLocaleDateString("ru-RU") : "";
    const postsHtml = (data.posts || []).map((post, i) => {
      const typeLabel = { meaningful: "Осмысленный", trigger: "Триггер", bite: "Байт" }[post.type] || post.type;
      const contentHtml = post.hook
        ? `<div class="post-hook">${escapeHtml(post.hook)}</div><div class="post-body">${escapeHtml(post.body || "")}</div>`
        : `<div class="post-content">${escapeHtml(post.content)}</div>`;
      return `
        <div class="post-card">
          <div class="post-type">${escapeHtml(typeLabel)} · ${escapeHtml(post.platform || "text")}</div>
          ${contentHtml}
          <div class="post-meta"><span class="post-chars">${post.char_count || 0} симв.</span></div>
        </div>
      `;
    }).join("");

    detail.innerHTML = `
      <div class="collection-detail-header">
        <button class="btn-sm" onclick="closeCollectionDetail()">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="15 18 9 12 15 6"/></svg>
          Назад
        </button>
        <div class="collection-detail-actions">
          <button class="btn-sm" onclick="downloadCollection('${data.id}')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
            Скачать TXT
          </button>
          <button class="btn-sm btn-danger" onclick="deleteCollection('${data.id}')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
            Удалить
          </button>
        </div>
      </div>
      <div class="collection-detail-title">${escapeHtml(data.video_title || "Без названия")}</div>
      <div class="collection-detail-meta">${date} · ${data.posts?.length || 0} пост${data.posts?.length > 1 ? (data.posts.length < 5 ? "а" : "ов") : ""}</div>
      <div class="posts-tile-grid">${postsHtml}</div>
    `;
  } catch (e) {
    alert(e.message);
  }
}

function closeCollectionDetail() {
  document.getElementById("collection-detail").style.display = "none";
  document.getElementById("tab-history-list").style.display = "block";
}

async function deleteCollection(id) {
  if (!confirm("Удалить эту коллекцию?")) return;
  try {
    const res = await fetch(`${API_BASE}/posts/${id}`, { method: "DELETE", headers: authHeaders() });
    if (!res.ok) throw new Error("Ошибка удаления");
    closeCollectionDetail();
    loadPostHistory(document.getElementById("history-search")?.value);
  } catch (e) {
    alert(e.message);
  }
}

async function downloadCollection(id) {
  try {
    const res = await fetch(`${API_BASE}/posts/${id}/download`, { headers: authHeaders() });
    if (!res.ok) throw new Error("Ошибка скачивания");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    const disposition = res.headers.get("content-disposition");
    const match = disposition?.match(/filename="(.+)"/);
    a.download = match ? match[1] : `collection-${id.slice(0, 8)}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (e) {
    alert(e.message);
  }
}

function onHistorySearch(value) {
  clearTimeout(historySearchTimeout);
  historySearchTimeout = setTimeout(() => loadPostHistory(value.trim()), 400);
}

function showError(message) {
  document.getElementById("progress-section").style.display = "none";
  document.getElementById("error-section").style.display = "block";
  document.getElementById("error-message").textContent = message;
  document.getElementById("submit-btn").disabled = false;
}

function resetUI() {
  currentJobId = null;
  currentBatchId = null;
  startTime = null;
  postsRendered = false;
  window._lastPosts = null;
  currentMaxShorts = null;
  if (pollingInterval) clearInterval(pollingInterval);
  if (batchPollingInterval) clearInterval(batchPollingInterval);
  document.getElementById("input-section").style.display = "block";
  document.getElementById("progress-section").style.display = "none";
  document.getElementById("batch-progress-section").style.display = "none";
  document.getElementById("results-section").style.display = "none";
  document.getElementById("error-section").style.display = "none";
  document.getElementById("steps-list").innerHTML = "";
  document.getElementById("batch-jobs-list").innerHTML = "";
  document.getElementById("shorts-grid").innerHTML = "";
  document.getElementById("posts-grid").innerHTML = "";
  document.querySelectorAll(".posts-section").forEach((s) => s.remove());
  document.querySelectorAll(".tab-btn").forEach((btn) => btn.classList.remove("hidden", "active"));
  document.querySelector('.tab-btn[data-tab="video"]').classList.add("active");
  document.getElementById("tab-video").style.display = "block";
  document.getElementById("tab-posts").style.display = "none";
  document.getElementById("video-badge").style.display = "none";
  document.getElementById("posts-badge").style.display = "none";
  document.getElementById("submit-btn").disabled = false;
  const localSubmit = document.getElementById("local-submit-btn");
  if (localSubmit) localSubmit.disabled = false;
  document.getElementById("stop-btn").disabled = true;
  document.getElementById("batch-stop-btn").disabled = true;
}

function handleStop() {
  // Null-id leak window: if neither id is known yet, do nothing and keep polling.
  if (currentJobId === null && currentBatchId === null) return;
  if (!confirm("Остановить обработку? Текущий прогресс будет потерян.")) return;

  const stopBtn = document.getElementById("stop-btn");
  const batchStopBtn = document.getElementById("batch-stop-btn");
  stopBtn.disabled = true;
  batchStopBtn.disabled = true;

  if (pollingInterval) clearInterval(pollingInterval);
  pollingInterval = null;
  if (batchPollingInterval) clearInterval(batchPollingInterval);
  batchPollingInterval = null;

  const isBatch = currentBatchId !== null;
  const url = isBatch
    ? `${API_BASE}/batch/${currentBatchId}/stop`
    : `${API_BASE}/jobs/${currentJobId}/stop`;
  const activeBtn = isBatch ? batchStopBtn : stopBtn;

  fetch(url, { method: "POST", headers: authHeaders() })
    .then((res) => {
      if (!res.ok) throw new Error("stop failed");
      showStopped();
    })
    .catch((err) => {
      // Don't desync: keep ids, re-enable the button the user pressed.
      console.error("Stop failed:", err);
      activeBtn.disabled = false;
    });
}

function showStopped() {
  document.getElementById("progress-section").style.display = "none";
  document.getElementById("batch-progress-section").style.display = "none";
  document.getElementById("error-section").style.display = "block";
  document.getElementById("error-message").textContent = "Обработка остановлена.";
  currentJobId = null;
  currentBatchId = null;
  startTime = null;
  document.getElementById("submit-btn").disabled = false;
  const localSubmit = document.getElementById("local-submit-btn");
  if (localSubmit) localSubmit.disabled = false;
  document.getElementById("stop-btn").disabled = true;
  document.getElementById("batch-stop-btn").disabled = true;
}

// === Download ZIP (with a build/download progress modal) ===

let _zipProgressElapsedTimer = null;
let _zipProgressStartedAt = null;
let _zipProgressHideTimer = null;

function _zipProgressEl(id) {
  return document.getElementById(id);
}

function _zipProgressShow(buildingText) {
  clearInterval(_zipProgressElapsedTimer);
  clearTimeout(_zipProgressHideTimer);
  _zipProgressEl("zip-progress-status").textContent = buildingText;
  _zipProgressEl("zip-progress-spinner").classList.remove("hidden");
  _zipProgressEl("zip-progress-bar-track").classList.add("hidden");
  _zipProgressEl("zip-progress-bar-fill").style.width = "0%";
  _zipProgressEl("zip-progress-elapsed").textContent = "";
  _zipProgressEl("zip-progress-close-btn").classList.add("hidden");
  _zipProgressEl("zip-progress-modal").classList.remove("hidden");

  _zipProgressStartedAt = Date.now();
  _zipProgressElapsedTimer = setInterval(() => {
    const sec = Math.floor((Date.now() - _zipProgressStartedAt) / 1000);
    _zipProgressEl("zip-progress-elapsed").textContent = `${sec} с`;
  }, 1000);
}

function _zipProgressStartDownloadPhase() {
  _zipProgressEl("zip-progress-spinner").classList.add("hidden");
  _zipProgressEl("zip-progress-bar-track").classList.remove("hidden");
}

function _zipProgressUpdateDownloadPhase(receivedBytes, totalBytes) {
  const receivedMb = (receivedBytes / (1024 * 1024)).toFixed(1);
  if (totalBytes > 0) {
    const pct = Math.min(100, Math.round((receivedBytes / totalBytes) * 100));
    const totalMb = (totalBytes / (1024 * 1024)).toFixed(1);
    _zipProgressEl("zip-progress-status").textContent = `Скачиваем: ${receivedMb} из ${totalMb} МБ (${pct}%)`;
    _zipProgressEl("zip-progress-bar-fill").style.width = `${pct}%`;
  } else {
    _zipProgressEl("zip-progress-status").textContent = `Скачиваем: ${receivedMb} МБ`;
  }
}

function _zipProgressDone() {
  clearInterval(_zipProgressElapsedTimer);
  _zipProgressEl("zip-progress-status").textContent = "Готово";
  _zipProgressEl("zip-progress-bar-fill").style.width = "100%";
  _zipProgressHideTimer = setTimeout(_zipProgressHide, 1500);
}

function _zipProgressFail(message) {
  clearInterval(_zipProgressElapsedTimer);
  _zipProgressEl("zip-progress-spinner").classList.add("hidden");
  _zipProgressEl("zip-progress-bar-track").classList.add("hidden");
  _zipProgressEl("zip-progress-status").textContent = message;
  const closeBtn = _zipProgressEl("zip-progress-close-btn");
  closeBtn.classList.remove("hidden");
  closeBtn.onclick = _zipProgressHide;
}

function _zipProgressHide() {
  clearInterval(_zipProgressElapsedTimer);
  _zipProgressEl("zip-progress-modal").classList.add("hidden");
}

// Fetches `url`, showing a build/download progress modal throughout, then saves the result
// as `filename`. Phase 1 (server still building the archive) is an indeterminate spinner
// with an elapsed-seconds counter; phase 2 reads the body stream via getReader() and shows
// a real progress bar against Content-Length (or just the received MB if that header is
// missing); phase 3 shows "Готово" and auto-closes. Throws on failure, after showing the
// error in the modal with a "Закрыть" button — callers decide whether to also alert/log.
async function _downloadWithProgress(url, filename, buildingText) {
  _zipProgressShow(buildingText);
  try {
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok) {
      let message = "Ошибка скачивания";
      try {
        const body = await res.json();
        if (body && body.detail) message = body.detail;
      } catch (_) { /* response wasn't JSON — keep the generic message */ }
      throw new Error(message);
    }

    _zipProgressStartDownloadPhase();
    const totalBytes = Number(res.headers.get("Content-Length")) || 0;
    let receivedBytes = 0;
    // Count bytes as they pass through, but let the browser assemble the Blob itself
    // (Response.blob() may back large bodies with disk) instead of holding every chunk in JS.
    const counter = new TransformStream({
      transform(chunk, controller) {
        receivedBytes += chunk.byteLength;
        _zipProgressUpdateDownloadPhase(receivedBytes, totalBytes);
        controller.enqueue(chunk);
      },
    });
    const blob = await new Response(res.body.pipeThrough(counter)).blob();
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = blobUrl;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(blobUrl);

    _zipProgressDone();
  } catch (e) {
    _zipProgressFail(e.message || "Ошибка скачивания");
    throw e;
  }
}

async function downloadZip(jobId, shortsCount) {
  const buildingText = shortsCount > 0 ? `Собираем архив из ${shortsCount} видео…` : "Собираем архив…";
  try {
    await _downloadWithProgress(`${API_BASE}/jobs/${jobId}/zip`, `shorts-${jobId.slice(0, 8)}.zip`, buildingText);
  } catch (_) { /* already shown in the progress modal */ }
}

async function downloadShortZip(button, jobId, index, filename) {
  if (button) button.disabled = true;
  const stem = (filename || "short").replace(/\.[^./]+$/, "") || "short";
  try {
    await _downloadWithProgress(
      `${API_BASE}/jobs/${jobId}/shorts/${index}/zip`,
      `${stem}.zip`,
      "Готовим видео с описанием…"
    );
  } catch (_) { /* already shown in the progress modal */ }
  finally { if (button) button.disabled = false; }
}

// === Utils ===

function formatElapsed(sec) {
  if (sec < 60) return `${sec}с`;
  return `${Math.floor(sec / 60)}м ${sec % 60}с`;
}

function formatDuration(seconds) {
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m > 0 ? `${m}м ${s}с` : `${s}с`;
}

function formatSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

// === Presets ===

function updateModeUI() {
  const panel = document.getElementById("settings-panel");
  const mode = document.querySelector('input[name="output-mode"]:checked')?.value;
  if (mode === "posts") {
    panel.classList.add("posts-mode");
  } else {
    panel.classList.remove("posts-mode");
  }
}

function collectSettings() {
  const max_shorts = parseInt(document.getElementById("max-shorts").value, 10);
  return {
    language: document.getElementById("language").value,
    max_shorts,
    caption_style: document.getElementById("caption-style").value,
    reframe_mode: document.getElementById("reframe-mode").value,
    add_music: document.getElementById("add-music").value,
    footage_layout: document.getElementById("footage-layout").value,
    footage_category: document.getElementById("footage-category").value || null,
    caption_position: document.getElementById("caption-position").value,
    add_watermark: document.getElementById("add-watermark").checked,
    output_mode: document.querySelector('input[name="output-mode"]:checked')?.value || "shorts",
  };
}

function applySettings(s) {
  document.getElementById("language").value = s.language || "auto";
  document.getElementById("max-shorts").value = String(s.max_shorts != null ? s.max_shorts : 5);
  document.getElementById("caption-style").value = s.caption_style || "default";
  document.getElementById("reframe-mode").value = s.reframe_mode || "center";
  document.getElementById("add-music").value = s.add_music || "none";
  document.getElementById("footage-layout").value = s.footage_layout || "none";
  document.getElementById("footage-category").value = s.footage_category || "";
  document.getElementById("caption-position").value = s.caption_position || "auto";
  document.getElementById("add-watermark").checked = s.add_watermark === true;
  if (s.output_mode) {
    const radio = document.querySelector(`input[name="output-mode"][value="${s.output_mode}"]`);
    if (radio) radio.checked = true;
  }
  updateModeUI();
}

async function loadPresets() {
  try {
    const res = await fetch(`${API_BASE}/presets`, { headers: authHeaders() });
    if (!res.ok) return;
    const presets = await res.json();
    const sel = document.getElementById("preset-select");
    sel.innerHTML = '<option value="">— Пресеты —</option>';
    presets.forEach(p => {
      const opt = document.createElement("option");
      opt.value = p.name;
      opt.textContent = p.name;
      sel.appendChild(opt);
    });
  } catch {}
}

function loadPreset() {
  const name = document.getElementById("preset-select").value;
  if (!name) return;
  fetch(`${API_BASE}/presets`, { headers: authHeaders() })
    .then(r => r.json())
    .then(presets => {
      const p = presets.find(p => p.name === name);
      if (p) applySettings(p.data);
    })
    .catch(() => {});
}

// === Local folder mode ===

let currentInputMode = "url";
let localVideos = [];
let localRoots = { input_root: "", output_root: "" };

const LS_SOURCE_KEY = "streamcut.local.source_dir";
const LS_OUTPUT_KEY = "streamcut.local.output_dir";

function switchInputMode(mode) {
  currentInputMode = mode;
  document.getElementById("mode-tab-url").classList.toggle("active", mode === "url");
  document.getElementById("mode-tab-local").classList.toggle("active", mode === "local");
  document.getElementById("url-input-wrap").style.display = mode === "url" ? "" : "none";
  const urlCount = document.getElementById("url-count-bar");
  if (urlCount && mode !== "url") urlCount.style.display = "none";
  document.getElementById("local-folder-wrap").style.display = mode === "local" ? "" : "none";
  if (mode === "local") {
    if (!localRoots.input_root) loadLocalRoots();
    if (localVideos.length === 0) loadLocalVideos();
  }
}

function formatBytes(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

async function loadLocalRoots() {
  try {
    const res = await fetch(`${API_BASE}/local-roots`, { headers: authHeaders() });
    if (!res.ok) return;
    localRoots = await res.json();
    const inEl = document.getElementById("source-root-hint");
    const outEl = document.getElementById("output-root-hint");
    if (inEl) inEl.textContent = `Корень: ${localRoots.input_root} (read-only)`;
    if (outEl) {
      const w = localRoots.output_root_writable ? "" : " — ⚠ нет доступа на запись";
      outEl.textContent = `Корень: ${localRoots.output_root}${w}`;
    }
  } catch (e) {
    console.error("loadLocalRoots", e);
  }

  // restore from localStorage
  const savedSource = localStorage.getItem(LS_SOURCE_KEY);
  const savedOutput = localStorage.getItem(LS_OUTPUT_KEY);
  if (savedSource !== null) document.getElementById("source-dir-input").value = savedSource;
  if (savedOutput !== null) document.getElementById("output-dir-input").value = savedOutput;
}

async function browseFolders(which) {
  const inputId = which === "input" ? "source-dir-input" : "output-dir-input";
  const suggestId = which === "input" ? "source-folder-suggestions" : "output-folder-suggestions";
  const subpath = document.getElementById(inputId).value.trim();
  const target = document.getElementById(suggestId);
  target.style.display = "block";
  target.innerHTML = '<div class="local-folder-empty">Загрузка...</div>';
  try {
    const url = `${API_BASE}/local-folders?root=${which}&subpath=${encodeURIComponent(subpath)}`;
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.status }));
      target.innerHTML = `<div class="local-folder-empty local-folder-error">${err.detail}</div>`;
      return;
    }
    const data = await res.json();
    if (data.error) {
      target.innerHTML = `<div class="local-folder-empty local-folder-error">${data.error}</div>`;
      return;
    }
    if (!data.folders || data.folders.length === 0) {
      target.innerHTML = '<div class="local-folder-empty">Подпапок нет.</div>';
      return;
    }
    target.innerHTML = "";
    if (subpath) {
      const up = document.createElement("button");
      up.className = "local-folder-chip";
      up.textContent = "⬆ Вверх";
      up.onclick = () => {
        const parts = subpath.split("/").filter(Boolean);
        parts.pop();
        const parent = parts.join("/");
        document.getElementById(inputId).value = parent;
        localStorage.setItem(which === "input" ? LS_SOURCE_KEY : LS_OUTPUT_KEY, parent);
        browseFolders(which);
      };
      target.appendChild(up);
    }
    data.folders.forEach(name => {
      const btn = document.createElement("button");
      btn.className = "local-folder-chip";
      btn.textContent = `📁 ${name}`;
      btn.onclick = () => {
        const next = subpath ? `${subpath}/${name}` : name;
        document.getElementById(inputId).value = next;
        localStorage.setItem(which === "input" ? LS_SOURCE_KEY : LS_OUTPUT_KEY, next);
        browseFolders(which);
        if (which === "input") loadLocalVideos();
      };
      target.appendChild(btn);
    });
  } catch (e) {
    target.innerHTML = `<div class="local-folder-empty local-folder-error">${e.message}</div>`;
  }
}

async function loadLocalVideos() {
  const list = document.getElementById("local-folder-list");
  const subpath = document.getElementById("source-dir-input").value.trim();
  localStorage.setItem(LS_SOURCE_KEY, subpath);
  const outVal = document.getElementById("output-dir-input").value.trim();
  localStorage.setItem(LS_OUTPUT_KEY, outVal);
  list.innerHTML = '<div class="local-folder-empty">Загрузка...</div>';
  try {
    const url = `${API_BASE}/local-videos?subpath=${encodeURIComponent(subpath)}`;
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Ошибка загрузки" }));
      list.innerHTML = `<div class="local-folder-empty local-folder-error">${err.detail || res.status}</div>`;
      return;
    }
    localVideos = await res.json();
    renderLocalVideos();
  } catch (e) {
    list.innerHTML = `<div class="local-folder-empty local-folder-error">${e.message}</div>`;
  }
}

function renderLocalVideos() {
  const list = document.getElementById("local-folder-list");
  const hint = document.getElementById("files-counter-hint");
  if (hint) hint.textContent = `${localVideos.length} ${localVideos.length === 1 ? "файл" : "файлов"}`;
  if (localVideos.length === 0) {
    list.innerHTML = '<div class="local-folder-empty">В этой папке нет видео. Положи файлы или открой другую подпапку.</div>';
    updateLocalCounter();
    return;
  }
  list.innerHTML = "";
  localVideos.forEach((v, i) => {
    const row = document.createElement("label");
    row.className = "local-file-row";
    const displayName = v.filename.split("/").pop();
    const inSub = v.filename.includes("/");
    row.innerHTML = `
      <input type="checkbox" class="local-file-check" data-index="${i}" onchange="updateLocalCounter()" />
      <span class="local-file-name">${inSub ? `<span class="local-file-path">${v.filename.split("/").slice(0, -1).join("/")}/</span>` : ""}${displayName}</span>
      <span class="local-file-meta">${formatBytes(v.size_bytes)}</span>
    `;
    list.appendChild(row);
  });
  updateLocalCounter();
}

function toggleLocalSelectAll() {
  const checks = document.querySelectorAll(".local-file-check");
  const allSelected = checks.length > 0 && Array.from(checks).every(c => c.checked);
  checks.forEach(c => { c.checked = !allSelected; });
  document.getElementById("local-select-all-btn").textContent = allSelected ? "Выбрать все" : "Снять выделение";
  updateLocalCounter();
}

function updateLocalCounter() {
  const checks = document.querySelectorAll(".local-file-check");
  const selected = Array.from(checks).filter(c => c.checked).length;
  document.getElementById("local-folder-counter").textContent = `${selected} выбрано из ${checks.length}`;
  document.getElementById("local-submit-btn").disabled = selected === 0;
  if (checks.length > 0) {
    document.getElementById("local-select-all-btn").textContent =
      selected === checks.length ? "Снять выделение" : "Выбрать все";
  }
}

async function submitLocalBatch() {
  const checks = document.querySelectorAll(".local-file-check");
  const filenames = Array.from(checks)
    .filter(c => c.checked)
    .map(c => {
      const v = localVideos[parseInt(c.dataset.index)];
      const subpath = document.getElementById("source-dir-input").value.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
      // server expects path relative to source_dir; v.filename is relative to input_root
      if (subpath && v.filename.startsWith(subpath + "/")) return v.filename.slice(subpath.length + 1);
      return v.filename;
    });
  if (filenames.length === 0) return;
  if (filenames.length > 50) {
    showError("Максимум 50 файлов за раз. Сними часть и попробуй снова.");
    return;
  }

  const sourceDir = document.getElementById("source-dir-input").value.trim() || null;
  const outputDir = document.getElementById("output-dir-input").value.trim() || null;
  localStorage.setItem(LS_SOURCE_KEY, sourceDir || "");
  localStorage.setItem(LS_OUTPUT_KEY, outputDir || "");

  const btn = document.getElementById("local-submit-btn");
  btn.disabled = true;
  startTime = Date.now();

  document.getElementById("input-section").style.display = "none";
  document.getElementById("batch-progress-section").style.display = "block";
  document.getElementById("results-section").style.display = "none";
  document.getElementById("error-section").style.display = "none";

  const s = collectSettings();
  try {
    const res = await fetch(`${API_BASE}/jobs/local-batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        filenames,
        source_dir: sourceDir,
        output_dir: outputDir,
        language: s.language,
        max_shorts: s.max_shorts,
        caption_style: s.caption_style,
        reframe_mode: s.reframe_mode,
        add_music: s.add_music,
        footage_layout: s.footage_layout || "footage_bottom",
        footage_category: s.footage_category,
        caption_position: s.caption_position,
        add_watermark: s.add_watermark,
        output_mode: s.output_mode,
        min_duration: 15,
        max_duration: 60,
      }),
    });
    if (!res.ok) {
      throw new Error(await extractErrorMessage(res, "Ошибка создания локального батча"));
    }
    const batch = await res.json();
    currentBatchId = batch.batch_id;
    document.getElementById("batch-stop-btn").disabled = false;
    renderBatchJobs(batch.jobs);
    startBatchPolling(currentBatchId);
  } catch (e) {
    showError(e.message);
    btn.disabled = false;
  }
}

function savePresetDialog() {
  const name = prompt("Имя пресета:");
  if (!name) return;
  const settings = collectSettings();
  settings.name = name;
  fetch(`${API_BASE}/presets`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(settings),
  })
    .then(r => r.json())
    .then(() => {
      loadPresets();
      document.getElementById("preset-select").value = name;
    })
    .catch(() => {});
}

function deletePreset() {
  const name = document.getElementById("preset-select").value;
  if (!name) return;
  if (!confirm(`Удалить пресет "${name}"?`)) return;
  fetch(`${API_BASE}/presets/${encodeURIComponent(name)}`, {
    method: "DELETE",
    headers: authHeaders(),
  })
    .then(r => r.json())
    .then(() => loadPresets())
    .catch(() => {});
}

// === Init ===

async function loadFootageCategories() {
  try {
    const resp = await fetch(`${API_BASE}/footage/categories`);
    if (!resp.ok) return;
    const data = await resp.json();
    const select = document.getElementById("footage-category");
    for (const cat of data.categories || []) {
      const opt = document.createElement("option");
      opt.value = cat;
      opt.textContent = cat;
      select.appendChild(opt);
    }
  } catch (err) {
    console.warn("Failed to load footage categories:", err);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  checkAuth();
  setupPreview();
  loadFootageCategories();
  document.querySelectorAll('input[name="output-mode"]').forEach(r => {
    r.addEventListener("change", updateModeUI);
  });
  const urlInput = document.getElementById("url-input");
  urlInput.addEventListener("input", autoResizeInput);
  urlInput.addEventListener("paste", () => setTimeout(autoResizeInput, 50));
  urlInput.addEventListener("keydown", (e) => {
    // Enter без Shift = отправить (если одна ссылка)
    if (e.key === "Enter" && !e.shiftKey) {
      const urls = getUrls();
      if (urls.length <= 1) {
        e.preventDefault();
        handleSubmit();
      }
      // Shift+Enter или несколько строк — обычный перенос
    }
  });
  document.getElementById("auth-password").addEventListener("keypress", (e) => {
    if (e.key === "Enter") authSubmit();
  });
});
