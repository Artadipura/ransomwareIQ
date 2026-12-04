// Halaman chat. Semua teks dari server dimasukkan lewat textContent, tidak pernah sebagai HTML.
(function () {
  "use strict";

  const MAX_CHARS = 500;
  const RATE_LIMIT = 5;
  const RATE_WINDOW_MS = 60000;
  // Server bisa butuh hampir satu menit saat Gemini sibuk, jadi batas di browser dibuat sedikit lebih longgar.
  const REQUEST_TIMEOUT_MS = 75000;

  // Teks per kode alasan mode cadangan. Kodenya sama dengan app/generation/fallback.py.
  const FALLBACK = {
    quota: {
      label: "Kuota habis",
      text: "Kuota gratis Gemini API sedang habis, jadi jawaban AI belum bisa dibuat. Kuota pulih dengan sendirinya. Coba lagi beberapa saat lagi.",
    },
    unavailable: {
      label: "Layanan sibuk",
      text: "Gemini API sedang sibuk atau tidak bisa dihubungi, bahkan setelah dicoba ulang. Gangguan seperti ini biasanya hanya sebentar.",
    },
    timeout: {
      label: "Waktu habis",
      text: "Gemini API tidak menjawab dalam batas waktu, jadi proses dihentikan supaya tidak menunggu terlalu lama.",
    },
    invalid_output: {
      label: "Jawaban tidak lolos pemeriksaan",
      text: "Gemini mengirim jawaban dengan format yang rusak. Jawaban itu tidak ditampilkan supaya tidak ada isi tanpa sitasi yang lolos.",
    },
    rejected: {
      label: "Permintaan ditolak",
      text: "Gemini API menolak permintaan ini. Coba ubah susunan kalimat pertanyaannya.",
    },
    not_configured: {
      label: "Belum tersambung ke Gemini",
      text: "Server belum tersambung ke Gemini API, jadi semua pertanyaan dijawab dengan pencarian kata kunci saja.",
    },
  };
  const RETRIEVAL = {
    keyword: "Potongan dokumen di bawah berasal dari pencarian kata kunci, bukan jawaban AI. Untuk pertanyaan berbahasa Indonesia, hasilnya bisa kurang tepat.",
    semantic: "Potongan dokumen di bawah berasal dari pencarian berdasarkan makna, bukan jawaban AI. Buka sumbernya untuk membaca penjelasan lengkap.",
  };

  const thread = document.getElementById("thread");
  const empty = document.getElementById("empty");
  const form = document.getElementById("composer");
  const input = document.getElementById("question");
  const sendBtn = document.getElementById("send");
  const counter = document.getElementById("counter");
  const limitNote = document.getElementById("limit-note");
  const statusPill = document.getElementById("status");

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const cached = new Map();
  const sentAt = [];
  let busy = false;
  let blockedUntil = 0;
  let countdownTimer = null;
  let messageSeq = 0;

  // Utilitas DOM

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of [].concat(children || [])) {
      if (child) node.append(child);
    }
    return node;
  }

  function icon(kind) {
    const paths = {
      info: "M8 7v4M8 4.6v.1M8 14.5a6.5 6.5 0 1 1 0-13 6.5 6.5 0 0 1 0 13Z",
      warn: "M8 5.5v3.5M8 11.4v.1M7 2.3 1.4 12.2A1.2 1.2 0 0 0 2.4 14h11.2a1.2 1.2 0 0 0 1-1.8L9 2.3a1.2 1.2 0 0 0-2 0Z",
      off: "M2 2l12 12M8 14.5a6.5 6.5 0 0 1-4.6-11.1M12.6 3.4A6.5 6.5 0 0 1 14.5 8",
    };
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.5");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", paths[kind]);
    svg.append(path);
    return svg;
  }

  function safeUrl(url) {
    try {
      const parsed = new URL(url);
      return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
    } catch (e) {
      return null;
    }
  }

  function location(card) {
    if (card.page_start === null || card.page_start === undefined) return card.section;
    const pages = card.page_start === card.page_end ? `hlm. ${card.page_start}` : `hlm. ${card.page_start}-${card.page_end}`;
    return `${card.section}, ${pages}`;
  }

  function scrollToEnd(node) {
    node.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "end" });
  }

  function formatDate(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return new Intl.DateTimeFormat("id-ID", { dateStyle: "long" }).format(d);
  }

  // Status sistem

  function setStatus(mode, reason) {
    statusPill.dataset.mode = mode;
    const text = statusPill.querySelector(".status-text");
    if (mode === "normal") text.textContent = "Mode normal";
    else if (mode === "fallback") text.textContent = `Mode cadangan: ${(FALLBACK[reason] || {}).label || "Gemini tidak tersedia"}`;
    else text.textContent = "Status sistem belum diketahui";
  }

  async function loadStatus() {
    try {
      const res = await fetch("/api/health", { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(String(res.status));
      const body = await res.json();
      if (!body.index_loaded) {
        statusPill.dataset.mode = "fallback";
        statusPill.querySelector(".status-text").textContent = "Index dokumen belum termuat";
        return;
      }
      setStatus(body.mode, body.fallback_reason);
    } catch (e) {
      setStatus("unknown");
    }
  }

  async function loadExamples() {
    try {
      const res = await fetch("/api/examples", { headers: { Accept: "application/json" } });
      if (!res.ok) return;
      const body = await res.json();
      for (const ex of body.examples || []) cached.set(ex.question.trim(), ex);
    } catch (e) {
      // Tanpa cache, contoh pertanyaan tetap bisa dikirim sebagai pertanyaan biasa.
    }
  }

  // Render jawaban

  function refList(citations, msgId, title) {
    if (!citations.length) return null;
    const items = citations.map((card, i) => {
      const href = safeUrl(card.url);
      return el("li", { class: "ref", id: `ref-${msgId}-${card.id}`, tabindex: "-1" }, [
        el("span", { class: "ref-num", text: `[${i + 1}]` }),
        el("div", {}, [
          el("p", { class: "ref-source", text: card.source_title }),
          el("p", { class: "ref-loc", text: location(card) }),
          card.snippet ? el("blockquote", { text: card.snippet }) : null,
          href
            ? el("a", { class: "text-link", href, target: "_blank", rel: "noopener" }, [
                "Buka dokumen",
                el("span", { class: "sr-only", text: " (tab baru)" }),
              ])
            : null,
        ]),
      ]);
    });
    return el("div", {}, [el("p", { class: "refs-title", text: title }), el("ol", { class: "refs" }, items)]);
  }

  function citeButton(cid, number, msgId) {
    return el("button", {
      class: "cite",
      type: "button",
      "aria-label": `Lihat sumber nomor ${number}`,
      text: String(number),
      onclick: () => {
        const target = document.getElementById(`ref-${msgId}-${cid}`);
        if (!target) return;
        target.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
        target.classList.add("is-target");
        target.focus({ preventScroll: true });
        setTimeout(() => target.classList.remove("is-target"), 2200);
      },
    });
  }

  function notice(kind, title, texts, action) {
    const iconKind = kind === "error" ? "warn" : kind === "fallback" ? "off" : "info";
    return el("div", { class: `notice is-${kind}` }, [
      el("p", { class: "notice-title" }, [icon(iconKind), title]),
      ...texts.filter(Boolean).map((t) => el("p", { text: t })),
      action || null,
    ]);
  }

  function renderResponse(resp, msgId) {
    const parts = [];
    const citations = resp.citations || [];

    if (resp.cached) {
      const date = formatDate(resp.generated_at);
      parts.push(el("span", { class: "badge", text: date ? `Jawaban tersimpan, dibuat ${date}` : "Jawaban tersimpan" }));
    }

    if (resp.status === "answered") {
      const numberOf = new Map(citations.map((c, i) => [c.id, i + 1]));
      parts.push(el("p", { class: "answer-text", text: resp.answer }));
      const items = (resp.points || []).map((p) =>
        el("li", {}, [p.text, ...p.citations.filter((c) => numberOf.has(c)).map((c) => citeButton(c, numberOf.get(c), msgId))])
      );
      if (items.length) parts.push(el("ul", { class: "points" }, items));
      parts.push(refList(citations, msgId, "Referensi dokumen"));
    } else if (resp.status === "insufficient_evidence") {
      parts.push(notice("info", "Bukti belum cukup", [resp.answer]));
      parts.push(refList(citations, msgId, "Sumber terdekat untuk diperiksa sendiri"));
    } else if (resp.status === "out_of_scope") {
      parts.push(notice("info", "Di luar topik", [resp.answer]));
    } else if (resp.status === "fallback") {
      const fb = resp.fallback || {};
      const reason = FALLBACK[fb.reason] || { label: "Gemini tidak tersedia", text: fb.message };
      parts.push(
        notice("fallback", `Mode cadangan: ${reason.label}`, [
          reason.text,
          citations.length ? RETRIEVAL[fb.retrieval] || RETRIEVAL.semantic : "Pencarian kata kunci juga tidak menemukan potongan dokumen yang cocok.",
        ])
      );
      parts.push(refList(citations, msgId, "Potongan dokumen terkait, bukan jawaban AI"));
      setStatus("fallback", fb.reason);
    }

    if (resp.mode === "normal" && !resp.cached) setStatus("normal");
    return parts;
  }

  function botMessage() {
    const body = el("div", { class: "msg-body" });
    const msg = el("div", { class: "msg-bot" }, [el("img", { class: "avatar", src: "/assets/mark.svg", alt: "" }), body]);
    thread.append(msg);
    return body;
  }

  function showLoading(body) {
    const label = el("span", { text: "Mencari dokumen yang relevan" });
    const hint = el("p", { class: "loading-hint" });
    const wrap = el("div", {}, [
      el("div", { class: "loading" }, [el("span", { class: "dots", "aria-hidden": "true" }, [el("i"), el("i"), el("i")]), label]),
      hint,
    ]);
    body.replaceChildren(wrap);
    const started = Date.now();
    const timer = setInterval(() => {
      const s = Math.round((Date.now() - started) / 1000);
      if (s >= 3) label.textContent = "Menyusun jawaban dari dokumen";
      if (s >= 12) hint.textContent = `Server Gemini sedang sibuk. Proses bisa memakan waktu sampai sekitar satu menit. Sudah ${s} detik.`;
    }, 1000);
    return () => clearInterval(timer);
  }

  // Batas pertanyaan per menit

  function recentSends() {
    const now = Date.now();
    while (sentAt.length && now - sentAt[0] >= RATE_WINDOW_MS) sentAt.shift();
    return sentAt.length;
  }

  function startCountdown(untilMs) {
    blockedUntil = Math.max(blockedUntil, untilMs);
    clearInterval(countdownTimer);
    const tick = () => {
      const left = Math.ceil((blockedUntil - Date.now()) / 1000);
      if (left <= 0) {
        clearInterval(countdownTimer);
        limitNote.textContent = "";
        updateSend();
        return;
      }
      limitNote.textContent = `Batas ${RATE_LIMIT} pertanyaan per menit tercapai. Bisa bertanya lagi dalam ${left} detik.`;
      updateSend();
    };
    tick();
    countdownTimer = setInterval(tick, 1000);
  }

  function updateSend() {
    const text = input.value.trim();
    sendBtn.disabled = busy || !text || Date.now() < blockedUntil;
    counter.textContent = `${input.value.length}/${MAX_CHARS}`;
  }

  // Kirim pertanyaan

  async function ask(question, body) {
    const ex = cached.get(question);
    if (ex) {
      body.replaceChildren(...renderResponse(ex, body.dataset.msg).filter(Boolean));
      return;
    }

    if (recentSends() >= RATE_LIMIT) {
      startCountdown(sentAt[0] + RATE_WINDOW_MS);
      body.replaceChildren(
        notice("error", "Pertanyaan belum dikirim", [
          `Batas ${RATE_LIMIT} pertanyaan per menit sudah tercapai. Tunggu hitungan mundur di bawah kolom pertanyaan selesai, lalu coba lagi.`,
        ], retryButton(question, body))
      );
      return;
    }

    sentAt.push(Date.now());
    const stop = showLoading(body);
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ question }),
        signal: controller.signal,
      });
      const data = await res.json().catch(() => null);
      if (res.ok && data && data.status) {
        body.replaceChildren(...renderResponse(data, body.dataset.msg).filter(Boolean));
        return;
      }
      const message = data && data.error && data.error.message;
      if (res.status === 429) {
        const wait = parseInt(res.headers.get("Retry-After") || "60", 10);
        startCountdown(Date.now() + wait * 1000);
        body.replaceChildren(
          notice("error", "Terlalu banyak pertanyaan", [message || "Batas pertanyaan per menit tercapai.", "Coba lagi setelah hitungan mundur selesai."], retryButton(question, body))
        );
      } else if (res.status === 400) {
        body.replaceChildren(notice("error", "Pertanyaan belum bisa diproses", [message || "Isi pertanyaan tidak valid."]));
        input.value = question;
        updateSend();
        input.focus();
      } else {
        body.replaceChildren(
          notice("error", "Terjadi kesalahan di server", [message || "Server sedang bermasalah.", "Pertanyaan tidak hilang. Coba kirim ulang."], retryButton(question, body))
        );
      }
    } catch (e) {
      const timedOut = e && e.name === "AbortError";
      body.replaceChildren(
        notice(
          "error",
          timedOut ? "Server terlalu lama menjawab" : "Tidak bisa terhubung ke server",
          [timedOut ? "Tidak ada jawaban dalam 75 detik. Server mungkin sedang sangat sibuk." : "Periksa koneksi internet, lalu coba lagi."],
          retryButton(question, body)
        )
      );
    } finally {
      clearTimeout(timeout);
      stop();
    }
  }

  function retryButton(question, body) {
    return el("button", {
      class: "btn btn-ghost",
      type: "button",
      text: "Coba lagi",
      onclick: async () => {
        if (busy) return;
        busy = true;
        updateSend();
        await ask(question, body);
        busy = false;
        updateSend();
      },
    });
  }

  async function submit(question) {
    question = question.trim().slice(0, MAX_CHARS);
    if (!question || busy) return;
    if (!cached.has(question) && Date.now() < blockedUntil) return;

    busy = true;
    empty.hidden = true;
    input.value = "";
    autosize();
    updateSend();

    thread.append(el("div", { class: "msg-user", text: question }));
    const body = botMessage();
    body.dataset.msg = String(++messageSeq);
    scrollToEnd(body.parentElement);

    await ask(question, body);
    busy = false;
    updateSend();
    input.focus({ preventScroll: true });
  }

  function autosize() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 200)}px`;
  }

  // Event

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submit(input.value);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!sendBtn.disabled) submit(input.value);
    }
  });
  input.addEventListener("input", () => {
    autosize();
    updateSend();
  });
  for (const chip of document.querySelectorAll("[data-example]")) {
    chip.addEventListener("click", () => submit(chip.textContent));
  }

  // Awal halaman

  loadStatus();
  const examplesReady = loadExamples();
  const fromHome = new URLSearchParams(window.location.search).get("q");
  if (fromHome) {
    history.replaceState(null, "", window.location.pathname);
    examplesReady.then(() => submit(fromHome));
  }
  updateSend();
})();
