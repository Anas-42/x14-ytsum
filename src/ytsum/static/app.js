/* ytsum demo UI — vanilla JS, no build step.
   States (DESIGN.md §7): empty · loading (skeleton) · result · error · offline.
   All text from the server is inserted as text nodes, never parsed as HTML. */
"use strict";

/* ------------------------------------------------------------------ i18n */
const STRINGS = {
  en: {
    tagline: "YouTube summary · proof of concept",
    heroTitle: "Summarize any YouTube video",
    heroSub: "Timestamped transcript, translation and a summary with key moments — in English or Arabic.",
    urlLabel: "YouTube link", clear: "Clear link", urlRequired: "Paste a YouTube link first.",
    outLabel: "Summary language",
    methodLabel: "Transcript method",
    methods: { auto: "Auto", captions: "Captions", gemini_video: "Gemini", audio_asr: "Audio" },
    methodHints: {
      auto: "Recommended. Tries captions → Gemini → audio speech recognition, switching automatically when one fails.",
      captions: "Only YouTube captions. No fallback: if the video has no usable captions, you get an error.",
      gemini_video: "Only Gemini reading the video from its link. No fallback.",
      audio_asr: "Only audio download + speech recognition (Deepgram, then Groq Whisper). No fallback. YouTube may block the download.",
    },
    forced: m => `Forced method: ${m} · fallbacks off`,
    forcedError: "You forced a single method, so no fallback was tried. Switch the method to Auto to let the tool fall back.",
    ignoreCache: "Re-process", ignoreCacheHint: "Ignore the cache and run everything again",
    submit: "Summarize", examples: "Try an example",
    ex: ["Arabic explainer → English", "English talk → Arabic", "Arabic, no captions", "Arabic podcast · 1h17", "Music only (no speech)"],
    howTitle: "How it works",
    how: [
      ["Find the words", "Human captions first. If missing or unreliable, Gemini reads the video; then audio speech recognition."],
      ["Translate", "Line by line, keeping every timestamp, into English or Arabic."],
      ["Summarize", "A short summary plus 4–8 key points, each linked to the exact moment it comes from."],
    ],
    loadingTitle: "Processing the video…", loadingBody: "Long videos without captions can take 1–2 minutes. Cached videos return instantly.",
    elapsed: s => `${s} s`, sec: "s",
    summary: "Summary", keyPoints: "Key points", jumpHint: "Click a key point to jump to that moment.",
    copy: "Copy", copied: "Summary copied", download: "JSON", downloaded: "Result downloaded",
    transcript: "Transcript", original: l => `Original · ${l}`, translation: l => `Translation · ${l}`,
    search: "Search transcript", noMatches: q => `No lines match “${q}”.`, lines: n => `${n} lines`,
    time: "Processing time", cost: "Estimated cost", source: "Text source", quality: "Transcript quality",
    fromCache: s => `From cache in ${s} s`, cachedSub: s => `Original run · served from cache now in ${s} s`, listPrices: "at paid list prices",
    q: { high: "High", medium: "Medium", low: "Low" },
    sources: { captions_manual: "Human captions", captions_auto: "YouTube auto-captions", captions: "Captions", gemini_video: "Gemini reads the video", audio_asr: "Audio + speech recognition" },
    details: "How this result was produced", chain: "Fallback chain", costs: "Time & cost by stage",
    stage: "Stage", timeCol: "Time (s)", costCol: "Est. cost",
    stages: { preflight: "Pre-flight check", transcript: "Transcript", translation: "Translation", summary: "Summary" },
    total: "Total", totalOriginal: "Total (original run)", thisRequest: "This request (cache hit)", freeQuota: "Free (API quota)", noCalls: "$0 · no API calls",
    evidence: "Audio evidence (proof the audio was really downloaded and transcribed)",
    ev: {
      downloaded: (mb, fmt, s) => `Downloaded ${mb} MB of audio (${fmt}) in ${s} s`,
      length: (a, v) => `Audio length ${a} · video length ${v}`,
      match: "lengths match: the whole video was listened to", mismatch: "lengths differ: only part of the audio was received",
      asr: (n, prov, billed) => `Speech recognition: ${n} chunk(s) by ${prov} · ${billed} of audio billed`,
      deleted: "Audio file deleted right after transcription",
    },
    notes: "Notes", status: { ok: "Worked", failed: "Failed", rejected: "Rejected", skipped: "Skipped" },
    summaryModel: m => `Summary model: ${m}`, actual: x => `Actual spend this run: $${x}.`, calls: n => `API calls: ${n}.`,
    openYT: "Open on YouTube",
    retry: "Try again", another: "Try another link", technical: "Technical details", sourcesTried: "Sources tried", noFabrication: "When we can't get real speech from a video, we show an error. We never make a summary up.",
    errors: {
      INVALID_URL: ["That isn't a YouTube video link", "Paste a link from youtube.com or youtu.be: a watch, Shorts or share link."],
      INVALID_LANGUAGE: ["Unsupported language", "Choose English or Arabic."],
      VIDEO_UNAVAILABLE: ["This video can't be accessed", "It may be private or removed, or the link may be wrong."],
      LIVE_NOT_SUPPORTED: ["Live streams aren't supported", "Try again once the stream has ended and the recording is available."],
      VIDEO_TOO_LONG: ["This video is too long", "The length limit protects against runaway costs. Try a shorter video."],
      NO_SPEECH: ["No speech found", "We couldn't find spoken words in this video, so no summary was created."],
      ALL_SOURCES_FAILED: ["We couldn't get a transcript", "Every source was tried and none of them worked. See the details below."],
      SUMMARY_FAILED: ["The summary didn't pass our checks", "The AI output failed validation twice, so we're not showing it. Try again."],
      CONFIG_ERROR: ["Setup problem", "An API key or setting is missing on the server. Check the .env file."],
      NETWORK: ["Can't reach the local server", "Make sure python -m ytsum.web is still running, then try again."],
      DEFAULT: ["Something went wrong", "An unexpected error happened. The details are below and in the server log."],
    },
    offline: "You're offline. YouTube and the AI providers need an internet connection.",
    themeNames: { system: "Theme: follow system", light: "Theme: light", dark: "Theme: dark" },
    uiSwitch: "العربية", uiSwitchLang: "ar",
    langNames: { en: "English", ar: "Arabic" },
  },
  ar: {
    tagline: "ملخص يوتيوب · نموذج أولي",
    heroTitle: "لخّص أي فيديو على يوتيوب",
    heroSub: "نص مفرّغ بتوقيتات، وترجمة، وملخص مع أهم اللحظات — بالعربية أو الإنجليزية.",
    urlLabel: "رابط يوتيوب", clear: "مسح الرابط", urlRequired: "الصق رابط يوتيوب أولاً.",
    outLabel: "لغة الملخص",
    methodLabel: "طريقة استخراج النص",
    methods: { auto: "تلقائي", captions: "الترجمة", gemini_video: "Gemini", audio_asr: "الصوت" },
    methodHints: {
      auto: "الموصى به. يجرّب الترجمة المكتوبة ← Gemini ← التعرّف على الكلام من الصوت، وينتقل تلقائياً عند فشل أي طريقة.",
      captions: "ترجمة يوتيوب المكتوبة فقط. بدون بديل: إن لم تتوفر ترجمة صالحة يظهر خطأ.",
      gemini_video: "Gemini يقرأ الفيديو من رابطه فقط. بدون بديل.",
      audio_asr: "تنزيل الصوت + التعرّف على الكلام فقط (Deepgram ثم Groq Whisper). بدون بديل. قد يحظر يوتيوب التنزيل.",
    },
    forced: m => `طريقة محددة: ${m} · البدائل متوقفة`,
    forcedError: "اخترت طريقة واحدة فقط، لذلك لم تُجرَّب أي بدائل. اختر «تلقائي» ليتمكن النظام من الانتقال إلى بديل.",
    ignoreCache: "إعادة المعالجة", ignoreCacheHint: "تجاهل النسخة المحفوظة وإعادة التشغيل بالكامل",
    submit: "لخّص", examples: "جرّب مثالاً",
    ex: ["شرح بالعربية ← إنجليزي", "محاضرة إنجليزية ← عربي", "عربي بدون ترجمة مكتوبة", "بودكاست عربي · ساعة و١٧ د", "موسيقى فقط (بدون كلام)"],
    howTitle: "كيف يعمل",
    how: [
      ["استخراج الكلام", "الترجمة المكتوبة يدوياً أولاً، وإن لم تتوفر أو كانت غير موثوقة يقرأ Gemini الفيديو، ثم التعرّف على الكلام من الصوت."],
      ["الترجمة", "سطراً بسطر مع الحفاظ على كل التوقيتات، إلى العربية أو الإنجليزية."],
      ["التلخيص", "ملخص قصير و٤–٨ نقاط رئيسية، كل نقطة مرتبطة باللحظة التي جاءت منها."],
    ],
    loadingTitle: "جارٍ معالجة الفيديو…", loadingBody: "الفيديوهات الطويلة بدون ترجمة مكتوبة قد تستغرق دقيقة أو دقيقتين. المحفوظة مسبقاً تظهر فوراً.",
    elapsed: s => `${s} ث`, sec: "ث",
    summary: "الملخص", keyPoints: "النقاط الرئيسية", jumpHint: "اضغط على أي نقطة للانتقال إلى تلك اللحظة.",
    copy: "نسخ", copied: "تم نسخ الملخص", download: "JSON", downloaded: "تم تنزيل النتيجة",
    transcript: "النص المفرّغ", original: l => `الأصلي · ${l}`, translation: l => `الترجمة · ${l}`,
    search: "ابحث في النص", noMatches: q => `لا توجد أسطر تطابق «${q}».`, lines: n => `${n} سطر`,
    time: "مدة المعالجة", cost: "التكلفة التقديرية", source: "مصدر النص", quality: "جودة النص",
    fromCache: s => `من الذاكرة المؤقتة في ${s} ث`, cachedSub: s => `التشغيل الأصلي · الآن من الذاكرة المؤقتة في ${s} ث`, listPrices: "بأسعار الخطط المدفوعة",
    q: { high: "عالية", medium: "متوسطة", low: "منخفضة" },
    sources: { captions_manual: "ترجمة مكتوبة يدوياً", captions_auto: "ترجمة يوتيوب التلقائية", captions: "الترجمة المكتوبة", gemini_video: "Gemini يقرأ الفيديو", audio_asr: "الصوت + التعرّف على الكلام" },
    details: "كيف تم إنتاج هذه النتيجة", chain: "سلسلة البدائل", costs: "الوقت والتكلفة لكل مرحلة",
    stage: "المرحلة", timeCol: "الوقت (ث)", costCol: "التكلفة",
    stages: { preflight: "الفحص المبدئي", transcript: "النص", translation: "الترجمة", summary: "الملخص" },
    total: "الإجمالي", totalOriginal: "الإجمالي (التشغيل الأصلي)", thisRequest: "هذا الطلب (من الذاكرة المؤقتة)", freeQuota: "مجاني (حصة API)", noCalls: "‎$0 · بدون استدعاءات",
    evidence: "دليل الصوت (إثبات أن الصوت نُزّل وفُرِّغ فعلاً)",
    ev: {
      downloaded: (mb, fmt, s) => `نُزّل ${mb} ميغابايت من الصوت (${fmt}) في ${s} ث`,
      length: (a, v) => `مدة الصوت ${a} · مدة الفيديو ${v}`,
      match: "المدتان متطابقتان: تم الاستماع للفيديو كاملاً", mismatch: "المدتان مختلفتان: وصل جزء من الصوت فقط",
      asr: (n, prov, billed) => `التعرّف على الكلام: ${n} جزء بواسطة ${prov} · ${billed} صوت محسوبة`,
      deleted: "حُذف ملف الصوت مباشرة بعد التفريغ",
    },
    notes: "ملاحظات", status: { ok: "نجح", failed: "فشل", rejected: "مرفوض", skipped: "تم التخطي" },
    summaryModel: m => `نموذج التلخيص: ${m}`, actual: x => `الإنفاق الفعلي لهذا التشغيل: $${x}.`, calls: n => `عدد الاستدعاءات: ${n}.`,
    openYT: "فتح على يوتيوب",
    retry: "حاول مجدداً", another: "جرّب رابطاً آخر", technical: "التفاصيل التقنية", sourcesTried: "المصادر التي جُرّبت", noFabrication: "عندما لا نتمكن من الحصول على كلام حقيقي من الفيديو نعرض خطأً، ولا نختلق ملخصاً أبداً.",
    errors: {
      INVALID_URL: ["هذا ليس رابط فيديو يوتيوب", "الصق رابطاً من youtube.com أو youtu.be: رابط مشاهدة أو Shorts أو مشاركة."],
      INVALID_LANGUAGE: ["لغة غير مدعومة", "اختر العربية أو الإنجليزية."],
      VIDEO_UNAVAILABLE: ["لا يمكن الوصول إلى هذا الفيديو", "قد يكون خاصاً أو محذوفاً، أو الرابط غير صحيح."],
      LIVE_NOT_SUPPORTED: ["البث المباشر غير مدعوم", "حاول مجدداً بعد انتهاء البث وتوفر التسجيل."],
      VIDEO_TOO_LONG: ["الفيديو طويل جداً", "حد الطول يحمي من التكاليف غير المتوقعة. جرّب فيديو أقصر."],
      NO_SPEECH: ["لا يوجد كلام", "لم نجد كلاماً منطوقاً في هذا الفيديو، لذلك لم يُنشأ ملخص."],
      ALL_SOURCES_FAILED: ["تعذّر الحصول على النص", "جُرّبت كل المصادر ولم ينجح أي منها. التفاصيل بالأسفل."],
      SUMMARY_FAILED: ["الملخص لم يجتز التحقق", "فشل ناتج الذكاء الاصطناعي في التحقق مرتين، لذلك لن نعرضه. حاول مجدداً."],
      CONFIG_ERROR: ["مشكلة في الإعداد", "مفتاح API أو إعداد مفقود على الخادم. راجع ملف ‎.env."],
      NETWORK: ["تعذّر الوصول إلى الخادم المحلي", "تأكد أن python -m ytsum.web ما زال يعمل ثم حاول مجدداً."],
      DEFAULT: ["حدث خطأ ما", "حدث خطأ غير متوقع. التفاصيل بالأسفل وفي سجل الخادم."],
    },
    offline: "أنت غير متصل. يوتيوب ومزوّدو الذكاء الاصطناعي يحتاجون اتصالاً بالإنترنت.",
    themeNames: { system: "المظهر: حسب النظام", light: "المظهر: فاتح", dark: "المظهر: داكن" },
    uiSwitch: "English", uiSwitchLang: "en",
    langNames: { en: "الإنجليزية", ar: "العربية" },
  },
};

const EXAMPLES = [
  ["https://www.youtube.com/watch?v=ZXfhxq-0fgE", "en"],
  ["https://www.youtube.com/watch?v=RcGyVTAoXEU", "ar"],
  ["https://www.youtube.com/watch?v=9hz6WiWEBA4", "ar"],
  ["https://www.youtube.com/watch?v=oRZfDIy_nZE", "en"],
  ["https://www.youtube.com/watch?v=HQOll8Lwvts", "en"],
];
const AED_PER_USD = 3.6725;

/* ------------------------------------------------------------------ icons (one stroke family) */
const ICONS = {
  logo: '<path d="M4 7h16M4 12h10M4 17h7"/><path d="m16 15 4 2.5-4 2.5Z" fill="currentColor"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  system: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z"/>',
  sparkles: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2Z"/><path d="M19 3v4M21 5h-4"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  alert: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>',
  minus: '<path d="M5 12h14"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  dollar: '<path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7Z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
  retry: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  play: '<path d="m7 4 13 8-13 8Z"/>',
  wifiOff: '<path d="m2 2 20 20M8.5 16.5a5 5 0 0 1 7 0M12 20h.01M5 12.9a10 10 0 0 1 5.2-2.8M19 12.9a10 10 0 0 0-2.4-1.7M2 8.8a15 15 0 0 1 4.2-2.7M22 8.8A15 15 0 0 0 10.7 5"/>',
  database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10a7 7 0 0 1-14 0M12 17v5"/>',
};
const DIRECTIONAL = new Set(["chevron", "external"]);
function icon(name, size = "") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", `icon ${size} ${DIRECTIONAL.has(name) ? "dir" : ""}`.trim());
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = ICONS[name]; // constant, trusted markup
  return svg;
}

/* ------------------------------------------------------------------ helpers */
const $ = (s, root = document) => root.querySelector(s);
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "style") n.style.cssText = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return n;
}
const fmtTs = sec => {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60, p = v => String(v).padStart(2, "0");
  return h ? `${h}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
};
const usd = x => `$${(x || 0).toFixed(4)}`;
const aed = x => `${((x || 0) * AED_PER_USD).toFixed(3)} AED`;
const dirOf = lang => (lang === "ar" ? "rtl" : "ltr");
const ltr = x => el("bdi", { dir: "ltr" }, x);   // keeps "$0.06" / "0.229 AED" intact inside Arabic text

/* ------------------------------------------------------------------ state */
const params = new URLSearchParams(location.search);
const state = {
  ui: document.documentElement.lang === "ar" ? "ar" : "en",
  themePref: params.get("theme") || localStorage.getItem("ytsum.theme") || "system",
  lang: params.get("lang") === "ar" ? "ar" : "en",
  method: ["captions", "gemini_video", "audio_asr"].includes(params.get("method")) ? params.get("method") : "auto",
  view: "empty",             // empty | loading | result | error
  result: null, error: null, startedAt: 0, lastRequest: null,
  transcriptView: "original", transcriptQuery: "",
};
const T = () => STRINGS[state.ui];

/* ------------------------------------------------------------------ chrome: theme, UI language, offline */
const media = matchMedia("(prefers-color-scheme: dark)");
function applyTheme() {
  const dark = state.themePref === "dark" || (state.themePref === "system" && media.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const btn = $("#themeToggle");
  btn.replaceChildren(icon(state.themePref === "system" ? "system" : state.themePref === "dark" ? "moon" : "sun"));
  btn.title = T().themeNames[state.themePref];
  btn.setAttribute("aria-label", btn.title);
}
media.addEventListener("change", applyTheme);
$("#themeToggle").addEventListener("click", () => {
  const order = ["system", "light", "dark"];
  state.themePref = order[(order.indexOf(state.themePref) + 1) % order.length];
  localStorage.setItem("ytsum.theme", state.themePref);
  applyTheme();
});

$("#uiToggle").addEventListener("click", () => {
  state.ui = state.ui === "ar" ? "en" : "ar";
  localStorage.setItem("ytsum.ui", state.ui);
  applyLocale();
  render();
});

function applyLocale() {
  const t = T(), d = document.documentElement;
  d.lang = state.ui; d.dir = dirOf(state.ui);
  document.querySelectorAll("[data-t]").forEach(n => { n.textContent = t[n.dataset.t]; });
  const ui = $("#uiToggle");
  ui.replaceChildren(icon("globe", "sm"), el("span", { lang: t.uiSwitchLang }, t.uiSwitch));
  $("#go").replaceChildren(icon("sparkles"), el("span", {}, t.submit));
  $("#clearUrl").setAttribute("aria-label", t.clear);
  $("#examples").replaceChildren(...EXAMPLES.map(([u, l], i) =>
    el("button", { class: "chip", type: "button", onclick: () => { $("#url").value = u; syncClear(); setLang(l); submit(); } },
      icon("play", "sm"), t.ex[i])));
  $("#offline").replaceChildren(icon("wifiOff", "sm"), el("span", {}, t.offline));
  document.querySelectorAll("#methodSeg button").forEach(b => { b.textContent = t.methods[b.dataset.v]; });
  applyTheme();
  setLang(state.lang);  // re-position indicator for the new direction
  setMethod(state.method);
}

function updateOnline() { $("#offline").classList.toggle("show", !navigator.onLine); }
addEventListener("online", updateOnline); addEventListener("offline", updateOnline);

addEventListener("scroll", () => $("#appbar").classList.toggle("scrolled", scrollY > 4), { passive: true });

/* ------------------------------------------------------------------ composer */
function setSegmented(seg, value) {
  const btns = [...seg.querySelectorAll("button")];
  const i = Math.max(0, btns.findIndex(b => b.dataset.v === value));
  btns.forEach((b, j) => b.setAttribute("aria-pressed", String(j === i)));
  seg.style.setProperty("--i", i);
}
function setLang(l) { state.lang = l; setSegmented($("#langSeg"), l); }
$("#langSeg").addEventListener("click", e => { const b = e.target.closest("button"); if (b) setLang(b.dataset.v); });
function setMethod(m) {
  state.method = m; setSegmented($("#methodSeg"), m);
  const hint = $("#methodHint"), forced = m !== "auto";
  hint.classList.toggle("forced", forced);
  hint.replaceChildren(icon(forced ? "alert" : "info", "sm"), el("span", {}, T().methodHints[m]));
}
$("#methodSeg").addEventListener("click", e => { const b = e.target.closest("button"); if (b) setMethod(b.dataset.v); });

function syncClear() { $("#clearUrl").hidden = !$("#url").value; }
$("#url").addEventListener("input", () => { syncClear(); showFieldError(null); });
$("#clearUrl").addEventListener("click", () => { $("#url").value = ""; syncClear(); $("#url").focus(); });

function showFieldError(msg) {
  $("#urlWrap").classList.toggle("invalid", !!msg);
  const box = $("#urlError");
  box.hidden = !msg;
  if (msg) box.replaceChildren(icon("alert", "sm"), el("span", {}, msg));
}

$("#form").addEventListener("submit", e => { e.preventDefault(); submit(); });

async function submit(retry = false) {
  const req = retry && state.lastRequest ? state.lastRequest
    : { url: $("#url").value.trim(), lang: state.lang, force: $("#force").checked, method: state.method };
  if (!req.url) { showFieldError(T().urlRequired); $("#url").focus(); return; }
  showFieldError(null);
  state.lastRequest = req;
  const q = { url: req.url, lang: req.lang };
  if (req.method && req.method !== "auto") q.method = req.method;
  history.replaceState(null, "", `?${new URLSearchParams(q)}`);

  state.view = "loading"; state.startedAt = Date.now(); render();
  $("#go").classList.add("loading"); $("#go").disabled = true;
  $("#out").scrollIntoView({ behavior: "smooth", block: "start" });
  try {
    const r = await fetch("/api/summarize", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(req) });
    const data = await r.json();
    if (data.error) { state.view = "error"; state.error = data.error; }
    else { state.view = "result"; state.result = data.result; state.transcriptView = "original"; state.transcriptQuery = ""; }
  } catch {
    state.view = "error"; state.error = { code: "NETWORK", message: "fetch failed", details: {} };
  } finally {
    $("#go").classList.remove("loading"); $("#go").disabled = false;
    render();
  }
}

/* ------------------------------------------------------------------ toast */
function toast(msg) {
  const host = $("#toastHost");
  const t = el("div", { class: "toast", role: "status" }, icon("check", "sm"), msg);
  host.replaceChildren(t);
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 250); }, 3000);
}

/* ------------------------------------------------------------------ render dispatcher (AnimatedSwitcher-like) */
let loadingTimer = null;
function render() {
  clearInterval(loadingTimer);
  stopPlayerPolling();
  const out = $("#out");
  const view = { empty: viewEmpty, loading: viewLoading, result: viewResult, error: viewError }[state.view]();
  view.classList.add("swap");
  out.replaceChildren(view);
  if (state.view === "result") mountPlayer(state.result.video.video_id);
}

/* ---------- Empty ---------- */
function viewEmpty() {
  const t = T();
  return el("div", {},
    el("div", { class: "t-overline", style: "text-align:center; margin-bottom: var(--sp-md)" }, t.howTitle),
    el("div", { class: "how" }, t.how.map(([title, body], i) =>
      el("div", { class: "how-step enter", style: `--i:${i + 1}` },
        el("div", { class: "how-num num" }, i + 1),
        el("div", { class: "t-h3" }, title),
        el("div", { class: "muted" }, body)))),
    el("p", { class: "t-caption", style: "text-align:center; margin-top: var(--sp-lg)" }, t.noFabrication));
}

/* ---------- Loading: skeleton of the real result layout ---------- */
function viewLoading() {
  const t = T();
  const counter = el("span", { class: "badge badge-neutral num" }, t.elapsed(0));
  loadingTimer = setInterval(() => { counter.textContent = t.elapsed(Math.round((Date.now() - state.startedAt) / 1000)); }, 500);
  const lines = (n, last = "60%") => Array.from({ length: n }, (_, i) => el("div", { class: "sk sk-line", style: i === n - 1 ? `width:${last}` : "" }));
  return el("div", { "aria-busy": "true" },
    el("div", { class: "loading-head" }, el("span", { class: "dot-pulse" }),
      el("div", { class: "stack", style: "flex:1" }, el("span", { class: "t-h3" }, t.loadingTitle), el("span", { class: "t-caption" }, t.loadingBody)),
      counter),
    el("div", { class: "results" },
      el("div", { class: "col col-side" },
        el("div", { class: "card" }, el("div", { class: "sk sk-video" }), el("div", { class: "sk sk-title", style: "margin-top: var(--sp-lg); width:70%" }), lines(1, "40%"),
          el("div", { class: "stats" }, [0, 1, 2, 3].map(() => el("div", { class: "sk sk-tile" }))))),
      el("div", { class: "col" },
        el("div", { class: "card" }, el("div", { class: "sk sk-title" }), lines(4), el("div", { class: "section-gap" }), el("div", { class: "sk sk-title", style: "width:30%" }),
          [0, 1, 2, 3, 4].map(() => el("div", { class: "row gap-md", style: "margin-top: var(--sp-lg)" },
            el("div", { class: "sk", style: "width:64px;height:22px;border-radius:999px;flex:none" }),
            el("div", { style: "flex:1" }, lines(2, "75%"))))))));
}

/* ---------- Error ---------- */
function viewError() {
  const t = T(), e = state.error || {};
  const [title, body] = t.errors[e.code] || t.errors.DEFAULT;
  const d = e.details || {};
  const tech = el("details", { class: "tech" },
    el("summary", {}, icon("chevron", "sm"), t.technical),
    el("div", { class: "stack gap-sm", style: "margin-top: var(--sp-sm)" },
      el("div", {}, el("code", { class: "code" }, e.code || "UNKNOWN")),
      e.message && el("div", { class: "muted", dir: "ltr", style: "text-align:start" }, e.message),
      d.detail && el("div", { class: "muted", dir: "ltr" }, d.detail)));
  if (Array.isArray(d.attempts) && d.attempts.length)
    tech.append(el("div", { class: "t-overline subhead" }, t.sourcesTried), chainView(d.attempts));

  const retryable = !["INVALID_URL", "INVALID_LANGUAGE", "VIDEO_TOO_LONG", "LIVE_NOT_SUPPORTED"].includes(e.code);
  return el("div", { class: "card error-card" },
    el("div", { class: "state", style: "padding-bottom:0" },
      el("div", { class: "state-icon error" }, icon(e.code === "NO_SPEECH" ? "mic" : e.code === "NETWORK" ? "wifiOff" : "alert", "lg")),
      el("h2", { class: "t-h2" }, title),
      el("p", { class: "muted t-body-lg" }, body),
      e.code === "NO_SPEECH" && el("p", { class: "t-caption" }, t.noFabrication),
      state.lastRequest && state.lastRequest.method && state.lastRequest.method !== "auto" &&
        el("p", { class: "badge badge-warning", style: "margin-top: var(--sp-md); white-space: normal" }, icon("alert", "sm"), t.forcedError),
      el("div", { class: "state-actions" },
        retryable && el("button", { class: "btn btn-primary", type: "button", onclick: () => submit(true) }, icon("retry", "sm"), t.retry),
        el("button", { class: retryable ? "btn btn-outline" : "btn btn-primary", type: "button",
          onclick: () => { $("#url").select(); $("#url").focus(); scrollTo({ top: 0, behavior: "smooth" }); } }, icon("link", "sm"), t.another)),
      tech));
}

/* ---------- Result ---------- */
function viewResult() {
  const t = T(), r = state.result;
  return el("div", { class: "results" },
    el("div", { class: "col col-side" }, videoCard(r)),
    el("div", { class: "col" }, summaryCard(r), transcriptCard(r), detailsCard(r)));
}

function sourceName(src) {
  const t = T();
  const key = Object.keys(t.sources).find(k => src === k || src.startsWith(k + ":")) || src;
  return t.sources[key] || src;
}
const langName = code => T().langNames[code] || code || "—";

function videoCard(r) {
  const t = T(), v = r.video, src = r.text_source, c = r.cost, tm = r.timing_s;
  const qBadge = { high: ["success", "check"], medium: ["warning", "info"], low: ["error", "alert"] }[src.quality] || ["neutral", "info"];
  const est = c.estimated_usd_at_paid_list_prices;
  const stat = (ic, label, value, sub, i) => el("div", { class: "stat enter", style: `--i:${i}` },
    el("div", { class: "stat-label t-caption" }, icon(ic, "sm"), label),
    el("div", { class: "stat-value num" }, value),
    sub && el("div", { class: "stat-sub t-caption" }, sub));
  return el("div", { class: "card enter" },
    el("div", { class: "player", id: "player" }),
    el("h2", { class: "t-h3 video-title", dir: "auto" }, v.title || v.video_id),
    el("div", { class: "video-meta t-caption" },
      v.channel && el("span", { dir: "auto" }, v.channel),
      el("span", { class: "num" }, fmtTs(v.duration_s)),
      r.cached && el("span", { class: "badge badge-success" }, icon("database", "sm"), t.fromCache(tm.this_request_total ?? 0)),
      r.source_mode && r.source_mode.forced && el("span", { class: "badge badge-warning" }, icon("alert", "sm"),
        t.forced(r.source_mode.order.map(m => t.methods[m] || m).join(" → ")))),
    el("div", { class: "stats" },
      stat("clock", t.time, `${tm.total} ${t.sec}`, r.cached ? t.cachedSub(tm.this_request_total ?? 0) : null, 1),
      stat("dollar", t.cost, ltr(usd(est)), [ltr(aed(est)), ` · ${t.listPrices}`], 2),
      stat("layers", t.source, sourceName(src.source), src.model, 3),
      el("div", { class: "stat enter", style: "--i:4" },
        el("div", { class: "stat-label t-caption" }, icon("shield", "sm"), t.quality),
        el("div", { style: "margin-top: var(--sp-sm)" }, el("span", { class: `badge badge-${qBadge[0]}` }, icon(qBadge[1], "sm"), t.q[src.quality] || src.quality)),
        el("div", { class: "stat-sub t-caption" }, langName(src.language)))));
}

function summaryCard(r) {
  const t = T(), s = r.summary, lang = r.target_language;
  const copy = async () => {
    const text = [s.summary, "", ...s.key_points.map(p => `[${fmtTs(p.start)}] ${p.point}`)].join("\n");
    try { await navigator.clipboard.writeText(text); toast(t.copied); } catch { /* clipboard blocked */ }
  };
  return el("section", { class: "card enter", style: "--i:1" },
    el("div", { class: "card-head" },
      el("h2", { class: "t-h2" }, t.summary),
      el("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: copy }, icon("copy", "sm"), t.copy),
      el("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => download(r) }, icon("download", "sm"), t.download)),
    el("p", { class: "prose", lang, dir: dirOf(lang) }, s.summary),
    el("div", { class: "section-gap" }),
    el("div", { class: "row gap-sm" }, el("h3", { class: "t-h3" }, t.keyPoints), el("span", { class: "badge badge-neutral num" }, s.key_points.length)),
    el("ol", { class: "kp-list", lang, dir: dirOf(lang) },
      s.key_points.map((p, i) => el("li", { class: "enter", style: `--i:${Math.min(i + 2, 9)}` },
        el("button", { class: "kp", type: "button", "data-start": p.start, onclick: () => seek(p.start, p.url) },
          el("span", { class: "ts-pill num" }, icon("play", "sm"), fmtTs(p.start)),
          el("span", { class: "kp-text" }, p.point))))),
    el("div", { class: "hint t-caption" }, icon("info", "sm"), t.jumpHint, " · ", t.summaryModel(s.model)));
}

function download(r) {
  const blob = new Blob([JSON.stringify(r, null, 2)], { type: "application/json" });
  const a = el("a", { href: URL.createObjectURL(blob), download: `ytsum_${r.video.video_id}_${r.target_language}.json` });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  toast(T().downloaded);
}

let segIndex = [];  // [{start, node}] of the rendered transcript, for "now playing" highlight
function transcriptCard(r) {
  const t = T();
  const views = { original: { label: t.original(langName(r.text_source.language)), segs: r.transcript, lang: r.text_source.language } };
  if (r.translation) views.translation = { label: t.translation(langName(r.translation.language)), segs: r.translation.segments, lang: r.translation.language };
  if (!views[state.transcriptView]) state.transcriptView = "original";

  const list = el("div", { class: "transcript", role: "list" });
  const count = el("span", { class: "badge badge-neutral num" });
  const fill = () => {
    const v = views[state.transcriptView], q = state.transcriptQuery.trim().toLowerCase();
    list.setAttribute("lang", v.lang || ""); list.dir = dirOf(v.lang);
    const segs = q ? v.segs.filter(g => g.text.toLowerCase().includes(q)) : v.segs;
    count.textContent = t.lines(segs.length);
    segIndex = [];
    if (!segs.length) { list.replaceChildren(el("p", { class: "muted", style: "padding: var(--sp-lg) var(--sp-sm)" }, t.noMatches(state.transcriptQuery))); return; }
    const frag = document.createDocumentFragment();
    for (const g of segs) {
      const node = el("button", { class: "seg", type: "button", role: "listitem", onclick: () => seek(g.start) },
        el("span", { class: "ts" }, fmtTs(g.start)), el("span", { class: "seg-text" }, highlight(g.text, q)));
      segIndex.push({ start: g.start, node });
      frag.append(node);
    }
    list.replaceChildren(frag);
  };

  const seg = el("div", { class: "segmented", role: "group", style: `--n:${Object.keys(views).length}` }, el("span", { class: "indicator" }),
    Object.entries(views).map(([k, v]) => el("button", { type: "button", "data-v": k, onclick: () => { state.transcriptView = k; setSegmented(seg, k); fill(); } }, v.label)));
  setSegmented(seg, state.transcriptView);
  seg.hidden = Object.keys(views).length < 2;

  let deb = null;
  const search = el("label", { class: "input-wrap search" }, icon("search", "sm"),
    el("span", { class: "sr-only" }, t.search),
    el("input", { type: "search", placeholder: t.search, value: state.transcriptQuery, dir: "auto",
      oninput: e => { clearTimeout(deb); deb = setTimeout(() => { state.transcriptQuery = e.target.value; fill(); }, 150); } }));

  fill();
  return el("section", { class: "card enter", style: "--i:2" },
    el("div", { class: "card-head" }, el("h2", { class: "t-h2" }, t.transcript), count),
    el("div", { class: "transcript-tools" }, seg, search),
    list);
}
function highlight(text, q) {
  if (!q) return text;
  const i = text.toLowerCase().indexOf(q);
  if (i < 0) return text;
  return [text.slice(0, i), el("mark", {}, text.slice(i, i + q.length)), text.slice(i + q.length)];
}

function chainView(attempts) {
  const t = T();
  const iconFor = { ok: "check", failed: "x", rejected: "alert", skipped: "minus" };
  return el("ol", { class: "chain" }, attempts.map(a => {
    const st = (a.status || "").split(" ")[0];
    return el("li", { class: "chain-step" },
      el("div", { class: `chain-dot ${st}` }, icon(iconFor[st] || "info", "sm")),
      el("div", { class: "chain-body" },
        el("div", { class: "chain-title" }, sourceName(a.source),
          el("span", { class: `badge badge-${st === "ok" ? "success" : st === "skipped" ? "neutral" : "error"}` }, t.status[st] || a.status),
          a.elapsed_s != null && el("span", { class: "t-caption num" }, `${a.elapsed_s} ${t.sec}`)),
        a.reason && el("div", { class: "chain-reason t-caption", dir: "ltr", style: "text-align:start" }, a.reason)));
  }));
}

function evidenceView(ev) {
  if (!ev || !ev.downloaded_bytes) return null;
  const t = T(), e = t.ev;
  const v = ev.video_duration_seconds, a = ev.downloaded_audio_seconds;
  const match = v ? Math.abs(a - v) <= Math.max(3, v * 0.02) : null;
  const row = (ic, cls, ...txt) => el("li", {}, el("span", { class: `badge badge-${cls}` }, icon(ic, "sm")), el("span", {}, ...txt));
  return [
    el("div", { class: "t-overline subhead" }, t.evidence),
    el("ul", { class: "evidence" },
      row("download", "primary", e.downloaded((ev.downloaded_bytes / 1048576).toFixed(1), ev.downloaded_file.split(".").pop(), ev.download_seconds)),
      row(match === false ? "alert" : "check", match === false ? "error" : "success",
        e.length(fmtTs(a), v ? fmtTs(v) : "—"), match == null ? "" : ` · ${match ? e.match : e.mismatch}`),
      row("mic", "primary", e.asr(ev.chunks, [...new Set(ev.asr_providers_per_chunk)].join(", "), fmtTs(ev.asr_audio_seconds_billed))),
      ev.audio_deleted_after_use && row("shield", "success", e.deleted)),
  ];
}

function detailsCard(r) {
  const t = T(), c = r.cost, tm = r.timing_s, est = c.estimated_usd_at_paid_list_prices;
  const prefixes = { preflight: [], transcript: ["transcribe"], translation: ["translate"], summary: ["summary"] };
  const costOf = k => {
    const b = c.by_stage_usd || {}; let sum = 0, any = false;
    for (const key of Object.keys(b)) if (prefixes[k].some(p => key.startsWith(p))) { sum += b[key]; any = true; }
    return any ? usd(sum) : k === "preflight" ? t.freeQuota : "$0";
  };
  const rows = Object.keys(prefixes).map(k => el("tr", {}, el("td", {}, t.stages[k]), el("td", { class: "n" }, tm[k] ?? "—"), el("td", { class: "n" }, costOf(k))));
  rows.push(el("tr", { class: "total" }, el("td", {}, r.cached ? t.totalOriginal : t.total), el("td", { class: "n" }, tm.total), el("td", { class: "n" }, usd(est))));
  if (r.cached) rows.push(el("tr", { class: "cache" }, el("td", {}, t.thisRequest), el("td", { class: "n" }, tm.this_request_total ?? "—"), el("td", { class: "n" }, t.noCalls)));

  const foot = [c.note, c.actual_spend_usd != null && t.actual(c.actual_spend_usd.toFixed(4)), c.api_calls != null && t.calls(c.api_calls)].filter(Boolean).join(" ");
  const warnings = r.warnings || [];
  return el("section", { class: "card enter", style: "--i:3" },
    el("div", { class: "card-head" }, el("h2", { class: "t-h2" }, t.details)),
    el("div", { class: "t-overline", style: "margin-bottom: var(--sp-md)" }, t.chain),
    chainView(r.source_attempts || []),
    evidenceView(r.text_source.evidence),
    el("div", { class: "t-overline subhead" }, t.costs),
    el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", {}, t.stage), el("th", { class: "n" }, t.timeCol), el("th", { class: "n" }, t.costCol))),
      el("tbody", {}, rows)),
    el("p", { class: "t-caption", dir: "ltr", style: "text-align:start; margin-top: var(--sp-md)" }, foot),
    c.unpriced_models && c.unpriced_models.length && el("p", { class: "t-caption" }, `Unpriced: ${c.unpriced_models.join(", ")}`),
    warnings.length && el("div", { class: "t-overline subhead" }, t.notes),
    warnings.length && el("ul", { class: "notes" }, warnings.map(w => el("li", { class: "t-caption" }, icon("info", "sm"), el("span", { dir: "ltr", style: "text-align:start" }, w)))));
}

/* ------------------------------------------------------------------ YouTube player (official IFrame API, with plain-embed fallback) */
let player = null, playerReady = false, pollTimer = null, fallbackId = null;
let ytApi = null;
function loadYtApi() {
  if (ytApi) return ytApi;
  ytApi = new Promise((resolve, reject) => {
    if (window.YT && window.YT.Player) return resolve(window.YT);
    window.onYouTubeIframeAPIReady = () => resolve(window.YT);
    const s = document.createElement("script");
    s.src = "https://www.youtube.com/iframe_api"; s.async = true; s.onerror = reject;
    document.head.append(s);
    setTimeout(() => reject(new Error("timeout")), 8000);
  });
  return ytApi;
}
function mountPlayer(videoId) {
  player = null; playerReady = false; fallbackId = null;
  const host = $("#player");
  if (!host) return;
  const target = el("div");
  host.replaceChildren(target);
  loadYtApi().then(YT => {
    if (!target.isConnected) return;
    player = new YT.Player(target, {
      videoId, host: "https://www.youtube-nocookie.com",
      playerVars: { rel: 0, playsinline: 1, modestbranding: 1, hl: state.ui },
      events: {
        onReady: () => { playerReady = true; },
        onStateChange: e => (e.data === YT.PlayerState.PLAYING ? startPlayerPolling() : stopPlayerPolling()),
      },
    });
  }).catch(() => {           // API blocked/offline → plain embed; seeking reloads with ?start=
    fallbackId = videoId;
    host.replaceChildren(el("iframe", { src: `https://www.youtube-nocookie.com/embed/${videoId}?rel=0`, allow: "autoplay; encrypted-media; picture-in-picture", allowfullscreen: true, title: "YouTube video" }));
  });
}
function seek(sec, url) {
  if (player && playerReady) {
    player.seekTo(sec, true); player.playVideo();
  } else if (fallbackId) {
    $("#player iframe").src = `https://www.youtube-nocookie.com/embed/${fallbackId}?rel=0&autoplay=1&start=${Math.floor(sec)}`;
  } else if (url) {
    window.open(url, "_blank", "noopener"); return;
  }
  if (matchMedia("(max-width: 999px)").matches) $("#player")?.scrollIntoView({ behavior: "smooth", block: "center" });
}

/* "Now playing" highlight for key points + transcript lines */
function startPlayerPolling() {
  stopPlayerPolling();
  pollTimer = setInterval(() => {
    if (!player || !player.getCurrentTime) return;
    const now = player.getCurrentTime();
    markActive([...document.querySelectorAll(".kp")].map(n => ({ start: +n.dataset.start, node: n })), now);
    markActive(segIndex, now);
  }, 500);
}
function stopPlayerPolling() { clearInterval(pollTimer); pollTimer = null; }
function markActive(items, now) {
  let best = null;
  for (const it of items) { if (it.start <= now && (!best || it.start >= best.start)) best = it; }
  for (const it of items) it.node.classList.toggle("active", it === best);
}

/* ------------------------------------------------------------------ boot */
$("#brandMark").append(icon("logo", "sm"));
$("#urlIcon").append(icon("link"));
$("#clearUrl").append(icon("x", "sm"));
applyLocale();
updateOnline();
render();
if (params.get("url")) { $("#url").value = params.get("url"); syncClear(); submit(); }  // shareable ?url=…&lang=…
