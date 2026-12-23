/* PowerTimer 界面逻辑
 * - 静态文本 Uid + L.Get，动态文本 L.Fmt
 * - 同一位置状态信息分固定槽位，禁止轮换文字
 * - 列表签名变化才重建 ItemsSource；跨线程后端事件统一走 __ptRefresh
 * - 图片背景按 48×48 采样亮度分布，由后端统一决策深浅文字与遮罩
 */
(function () {
  'use strict';

  const ORDER = ['shutdown', 'restart', 'logoff', 'sleep', 'lock'];
  const TONE = { shutdown: 'red', restart: 'amber', logoff: 'purple', sleep: 'blue', lock: 'teal' };
  const ICON = {
    shutdown: '<path d="M12 3.6v8.2"/><path d="M6.9 6.6a7.4 7.4 0 1 0 10.2 0"/>',
    restart: '<path d="M20.2 12a8.2 8.2 0 1 1-2.4-5.8"/><path d="M20.4 3.6v4.9h-4.9"/>',
    logoff: '<path d="M14.6 4.2h3.2a1.8 1.8 0 0 1 1.8 1.8v12a1.8 1.8 0 0 1-1.8 1.8h-3.2"/><path d="M9.6 8.3 5.9 12l3.7 3.7"/><path d="M5.9 12h8.1"/>',
    sleep: '<path d="M20 14.6A8.6 8.6 0 0 1 9.4 4a8.6 8.6 0 1 0 10.6 10.6z"/>',
    lock: '<rect x="4.8" y="10.2" width="14.4" height="9.6" rx="2.8"/><path d="M8.4 10.2V7.6a3.6 3.6 0 0 1 7.2 0v2.6"/>'
  };
  const PRESETS = ['#171A22', '#2C3E50', '#3B3B98', '#6D28D9', '#9D174D', '#0F766E', '#F1E9D8', '#FFFFFF'];
  const VIEWS = {
    status: ['title.status', 'nav.statusSub'],
    countdown: ['title.countdown', 'nav.countdownSub'],
    schedule: ['title.schedule', 'nav.scheduleSub'],
    run: ['title.run', 'nav.runSub'],
    appearance: ['title.appearance', 'nav.appearanceSub'],
    help: ['title.help', 'nav.helpSub']
  };

  let S = {};                 // 当前三语字典
  let state = { tasks: [], settings: {}, checklist: [], osAbortIn: 0, logLines: [] };
  let view = 'status';
  let relAction = 'shutdown';
  let absAction = 'shutdown';
  let repeat = 'once';
  let lastNoticeTs = 0;
  let lastTaskSig = '';
  let lastWpVersion = null;
  let themeBusy = false;
  let toneTokens = null;
  let refreshTimer = null;
  let visible = true;

  const $ = id => document.getElementById(id);
  const api = () => window.pywebview && window.pywebview.api;
  const svg = k => '<svg viewBox="0 0 24 24">' + ICON[k] + '</svg>';
  const pad = n => String(n).padStart(2, '0');
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const L = {
    Get(uid) { return (S && S[uid]) || uid; },
    Fmt(uid, args) {
      const tpl = L.Get(uid);
      try { return tpl.replace(/\{(\w+)\}/g, (_, k) => String(args[k] ?? '')); }
      catch (_) { return tpl; }
    }
  };
  function dur(sec) {
    sec = Math.max(0, Math.round(sec));
    const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
    return h > 0 ? h + ':' + pad(m) + ':' + pad(s) : pad(m) + ':' + pad(s);
  }
  function toast(msg, isErr) {
    const el = $('toast');
    el.textContent = msg || '';
    el.className = 'toast show' + (isErr ? ' err' : '');
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.className = 'toast' + (isErr ? ' err' : ''); }, 2600);
  }
  function nextOccurrence(txt, rep) {
    const parts = (txt || '').split(':').map(Number);
    if (parts.length < 2 || isNaN(parts[0]) || isNaN(parts[1])) return null;
    const now = new Date();
    for (let i = 0; i < 10; i++) {
      const d = new Date(now.getTime());
      d.setDate(now.getDate() + i);
      d.setHours(parts[0], parts[1], 0, 0);
      if (d - now < 800) continue;
      const wd = (d.getDay() + 6) % 7;
      if (rep === 'workday' && wd > 4) continue;
      return d;
    }
    return null;
  }
  function dayText(d) {
    const now = new Date();
    const diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) -
      new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
    if (diff === 0) return L.Get('label.today');
    if (diff === 1) return L.Get('label.tomorrow');
    return (d.getMonth() + 1) + '/' + d.getDate();
  }

  /* ---------------- 本地化绑定 ---------------- */
  function applyLocale() {
    document.documentElement.lang = (state.language || 'zh') === 'zh' ? 'zh-CN' :
      (state.language === 'ja' ? 'ja' : 'en');
    document.querySelectorAll('[data-uid]').forEach(el => {
      let args = {};
      try { args = JSON.parse(el.dataset.args || '{}'); } catch (_) {}
      const text = Object.keys(args).length ? L.Fmt(el.dataset.uid, args) : L.Get(el.dataset.uid);
      el.textContent = text;
    });
    $('viewTitle').textContent = L.Get(VIEWS[view][0]);
    $('viewSub').textContent = L.Get(VIEWS[view][1]);
    buildActs();
    syncRel();
    syncAbs();
    renderChecklist();
    renderNotice();
    renderLog();
    lastTaskSig = '';   // 语言变化强制重建任务列表
    renderTasks();
    document.querySelectorAll('#segLang button').forEach(b =>
      b.classList.toggle('on', b.dataset.lang === state.language));
  }

  /* ---------------- 动作选择 ---------------- */
  function buildActs() {
    [['relActs', relAction], ['absActs', absAction]].forEach(([id, cur]) => {
      const host = $(id);
      if (!host) return;
      host.innerHTML = ORDER.map(k =>
        '<button class="act ' + (k === cur ? 'on' : '') + '" data-act="' + k +
        '" data-tone="' + TONE[k] + '">' + svg(k) + '<span>' +
        L.Get('act.' + k) + '</span></button>').join('');
      host.querySelectorAll('.act').forEach(b => {
        b.onclick = () => {
          if (id === 'relActs') relAction = b.dataset.act; else absAction = b.dataset.act;
          host.querySelectorAll('.act').forEach(x => x.classList.toggle('on', x === b));
          syncRel(); syncAbs();
        };
      });
    });
  }

  /* ---------------- 倒计时页 ---------------- */
  function relSeconds() {
    const h = clamp(parseInt($('inH').value || 0, 10) || 0, 0, 72);
    const m = clamp(parseInt($('inM').value || 0, 10) || 0, 0, 59);
    return h * 3600 + m * 60;
  }
  function syncRel() {
    const s = relSeconds();
    const guessKey = s <= 300 ? 'rel.guessShort' : s <= 1200 ? 'rel.guessBreak' :
      s <= 2700 ? 'rel.guessNap' : s <= 5400 ? 'rel.guessFocus' :
      s <= 7200 ? 'rel.guessLong' : 'rel.guessCustom';
    $('relPreview').dataset.tone = 'blue';
    $('relPreview').innerHTML = '<span class="dot"></span>' +
      L.Fmt('rel.preview', { duration: '<b>' + dur(s) + '</b>', action: L.Get('act.' + relAction) }) +
      ' · ' + L.Get(guessKey);
  }
  ['inH', 'inM'].forEach(id => $(id).addEventListener('input', syncRel));
  $('presets').querySelectorAll('.chip').forEach(c => {
    c.onclick = () => {
      const mins = parseInt(c.dataset.min, 10);
      $('inH').value = Math.floor(mins / 60);
      $('inM').value = mins % 60;
      syncRel();
    };
  });
  $('btnRel').onclick = async () => {
    const s = relSeconds();
    if (s < 10) { toast(L.Get('err.minSeconds'), true); return; }
    $('btnRel').disabled = true;
    try {
      const r = await api().add_relative(relAction, s);
      toast(r.msg, !r.ok);
      if (r.ok) switchView('schedule');
    } catch (_) { toast(L.Get('err.startFailed'), true); }
    $('btnRel').disabled = false;
  };

  /* ---------------- 定时计划页 ---------------- */
  function syncAbs() {
    const d = nextOccurrence($('inTime').value || '23:00', repeat);
    const hint = $('absHint');
    if (!d) { hint.textContent = L.Get('abs.invalidTime'); return; }
    const sec = Math.max(0, Math.round((d - new Date()) / 1000));
    hint.dataset.tone = 'blue';
    hint.innerHTML = L.Fmt('abs.hint', {
      when: '<b>' + dayText(d) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + '</b>',
      remain: '<b>' + dur(sec) + '</b>'
    });
  }
  $('inTime').addEventListener('input', syncAbs);
  $('segRepeat').querySelectorAll('button').forEach(b => {
    b.onclick = () => {
      repeat = b.dataset.repeat;
      $('segRepeat').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
      syncAbs();
    };
  });
  $('btnAbs').onclick = async () => {
    if (!$('inTime').value) { toast(L.Get('abs.noTime'), true); return; }
    $('btnAbs').disabled = true;
    try {
      const r = await api().add_at(absAction, $('inTime').value, repeat);
      toast(r.msg, !r.ok);
      if (r.ok) switchView('schedule');
    } catch (_) { toast(L.Get('err.startFailed'), true); }
    $('btnAbs').disabled = false;
  };

  /* ---------------- 视图切换 ---------------- */
  function switchView(v) {
    view = v;
    document.querySelectorAll('.navitem').forEach(n => n.classList.toggle('active', n.dataset.view === v));
    document.querySelectorAll('.view').forEach(s => s.classList.add('hidden'));
    $('view-' + v).classList.remove('hidden');
    $('viewTitle').textContent = L.Get(VIEWS[v][0]);
    $('viewSub').textContent = L.Get(VIEWS[v][1]);
    if (v === 'abs') syncAbs();
    if (v === 'schedule' || v === 'status') syncScrim();
    try { api().set_visible(visible); } catch (_) {}
  }
  $('nav').querySelectorAll('.navitem').forEach(n => { n.onclick = () => switchView(n.dataset.view); });

  /* ---------------- 固定槽位渲染 ---------------- */
  function renderChecklist() {
    const host = $('slotChecklist');
    const items = state.checklist || [];
    host.innerHTML = items.map(it =>
      '<div class="check-item" data-tone="' + it.tone + '"><i></i><span>' +
      it.text + '</span>' + (it.cta ? '<button data-go="' + it.view + '">' + it.cta + '</button>' : '') +
      '</div>').join('');
    host.querySelectorAll('button[data-go]').forEach(b => { b.onclick = () => switchView(b.dataset.go); });
  }
  function renderNotice() {
    const n = state.notice;
    const host = $('slotNotice');
    host.dataset.tone = n ? n.kind : 'gray';
    $('noticeText').textContent = n ? n.text : L.Get('status.noNotice');
  }
  function logLevel(line) {
    if (/ERROR|失败|Traceback|异常/i.test(line)) return 'ERROR';
    if (/WARN|警告|兜底|失败 code/i.test(line)) return 'WARN';
    if (/DEBUG|dry-run/i.test(line)) return 'DEBUG';
    return 'INFO';
  }
  function renderLog() {
    const lines = state.logLines || [];
    const html = lines.length ? lines.slice(-5).map(l => {
      const lv = logLevel(l);
      return '<div class="log-line ' + lv + '">' + l.replace(/[<>]/g, '') + '</div>';
    }).join('') : '<div class="log-line">' + L.Get('help.logEmpty') + '</div>';
    $('slotLog').innerHTML = html;
    $('logView').innerHTML = lines.length ? lines.map(l => {
      const lv = logLevel(l);
      return '<div class="log-line ' + lv + '">' + l.replace(/[<>]/g, '') + '</div>';
    }).join('') : '<div class="log-line">' + L.Get('help.logEmpty') + '</div>';
  }
  function renderTasks() {
    const tasks = state.tasks || [];
    const sig = JSON.stringify(tasks.map(t => [t.id, t.action, t.kind, t.when, t.guess, t.label]));
    if (sig === lastTaskSig) return;    // 列表签名未变，避免全表重绘
    lastTaskSig = sig;
    const badge = $('badge');
    badge.textContent = tasks.length;
    badge.classList.toggle('zero', tasks.length === 0);
    const list = $('taskList');
    if (!tasks.length) {
      list.innerHTML = '<div class="empty"><p>' + L.Get('tasks.empty') +
        '</p><small>' + L.Get('tasks.emptyHint') + '</small></div>';
      $('btnClear').style.display = 'none';
    } else {
      $('btnClear').style.display = '';
      list.innerHTML = tasks.map(t =>
        '<div class="task" data-tone="' + TONE[t.action] + '">' +
        '<div class="ticon">' + svg(t.action) + '</div>' +
        '<div class="tmain"><div class="ttitle">' + t.label +
        '<span class="ttag">' + t.kind + '</span></div>' +
        '<div class="tsub">' + t.when + ' · ' + t.guess + '</div></div>' +
        '<div class="tremain" data-remain="' + t.ts + '">' + dur(t.remain) + '</div>' +
        '<button class="tdel" data-id="' + t.id + '">' + L.Get('btn.cancel') + '</button></div>').join('');
      list.querySelectorAll('.tdel').forEach(b => {
        b.onclick = async () => {
          try { const r = await api().cancel(b.dataset.id); toast(r.msg, !r.ok); }
          catch (_) { toast(L.Get('err.startFailed'), true); }
          refresh();
        };
      });
    }
    syncScrim();  // 动态列表生成后同步补光
  }
  function tickRemaining() {
    const now = Date.now() / 1000;
    document.querySelectorAll('[data-remain]').forEach(el => {
      el.textContent = dur(parseFloat(el.dataset.remain) - now);
    });
    const next = $('nextRemain');
    if (next && next.dataset.ts) {
      next.textContent = dur(parseFloat(next.dataset.ts) - now);
    }
    syncAbs();
  }

  function renderWarn(s) {
    const warn = $('warn');
    if (s.osAbortIn > 0) {
      warn.classList.add('show');
      $('warnText').textContent = L.Fmt('status.warnFmt', {
        sec: s.osAbortIn, action: s.osAction || ''
      });
    } else { warn.classList.remove('show'); }
  }

  function renderState(s) {
    state = s;
    const tasks = s.tasks || [];
    const next = tasks[0];
    const nextBody = $('slotNext');
    if (next) {
      nextBody.dataset.tone = s.osAbortIn > 0 ? 'amber' : 'green';
      $('nextRemain').textContent = dur(next.remain);
      $('nextRemain').dataset.ts = next.ts;
      $('nextDesc').textContent = L.Fmt('status.nextFmt', {
        action: next.label, when: next.when
      });
    } else {
      nextBody.dataset.tone = 'gray';
      $('nextRemain').textContent = '--:--';
      delete $('nextRemain').dataset.ts;
      $('nextDesc').textContent = L.Get('status.noNext');
    }
    const pill = $('pill'), pillText = $('pillText');
    if (s.osAbortIn > 0) {
      pill.dataset.tone = 'red';
      pillText.textContent = L.Fmt('status.executing', { action: s.osAction || '' });
    } else if (tasks.length) {
      pill.dataset.tone = 'green';
      pillText.textContent = L.Fmt('status.scheduled', { count: tasks.length });
    } else {
      pill.dataset.tone = 'gray';
      pillText.textContent = L.Get('status.idle');
    }
    renderWarn(s);

    $('swAuto').classList.toggle('on', !!s.autostart);
    $('selGrace').value = String(s.settings.grace || 30);
    $('refreshNote').textContent = L.Fmt('status.lastRefresh', { time: s.lastRefreshText || '--:--:--' });
    $('shortcutLine').textContent = '';
    $('projectLine').textContent = L.Get('help.projectNone');

    renderChecklist();
    renderNotice();
    renderLog();
    renderTasks();
    applyTheme(s.settings, false);
    if (s.notice && s.notice.ts > lastNoticeTs) {
      lastNoticeTs = s.notice.ts;
      toast(s.notice.text, s.notice.kind === 'err');
    }
  }

  /* ---------------- 图片背景 48×48 亮度采样与自适应 ---------------- */
  function sampleWallpaper(dataUrl) {
    return new Promise(resolve => {
      const img = new Image();
      img.onload = () => {
        try {
          const c = document.createElement('canvas');
          c.width = 48; c.height = 48;
          const ctx = c.getContext('2d', { willReadFrequently: true });
          ctx.drawImage(img, 0, 0, 48, 48);
          const d = ctx.getImageData(0, 0, 48, 48).data;
          let sum = 0, sum2 = 0, light = 0;
          const n = 48 * 48;
          for (let i = 0; i < d.length; i += 4) {
            const lum = (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]) / 255;
            sum += lum; sum2 += lum * lum;
            if (lum > 0.55) light++;
          }
          const mean = sum / n;
          const variance = Math.max(0, sum2 / n - mean * mean);
          resolve({ mean, lightRatio: light / n, contrastRisk: clamp(Math.sqrt(variance) * 2.2, 0, 1) });
        } catch (_) { resolve(null); }
      };
      img.onerror = () => resolve(null);
      img.src = dataUrl;
    });
  }
  async function loadWallpaper(st) {
    const version = st.wallpaperVersion;
    if (version === lastWpVersion) return;
    lastWpVersion = version;
    try {
      const r = await api().get_wallpaper();
      const prev = $('wpPreview'), main = $('main');
      if (r && r.data) {
        document.body.classList.add('wp');
        main.style.backgroundImage = 'url("' + r.data + '")';
        prev.style.backgroundImage = 'url("' + r.data + '")';
        prev.classList.add('has');
        prev.innerHTML = '';
        const m = await sampleWallpaper(r.data);
        const decision = m ? await api().apply_wallpaper_metrics(m.mean, m.lightRatio, m.contrastRisk) : null;
        toneTokens = decision && decision.ok ? decision : null;
        $('adaptNote').textContent = toneTokens && toneTokens.tone === 'dark' ?
          L.Get('appear.adaptDark') : L.Get('appear.adaptLight');
        $('adaptNote').dataset.tone = toneTokens && toneTokens.tone === 'dark' ? 'teal' : 'green';
      } else {
        document.body.classList.remove('wp');
        document.body.removeAttribute('data-tone-scheme');
        main.style.backgroundImage = '';
        prev.style.backgroundImage = '';
        prev.classList.remove('has');
        prev.innerHTML = '<span data-uid="appear.noWallpaper">' + L.Get('appear.noWallpaper') + '</span>';
        toneTokens = null;
      }
      applyTheme(st, true);
    } catch (_) {}
  }
  function syncScrim() {
    const root = document.documentElement.style;
    const base = toneTokens ? toneTokens.scrim : 0;
    const bias = (state.settings && state.settings.scrim != null ? state.settings.scrim : 0.12) - 0.12;
    if (document.body.classList.contains('wp') && toneTokens) {
      const lo = toneTokens.tone === 'dark' ? 0.32 : 0.18;
      const hi = toneTokens.tone === 'dark' ? 0.62 : 0.48;
      root.setProperty('--scrim-alpha', String(clamp(base + bias, lo, hi)));
      root.setProperty('--scrim-color', toneTokens.scrimColor);
      root.setProperty('--glow', toneTokens.glow);
      document.body.dataset.toneScheme = toneTokens.tone;
    } else {
      root.setProperty('--scrim-alpha', '0');
      root.setProperty('--glow', 'none');
    }
  }
  function applyTheme(st, force) {
    if (!st) return;
    if (lastWpVersion !== st.wallpaperVersion) loadWallpaper(st);
    if (!themeBusy || force) {
      const t = toneTokens;
      const root = document.documentElement.style;
      if (t && document.body.classList.contains('wp')) {
        root.setProperty('--ink', t.ink);
        root.setProperty('--ink-2', t.ink2);
        root.setProperty('--muted', t.muted);
        root.setProperty('--accent-text', t.accentText);
        root.setProperty('--popup-bg', t.popupBg);
        root.setProperty('--surface', t.surface);
        root.setProperty('--border', t.border);
        root.setProperty('--accent', t.tone === 'dark' ? '#34D399' : '#10B981');
      } else {
        root.setProperty('--ink', st.ink || '#171A22');
        root.setProperty('--ink-2', '#4B5261');
        root.setProperty('--muted', '#6E7687');
        root.setProperty('--accent-text', '#047857');
        root.setProperty('--popup-bg', 'rgba(255,255,255,0.98)');
        root.setProperty('--surface', 'rgba(255,255,255,0.56)');
        root.setProperty('--border', '#E9EDF3');
        root.setProperty('--accent', '#10B981');
      }
      const swatches = document.querySelectorAll('.swatch');
      swatches.forEach(x => x.classList.toggle('on', x.dataset.color.toLowerCase() ===
        String(st.ink || '').toLowerCase()));
      $('inColor').value = st.ink || '#171A22';
      $('inkPreview').textContent = st.ink || '#171A22';
      $('inScrim').value = Math.round((st.scrim == null ? 0.12 : st.scrim) * 100);
      $('scrimVal').textContent = Math.round((st.scrim == null ? 0.12 : st.scrim) * 100) + '%';
    }
    syncScrim();
  }

  /* ---------------- 外观与语言控件 ---------------- */
  (function buildSwatches() {
    const host = $('swatches');
    PRESETS.forEach(c => {
      const b = document.createElement('button');
      b.className = 'swatch'; b.dataset.color = c; b.style.background = c; b.title = c;
      b.onclick = async () => {
        try {
          const r = await api().set_theme('ink', c);
          toast(r.msg, !r.ok);
          if (r.ok && r.settings) { state.settings = r.settings; applyTheme(state.settings, true); }
        } catch (_) { toast(L.Get('err.startFailed'), true); }
      };
      host.appendChild(b);
    });
  })();
  $('segLang').querySelectorAll('button').forEach(b => {
    b.onclick = async () => {
      try {
        const r = await api().set_language(b.dataset.lang);
        if (r.ok && r.strings) { S = r.strings; applyLocale(); }
        toast(r.msg, !r.ok);
      } catch (_) { toast(L.Get('err.startFailed'), true); }
    };
  });
  $('btnWpPick').onclick = async () => {
    try {
      const r = await api().choose_wallpaper();
      toast(r.msg, !r.ok);
      if (r.ok && r.settings) { state.settings = r.settings; applyTheme(state.settings, true); }
    } catch (_) { toast(L.Get('msg.noFileDialog'), true); }
  };
  $('btnWpReset').onclick = async () => {
    try {
      const r = await api().reset_wallpaper();
      toast(r.msg, !r.ok);
      if (r.ok && r.settings) { state.settings = r.settings; applyTheme(state.settings, true); }
    } catch (_) { toast(L.Get('err.startFailed'), true); }
  };
  $('inScrim').addEventListener('input', () => {
    themeBusy = true;
    const v = $('inScrim').value / 100;
    $('scrimVal').textContent = $('inScrim').value + '%';
    document.documentElement.style.setProperty('--scrim-alpha', String(v));
  });
  $('inScrim').addEventListener('change', async () => {
    try {
      const r = await api().set_theme('scrim', $('inScrim').value / 100);
      if (r.ok && r.settings) state.settings = r.settings;
    } catch (_) {}
    themeBusy = false;
    syncScrim();
  });
  $('inColor').addEventListener('input', () => {
    themeBusy = true;
    const v = $('inColor').value;
    $('inkPreview').textContent = v;
    document.documentElement.style.setProperty('--ink', v);
  });
  $('inColor').addEventListener('change', async () => {
    try {
      const r = await api().set_theme('ink', $('inColor').value);
      toast(r.msg, !r.ok);
      if (r.ok && r.settings) state.settings = r.settings;
    } catch (_) {}
    themeBusy = false;
    applyTheme(state.settings, true);
  });

  /* ---------------- 运行与操作 ---------------- */
  $('btnClear').onclick = async () => {
    try { const r = await api().cancel_all(); toast(r.msg, !r.ok); }
    catch (_) { toast(L.Get('err.startFailed'), true); }
    refresh();
  };
  $('btnAbort').onclick = async () => {
    try { const r = await api().abort_shutdown(); toast(r.msg, !r.ok); }
    catch (_) { toast(L.Get('msg.abortFailed'), true); }
    refresh();
  };
  $('swAuto').onclick = async () => {
    try { const r = await api().set_autostart(!state.autostart); toast(r.msg, !r.ok); }
    catch (_) { toast(L.Get('err.autostartFailed'), true); }
    refresh();
  };
  $('selGrace').onchange = async () => {
    try { const r = await api().set_grace($('selGrace').value); toast(r.msg, !r.ok); }
    catch (_) { toast(L.Get('err.startFailed'), true); }
  };
  $('btnExit').onclick = async () => {
    try { await api().exit_app(); } catch (_) {}
  };

  /* ---------------- 轮询与后端事件 ---------------- */
  function schedulePoll() {
    clearInterval(refreshTimer);
    refreshTimer = setInterval(refresh, visible ? 1000 : 4000);
  }
  async function refresh() {
    try {
      const s = await api().get_state();
      if (!s || s.ok === false) return;
      if (s.language !== state.language) {
        const loc = await api().get_locale();
        if (loc && loc.strings) S = loc.strings;
      }
      if (s.signature === state.signature && state.signature) {
        // 签名未变：只更新即时刷新时间与倒计时数字，不重建任何列表或槽位。
        $('refreshNote').textContent = L.Fmt('status.lastRefresh', { time: s.lastRefreshText || '--:--:--' });
        renderWarn(s);
        if (s.notice && s.notice.ts > lastNoticeTs) {
          lastNoticeTs = s.notice.ts;
          toast(s.notice.text, s.notice.kind === 'err');
          renderNotice();
        }
        tickRemaining();
        return;
      }
      renderState(s);
      tickRemaining();
    } catch (_) {}
  }
  window.__ptRefresh = function () { refresh(); };
  document.addEventListener('visibilitychange', () => {
    visible = document.visibilityState === 'visible';
    try { api().set_visible(visible); } catch (_) {}
    schedulePoll();
    if (visible) refresh();
  });
  window.addEventListener('resize', () => {
    if (view === 'schedule' || view === 'status') syncScrim();
  });

  async function boot() {
    try {
      const loc = await api().get_locale();
      S = loc.strings || {};
    } catch (_) {}
    buildActs();
    applyLocale();
    syncRel(); syncAbs();
    await refresh();
    schedulePoll();
    setInterval(tickRemaining, 1000);
    try {
      const sc = await api().get_desktop_shortcut();
      $('shortcutLine').textContent = sc.ok ? L.Fmt('help.shortcutDesktop', { path: sc.path }) :
        L.Get('help.shortcutNone');
      const pj = await api().get_project_url();
      $('projectLine').textContent = pj.ok ? L.Fmt('help.project', { url: pj.url }) :
        L.Get('help.projectNone');
    } catch (_) {}
  }
  if (window.pywebview && window.pywebview.api) boot();
  else window.addEventListener('pywebviewready', boot);
})();
