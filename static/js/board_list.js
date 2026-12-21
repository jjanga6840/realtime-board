/* 📋 실시간 협업 보드 — 보드 목록 / 새 보드 만들기 (/board) */
(() => {
  'use strict';

  const BOOT = window.__BOOT__ || {};
  const LAYOUTS = BOOT.layouts || [];
  const THEMES = BOOT.themes || [];
  const $ = (id) => document.getElementById(id);

  let selLayout = 'wall';
  let selTheme = 'sunrise';
  let creating = false;
  let toastTimer = null;

  function h(tag, opts = {}, ...children) {
    const el = document.createElement(tag);
    if (opts.class) el.className = opts.class;
    if (opts.text != null) el.textContent = opts.text;
    if (opts.attrs) {
      for (const [k, v] of Object.entries(opts.attrs)) {
        if (v === false || v == null) continue;
        el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    if (opts.dataset) for (const [k, v] of Object.entries(opts.dataset)) el.dataset[k] = v;
    if (opts.style) for (const [k, v] of Object.entries(opts.style)) el.style.setProperty(k, v);
    if (opts.on) for (const [k, v] of Object.entries(opts.on)) el.addEventListener(k, v);
    for (const c of children.flat()) {
      if (c == null || c === false) continue;
      el.append(c.nodeType ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  function toast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
  }

  function layoutMeta(id) {
    return LAYOUTS.find((l) => l.id === id) || { emoji: '🧱', label: '담벼락' };
  }

  function dateLabel(ms) {
    const d = new Date(ms);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}. ${d.getMonth() + 1}. ${d.getDate()}.`;
  }

  /* ------------------------------------------------------------ 픽커 */
  function renderPickers() {
    const lp = $('layoutPick');
    lp.innerHTML = '';
    LAYOUTS.forEach((l) => {
      const active = l.id === selLayout;
      const btn = h('button', {
        class: 'pick-card' + (active ? ' active' : ''),
        attrs: { type: 'button', role: 'radio', 'aria-checked': active ? 'true' : 'false', 'data-layout': l.id },
        on: { click: () => { selLayout = l.id; renderPickers(); } },
      },
      h('span', { class: 'pick-emoji', text: l.emoji }),
      h('span', { class: 'pick-text' }, h('b', { text: l.label }), h('small', { text: l.desc })));
      lp.appendChild(btn);
    });

    const tp = $('themePick');
    tp.innerHTML = '';
    THEMES.forEach((t) => {
      const active = t.id === selTheme;
      const btn = h('button', {
        class: 'theme-dot' + (active ? ' active' : ''),
        attrs: { type: 'button', role: 'radio', 'aria-checked': active ? 'true' : 'false', 'data-theme': t.id, title: t.label + ' 테마' },
        style: { '--sw': t.swatch },
        on: { click: () => { selTheme = t.id; renderPickers(); } },
      }, h('span', { class: 'sw' }), h('span', { text: `${t.emoji} ${t.label}` }));
      tp.appendChild(btn);
    });
  }

  /* ------------------------------------------------------------ 목록 */
  async function loadBoards() {
    const grid = $('boardGrid');
    try {
      const res = await fetch('/board/api/boards', { cache: 'no-store' });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error((data && data.message) || '보드 목록을 불러오지 못했어요');
      renderBoards(data.boards || []);
    } catch (err) {
      grid.innerHTML = '';
      grid.appendChild(h('div', { class: 'empty-state', text: '보드 목록을 불러오지 못했어요. 잠시 후 새로고침해 주세요.' }));
    }
  }

  function renderBoards(boards) {
    $('boardCount').textContent = String(boards.length);
    const grid = $('boardGrid');
    grid.innerHTML = '';
    if (!boards.length) {
      grid.appendChild(h('div', { class: 'empty-state', text: '아직 만든 보드가 없어요. 위에서 첫 보드를 만들어 보세요! ✨' }));
      return;
    }
    boards.forEach((b) => {
      const lm = layoutMeta(b.layout);
      const card = h('a', { class: 'board-card', attrs: { href: `/board/${encodeURIComponent(b.id)}` } },
        h('div', { class: `bc-band band-${b.theme || 'sunrise'}` },
          h('span', { class: 'bc-layout', text: `${lm.emoji} ${lm.label}` }),
          b.locked ? h('span', { class: 'bc-lock', text: '🔒 작성 잠금' }) : null),
        h('div', { class: 'bc-body' },
          h('div', { class: 'bc-title', text: b.title }),
          h('div', { class: 'bc-desc', text: b.desc || '설명 없음' }),
          h('div', { class: 'bc-meta' },
            h('span', { class: 'bc-chip', text: `📝 글 ${b.postCount || 0}개` }),
            h('span', { class: 'bc-chip', text: dateLabel(b.createdAt) }),
            h('span', { class: 'bc-open', text: '열기 →' }))));
      grid.appendChild(card);
    });
  }

  /* ------------------------------------------------------------ 만들기 */
  function showCreateError(msg) {
    const el = $('createError');
    if (!msg) { el.classList.add('hidden'); el.textContent = ''; return; }
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  async function onCreateSubmit(ev) {
    ev.preventDefault();
    if (creating) return;
    showCreateError('');
    const title = $('fTitle').value.trim();
    const desc = $('fDesc').value.trim();
    const pin = $('fPin').value.trim();
    if (!title) { showCreateError('보드 제목을 입력해 주세요.'); $('fTitle').focus(); return; }
    if (!/^\d{4,8}$/.test(pin)) { showCreateError('호스트 PIN은 숫자 4~8자리로 정해 주세요.'); $('fPin').focus(); return; }
    creating = true;
    const btn = $('createSubmit');
    btn.disabled = true;
    btn.textContent = '만드는 중…';
    try {
      const res = await fetch('/board/api/boards', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title, desc, layout: selLayout, theme: selTheme, pin }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data || !data.ok) throw new Error((data && data.message) || '보드를 만들지 못했어요');
      window.location.href = data.url || `/board/${data.id}`;
    } catch (err) {
      showCreateError(err.message || '보드를 만들지 못했어요');
      btn.disabled = false;
      btn.textContent = '보드 만들기 →';
      creating = false;
    }
  }

  function init() {
    renderPickers();
    $('createForm').addEventListener('submit', onCreateSubmit);
    $('refreshBoards').addEventListener('click', loadBoards);
    $('pinEye').addEventListener('click', () => {
      const inp = $('fPin');
      const show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      $('pinEye').textContent = show ? '🙈 숨기기' : '👁 보기';
    });
    $('fPin').addEventListener('input', () => {
      $('fPin').value = $('fPin').value.replace(/[^0-9]/g, '').slice(0, 8);
    });
    loadBoards();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
