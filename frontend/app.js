/* ============================================================
   CẤU HÌNH KẾT NỐI CHÍNH (HỖ TRỢ BẢN ĐÓNG GÓI ĐƠN index.html)
   Ưu tiên: tham số URL ?backend=... -> localStorage -> mặc định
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
      // Nếu trang mở qua HTTPS (GitHub Pages / điện thoại) mà bộ nhớ cũ còn lưu http://127.0.0.1:8000,
      // tự nâng cấp lên máy chủ Railway HTTPS để tránh lỗi mixed-content.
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
  // Khóa chi phí: tự ngắt phiên LiveKit/Simli sau 25 giây im lặng
  IDLE_TIMEOUT_SECONDS: 25,
  IDLE_VIDEO_SRC: "assets/idle_loop.mp4",
  FAQ_CONFIG_URL: "faq_config.json",
};

// Hỗ trợ nạp tài nguyên MP4 nhúng Base64 (từ bản đóng gói standalone index.html)
function resolveMediaSrc(relativeSrc) {
  if (window.EMBEDDED_MEDIA && window.EMBEDDED_MEDIA[relativeSrc]) {
    return window.EMBEDDED_MEDIA[relativeSrc];
  }
  return relativeSrc;
}

// ============================================================
// THAM CHIẾU PHẦN TỬ GIAO DIỆN
// ============================================================
const el = {
  backendBadge: document.getElementById("backendBadge"),
  modeBadge: document.getElementById("modeBadge"),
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
  quickAskLabel: document.getElementById("quickAskLabel"),
  quickQuestionInput: document.getElementById("quickQuestionInput"),
  voiceQuickBtn: document.getElementById("voiceQuickBtn"),
  faqButtons: document.getElementById("faqButtons"),
  detailSourceBadge: document.getElementById("detailSourceBadge"),
  detailTitle: document.getElementById("detailTitle"),
  detailSummary: document.getElementById("detailSummary"),
  detailContent: document.getElementById("detailContent"),
  detailTableWrap: document.getElementById("detailTableWrap"),
  detailTableHead: document.getElementById("detailTableHead"),
  detailTableBody: document.getElementById("detailTableBody"),
  detailSourceRef: document.getElementById("detailSourceRef"),
  historyList: document.getElementById("historyList"),
  clearHistoryBtn: document.getElementById("clearHistoryBtn"),
  backendUrlInput: document.getElementById("backendUrlInput"),
  saveBackendBtn: document.getElementById("saveBackendBtn"),
};

const state = {
  faqs: [],
  history: [],
  room: null,
  isConnected: false,
  isMicEnabled: false,
  hasMicDevice: false,
  isAudioOnly: false,
  idleRemaining: APP_CONFIG.IDLE_TIMEOUT_SECONDS,
  idleIntervalId: null,
  backendReady: false,
  livekitReady: false,
};

// ============================================================
// TIỆN ÍCH XỬ LÝ TIẾNG VIỆT & BẢO MẬT DOM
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
    second: "2-digit",
  });
}

function setStatus(message) {
  el.statusText.textContent = message;
}

function setModeBadge(label, cssClass) {
  el.modeBadge.className = `badge ${cssClass}`;
  el.modeBadge.textContent = label;
}

// ============================================================
// TRÌNH PHÁT VIDEO 2 LỚP (ZERO-FLASH CROSSFADE)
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

function playLayer0FaqVideo(videoSrc) {
  el.webrtcVideo.classList.remove("is-visible");
  el.audioOnlyOverlay.classList.add("hidden");
  el.timeoutOverlay.classList.add("hidden");

  el.baseVideo.loop = false;
  el.baseVideo.muted = true;
  el.baseVideo.src = resolveMediaSrc(videoSrc);
  el.baseVideo.currentTime = 0;
  el.baseVideo.play().catch(() => {
    setStatus("Đã mở hướng dẫn nhanh. Chạm vào video nếu trình duyệt tạm dừng phát.");
  });
}

el.baseVideo.addEventListener("ended", () => {
  if (!state.isConnected) {
    playIdleLoop();
    setStatus("Đã phát xong hướng dẫn nhanh. Bác chọn câu khác hoặc kết nối Avatar AI nhé.");
  }
});

function showWebrtcVideoWhenReady() {
  const reveal = () => {
    if (state.isConnected && !state.isAudioOnly) {
      el.webrtcVideo.classList.add("is-visible");
      el.audioOnlyOverlay.classList.add("hidden");
      setModeBadge("LiveKit · Avatar Video", "badge-live");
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
// THẺ CHI TIẾT (DETAIL_CARD) & BẢNG SỐ LIỆU
// ============================================================
function renderDetailCard(card, sourceType = "layer0") {
  if (!card) return;

  el.detailSourceBadge.className = sourceType === "rag" ? "chip chip-rag" : "chip chip-layer0";
  el.detailSourceBadge.textContent =
    sourceType === "rag" ? "Dữ liệu chuyên ngành (Live RAG)" : "Lớp 0 · FAQ 0 đồng";

  el.detailTitle.textContent = card.title || "Thông tin tư vấn chăm sóc cây cảnh";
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
    el.detailSourceRef.textContent = `Nguồn trích dẫn: ${card.source_ref}`;
    el.detailSourceRef.classList.remove("hidden");
  } else {
    el.detailSourceRef.classList.add("hidden");
  }
}

function addHistoryEntry(question, card, sourceLabel) {
  state.history.unshift({
    id: `${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
    time: formatTimeNow(),
    question,
    card,
    sourceLabel,
  });
  if (state.history.length > 15) state.history.pop();
  renderHistory();
}

function renderHistory() {
  if (state.history.length === 0) {
    el.historyList.innerHTML =
      '<li class="history-empty">Chưa có câu hỏi nào. Hãy bấm một câu hỏi nhanh ở trên!</li>';
    return;
  }
  el.historyList.innerHTML = state.history
    .map(
      (item, idx) => `
      <li class="history-item" data-index="${idx}">
        <div class="history-item-top">
          <span>${escapeHtml(item.question)}</span>
          <span>${escapeHtml(item.time)}</span>
        </div>
        <div class="history-item-meta">${escapeHtml(item.sourceLabel)} · ${escapeHtml(item.card?.title || "")}</div>
      </li>
    `
    )
    .join("");

  el.historyList.querySelectorAll(".history-item").forEach((li) => {
    li.addEventListener("click", () => {
      const item = state.history[Number(li.dataset.index)];
      if (item && item.card) {
        renderDetailCard(item.card, item.sourceLabel.includes("RAG") ? "rag" : "layer0");
      }
    });
  });
}

// ============================================================
// LỚP 0 — CHẶN FAQ (0 ĐỒNG, HỖ TRỢ CẢ NHÚNG OFFLINE)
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
    el.faqButtons.innerHTML =
      '<p class="history-empty">Không tải được danh sách FAQ.</p>';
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
    btn.addEventListener("click", () => triggerLayer0Faq(faq));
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

// Tìm nhanh trong kho tri thức nhúng sẵn (khi chạy offline từ file:// không có Backend)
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
    source_ref: `${best.source_ref || ""} (Dữ liệu nhúng offline)`,
    table_data: best.table_data,
  };
}

function triggerLayer0Faq(faq) {
  document.querySelectorAll(".faq-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.faqId === faq.id);
  });
  if (!state.isConnected) {
    setModeBadge("Lớp 0 · FAQ 0đ", "badge-layer0");
    playLayer0FaqVideo(faq.video_src);
    setStatus(`Đang phát hướng dẫn có sẵn (0đ): “${faq.button_label}”.`);
  } else {
    setStatus(`Đã mở nhanh bảng: “${faq.button_label}”.`);
  }
  renderDetailCard(faq.detail_card, "layer0");
  addHistoryEntry(faq.question, faq.detail_card, "Lớp 0 (0đ)");
}

// ============================================================
// KHÓA CHI PHÍ IDLE TIMEOUT 25 GIÂY
// ============================================================
function resetIdleTimer() {
  state.idleRemaining = APP_CONFIG.IDLE_TIMEOUT_SECONDS;
  el.idleSeconds.textContent = String(state.idleRemaining);
}

function startIdleTimer() {
  stopIdleTimer();
  resetIdleTimer();
  el.idleTimerPill.classList.remove("hidden");
  state.idleIntervalId = window.setInterval(async () => {
    if (!state.isConnected) {
      stopIdleTimer();
      return;
    }
    state.idleRemaining -= 1;
    el.idleSeconds.textContent = String(Math.max(0, state.idleRemaining));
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
// KIỂM TRA SỨC KHỎE BACKEND (/health)
// ============================================================
async function checkBackendHealth() {
  try {
    const resp = await fetch(`${APP_CONFIG.BACKEND_URL}/health`, { method: "GET" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    state.backendReady = true;
    state.livekitReady = Boolean(data.livekit_configured);

    if (data.livekit_configured) {
      el.backendBadge.className = "badge badge-ok";
      el.backendBadge.textContent = `Máy chủ sẵn sàng · RAG: ${data.rag_mode}`;
    } else {
      el.backendBadge.className = "badge badge-warn";
      el.backendBadge.textContent = "Backend online (chưa điền key)";
    }
  } catch {
    state.backendReady = false;
    state.livekitReady = false;
    el.backendBadge.className = "badge badge-warn";
    el.backendBadge.textContent = "Offline (dùng FAQ & dữ liệu nhúng)";
  }
}

// ============================================================
// KIỂM TRA THIẾT BỊ MICRO (KHÔNG CHẶN NẾU PC KHÔNG CÓ MIC)
// ============================================================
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

// ============================================================
// KẾT NỐI PHÒNG LIVEKIT (HỖ TRỢ CẢ CÓ MIC & KHÔNG CÓ MIC)
// ============================================================
async function connectLiveSession(initialTextToSend = "") {
  if (state.isConnected) return;

  if (typeof window.LivekitClient === "undefined") {
    setStatus("Chưa tải được thư viện LiveKit Client từ CDN. Vui lòng kiểm tra mạng Internet.");
    return;
  }

  el.timeoutOverlay.classList.add("hidden");
  el.liveCaption.classList.add("hidden");
  el.liveCaption.textContent = "";
  el.unlockAudioBtn.classList.add("hidden");
  el.connectBtn.disabled = true;
  setStatus("Đang xin vé kết nối bảo mật (TTL 15 phút)…");

  try {
    const tokenResp = await fetch(`${APP_CONFIG.BACKEND_URL}/api/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ participant_name: "Người yêu cây" }),
    });

    if (!tokenResp.ok) {
      let msg = `Token Server trả lỗi HTTP ${tokenResp.status}`;
      try {
        const errBody = await tokenResp.json();
        if (errBody.detail) msg = errBody.detail;
      } catch {}
      throw new Error(msg);
    }

    const { token, url, room_name: roomName } = await tokenResp.json();
    setStatus(`Đang kết nối Avatar AI (phòng ${roomName})…`);

    const room = new window.LivekitClient.Room({
      adaptiveStream: true,
      dynacast: true,
    });
    state.room = room;

    room.on(window.LivekitClient.RoomEvent.TrackSubscribed, (track) => {
      if (track.kind === window.LivekitClient.Track.Kind.Video) {
        track.attach(el.webrtcVideo);
        el.webrtcVideo.muted = true;
        el.webrtcVideo.play().catch(() => {});
        showWebrtcVideoWhenReady();
        resetIdleTimer();
      } else if (track.kind === window.LivekitClient.Track.Kind.Audio) {
        track.attach(el.remoteAudio);
        el.remoteAudio.muted = false;
        el.remoteAudio.volume = 1.0;
        el.remoteAudio.play().catch(() => {
          el.unlockAudioBtn.classList.remove("hidden");
          setStatus("Trình duyệt đang tạm tắt tiếng. Bác bấm nút “🔊 Bật tiếng Avatar” để nghe nhé!");
        });
        resetIdleTimer();
      }
    });

    room.on(window.LivekitClient.RoomEvent.AudioPlaybackStatusChanged, () => {
      if (room.canPlaybackAudio) {
        el.unlockAudioBtn.classList.add("hidden");
      } else {
        el.unlockAudioBtn.classList.remove("hidden");
        setStatus("Trình duyệt đang tạm tắt tiếng. Bác bấm nút “🔊 Bật tiếng Avatar” để nghe nhé!");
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
        handleDataChannelMessage(msg);
      } catch (err) {
        console.warn("Không giải mã được gói Data Channel:", err);
      }
    });

    room.on(window.LivekitClient.RoomEvent.Disconnected, () => {
      cleanupAfterDisconnect(false);
    });

    await room.connect(url, token);
    state.isConnected = true;
    state.isAudioOnly = false;

    // Mở khóa âm thanh ngay trong ngữ cảnh thao tác click của người dùng
    el.remoteAudio.muted = false;
    el.remoteAudio.volume = 1.0;
    try {
      await room.startAudio();
    } catch {}
    if (typeof room.canPlaybackAudio === "boolean" && !room.canPlaybackAudio) {
      el.unlockAudioBtn.classList.remove("hidden");
    } else {
      el.unlockAudioBtn.classList.add("hidden");
    }

    // Tự phát hiện micro; nếu PC không có micro thì chuyển sang chế độ gõ chữ gửi trực tiếp!
    let micReady = false;
    state.hasMicDevice = await detectMicrophone();
    if (state.hasMicDevice) {
      try {
        await room.localParticipant.setMicrophoneEnabled(true);
        micReady = true;
      } catch (micErr) {
        console.warn("Không bật được micro, chuyển sang chế độ gõ chữ:", micErr);
      }
    }
    state.isMicEnabled = micReady;

    el.connectBtn.classList.add("hidden");
    el.disconnectBtn.classList.remove("hidden");
    el.micToggleBtn.classList.toggle("hidden", !micReady);
    if (micReady) {
      el.micToggleBtn.textContent = "🔇 Tắt mic";
      setModeBadge("LiveKit · Đang kết nối", "badge-live");
      setStatus("Đã kết nối Avatar AI! Bác có thể nói trực tiếp hoặc gõ câu hỏi bên dưới.");
    } else {
      setModeBadge("LiveKit · Gõ chữ (không Mic)", "badge-live");
      el.quickAskLabel.textContent = "Gõ câu hỏi gửi trực tiếp cho Avatar AI trả lời bằng giọng nói:";
      setStatus("Đã kết nối Avatar AI (Chế độ gõ chữ — không cần Micro). Bác gõ câu hỏi bên dưới để Avatar trả lời!");
      el.quickQuestionInput.focus();
    }

    startIdleTimer();

    // Nếu người dùng vừa bấm Gửi 1 câu hỏi khi chưa kết nối -> tự gửi ngay sau khi vào phòng
    if (initialTextToSend) {
      window.setTimeout(() => sendUserTextToAgent(initialTextToSend), 1200);
    }
  } catch (err) {
    console.warn("Không thể mở phiên LiveKit:", err);
    setStatus(err.message || "Chưa kết nối được máy chủ LiveKit. Bác có thể dùng ngay 5 FAQ 0đ ở dưới.");
    cleanupAfterDisconnect(false);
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
    setStatus(`Đã gửi câu hỏi: “${clean}” — Avatar AI đang trả lời…`);
    el.quickQuestionInput.value = "";
    return true;
  } catch (err) {
    console.warn("Lỗi gửi USER_TEXT qua Data Channel:", err);
    setStatus("Không gửi được câu hỏi đến Avatar. Bác thử bấm Gửi lại nhé.");
    return false;
  }
}

function handleDataChannelMessage(msg) {
  if (!msg || typeof msg !== "object") return;
  if (msg.type === "MODE_CHANGE") {
    if (msg.mode === "AUDIO_ONLY") {
      state.isAudioOnly = true;
      el.webrtcVideo.classList.remove("is-visible");
      el.audioOnlyOverlay.classList.remove("hidden");
      setModeBadge("LiveKit · Audio Only", "badge-audio");
      setStatus("Simli tạm nghỉ — đã chuyển mượt sang chế độ giọng nói Audio Only.");
    } else if (msg.mode === "AVATAR_VIDEO") {
      state.isAudioOnly = false;
      el.audioOnlyOverlay.classList.add("hidden");
      showWebrtcVideoWhenReady();
    }
    return;
  }
  if (msg.type === "TRANSCRIPT" && msg.text) {
    el.liveCaption.textContent = `🗣️ ${msg.text}`;
    el.liveCaption.classList.remove("hidden");
    return;
  }
  if (msg.type === "DETAIL_CARD" && msg.data) {
    renderDetailCard(msg.data, "rag");
    const qText = msg.data.query || msg.data.title || "Câu hỏi trực tiếp";
    addHistoryEntry(qText, msg.data, `Live RAG (${msg.data.rag_mode || "local"})`);
    setStatus(`Avatar đang đọc tóm tắt & đã mở bảng: “${msg.data.title}”.`);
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
  el.micToggleBtn.classList.add("hidden");
  el.disconnectBtn.classList.add("hidden");
  el.quickAskLabel.textContent = "Gõ câu hỏi (ưu tiên FAQ 0đ, hoặc gửi thẳng cho Avatar AI khi kết nối):";

  setModeBadge("Lớp 0 · FAQ 0đ", "badge-layer0");
  playIdleLoop();

  if (dueToIdleTimeout) {
    el.timeoutOverlay.classList.remove("hidden");
    setStatus("Đã tự ngắt kết nối sau 25 giây im lặng để tiết kiệm chi phí.");
  } else {
    el.timeoutOverlay.classList.add("hidden");
  }
}

// ============================================================
// XỬ LÝ HỎI GÕ CHỮ / GIỌNG NÓI NHANH
// ============================================================
async function handleQuickQuestion(rawText) {
  const text = (rawText || "").trim();
  if (!text) return;

  // Nếu đang kết nối LiveKit -> gửi thẳng câu hỏi cho Avatar AI đọc miệng & tra cứu RAG!
  if (state.isConnected) {
    await sendUserTextToAgent(text);
    return;
  }

  // Ở chế độ chờ: 1) Chặn bằng 5 FAQ Lớp 0 (0 đồng)
  const matchedFaq = findMatchingFaq(text);
  if (matchedFaq) {
    triggerLayer0Faq(matchedFaq);
    return;
  }

  // 2) Nếu Backend online -> tra nhanh REST RAG để hiện bảng ngay
  if (state.backendReady) {
    try {
      const resp = await fetch(`${APP_CONFIG.BACKEND_URL}/api/rag/search?q=${encodeURIComponent(text)}`);
      if (resp.ok) {
        const rag = await resp.json();
        if (rag.found && rag.top_match) {
          renderDetailCard(rag.top_match, "rag");
          addHistoryEntry(text, rag.top_match, `Tra cứu nhanh (${rag.mode})`);
          setStatus("Đã mở bảng thông tin! Bấm “Kết nối Avatar AI” nếu muốn nghe chuyên gia giải thích.");
          return;
        }
      }
    } catch {}
  }

  // 3) Nếu chạy bản đóng gói offline -> tìm trong kho tri thức nhúng sẵn
  const offlineHit = searchEmbeddedKnowledge(text);
  if (offlineHit) {
    renderDetailCard(offlineHit, "rag");
    addHistoryEntry(text, offlineHit, "Kho nhúng offline");
    setStatus("Đã tìm thấy trong kho kiến thức nhúng sẵn.");
    return;
  }

  // 4) Không khớp dữ liệu sẵn -> mở kết nối LiveKit và gửi câu hỏi
  setStatus("Đang kết nối Avatar AI để trả lời câu hỏi này…");
  await connectLiveSession(text);
}

function startQuickVoiceInput() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    setStatus("Thiết bị/trình duyệt này không có micro hoặc không hỗ trợ nhận giọng. Bác gõ chữ ở ô bên cạnh nhé!");
    el.quickQuestionInput.focus();
    return;
  }
  const recognition = new SpeechRecognition();
  recognition.lang = "vi-VN";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  el.voiceQuickBtn.disabled = true;
  el.voiceQuickBtn.textContent = "…";
  setStatus("Đang nghe câu hỏi tiếng Việt…");

  recognition.onresult = (event) => {
    const transcript = event.results?.[0]?.[0]?.transcript || "";
    el.quickQuestionInput.value = transcript;
    handleQuickQuestion(transcript);
  };
  recognition.onerror = () => {
    setStatus("Chưa nhận được micro. Bác gõ chữ trực tiếp vào ô hỏi nhé!");
    el.quickQuestionInput.focus();
  };
  recognition.onend = () => {
    el.voiceQuickBtn.disabled = false;
    el.voiceQuickBtn.textContent = "🎤";
  };
  recognition.start();
}

// ============================================================
// ĐĂNG KÝ SỰ KIỆN
// ============================================================
el.connectBtn.addEventListener("click", () => connectLiveSession());
el.unlockAudioBtn.addEventListener("click", async () => {
  el.remoteAudio.muted = false;
  el.remoteAudio.volume = 1.0;
  try {
    if (state.room) await state.room.startAudio();
    await el.remoteAudio.play();
    el.unlockAudioBtn.classList.add("hidden");
    setStatus("Đã bật tiếng Avatar!");
    resetIdleTimer();
  } catch {
    setStatus("Chưa bật được loa — bác kiểm tra âm lượng trình duyệt/máy tính nhé.");
  }
});
el.resumeBtn.addEventListener("click", () => {
  el.timeoutOverlay.classList.add("hidden");
  connectLiveSession();
});
el.disconnectBtn.addEventListener("click", () => {
  disconnectSession(false);
  setStatus("Đã ngắt kết nối. Sẵn sàng phát FAQ 0đ hoặc kết nối lại.");
});
el.micToggleBtn.addEventListener("click", async () => {
  if (!state.room || !state.isConnected || !state.hasMicDevice) return;
  state.isMicEnabled = !state.isMicEnabled;
  try {
    await state.room.localParticipant.setMicrophoneEnabled(state.isMicEnabled);
    el.micToggleBtn.textContent = state.isMicEnabled ? "🔇 Tắt mic" : "🎙️ Bật mic";
    setStatus(state.isMicEnabled ? "Đã bật micro." : "Đã tạm tắt micro.");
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

el.saveBackendBtn.addEventListener("click", async () => {
  const newUrl = (el.backendUrlInput.value || "").trim().replace(/\/+$/, "");
  if (!newUrl) return;
  APP_CONFIG.BACKEND_URL = newUrl;
  try { localStorage.setItem(STORAGE_BACKEND_KEY, newUrl); } catch {}
  el.backendBadge.className = "badge badge-checking";
  el.backendBadge.textContent = "Đang kiểm tra…";
  await checkBackendHealth();
  setStatus(`Đã lưu địa chỉ Backend: ${newUrl}`);
});

(async function init() {
  el.backendUrlInput.value = APP_CONFIG.BACKEND_URL;
  playIdleLoop();
  await Promise.all([loadFaqConfig(), checkBackendHealth()]);
})();
