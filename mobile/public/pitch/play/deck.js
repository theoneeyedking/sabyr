/* Движок страницы «Демо» Sabyr. Сцена 1920×1080 масштабируется под окно; на телефоне в портретной ориентации
   у фильма своя вертикальная сцена шириной 1080 (класс body.tall, раскладка — в конце deck.css). Три режима:
     демо (по умолчанию)  — фильм: шаги идут сами под голос диктора, есть пауза, перемотка и субтитры;
     ?slides              — те же слайды, но листаются вручную (для выступления), P открывает окно ведущего;
     ?presenter           — окно ведущего: таймер, текст выступления, ответы на вопросы жюри.
   Без зависимостей. Разметка слайдов — в index.html:
     data-film         слайд входит в фильм (остальные показываются только в режиме ?slides)
     data-in="n"       элемент виден начиная с шага n
     data-out="n"      элемент скрыт начиная с шага n
     data-only="a,b"   элемент виден только на перечисленных шагах
     data-count="N"    число «досчитывается» при появлении
     <video data-clip="имя">  запись экрана: играет с начала, когда её шаг становится активным
     <aside class="notes"><p data-s="n" data-say="…">…</p></aside> — реплика диктора для шага n (она же субтитры);
                       data-say — как прочитать вслух, если написание отличается (Sabyr → Сабыр).
   Голос: если есть записанные дорожки (voice/voice.json), играют они; иначе — голос браузера; иначе — только субтитры. */
(() => {
  const W = 1920;
  const H = 1080;
  const PW = 1080;       // ширина портретной сцены фильма; высота — по пропорциям окна
  const BUDGET = 5 * 60; // секунд на выступление (окно ведущего)
  const GAP = 0.3;       // пауза между репликами в фильме, с
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const params = new URLSearchParams(location.search);
  const presenter = params.has('presenter');
  const filmMode = !presenter && !params.has('slides');
  const channel = 'BroadcastChannel' in window ? new BroadcastChannel('sabyr-deck') : null;

  const slides = $$('.slide');
  // Показ на 5 минут (?slides&show): основная линия — эти слайды по порядку; остальные — приложение,
  // вызываются одной клавишей (цифра), Esc или 0 возвращает на место. Раскладка по времени — docs/speech.md.
  const SHOW = ['s-story', 's-scale', 's-exists', 's-live', 's-money', 's-deploy', 's-honest', 's-end'];
  const showMode = params.has('show');
  // слайды-ответы на вопросы жюри (.qa) в основную линию не входят никогда: их выводит ведущий
  const line = showMode ? SHOW.map((id) => slides.findIndex((sl) => sl.id === id)).filter((n) => n >= 0)
    : slides.map((_, n) => n).filter((n) => !slides[n].classList.contains('qa'));
  const appendix = slides.map((_, n) => n).filter((n) => !line.includes(n));
  let ret = null;   // куда вернуться из приложения
  const stepped = (sl) => $$('[data-in],[data-out],[data-only]', sl);
  const nums = (v) => (v == null ? [] : String(v).split(',').map(Number));
  const stepsOf = (sl) => {
    if (sl._steps == null) {
      sl._steps = Math.max(0, ...stepped(sl).flatMap((el) => [...nums(el.dataset.in), ...nums(el.dataset.out), ...nums(el.dataset.only)]));
    }
    return sl._steps;
  };
  const lineOf = (sl, step) => {
    const lines = $$('.notes p', sl).filter((p) => Number(p.dataset.s || 0) <= step);
    return lines.length ? lines[lines.length - 1] : null;
  };
  // субтитры на казахском (captions-kz.js): голос остаётся русским, меняется только текст на экране
  const KZ = window.SABYR_CAP_KZ || {};
  let capLang = params.has('kz') ? 'kz' : 'ru';
  const ruNoteOf = (sl, step) => lineOf(sl, step)?.textContent.trim() ?? '';
  const noteOf = (sl, step) => {
    const line = lineOf(sl, step);
    if (!line) return '';
    return (capLang === 'kz' && KZ[`${sl.id}-${Number(line.dataset.s || 0)}`]) || line.textContent.trim();
  };
  let ruWords = 0;   // сколько слов в русской реплике шага: подсветка идёт по голосу, а он русский
  const visibleAt = (el, step) => (el.dataset.only != null
    ? nums(el.dataset.only).includes(step)
    : step >= (el.dataset.in != null ? Number(el.dataset.in) : 0) && step < (el.dataset.out != null ? Number(el.dataset.out) : Infinity));

  let i = 0;
  let s = 0;
  let startedAt = null;
  let slideAt = Date.now();
  // в фильме субтитры включены; на выступлении (?slides) текст реплик — в окне ведущего, на экране его включает T
  let captions = filmMode || params.has('cap');

  const money = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  // Число «досчитывается» один раз за всё время жизни страницы и останавливается на итоге. Раньше счёт был
  // привязан к шагу слайда: каждый новый шаг запускал все числа слайда с нуля, и они не успевали остановиться.
  function count(el) {
    const target = Number(el.dataset.count);
    if (el._done) { el.textContent = money(target); return; }   // вернулись на слайд — сразу итог
    if (el._run) return;                                        // уже считает
    el._run = true;
    const from = performance.now();
    const finish = () => { el._done = true; el.textContent = money(target); };
    const tick = () => {
      if (el._done) return;
      const k = (performance.now() - from) / 1000;
      if (k >= 1) { finish(); return; }
      el.textContent = money(target * (1 - Math.pow(1 - k, 3)));
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    setTimeout(finish, 1100);   // страховка: кадры могут не приходить (скрытая вкладка, медленная отрисовка)
  }

  // ---------- слайд «Живое демо»: со стенда — QR входа, без стенда — запись ----------
  // Адрес входа знает только стенд (и только с ключом ведущего, который лежит в браузере пульта и режиссёра).
  // На сайте без стенда и у зрителя без ключа остаётся кнопка «Смотреть запись демо» — пустого слайда нет.
  function initLive() {
    const box = $('#live-join');
    if (!box) return;
    let key = null;
    try { key = localStorage.getItem('sabyr.stageKey'); } catch { /* приватный режим */ }
    if (!key || !window.qrcode) return;
    let shown = '';
    const load = () => fetch('/api/stage/current', { headers: { 'X-Stage-Key': key, Accept: 'application/json' } })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((st) => {
        if (!st || !st.join_path) return;
        const url = `${(st.public_url || location.origin).replace(/\/+$/, '')}${st.join_path}`;
        // адрес этой же машины телефон в зале не откроет — тогда остаётся кнопка записи
        if (/^(localhost|127\.0\.0\.1|\[::1\])$/.test(new URL(url).hostname)) return;
        if (url === shown) return;                       // адрес туннеля мог смениться — тогда перерисовываем
        const qr = window.qrcode(0, 'M'); qr.addData(url); qr.make();
        const n = qr.getModuleCount(); const q = 2; let path = '';
        for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (qr.isDark(r, c)) path += `M${c + q} ${r + q}h1v1h-1z`;
        $('#live-qr').innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${n + 2 * q} ${n + 2 * q}" shape-rendering="crispEdges">`
          + `<rect width="100%" height="100%" fill="#FFFFFF"/><path d="${path}" fill="#0F1B2A"/></svg>`;
        $('#live-url').textContent = url.replace(/^https?:\/\//, '');
        $('#live-video').pause();
        box.dataset.mode = 'qr';
        shown = url;
      })
      .catch(() => { /* стенда нет или ключ не подошёл — остаётся кнопка записи */ });
    load();
    setInterval(load, 15000);
  }

  // Кнопка и запись лежат под слоем #catch, который ловит щелчки для перелистывания: проверяем попадание сами
  function liveClick(e) {
    const box = $('#live-join');
    if (!box || box.dataset.mode === 'qr' || !box.closest('.slide').classList.contains('on')) return false;
    const hit = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom; };
    const video = $('#live-video');
    if (box.dataset.mode === 'playing' && hit(video)) {
      if (video.ended) video.currentTime = 8;
      if (video.paused) video.play().catch(() => {}); else video.pause();
      return true;
    }
    if (box.dataset.mode !== 'playing' && hit($('#live-watch'))) {
      box.dataset.mode = 'playing';
      if (!video.src) video.src = `${video.dataset.src}#t=8`;   // первые секунды записи — QR давно закрытого адреса
      else video.currentTime = 8;
      video.play().catch(() => {});
      return true;
    }
    return false;
  }

  function nextLabel() {
    const sl = slides[i];
    if (s < stepsOf(sl)) return noteOf(sl, s + 1) || sl.dataset.title;
    return slides[i + 1] ? `Слайд: ${slides[i + 1].dataset.title}` : 'Конец';
  }

  function state() {
    return {
      type: 'state', i, s, total: slides.length, steps: stepsOf(slides[i]), title: slides[i].dataset.title,
      note: noteOf(slides[i], s), next: nextLabel(), startedAt, slideAt,
    };
  }

  function apply(snap) {
    slides.forEach((sl, idx) => {
      sl.classList.toggle('on', idx === i);
      sl.classList.toggle('snap', !!snap);
      if (idx !== i) {
        $$('video', sl).forEach((v) => { v.pause(); v._on = false; });
        return;
      }
      sl.dataset.step = String(s);
      stepped(sl).forEach((el) => {
        const show = visibleAt(el, s);
        el.classList.toggle('in', show);
        if (show && el.dataset.count != null) count(el);
        if (el.tagName === 'VIDEO') {
          if (show && !el._on) { el._on = true; el.currentTime = 0; el.play().catch(() => {}); }
          if (!show && el._on) { el._on = false; el.pause(); }
        }
      });
      // число внутри блока, который появляется по шагам, считается, когда появился сам блок
      $$('[data-count]:not([data-in]):not([data-only]):not([data-out])', sl).forEach((el) => {
        const host = el.closest('[data-in], [data-only], [data-out]');
        if (!host || !sl.contains(host) || visibleAt(host, s)) count(el);
      });
    });
    document.body.dataset.slide = slides[i].id || String(i);
    window.SabyrScene?.setBeat(slides[i].id, s, !!snap); // трёхмерная сцена (scene.js) показывает тот же шаг
    const total = slides.reduce((acc, sl) => acc + stepsOf(sl) + 1, 0);
    const done = slides.slice(0, i).reduce((acc, sl) => acc + stepsOf(sl) + 1, 0) + s + 1;
    $('#progress i').style.width = `${(done / total) * 100}%`;
    $('#pos').textContent = `${i + 1} / ${slides.length}`;
    const note = noteOf(slides[i], s);
    ruWords = ruNoteOf(slides[i], s).split(' ').filter(Boolean).length;
    $('#cap').hidden = !captions || !note;
    $('#cap').lang = capLang === 'kz' ? 'kk' : 'ru';
    // субтитры — по словам, чтобы фильм мог подсвечивать произносимое
    $('#cap p').replaceChildren(...note.split(' ').filter(Boolean).flatMap((word, n) => {
      const span = document.createElement('span');
      span.className = filmMode ? 'w' : 'w on';
      span.textContent = word;
      return n ? [' ', span] : [span];
    }));
    history.replaceState(null, '', `${location.pathname}${location.search}#${i + 1}.${s}`);
    channel?.postMessage(state());
  }

  function go(ni, ns, snap) {
    const before = i;
    i = Math.max(0, Math.min(slides.length - 1, ni));
    s = Math.max(0, Math.min(stepsOf(slides[i]), ns));
    if (i !== before) slideAt = Date.now();
    apply(snap);
  }
  function next() {
    if (startedAt == null) startedAt = Date.now();
    $('#hint').hidden = true;
    const at = line.indexOf(i);
    if (s < stepsOf(slides[i])) go(i, s + 1);
    else if (at === -1) back();                                   // слайд приложения досмотрен — назад в показ
    else if (at < line.length - 1) go(line[at + 1], 0);
  }
  function prev() {
    const at = line.indexOf(i);
    if (s > 0) go(i, s - 1);
    else if (at === -1) back();
    else if (at > 0) go(line[at - 1], stepsOf(slides[line[at - 1]]));
  }
  // приложение: слайд вне основной линии, сразу целиком
  function openAppendix(n) {
    const idx = appendix[n];
    if (idx == null) return;
    if (line.includes(i)) ret = { i, s };
    go(idx, stepsOf(slides[idx]));
  }
  function back() {
    if (ret) go(ret.i, ret.s); else go(line[0], 0);
    ret = null;
  }
  function home() {
    startedAt = null;
    ret = null;
    go(line[0], 0);
  }

  const touch = matchMedia('(pointer: coarse)').matches;
  const size = { w: W, h: H, k: 1, tall: false };
  function fit() {
    const vw = innerWidth;
    const vh = innerHeight;
    const portrait = vh > vw * 1.15;
    // Фильм в портрете: не уменьшенная горизонтальная сцена, а своя вертикальная — текст и запись приложения крупнее.
    size.tall = filmMode && portrait;
    size.w = size.tall ? PW : W;
    size.h = size.tall ? Math.round(Math.max(1500, Math.min(2400, (PW * vh) / vw))) : H;
    size.k = Math.min(vw / size.w, vh / size.h);
    const stage = $('#stage');
    stage.style.width = `${size.w * size.k}px`;
    stage.style.height = `${size.h * size.k}px`;
    const comp = $('#comp');
    comp.style.width = `${size.w}px`;
    comp.style.height = `${size.h}px`;
    comp.style.transform = `scale(${size.k})`;
    comp.style.setProperty('--k', String(size.k));     // чтобы в стилях сцены задавать размеры в настоящих пикселях
    comp.style.setProperty('--sh', `${size.h}px`);
    document.body.classList.toggle('portrait', portrait);
    document.body.classList.toggle('tall', size.tall);
    document.body.classList.toggle('touch', touch);
    document.body.classList.toggle('compact', touch && size.k < 0.5); // телефон: сцена сильно уменьшена, мелкие подписи нужно укрупнить
    window.SabyrScene?.resize(size.w, size.h, size.tall);
  }

  let idle;
  let wokeAt = 0; // когда касание вернуло спрятанный плеер
  function wake() {
    if (document.body.classList.contains('idle')) wokeAt = performance.now();
    document.body.classList.remove('idle');
    clearTimeout(idle);
    idle = setTimeout(() => document.body.classList.add('idle'), 2600);
  }

  // На iPhone полноэкранного режима для страниц нет — кнопку «Экран» там не показываем.
  const root = document.documentElement;
  const canFullscreen = !!(root.requestFullscreen || root.webkitRequestFullscreen);
  document.body.classList.toggle('no-fs', !canFullscreen);
  function fullscreen() {
    if (!canFullscreen) return;
    if (document.fullscreenElement || document.webkitFullscreenElement) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    else if (root.requestFullscreen) root.requestFullscreen().catch(() => {});
    else root.webkitRequestFullscreen();
  }
  const toggleCaptions = () => { captions = !captions; apply(); };
  const langLabel = () => $$('#pl-lang, #cap-lang').forEach((b) => { b.textContent = capLang === 'kz' ? 'РУС' : 'ҚАЗ'; });
  document.addEventListener('DOMContentLoaded', langLabel);
  langLabel();
  const toggleCapLang = () => { capLang = capLang === 'kz' ? 'ru' : 'kz'; captions = true; langLabel(); apply(); };
  const clock = (sec) => `${sec < 0 ? '−' : ''}${Math.floor(Math.abs(sec) / 60)}:${String(Math.floor(Math.abs(sec) % 60)).padStart(2, '0')}`;

  // ---------- фильм ----------
  const film = {
    seq: [], k: 0, playing: false, token: 0, stepStart: 0, muted: false, clips: {}, voice: {}, audio: new Audio(), timers: [], urls: {},
  };

  /** Сколько длится шаг: записанная дорожка или оценка по длине реплики, но не короче видео на экране. */
  function measure(entry) {
    const voiced = film.voice[entry.key]?.dur ?? Math.max(2.4, entry.say.length * 0.07 + 0.6);
    return Math.max(voiced, entry.hold) + GAP;
  }

  function buildFilm() {
    film.seq = [];
    slides.forEach((sl, idx) => {
      if (!sl.hasAttribute('data-film')) return;
      for (let step = 0; step <= stepsOf(sl); step += 1) {
        const line = lineOf(sl, step);
        if (!line || Number(line.dataset.s || 0) !== step) continue; // шаг без своей реплики в фильм не входит
        const video = $$('video', sl).find((v) => visibleAt(v, step));
        film.seq.push({
          i: idx, s: step, key: `${sl.id}-${step}`, text: line.textContent.trim(), say: (line.dataset.say || line.textContent.trim()).replace(/\u0301/g, ''), // знаки ударения — только для синтезатора
          hold: video ? (film.clips[video.dataset.clip] ?? 0) : 0,
        });
      }
    });
    let at = 0;
    film.seq.forEach((e) => { e.dur = measure(e); e.at = at; at += e.dur; });
    film.total = at;
  }

  /** Подсвечивает слова субтитров до n-го включительно. */
  const litWords = (n) => {
    const words = $$('#cap .w');
    // казахский перевод другой длины: номер произносимого русского слова переводим в долю реплики
    const upTo = capLang === 'kz' && ruWords ? Math.round(((n + 1) / ruWords) * words.length) - 1 : n;
    words.forEach((el, idx) => el.classList.toggle('on', idx <= upTo));
  };
  /** Подсветка по времени, пропорционально длине слов (когда точных отметок от голоса нет). */
  const weight = (word) => word.length + 1 + (/[,;:—–]$/.test(word) || word === '—' ? 3 : 0);
  /** Подсвечивает слова words (с номера first) равномерно по их длине за seconds секунд, начиная через delay. */
  function spread(words, first, seconds, delay = 0) {
    const total = words.reduce((acc, w) => acc + weight(w), 0);
    let before = 0;
    const ids = words.map((w, n) => {
      const id = setTimeout(() => litWords(first + n), (delay + (before / total) * seconds) * 1000);
      before += weight(w);
      return id;
    });
    film.timers.push(...ids);
    return ids;
  }
  /** Подсветка по времени, когда точных отметок от голоса нет. */
  const wordsByClock = (entry, seconds) => spread(entry.text.split(' ').filter(Boolean), 0, seconds);
  /** Подсветка по предложениям: parts — длительность каждого предложения в записанной дорожке. */
  function wordsByParts(entry, clip) {
    const sentences = entry.text.match(/[^.!?…]+[.!?…]+[»")]*\s*|[^.!?…]+$/g) ?? [entry.text];
    if (!clip.parts || clip.parts.length !== sentences.length) return wordsByClock(entry, clip.dur);
    let first = 0;
    let delay = 0;
    sentences.forEach((sentence, n) => {
      const words = sentence.split(' ').filter(Boolean);
      spread(words, first, clip.parts[n] * 0.94, delay);
      first += words.length;
      delay += clip.parts[n];
    });
    return [];
  }

  // Русские голоса браузера сильно различаются по качеству: «нейронные» и сетевые звучат заметно лучше системных.
  const VOICE_RANK = [/natural|neural/i, /online/i, /google/i, /premium|enhanced|siri/i, /milena|yuri|katya/i];
  const ruVoice = () => {
    const voices = (window.speechSynthesis?.getVoices() ?? []).filter((v) => /^ru/i.test(v.lang));
    const score = (v) => { const n = VOICE_RANK.findIndex((re) => re.test(v.name)); return n < 0 ? VOICE_RANK.length : n; };
    return voices.sort((a, b) => score(a) - score(b))[0];
  };

  /** Произносит реплику и вызывает done по окончании. Возвращает название способа (для подсказки). */
  function speak(entry, done) {
    const my = film.token;
    const live = (fn) => () => { if (my === film.token) fn(); }; // шаг уже сменился — запоздавшие события дорожки не нужны
    const fallback = live(() => { wordsByClock(entry, entry.dur - GAP); film.timers.push(setTimeout(done, (entry.dur - GAP) * 1000)); });
    if (film.muted) { fallback(); return 'mute'; }
    const clip = film.voice[entry.key];
    if (clip) {
      // Все реплики играет ОДИН элемент: Safari на iPhone разрешает звук только тому элементу, который запущен
      // касанием. Отдельный Audio на каждую реплику замолкал бы после первой — следующие стартуют уже по таймеру.
      const player = film.audio;
      player.onended = live(done);
      player.onerror = fallback;
      player.onplaying = live(() => { player.onplaying = null; wordsByParts(entry, clip); }); // подсветка — с первым звуком
      player.src = film.urls[entry.key] ?? `voice/${clip.file}`;
      player.play().catch(fallback);
      return 'clip';
    }
    const voice = ruVoice();
    if (!voice) { fallback(); return 'none'; }
    const u = new SpeechSynthesisUtterance(entry.say);
    u.voice = voice; u.lang = voice.lang; u.rate = 1.04; u.pitch = 1;
    let finished = false;
    const end = () => { if (!finished) { finished = true; done(); } };
    u.onend = end; u.onerror = end;
    // браузер сообщает, какое слово сейчас произносит, — подсвечиваем его в субтитрах
    const clocked = wordsByClock(entry, entry.dur - GAP); // на случай, если отметок не будет
    let exact = false;
    u.onboundary = (e) => {
      if (e.name && e.name !== 'word') return;
      if (!exact) { exact = true; clocked.forEach(clearTimeout); }
      litWords(entry.say.slice(0, e.charIndex).split(' ').filter(Boolean).length);
    };
    film.timers.push(setTimeout(end, (entry.dur * 2 + 4) * 1000)); // на случай, если браузер «потерял» окончание
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
    return 'tts';
  }

  function silence() {
    film.token += 1;
    film.timers.forEach(clearTimeout);
    film.timers = [];
    film.audio.pause();
    window.speechSynthesis?.cancel();
  }

  function playStep(k) {
    silence();
    film.k = Math.max(0, Math.min(film.seq.length - 1, k));
    const entry = film.seq[film.k];
    const my = film.token;
    go(entry.i, entry.s);
    film.stepStart = performance.now();
    $('#end').hidden = true;
    if (!film.playing) { $$('video', slides[i]).forEach((v) => v.pause()); return; }
    let voiced = false;
    let held = entry.hold === 0;
    const advance = () => {
      if (my !== film.token || !voiced || !held) return;
      film.timers.push(setTimeout(() => {
        if (my !== film.token) return;
        if (film.k < film.seq.length - 1) playStep(film.k + 1); else finish();
      }, GAP * 1000));
    };
    const how = speak(entry, () => { voiced = true; advance(); });
    $('#novoice').hidden = how !== 'none';
    if (!held) film.timers.push(setTimeout(() => { held = true; advance(); }, entry.hold * 1000));
  }

  function setPlaying(on) {
    film.playing = on;
    $('#pl-play').dataset.state = on ? 'playing' : 'paused';
    $('#pl-play').setAttribute('aria-label', on ? 'Пауза' : 'Смотреть');
    document.body.classList.toggle('film-paused', !on);
  }
  const music = () => window.SabyrMusic;   // фоновая музыка (music.js); её может не быть в старых браузерах
  function play() { setPlaying(true); if (!film.muted) music()?.start(); playStep(film.k); }
  function pause() { setPlaying(false); silence(); music()?.pause(); $$('video', slides[i]).forEach((v) => v.pause()); }
  function finish() {
    setPlaying(false);
    music()?.pause(4);
    silence();
    film.k = film.seq.length - 1;
    film.stepStart = -1e9;
    $('#end').hidden = false;
  }
  function seek(seconds) {
    const t = Math.max(0, Math.min(film.total - 0.01, seconds));
    let k = film.seq.findIndex((e) => t < e.at + e.dur);
    if (k < 0) k = film.seq.length - 1;
    playStep(k);
  }

  function drawPlayer() {
    const entry = film.seq[film.k];
    if (entry) {
      const inside = film.playing ? Math.min(entry.dur, (performance.now() - film.stepStart) / 1000) : (film.stepStart < 0 ? entry.dur : 0);
      const t = entry.at + inside;
      $('#pl-fill').style.width = `${(t / film.total) * 100}%`;
      $('#pl-cur').textContent = clock(t);
    }
    requestAnimationFrame(drawPlayer);
  }

  async function loadJson(url) {
    try {
      const res = await fetch(url, { cache: 'no-cache' });
      return res.ok ? await res.json() : {};
    } catch {
      return {};
    }
  }

  async function filmView() {
    document.body.classList.add('audience', 'film');
    fit();
    addEventListener('resize', fit);
    addEventListener('orientationchange', () => setTimeout(fit, 250)); // iOS сообщает новые размеры с задержкой
    window.visualViewport?.addEventListener('resize', fit);
    [film.clips, film.voice] = await Promise.all([loadJson('../video/clips.json'), loadJson('voice/voice.json')]);
    // дорожки грузятся заранее (в память), чтобы голос не запаздывал на загрузку в начале каждой реплики
    film.audio.preload = 'auto';
    for (const [key, clip] of Object.entries(film.voice)) {
      fetch(`voice/${clip.file}`).then((res) => (res.ok ? res.blob() : null))
        .then((blob) => { if (blob) film.urls[key] = URL.createObjectURL(blob); })
        .catch(() => {}); // не загрузилась заранее — элемент возьмёт её по адресу
    }
    buildFilm();
    $('#pl-dur').textContent = clock(film.total);
    $('#start-len').textContent = `${Math.max(1, Math.round(film.total / 60))} мин`;
    go(film.seq[0].i, film.seq[0].s, true);
    requestAnimationFrame(() => slides.forEach((sl) => sl.classList.remove('snap')));
    setPlaying(false);
    window.speechSynthesis?.getVoices(); // браузер подгружает голоса не сразу
    requestAnimationFrame(drawPlayer);

    const begin = () => { $('#start').hidden = true; film.k = 0; play(); wake(); };
    $('#start').addEventListener('click', begin);
    $('#pl-play').addEventListener('click', () => (film.playing ? pause() : play()));
    $('#catch').addEventListener('click', (e) => {
      if (liveClick(e)) return;
      if (!$('#start').hidden || !$('#end').hidden) return;
      // на телефоне первое касание только показывает плеер; пауза — вторым касанием или кнопкой
      if (touch && film.playing && performance.now() - wokeAt < 600) return;
      if (film.playing) pause(); else play();
    });
    $('#pl-mute').addEventListener('click', () => {
      film.muted = !film.muted;
      $('#pl-mute').dataset.state = film.muted ? 'off' : 'on';
      $('#pl-mute').textContent = film.muted ? 'Без звука' : 'Звук';
      if (film.muted) music()?.pause(0.4); else if (film.playing) music()?.start();
      if (film.playing) playStep(film.k);
    });
    $('#pl-music').addEventListener('click', () => {
      const on = !music()?.isEnabled();
      music()?.setEnabled(on);
      $('#pl-music').dataset.state = on ? 'on' : 'off';
      if (on && film.playing && !film.muted) music()?.start();
    });
    addEventListener('pagehide', () => music()?.pause(0.1));
    $('#pl-cap').addEventListener('click', toggleCaptions);
    $('#pl-lang').addEventListener('click', toggleCapLang);
    $('#pl-fs').addEventListener('click', fullscreen);
    $('#end-replay').addEventListener('click', begin);
    const scrub = $('#pl-scrub');
    const at = (e) => { const box = scrub.getBoundingClientRect(); return ((e.clientX - box.left) / box.width) * film.total; };
    scrub.addEventListener('pointerdown', (e) => { scrub.setPointerCapture(e.pointerId); $('#start').hidden = true; seek(at(e)); });
    scrub.addEventListener('pointermove', (e) => { if (e.buttons) seek(at(e)); });

    addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key;
      if (k === ' ' || k === 'k' || k === 'K' || k === 'Enter') {
        e.preventDefault();
        if (!$('#start').hidden) begin(); else if (film.playing) pause(); else play();
      } else if (k === 'ArrowRight') { $('#start').hidden = true; playStep(film.k + 1); }
      else if (k === 'ArrowLeft') playStep(film.k - 1);
      else if (k === 'Home') playStep(0);
      else if (k === 'f' || k === 'F' || k === 'а' || k === 'А') fullscreen();
      else if (k === 't' || k === 'T' || k === 'е' || k === 'Е') toggleCaptions();
      else if (k === 'l' || k === 'L' || k === 'д' || k === 'Д') toggleCapLang();
      else if (k === 'm' || k === 'M' || k === 'ь' || k === 'Ь') $('#pl-mute').click();
      wake();
    });
    ['mousemove', 'touchstart', 'click'].forEach((ev) => addEventListener(ev, wake, { passive: true }));
    addEventListener('pagehide', silence);
    wake();
  }

  initLive();

  // ---------- слайды вручную ----------
  function slidesView() {
    document.body.classList.add('audience', 'manual');
    fit();
    addEventListener('resize', fit);
    addEventListener('orientationchange', () => setTimeout(fit, 250)); // iOS сообщает новые размеры с задержкой
    window.visualViewport?.addEventListener('resize', fit);
    const [hi, hs] = location.hash.slice(1).split('.').map(Number);
    go(Number.isFinite(hi) && hi > 0 ? hi - 1 : line[0], Number.isFinite(hs) ? hs : 0, true);
    requestAnimationFrame(() => slides.forEach((sl) => sl.classList.remove('snap')));
    if (params.has('bare')) document.body.classList.add('bare');   // слайд внутри экрана режиссёра: без кнопок
    setTimeout(() => { $('#hint').hidden = true; }, 6000);          // подсказка клавиш не висит над заголовком
    if (showMode) {
      $('#hint').innerHTML = '<b>→</b> дальше · <b>1–9</b> — слайд из приложения · <b>Esc</b> — вернуться · <b>P</b> — окно ведущего';
    }

    addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (params.has('bare')) return;   // слайды внутри окна режиссёра листает только режиссёр
      const k = e.key;
      if (showMode && /^[1-9]$/.test(k)) { openAppendix(Number(k) - 1); wake(); return; }
      if (showMode && (k === 'Escape' || k === '0')) { back(); wake(); return; }
      if (k === 'ArrowRight' || k === ' ' || k === 'PageDown' || k === 'Enter') { e.preventDefault(); next(); }
      else if (k === 'ArrowLeft' || k === 'PageUp' || k === 'Backspace') { e.preventDefault(); prev(); }
      else if (k === 'Home') home();
      else if (k === 'End') go(line.length ? line[line.length - 1] : slides.length - 1, 0);
      else if (k === 'f' || k === 'F' || k === 'а' || k === 'А') fullscreen();
      else if (k === 't' || k === 'T' || k === 'е' || k === 'Е') toggleCaptions();
      else if (k === 'l' || k === 'L' || k === 'д' || k === 'Д') toggleCapLang();
      else if (k === 'p' || k === 'P' || k === 'з' || k === 'З') {
        window.open(`${location.pathname}?presenter=1`, 'sabyr-presenter', 'width=980,height=760');
      }
      wake();
    });
    $('#nav-next').addEventListener('click', next);
    $('#nav-prev').addEventListener('click', prev);
    $('#cap-toggle').addEventListener('click', toggleCaptions);
    $('#cap-lang').addEventListener('click', toggleCapLang);
    $('#fs-toggle').addEventListener('click', fullscreen);
    // касание: правая часть сцены — вперёд, левая треть — назад
    $('#catch').addEventListener('click', (e) => {
      if (liveClick(e)) return;
      const box = e.currentTarget.getBoundingClientRect();
      if ((e.clientX - box.left) / box.width < 0.3) prev(); else next();
    });
    ['mousemove', 'touchstart', 'click'].forEach((ev) => addEventListener(ev, wake, { passive: true }));
    wake();

    channel?.addEventListener('message', ({ data }) => {
      if (data?.type === 'hello') channel.postMessage(state());
      if (data?.type !== 'cmd') return;
      if (data.cmd === 'next') next();
      if (data.cmd === 'prev') prev();
      if (data.cmd === 'home') home();
      if (data.cmd === 'appendix') {                                // слайд-ответ на вопрос жюри; «дальше» вернёт в показ
        const idx = slides.findIndex((sl) => sl.id === data.id);
        if (idx >= 0) { if (line.includes(i)) ret = { i, s }; go(idx, stepsOf(slides[idx]), true); }
      }
      if (data.cmd === 'back') back();
      if (data.cmd === 'pause') window.SabyrScene?.pause(!!data.on); // слайды скрыты — трёхмерную сцену не рисуем
      if (data.cmd === 'goto') {                                    // экран режиссёра ставит нужный слайд и шаг
        const idx = slides.findIndex((sl) => sl.id === data.id);
        if (idx >= 0) go(idx, data.step === 'last' ? stepsOf(slides[idx]) : Number(data.step) || 0);
      }
    });
  }

  // ---------- окно ведущего ----------
  function presenterView() {
    document.body.classList.add('presenter');
    document.title = 'Sabyr — окно ведущего';
    let last = null;
    const render = () => {
      if (!last) return;
      const elapsed = last.startedAt ? (Date.now() - last.startedAt) / 1000 : 0;
      $('#elapsed').textContent = clock(elapsed);
      $('#remain').textContent = clock(BUDGET - elapsed);
      $('#remain').classList.toggle('over', elapsed > BUDGET);
      $('#onslide').textContent = clock((Date.now() - last.slideAt) / 1000);
    };
    const send = (cmd) => channel?.postMessage({ type: 'cmd', cmd });
    channel?.addEventListener('message', ({ data }) => {
      if (data?.type !== 'state') return;
      last = data;
      $('#status').hidden = true;
      $('#step').textContent = `${data.i + 1}/${data.total} · шаг ${data.s}/${data.steps}`;
      $('#sayhead').textContent = data.title;
      $('#say').textContent = data.note || '—';
      $('#nexttext').textContent = data.next;
      render();
    });
    channel?.postMessage({ type: 'hello' });
    setInterval(render, 250);
    $('#bnext').addEventListener('click', () => send('next'));
    $('#bprev').addEventListener('click', () => send('prev'));
    $('#bhome').addEventListener('click', () => send('home'));
    $('#bqa').addEventListener('click', () => { $('#qa').hidden = !$('#qa').hidden; });
    // у каждого вопроса — кнопка, которая выводит его слайд на экран зрителей, и возврат к показу
    $$('#qa details[data-q]').forEach((d) => {
      const b = Object.assign(document.createElement('button'), { type: 'button', textContent: 'На экран', className: 'qa-show' });
      b.addEventListener('click', (e) => { e.preventDefault(); channel?.postMessage({ type: 'cmd', cmd: 'appendix', id: d.dataset.q }); d.open = true; });
      $('summary', d).append(' ', b);
    });
    const backBtn = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Вернуться к показу', className: 'qa-show' });
    backBtn.addEventListener('click', () => send('back'));
    $('#qa').prepend(backBtn);
    addEventListener('keydown', (e) => {
      const k = e.key;
      if (k === 'ArrowRight' || k === ' ' || k === 'PageDown') { e.preventDefault(); send('next'); }
      else if (k === 'ArrowLeft' || k === 'PageUp') { e.preventDefault(); send('prev'); }
      else if (k === 'Home') send('home');
      else if (k === 'q' || k === 'Q' || k === 'й' || k === 'Й') $('#qa').hidden = !$('#qa').hidden;
    });
    if (!channel) $('#status').textContent = 'Этот браузер не умеет связывать окна. Листайте в окне зрителей.';
  }

  window.SabyrDeck = { current: () => ({ id: slides[i].id, step: s }), size: () => size };
  if (presenter) presenterView();
  else if (filmMode) filmView();
  else slidesView();
})();
