/* ============================================================
   CHUYÊN GIA CÂY CẢNH — LOGIC GIAO DIỆN ĐƠN GIẢN, DỄ DÙNG
   (Giữ nguyên kiến trúc tiết kiệm chi phí bên dưới)
   ============================================================ */
const STORAGE_BACKEND_KEY = "caycanh_backend_url";
const DEFAULT_BACKEND_URL = "https://token-server-production-55467af8.up.railway.app";

function resolveBackendUrl() {
  const params = new URLSearchParams(window.location.search);
  const fromQuery = (params.get("backend") || "").trim();
  if (fromQuery) {
    try { localStorage.setItem(STORAGE_BACKEND_KEY, fromQuery); } catch {}
    return fromQuery.replace(/\/+$/, "");
  }
  try {
    const saved = (localStorage.getItem(STORAGE_BACKEND_KEY) || "").trim();
    if (saved) {
      const isLocalSaved = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?/i.test(saved);
      if (window.location.protocol === "https:" && isLocalSaved) {
        localStorage.setItem(STORAGE_BACKEND_KEY, DEFAULT_BACKEND_URL);
        return DEFAULT_BACKEND_URL;
      }
      return saved.replace(/\/+$/, "");
    }
  } catch {}
  return (window.APP_BACKEND_URL || DEFAULT_BACKEND_URL).replace(/\/+$/, "");
}

const APP_CONFIG = {
  BACKEND_URL: resolveBackendUrl(),
  IDLE_TIMEOUT_SECONDS: 25,
  IDLE_WARN_SECONDS: 10,
  PREFETCH_MAX_AGE_MS: 10 * 60 * 1000, // Vé chờ làm nóng có hạn dùng 10 phút (dưới TTL 15p)
  IDLE_VIDEO_SRC: "assets/idle_loop.mp4",
  FAQ_CONFIG_URL: "faq_config.json",
};

function resolveMediaSrc(relativeSrc) {
  if (window.EMBEDDED_MEDIA && window.EMBEDDED_MEDIA[relativeSrc]) {
    return window.EMBEDDED_MEDIA[relativeSrc];
  }
  return relativeSrc;
}

// ============================================================
// PHẦN TỬ GIAO DIỆN
// ============================================================
const el = {
  avatarStage: document.getElementById("avatarStage"),
  baseVideo: document.getElementById("baseVideo"),
  webrtcVideo: document.getElementById("webrtcVideo"),
  remoteAudio: document.getElementById("remoteAudio"),
  audioOnlyOverlay: document.getElementById("audioOnlyOverlay"),
  idleTimerPill: document.getElementById("idleTimerPill"),
  idleSeconds: document.getElementById("idleSeconds"),
  timeoutOverlay: document.getElementById("timeoutOverlay"),
  resumeBtn: document.getElementById("resumeBtn"),
  statusText: document.getElementById("statusText"),
  liveCaption: document.getElementById("liveCaption"),
  connectBtn: document.getElementById("connectBtn"),
  unlockAudioBtn: document.getElementById("unlockAudioBtn"),
  micToggleBtn: document.getElementById("micToggleBtn"),
  disconnectBtn: document.getElementById("disconnectBtn"),
  quickAskForm: document.getElementById("quickAskForm"),
  quickQuestionInput: document.getElementById("quickQuestionInput"),
  voiceQuickBtn: document.getElementById("voiceQuickBtn"),
  sendAskBtn: document.getElementById("sendAskBtn"),
  faqButtons: document.getElementById("faqButtons"),
  detailCard: document.getElementById("detailCard"),
  detailTitle: document.getElementById("detailTitle"),
  detailSummary: document.getElementById("detailSummary"),
  detailContent: document.getElementById("detailContent"),
  detailTableWrap: document.getElementById("detailTableWrap"),
  detailTableHead: document.getElementById("detailTableHead"),
  detailTableBody: document.getElementById("detailTableBody"),
  detailSourceRef: document.getElementById("detailSourceRef"),
  historySection: document.getElementById("historySection"),
  historyList: document.getElementById("historyList"),
  clearHistoryBtn: document.getElementById("clearHistoryBtn"),
};

const state = {
  faqs: [],
  history: [],
  room: null,
  prefetched: null, // { token, url, room, fetchedAt }
  isPrewarming: false,
  isConnected: false,
  isMicEnabled: false,
  hasMicDevice: false,
  micChecked: false,
  isAudioOnly: false,
  idleRemaining: APP_CONFIG.IDLE_TIMEOUT_SECONDS,
  idleIntervalId: null,
  backendReady: false,
  openrouterReady: false,
  isTextChatBusy: false,
  chatHistory: [],
};

// ============================================================
// TIỆN ÍCH
// ============================================================
function stripAccents(str) {
  return String(str || "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = String(text ?? "");
  return div.innerHTML;
}

function formatTimeNow() {
  return new Date().toLocaleTimeString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function setStatus(message) {
  const clean = (message || "").trim();
  el.statusText.textContent = clean;
  el.statusText.classList.toggle("hidden", !clean);
}

// ============================================================
// TRÌNH PHÁT VIDEO 2 LỚP (CHUYỂN CẢNH MƯỢT 200ms)
// ============================================================
function playIdleLoop() {
  const target = resolveMediaSrc(APP_CONFIG.IDLE_VIDEO_SRC);
  if (el.baseVideo.getAttribute("src") !== target) {
    el.baseVideo.src = target;
  }
  el.baseVideo.loop = true;
  el.baseVideo.muted = true;
  el.baseVideo.play().catch(() => {});
}

function playQuickGuideVideo(videoSrc) {
  el.webrtcVideo.classList.remove("is-visible");
  el.audioOnlyOverlay.classList.add("hidden");
  el.timeoutOverlay.classList.add("hidden");

  el.baseVideo.loop = false;
  el.baseVideo.muted = true;
  el.baseVideo.src = resolveMediaSrc(videoSrc);
  el.baseVideo.currentTime = 0;
  el.baseVideo.play().catch(() => {});
}

el.baseVideo.addEventListener("ended", () => {
  if (!state.isConnected) {
    playIdleLoop();
    setStatus("");
  }
});

function showLiveVideoWhenReady() {
  const reveal = () => {
    if (state.isConnected && !state.isAudioOnly) {
      el.webrtcVideo.classList.add("is-visible");
      el.audioOnlyOverlay.classList.add("hidden");
    }
  };
  if (el.webrtcVideo.readyState >= 2) {
    reveal();
  } else {
    el.webrtcVideo.addEventListener("loadeddata", reveal, { once: true });
    el.webrtcVideo.addEventListener("playing", reveal, { once: true });
  }
}

// ============================================================
// THẺ HƯỚNG DẪN & BẢNG SỐ LIỆU
// ============================================================
function renderDetailCard(card) {
  if (!card) return;

  el.detailTitle.textContent = card.title || "Hướng dẫn chăm sóc cây cảnh";
  el.detailSummary.textContent = card.summary || "";
  el.detailSummary.classList.toggle("hidden", !card.summary);

  el.detailContent.textContent = card.content || "";
  el.detailContent.classList.toggle("hidden", !card.content);

  const tableData = card.table_data;
  if (tableData && Array.isArray(tableData.headers) && Array.isArray(tableData.rows) && tableData.rows.length > 0) {
    el.detailTableHead.innerHTML = `<tr>${tableData.headers.map((h) => `<th>${escapeHtml(h)}</th>`).join("")}</tr>`;
    el.detailTableBody.innerHTML = tableData.rows
      .map((row) => `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join("")}</tr>`)
      .join("");
    el.detailTableWrap.classList.remove("hidden");
  } else {
    el.detailTableWrap.classList.add("hidden");
  }

  if (card.source_ref) {
    const cleanRef = String(card.source_ref).replace(/\s*\(Lớp 0 FAQ\)\s*$/i, "");
    el.detailSourceRef.textContent = `Nguồn: ${cleanRef}`;
    el.detailSourceRef.classList.remove("hidden");
  } else {
    el.detailSourceRef.classList.add("hidden");
  }

  el.detailCard.classList.remove("hidden");
}

function addHistoryEntry(question, card) {
  state.history.unshift({
    id: `${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
    time: formatTimeNow(),
    question,
    card,
  });
  if (state.history.length > 12) state.history.pop();
  renderHistory();
}

function renderHistory() {
  if (state.history.length === 0) {
    el.historySection.classList.add("hidden");
    el.historyList.innerHTML = "";
    return;
  }
  el.historySection.classList.remove("hidden");
  el.historyList.innerHTML = state.history
    .map(
      (item, idx) => `
      <li class="history-item" data-index="${idx}">
        <div class="history-item-top">
          <span>${escapeHtml(item.question)}</span>
          <span class="history-item-time">${escapeHtml(item.time)}</span>
        </div>
      </li>
    `
    )
    .join("");

  el.historyList.querySelectorAll(".history-item").forEach((li) => {
    li.addEventListener("click", () => {
      const item = state.history[Number(li.dataset.index)];
      if (item && item.card) {
        renderDetailCard(item.card);
        el.detailCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  });
}

// ============================================================
// CHỦ ĐỀ HAY HỎI (TRẢ LỜI TỨC THÌ, KHÔNG TỐN PHÍ KẾT NỐI)
// ============================================================
async function loadFaqConfig() {
  if (Array.isArray(window.EMBEDDED_FAQS) && window.EMBEDDED_FAQS.length > 0) {
    state.faqs = window.EMBEDDED_FAQS;
    renderFaqButtons();
    return;
  }
  try {
    const resp = await fetch(APP_CONFIG.FAQ_CONFIG_URL, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    state.faqs = await resp.json();
    renderFaqButtons();
  } catch (err) {
    console.warn("Không nạp được faq_config.json:", err);
  }
}

function renderFaqButtons() {
  el.faqButtons.innerHTML = "";
  state.faqs.forEach((faq) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "faq-btn";
    btn.dataset.faqId = faq.id;
    btn.textContent = faq.button_label;
    btn.title = faq.question;
    btn.addEventListener("click", () => showQuickTopic(faq));
    el.faqButtons.appendChild(btn);
  });
}

function findMatchingFaq(queryText) {
  const normQuery = stripAccents(queryText);
  if (!normQuery) return null;
  let bestFaq = null;
  let bestScore = 0;
  for (const faq of state.faqs) {
    let score = 0;
    for (const kw of faq.keywords || []) {
      const normKw = stripAccents(kw);
      if (normKw && normQuery.includes(normKw)) {
        score += normKw.includes(" ") ? 3 : 1;
      }
    }
    if (score > bestScore) {
      bestScore = score;
      bestFaq = faq;
    }
  }
  return bestScore > 0 ? bestFaq : null;
}

function searchEmbeddedKnowledge(queryText) {
  const list = window.EMBEDDED_KNOWLEDGE;
  if (!Array.isArray(list) || list.length === 0) return null;
  const normQ = stripAccents(queryText);
  let best = null;
  let bestScore = 0;
  for (const doc of list) {
    let score = 0;
    for (const kw of doc.keywords || []) {
      const nkw = stripAccents(kw);
      if (nkw && normQ.includes(nkw)) score += nkw.includes(" ") ? 3 : 1;
    }
    const titleNorm = stripAccents(doc.title || "");
    for (const tok of normQ.split(" ")) {
      if (tok.length > 2 && titleNorm.includes(tok)) score += 0.6;
    }
    if (score > bestScore) {
      bestScore = score;
      best = doc;
    }
  }
  if (!best || bestScore < 1) return null;
  return {
    id: best.id,
    title: best.title,
    summary: best.summary_voice || "",
    content: best.content || "",
    source_ref: best.source_ref || "",
    table_data: best.table_data,
  };
}

function showQuickTopic(faq) {
  document.querySelectorAll(".faq-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.faqId === faq.id);
  });
  if (!state.isConnected) {
    playQuickGuideVideo(faq.video_src);
    setStatus("");
  }
  renderDetailCard(faq.detail_card);
  addHistoryEntry(faq.question, faq.detail_card);
  el.detailCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// ============================================================
// TỰ ĐỘNG TẠM NGHỈ SAU 25 GIÂY IM LẶNG (ẨN THANH ĐẾM ĐẾN 10s CUỐI)
// ============================================================
function resetIdleTimer() {
  state.idleRemaining = APP_CONFIG.IDLE_TIMEOUT_SECONDS;
  el.idleSeconds.textContent = String(state.idleRemaining);
  el.idleTimerPill.classList.add("hidden");
}

function startIdleTimer() {
  stopIdleTimer();
  resetIdleTimer();
  state.idleIntervalId = window.setInterval(async () => {
    if (!state.isConnected) {
      stopIdleTimer();
      return;
    }
    state.idleRemaining -= 1;
    el.idleSeconds.textContent = String(Math.max(0, state.idleRemaining));
    if (state.idleRemaining <= APP_CONFIG.IDLE_WARN_SECONDS && state.idleRemaining > 0) {
      el.idleTimerPill.classList.remove("hidden");
    }
    if (state.idleRemaining <= 0) {
      stopIdleTimer();
      await disconnectSession(true);
    }
  }, 1000);
}

function stopIdleTimer() {
  if (state.idleIntervalId !== null) {
    window.clearInterval(state.idleIntervalId);
    state.idleIntervalId = null;
  }
  el.idleTimerPill.classList.add("hidden");
}

// ============================================================
// KIỂM TRA KẾT NỐI & LÀM NÓNG ĐƯỜNG TRUYỀN MIỄN PHÍ (0 ĐỒNG)
// Chỉ lấy sẵn vé + prepareConnection (DNS/TLS), KHÔNG tạo phòng / KHÔNG gọi Simli
// ============================================================
async function checkBackendHealth() {
  try {
    const resp = await fetch(`${APP_CONFIG.BACKEND_URL}/health`, { method: "GET" });
    state.backendReady = resp.ok;
    if (resp.ok) {
      const data = await resp.json().catch(() => ({}));
      state.openrouterReady = Boolean(data && data.openrouter_configured);
    }
  } catch {
    state.backendReady = false;
    state.openrouterReady = false;
  }
}

async function detectMicrophone() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) {
    return false;
  }
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    return devices.some((d) => d.kind === "audioinput");
  } catch {
    return false;
  }
}

async function prewarmConnection() {
  if (state.isConnected || state.isPrewarming) return;
  if (typeof window.LivekitClient === "undefined") return;
  if (state.prefetched && Date.now() - state.prefetched.fetchedAt < APP_CONFIG.PREFETCH_MAX_AGE_MS) {
    return;
  }
  state.isPrewarming = true;
  try {
    const [tokenResp, hasMic] = await Promise.all([
      fetch(`${APP_CONFIG.BACKEND_URL}/api/token`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ participant_name: "Người yêu cây" }),
      }),
      state.micChecked ? Promise.resolve(state.hasMicDevice) : detectMicrophone(),
    ]);
    state.hasMicDevice = Boolean(hasMic);
    state.micChecked = true;
    if (!tokenResp.ok) return;
    state.backendReady = true;
    const { token, url } = await tokenResp.json();
    const warmRoom = new window.LivekitClient.Room({
      adaptiveStream: true,
      dynacast: true,
    });
    // Làm nóng DNS/TLS/signaling WebRTC (không vào phòng -> tốn 0 đồng)
    if (typeof warmRoom.prepareConnection === "function") {
      warmRoom.prepareConnection(url, token).catch(() => {});
    }
    state.prefetched = { token, url, room: warmRoom, fetchedAt: Date.now() };
  } catch {
    // Im lặng bỏ qua nếu mạng tạm chập chờn
  } finally {
    state.isPrewarming = false;
  }
}

// ============================================================
// TRÒ CHUYỆN TRỰC TIẾP VỚI CHUYÊN GIA
// ============================================================
async function connectLiveSession(initialTextToSend = "") {
  if (state.isConnected) return;

  if (typeof window.LivekitClient === "undefined") {
    if (initialTextToSend && (await askOpenRouterTextChat(initialTextToSend))) {
      return;
    }
    setStatus("Chưa tải được cuộc trò chuyện giọng nói. Bác nhập câu hỏi bên dưới để hỏi bằng chữ nhé.");
    return;
  }

  el.timeoutOverlay.classList.add("hidden");
  el.liveCaption.classList.add("hidden");
  el.liveCaption.textContent = "";
  el.unlockAudioBtn.classList.add("hidden");
  el.connectBtn.disabled = true;
  el.connectBtn.textContent = "⏳ Đang nối máy…";
  el.avatarStage.classList.add("is-connecting");
  setStatus("Đang kết nối với chuyên gia…");

  try {
    let token, url, room;
    const cached = state.prefetched;
    state.prefetched = null;

    if (cached && Date.now() - cached.fetchedAt < APP_CONFIG.PREFETCH_MAX_AGE_MS) {
      token = cached.token;
      url = cached.url;
      room = cached.room;
    } else {
      const tokenResp = await fetch(`${APP_CONFIG.BACKEND_URL}/api/token`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ participant_name: "Người yêu cây" }),
      });

      if (!tokenResp.ok) {
        throw new Error("Chuyên gia đang bận, bác vui lòng thử lại sau nhé.");
      }

      const minted = await tokenResp.json();
      token = minted.token;
      url = minted.url;
      room = new window.LivekitClient.Room({
        adaptiveStream: true,
        dynacast: true,
      });
    }
    state.room = room;

    room.on(window.LivekitClient.RoomEvent.TrackSubscribed, (track) => {
      if (track.kind === window.LivekitClient.Track.Kind.Video) {
        track.attach(el.webrtcVideo);
        el.webrtcVideo.muted = true;
        el.webrtcVideo.play().catch(() => {});
        showLiveVideoWhenReady();
        resetIdleTimer();
      } else if (track.kind === window.LivekitClient.Track.Kind.Audio) {
        track.attach(el.remoteAudio);
        el.remoteAudio.muted = false;
        el.remoteAudio.volume = 1.0;
        el.remoteAudio.play().catch(() => {
          el.unlockAudioBtn.classList.remove("hidden");
          setStatus("Bấm “Bật tiếng” để nghe chuyên gia nói.");
        });
        resetIdleTimer();
      }
    });

    room.on(window.LivekitClient.RoomEvent.AudioPlaybackStatusChanged, () => {
      if (room.canPlaybackAudio) {
        el.unlockAudioBtn.classList.add("hidden");
      } else {
        el.unlockAudioBtn.classList.remove("hidden");
        setStatus("Bấm “Bật tiếng” để nghe chuyên gia nói.");
      }
    });

    room.on(window.LivekitClient.RoomEvent.TrackUnsubscribed, (track) => {
      if (track.kind === window.LivekitClient.Track.Kind.Video) {
        track.detach(el.webrtcVideo);
        el.webrtcVideo.classList.remove("is-visible");
      } else if (track.kind === window.LivekitClient.Track.Kind.Audio) {
        track.detach(el.remoteAudio);
      }
    });

    room.on(window.LivekitClient.RoomEvent.ActiveSpeakersChanged, (speakers) => {
      if (Array.isArray(speakers) && speakers.length > 0) {
        resetIdleTimer();
      }
    });

    room.on(window.LivekitClient.RoomEvent.DataReceived, (payload) => {
      resetIdleTimer();
      try {
        const msg = JSON.parse(new TextDecoder().decode(payload));
        handleServerMessage(msg);
      } catch {}
    });

    room.on(window.LivekitClient.RoomEvent.Disconnected, () => {
      cleanupAfterDisconnect(false);
    });

    await room.connect(url, token);
    state.isConnected = true;
    state.isAudioOnly = false;

    el.remoteAudio.muted = false;
    el.remoteAudio.volume = 1.0;
    try { await room.startAudio(); } catch {}
    if (typeof room.canPlaybackAudio === "boolean" && !room.canPlaybackAudio) {
      el.unlockAudioBtn.classList.remove("hidden");
    } else {
      el.unlockAudioBtn.classList.add("hidden");
    }

    let micReady = false;
    if (!state.micChecked) {
      state.hasMicDevice = await detectMicrophone();
      state.micChecked = true;
    }
    if (state.hasMicDevice) {
      try {
        await room.localParticipant.setMicrophoneEnabled(true);
        micReady = true;
      } catch {}
    }
    state.isMicEnabled = micReady;
    el.avatarStage.classList.remove("is-connecting");

    el.connectBtn.classList.add("hidden");
    el.disconnectBtn.classList.remove("hidden");
    el.micToggleBtn.classList.toggle("hidden", !micReady);
    if (micReady) {
      el.micToggleBtn.textContent = "🔇 Tắt mic";
      setStatus("Đang lắng nghe…");
    } else {
      setStatus("Hãy nhập câu hỏi ở bên dưới.");
      el.quickQuestionInput.focus();
    }

    startIdleTimer();

    if (initialTextToSend) {
      window.setTimeout(() => sendUserTextToAgent(initialTextToSend), 1200);
    }
  } catch (err) {
    console.warn("Không thể mở cuộc trò chuyện:", err);
    cleanupAfterDisconnect(false);
    if (initialTextToSend && (await askOpenRouterTextChat(initialTextToSend))) {
      return;
    }
    setStatus(
      state.openrouterReady
        ? "Hiện chưa nối máy giọng nói được. Bác nhập câu hỏi vào ô bên dưới để hỏi bằng chữ nhé."
        : "Hiện chưa kết nối được. Bác xem tạm các chủ đề hay hỏi bên dưới nhé."
    );
  } finally {
    el.connectBtn.disabled = false;
  }
}

async function sendUserTextToAgent(text) {
  const clean = (text || "").trim();
  if (!clean || !state.room || !state.isConnected) return false;
  try {
    const payload = JSON.stringify({ type: "USER_TEXT", text: clean });
    await state.room.localParticipant.publishData(
      new TextEncoder().encode(payload),
      { reliable: true }
    );
    resetIdleTimer();
    setStatus("Chuyên gia đang trả lời…");
    el.quickQuestionInput.value = "";
    return true;
  } catch {
    setStatus("Chưa gửi được câu hỏi. Bác thử bấm Gửi lại nhé.");
    return false;
  }
}

function handleServerMessage(msg) {
  if (!msg || typeof msg !== "object") return;
  if (msg.type === "MODE_CHANGE") {
    if (msg.mode === "AUDIO_ONLY") {
      state.isAudioOnly = true;
      el.webrtcVideo.classList.remove("is-visible");
      el.audioOnlyOverlay.classList.remove("hidden");
    } else if (msg.mode === "AVATAR_VIDEO") {
      state.isAudioOnly = false;
      el.audioOnlyOverlay.classList.add("hidden");
      showLiveVideoWhenReady();
    }
    return;
  }
  if (msg.type === "TRANSCRIPT" && msg.text) {
    el.liveCaption.textContent = msg.text;
    el.liveCaption.classList.remove("hidden");
    return;
  }
  if (msg.type === "DETAIL_CARD" && msg.data) {
    renderDetailCard(msg.data);
    addHistoryEntry(msg.data.query || msg.data.title || "Câu hỏi", msg.data);
    setStatus("");
  }
}

async function disconnectSession(dueToIdleTimeout = false) {
  stopIdleTimer();
  el.webrtcVideo.classList.remove("is-visible");
  el.audioOnlyOverlay.classList.add("hidden");

  if (state.room) {
    try { await state.room.disconnect(); } catch {}
    state.room = null;
  }
  cleanupAfterDisconnect(dueToIdleTimeout);
}

function cleanupAfterDisconnect(dueToIdleTimeout) {
  state.isConnected = false;
  state.isAudioOnly = false;
  state.isMicEnabled = false;
  state.room = null;
  stopIdleTimer();

  el.webrtcVideo.classList.remove("is-visible");
  el.webrtcVideo.srcObject = null;
  el.remoteAudio.srcObject = null;
  el.audioOnlyOverlay.classList.add("hidden");
  el.unlockAudioBtn.classList.add("hidden");
  el.liveCaption.classList.add("hidden");
  el.liveCaption.textContent = "";

  el.connectBtn.classList.remove("hidden");
  el.connectBtn.disabled = false;
  el.connectBtn.textContent = "🎙️ Trò chuyện với chuyên gia";
  el.avatarStage.classList.remove("is-connecting");
  el.micToggleBtn.classList.add("hidden");
  el.disconnectBtn.classList.add("hidden");

  playIdleLoop();
  // Làm nóng lại vé mới cho lượt hỏi tiếp theo (0 đồng)
  window.setTimeout(() => prewarmConnection(), 800);

  if (dueToIdleTimeout) {
    el.timeoutOverlay.classList.remove("hidden");
  } else {
    el.timeoutOverlay.classList.add("hidden");
  }
}

// ============================================================
// CHẾ ĐỘ CHAT CHỮ DỰ PHÒNG (OPENROUTER + RAG CỤC BỘ)
// ============================================================
async function askOpenRouterTextChat(rawText) {
  const text = (rawText || "").trim();
  if (!text || state.isTextChatBusy) return false;

  state.isTextChatBusy = true;
  if (el.sendAskBtn) el.sendAskBtn.disabled = true;
  setStatus("💬 Chuyên gia đang trả lời bằng chữ…");

  try {
    const resp = await fetch(`${APP_CONFIG.BACKEND_URL}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        domain: "cay-canh",
        history: state.chatHistory.slice(-6),
      }),
    });
    if (!resp.ok) {
      return false;
    }
    const data = await resp.json();
    const reply = (data.reply || "").trim();
    if (!reply) return false;

    state.chatHistory.push({ role: "user", content: text });
    state.chatHistory.push({ role: "assistant", content: reply });
    if (state.chatHistory.length > 12) {
      state.chatHistory = state.chatHistory.slice(-12);
    }

    const baseCard = data.detail_card || {};
    const sourceParts = [];
    if (baseCard.source_ref) sourceParts.push(baseCard.source_ref);
    sourceParts.push("Chế độ Chat chữ dự phòng (AI)");

    const card = {
      title: baseCard.title || `Tư vấn: ${text}`,
      summary: "",
      content: reply,
      table_data: baseCard.table_data || null,
      source_ref: sourceParts.join(" • "),
    };

    renderDetailCard(card);
    addHistoryEntry(text, card);
    el.quickQuestionInput.value = "";
    setStatus("");
    el.detailCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    return true;
  } catch (err) {
    console.warn("Chat chữ dự phòng tạm lỗi:", err);
    return false;
  } finally {
    state.isTextChatBusy = false;
    if (el.sendAskBtn) el.sendAskBtn.disabled = false;
  }
}

// ============================================================
// HỎI NHANH BẰNG CHỮ / GIỌNG NÓI
// ============================================================
async function handleQuickQuestion(rawText) {
  const text = (rawText || "").trim();
  if (!text) return;

  if (state.isConnected) {
    await sendUserTextToAgent(text);
    return;
  }

  const matchedFaq = findMatchingFaq(text);
  if (matchedFaq) {
    showQuickTopic(matchedFaq);
    el.quickQuestionInput.value = "";
    return;
  }

  if (state.backendReady) {
    try {
      const resp = await fetch(`${APP_CONFIG.BACKEND_URL}/api/rag/search?q=${encodeURIComponent(text)}`);
      if (resp.ok) {
        const rag = await resp.json();
        if (rag.found && rag.top_match) {
          renderDetailCard(rag.top_match);
          addHistoryEntry(text, rag.top_match);
          el.quickQuestionInput.value = "";
          el.detailCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
          return;
        }
      }
    } catch {}
  }

  const offlineHit = searchEmbeddedKnowledge(text);
  if (offlineHit) {
    renderDetailCard(offlineHit);
    addHistoryEntry(text, offlineHit);
    el.quickQuestionInput.value = "";
    el.detailCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    return;
  }

  // Ưu tiên trả lời ngay bằng chế độ Chat chữ dự phòng (OpenRouter) nếu sẵn sàng
  if (state.backendReady && (await askOpenRouterTextChat(text))) {
    return;
  }

  await connectLiveSession(text);
}

function startQuickVoiceInput() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    setStatus("Thiết bị chưa hỗ trợ micro. Bác nhập câu hỏi nhé.");
    el.quickQuestionInput.focus();
    return;
  }
  const recognition = new SpeechRecognition();
  recognition.lang = "vi-VN";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  el.voiceQuickBtn.disabled = true;
  el.voiceQuickBtn.textContent = "…";
  setStatus("Đang nghe…");

  recognition.onresult = (event) => {
    const transcript = event.results?.[0]?.[0]?.transcript || "";
    el.quickQuestionInput.value = transcript;
    handleQuickQuestion(transcript);
  };
  recognition.onerror = () => {
    setStatus("Chưa nghe rõ. Bác thử lại hoặc nhập chữ nhé.");
    el.quickQuestionInput.focus();
  };
  recognition.onend = () => {
    el.voiceQuickBtn.disabled = false;
    el.voiceQuickBtn.textContent = "🎤";
    if (!state.isConnected) setStatus("");
  };
  recognition.start();
}

// ============================================================
// SỰ KIỆN
// ============================================================
el.connectBtn.addEventListener("click", () => connectLiveSession());
el.unlockAudioBtn.addEventListener("click", async () => {
  el.remoteAudio.muted = false;
  el.remoteAudio.volume = 1.0;
  try {
    if (state.room) await state.room.startAudio();
    await el.remoteAudio.play();
    el.unlockAudioBtn.classList.add("hidden");
    setStatus("");
    resetIdleTimer();
  } catch {
    setStatus("Chưa bật được loa — bác kiểm tra âm lượng nhé.");
  }
});
el.resumeBtn.addEventListener("click", () => {
  el.timeoutOverlay.classList.add("hidden");
  connectLiveSession();
});
el.disconnectBtn.addEventListener("click", () => {
  disconnectSession(false);
  setStatus("");
});
el.micToggleBtn.addEventListener("click", async () => {
  if (!state.room || !state.isConnected || !state.hasMicDevice) return;
  state.isMicEnabled = !state.isMicEnabled;
  try {
    await state.room.localParticipant.setMicrophoneEnabled(state.isMicEnabled);
    el.micToggleBtn.textContent = state.isMicEnabled ? "🔇 Tắt mic" : "🎙️ Bật mic";
    setStatus(state.isMicEnabled ? "Đang lắng nghe…" : "Đã tắt mic.");
    resetIdleTimer();
  } catch {}
});

el.quickAskForm.addEventListener("submit", (e) => {
  e.preventDefault();
  handleQuickQuestion(el.quickQuestionInput.value);
});
el.voiceQuickBtn.addEventListener("click", startQuickVoiceInput);
el.clearHistoryBtn.addEventListener("click", () => {
  state.history = [];
  renderHistory();
});

(async function init() {
  playIdleLoop();
  await loadFaqConfig();
  await Promise.all([prewarmConnection(), checkBackendHealth()]);
})();
