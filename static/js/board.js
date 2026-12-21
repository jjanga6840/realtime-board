/* 📋 자체 실시간 협업 보드 — 보드 화면 (/board/<board_id>) */
(() => {
  'use strict';

  const BOOT = window.__BOOT__ || {};
  const BOARD_ID = String(BOOT.boardId || '');
  const API = `/board/api/boards/${encodeURIComponent(BOARD_ID)}`;
  const LAYOUTS = BOOT.layouts || [];
  const THEMES = BOOT.themes || [];
  const REACTIONS = BOOT.reactions || [
    { id: 'heart', emoji: '❤️', label: '하트' },
    { id: 'like', emoji: '👍', label: '좋아요' },
    { id: 'clap', emoji: '👏', label: '박수' },
    { id: 'party', emoji: '🎉', label: '축하' },
  ];
  const CARD_COLORS = BOOT.cardColors || ['yellow', 'pink', 'mint', 'sky', 'lavender', 'orange'];
  const COLOR_HEX = { yellow: '#ffe98a', pink: '#ffc4dc', mint: '#b7efd5', sky: '#b9e2ff', lavender: '#d7cbff', orange: '#ffd0a3' };
  const LIMITS = Object.assign({ text: 500, author: 20, comment: 200, imageBytes: 1572864 }, BOOT.limits || {});
  const SHARE_URL = BOOT.shareUrl || `${location.origin}/board/${BOARD_ID}`;
  const $ = (id) => document.getElementById(id);

  const TOKEN_KEY = 'qrr_board_token';
  const NAME_KEY = 'qrr_board_name';
  const PIN_KEY = `qrr_board_pin_${BOARD_ID}`;

  /* --------------------------------------------------------------- 토큰/상태 */
  function randToken() {
    const a = new Uint8Array(16);
    if (window.crypto && crypto.getRandomValues) crypto.getRandomValues(a);
    else for (let i = 0; i < a.length; i++) a[i] = Math.floor(Math.random() * 256);
    return Array.from(a, (b) => b.toString(16).padStart(2, '0')).join('');
  }
  let token = '';
  try { token = localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { /* 저장소 막힘 */ }
  if (!token) {
    token = randToken();
    try { localStorage.setItem(TOKEN_KEY, token); } catch (e) { /* 무시 */ }
  }

  let pin = '';
  try { pin = sessionStorage.getItem(PIN_KEY) || ''; } catch (e) { /* 무시 */ }

  let meta = null;
  let posts = [];
  let host = false;
  let readerKey = '';
  let online = 1;
  let isDeleted = false;
  let joinedOnce = false;

  const openComments = new Set();
  const commentDrafts = new Map();
  const animateIds = new Set();
  const seenIds = new Set();

  // 작성 모달 상태
  let composerMode = 'create';
  let editingPostId = null;
  let composerColor = 'yellow';
  let composerImage = null; // { dataUrl, w, h, bytes }
  let composerBusy = false;
  let settingsTheme = 'sunrise';
  let confirmCallback = null;
  let toastTimer = null;

  /* --------------------------------------------------------------- DOM 헬퍼 */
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
    return LAYOUTS.find((l) => l.id === id) || { id, emoji: '🧱', label: id };
  }

  function relTime(ms, now) {
    now = now || Date.now();
    const diff = Math.max(0, now - ms);
    if (diff < 45 * 1000) return '방금 전';
    if (diff < 60 * 60 * 1000) return `${Math.max(1, Math.round(diff / 60000))}분 전`;
    if (diff < 24 * 3600 * 1000) return `${Math.round(diff / 3600000)}시간 전`;
    if (diff < 7 * 24 * 3600 * 1000) return `${Math.round(diff / 86400000)}일 전`;
    const d = new Date(ms);
    const p = (n) => String(n).padStart(2, '0');
    const sameYear = d.getFullYear() === new Date(now).getFullYear();
    return `${sameYear ? '' : d.getFullYear() + '. '}${d.getMonth() + 1}월 ${d.getDate()}일 ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function fullTime(ms) {
    const d = new Date(ms);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}.${p(d.getMonth() + 1)}.${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function hueOf(str) {
    let v = 0;
    for (let i = 0; i < str.length; i++) v = (v * 31 + str.charCodeAt(i)) >>> 0;
    return v % 360;
  }

  function storedName() {
    try { return (localStorage.getItem(NAME_KEY) || '').trim(); } catch (e) { return ''; }
  }
  function rememberName(name) {
    try { if (name) localStorage.setItem(NAME_KEY, name); } catch (e) { /* 무시 */ }
  }

  function normalizePost(p) {
    const out = Object.assign({}, p);
    out.reactions = Object.assign({ heart: 0, like: 0, clap: 0, party: 0 }, p.reactions || {});
    out.myReactions = Array.isArray(p.myReactions) ? p.myReactions.slice() : [];
    out.comments = Array.isArray(p.comments) ? p.comments.slice() : [];
    out.commentCount = typeof p.commentCount === 'number' ? p.commentCount : out.comments.length;
    out.text = out.text || '';
    out.author = out.author || '익명';
    out.color = out.color || 'yellow';
    out.section = out.section || '';
    return out;
  }

  /* --------------------------------------------------------------- API */
  async function api(path, opts = {}) {
    const method = opts.method || (opts.body !== undefined ? 'POST' : 'GET');
    const init = { method, cache: 'no-store' };
    if (opts.body !== undefined) {
      init.headers = { 'Content-Type': 'application/json' };
      init.body = JSON.stringify(opts.body);
    }
    const res = await fetch(API + path, init);
    let data = null;
    try { data = await res.json(); } catch (e) { /* JSON 아님 */ }
    if (!res.ok || !data || data.ok === false) {
      const err = new Error((data && data.message) || '요청을 처리하지 못했어요');
      err.code = data && data.error;
      err.status = res.status;
      throw err;
    }
    return data;
  }

  /* --------------------------------------------------------------- 모달 공통 */
  const modalEls = ['composerModal', 'qrModal', 'pinModal', 'settingsModal', 'confirmModal'];
  function openModal(el) {
    if (!el) return;
    el.classList.remove('hidden');
    document.body.classList.add('modal-open');
  }
  function closeModal(el) {
    if (!el) return;
    el.classList.add('hidden');
    syncModalOpen();
  }
  function syncModalOpen() {
    const anyOpen = modalEls.some((id) => !$(id).classList.contains('hidden')) || !$('lightbox').classList.contains('hidden');
    document.body.classList.toggle('modal-open', anyOpen);
  }
  function closeTopModal() {
    if (!$('lightbox').classList.contains('hidden')) { closeModal($('lightbox')); return true; }
    for (const id of ['confirmModal', 'settingsModal', 'pinModal', 'composerModal', 'qrModal']) {
      const el = $(id);
      if (!el.classList.contains('hidden')) {
        if (id === 'confirmModal') confirmCallback = null;
        closeModal(el);
        return true;
      }
    }
    return false;
  }

  function openConfirm({ emoji = '🗑', title, desc, okLabel = '삭제', onOk }) {
    $('confirmEmoji').textContent = emoji;
    $('confirmTitle').textContent = title || '삭제할까요?';
    $('confirmDesc').textContent = desc || '';
    $('confirmOk').textContent = okLabel;
    confirmCallback = onOk || null;
    openModal($('confirmModal'));
    $('confirmOk').focus();
  }

  /* --------------------------------------------------------------- 소켓 */
  const socket = io({
    transports: ['polling', 'websocket'],
    reconnection: true,
    reconnectionDelay: 500,
    reconnectionDelayMax: 4000,
    timeout: 10000,
  });

  socket.on('connect', () => {
    $('reconnectBar').classList.add('hidden');
    joinBoard();
  });
  socket.on('disconnect', () => { $('reconnectBar').classList.remove('hidden'); });
  socket.on('connect_error', () => { $('reconnectBar').classList.remove('hidden'); });

  function joinBoard(extraPin) {
    if (isDeleted) return;
    const usePin = extraPin !== undefined ? extraPin : pin;
    socket.emit('board:join', { boardId: BOARD_ID, token, pin: usePin || '' }, (res) => {
      if (!res) return;
      if (!res.ok) { toast(res.message || '보드를 불러오지 못했어요'); return; }
      if (usePin && !res.host && extraPin === undefined) {
        // 저장해 둔 PIN 이 더 이상 맞지 않음
        if (host) toast('호스트 PIN이 바뀌어 호스트 모드가 해제되었어요');
        pin = '';
        try { sessionStorage.removeItem(PIN_KEY); } catch (e) { /* 무시 */ }
      }
      joinedOnce = true;
      applySnapshot(res.board);
    });
  }

  function postById(id) { return posts.find((p) => p.id === id); }

  function upsertPost(raw, actorKey) {
    if (!raw || !raw.id) return false;
    const p = normalizePost(raw);
    if (actorKey && readerKey && actorKey === readerKey) {
      p.mine = true; p.canEdit = true; p.canDelete = true;
    }
    const idx = posts.findIndex((x) => x.id === p.id);
    if (idx >= 0) {
      const cur = posts[idx];
      const merged = Object.assign({}, cur, p);
      merged.mine = cur.mine || p.mine;
      merged.canEdit = cur.canEdit || p.canEdit;
      merged.canDelete = cur.canDelete || p.canDelete;
      if (!(p.myReactions && p.myReactions.length)) merged.myReactions = cur.myReactions || [];
      if ((!p.comments || !p.comments.length) && cur.comments && cur.comments.length) merged.comments = cur.comments;
      merged.commentCount = p.commentCount != null ? p.commentCount : (merged.comments || []).length;
      merged.reactions = Object.assign({}, cur.reactions, p.reactions);
      posts[idx] = merged;
      return false;
    }
    posts.push(p);
    seenIds.add(p.id);
    return true;
  }

  socket.on('board:post', (d) => {
    if (!d || d.boardId !== BOARD_ID || !d.post) return;
    const isNew = !postById(d.post.id);
    const wasPending = host && posts.some((x) => x.id === d.post.id && !x.approved);
    const own = !!(d.actorKey && readerKey && d.actorKey === readerKey);
    upsertPost(d.post, d.actorKey);
    if (isNew && !own) {
      animateIds.add(d.post.id);
      toast(`${d.post.author || '익명'} 님이 새 글을 남겼어요`);
    }
    if (wasPending) toast('✅ 글을 승인했어요');
    renderPosts();
  });

  socket.on('board:pending', (d) => {
    if (!d || d.boardId !== BOARD_ID || !d.post) return;
    const isNew = !postById(d.post.id);
    upsertPost(d.post, d.actorKey > 0 ? d.actorKey : -1);
    if (isNew) toast('⏳ 새 글이 승인을 기다리고 있어요');
    renderPosts();
  });

  socket.on('board:post_updated', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    const p = postById(d.postId);
    if (!p) return;
    p.text = d.text != null ? d.text : p.text;
    p.color = d.color || p.color;
    p.section = d.section != null ? d.section : p.section;
    p.updatedAt = d.updatedAt || p.updatedAt;
    if (d.post && d.post.comments) {
      const keep = p.comments.map((c) => c);
      p.comments = d.post.comments.map((c) => {
        const old = keep.find((x) => x.id === c.id);
        return old ? Object.assign({}, c, { mine: old.mine, canDelete: old.canDelete }) : normalizeComment(c);
      });
      p.commentCount = p.comments.length;
    }
    if (meta && meta.layout === 'columns') renderPosts(); else rerenderPost(d.postId);
  });

  socket.on('board:post_pinned', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    const p = postById(d.postId);
    if (!p) return;
    p.pinned = !!d.pinned;
    renderPosts();
    toast(p.pinned ? '📌 글을 고정했어요' : '고정을 해제했어요');
  });

  socket.on('board:post_deleted', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    const had = postById(d.postId);
    posts = posts.filter((p) => p.id !== d.postId);
    openComments.delete(d.postId);
    commentDrafts.delete(d.postId);
    if (had) toast('🗑 글이 삭제되었어요');
    renderPosts();
  });

  socket.on('board:reaction', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    const p = postById(d.postId);
    if (!p) return;
    p.reactions = Object.assign({}, p.reactions, d.reactions || {});
    if (d.reactorKey && readerKey && d.reactorKey === readerKey) {
      const set = new Set(p.myReactions || []);
      if (d.action === 'added') set.add(d.reaction); else set.delete(d.reaction);
      p.myReactions = Array.from(set);
    }
    rerenderPost(d.postId);
  });

  function normalizeComment(c) {
    return {
      id: c.id, text: c.text || '', author: c.author || '익명', createdAt: c.createdAt || Date.now(),
      mine: !!c.mine, canDelete: !!c.canDelete,
    };
  }

  socket.on('board:comment', (d) => {
    if (!d || d.boardId !== BOARD_ID || !d.comment) return;
    const p = postById(d.postId);
    if (!p) return;
    openComments.add(p.id);
    const existing = p.comments.find((c) => c.id === d.comment.id);
    if (!existing) {
      const c = normalizeComment(d.comment);
      if (d.actorKey && readerKey && d.actorKey === readerKey) { c.mine = true; c.canDelete = true; }
      p.comments.push(c);
    }
    p.commentCount = typeof d.commentCount === 'number' ? d.commentCount : p.comments.length;
    rerenderPost(p.id);
  });

  socket.on('board:comment_deleted', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    const p = postById(d.postId);
    if (!p) return;
    p.comments = p.comments.filter((c) => c.id !== d.commentId);
    p.commentCount = typeof d.commentCount === 'number' ? d.commentCount : p.comments.length;
    rerenderPost(p.id);
  });

  socket.on('board:settings', (d) => {
    if (!d || d.id !== BOARD_ID || !meta) return;
    const prev = Object.assign({}, meta);
    applyMeta(d);
    if (prev.layout !== meta.layout) {
      toast(`레이아웃이 '${layoutMeta(meta.layout).label}'(으)로 바뀌었어요`);
      try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { /* 무시 */ }
    }
    if (prev.locked !== meta.locked) toast(meta.locked ? '🔒 작성이 잠겼어요' : '🔓 다시 글을 쓸 수 있어요');
    if (prev.approval !== meta.approval) toast(meta.approval ? '✅ 승인 모드가 켜졌어요' : '승인 모드가 꺼졌어요');
    if (prev.theme !== meta.theme) toast(`배경 테마가 '${(THEMES.find((t) => t.id === meta.theme) || {}).label || meta.theme}'(으)로 바뀌었어요`);
    if (prev.title !== meta.title || prev.desc !== meta.desc) { /* 제목/설명 변경은 조용히 반영 */ }
    renderAll();
  });

  socket.on('board:cleared', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    posts = [];
    openComments.clear();
    commentDrafts.clear();
    renderPosts();
    toast('🧹 보드가 초기화되었어요');
  });

  socket.on('board:deleted', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    isDeleted = true;
    $('deletedOverlay').classList.remove('hidden');
    document.body.classList.add('modal-open');
  });

  socket.on('board:presence', (d) => {
    if (!d || d.boardId !== BOARD_ID) return;
    online = d.count || 1;
    renderOnline();
  });

  /* --------------------------------------------------------------- 스냅샷/메타 */
  const META_KEYS = ['id', 'title', 'desc', 'layout', 'theme', 'columns', 'locked', 'approval', 'createdAt', 'updatedAt'];
  function applyMeta(src) {
    if (!src || !meta) return;
    for (const k of META_KEYS) if (k in src) meta[k] = src[k];
    if (!Array.isArray(meta.columns)) meta.columns = [];
  }

  function applySnapshot(board) {
    if (!board) return;
    meta = {
      id: board.id || BOARD_ID,
      title: board.title || '보드',
      desc: board.desc || '',
      layout: ['wall', 'columns', 'timeline'].includes(board.layout) ? board.layout : 'wall',
      theme: board.theme || 'sunrise',
      columns: Array.isArray(board.columns) ? board.columns.slice() : [],
      locked: !!board.locked,
      approval: !!board.approval,
      createdAt: board.createdAt || Date.now(),
      updatedAt: board.updatedAt || Date.now(),
    };
    posts = Array.isArray(board.posts) ? board.posts.map(normalizePost) : [];
    host = !!board.host;
    readerKey = board.readerKey || readerKey || '';
    online = board.online || online || 1;
    posts.forEach((p) => seenIds.add(p.id));
    renderAll();
  }

  async function initialFetch() {
    try {
      const d = await api('?token=' + encodeURIComponent(token));
      if (!meta && d && d.board) applySnapshot(d.board);
    } catch (err) {
      if (err && err.status === 404) {
        isDeleted = true;
        $('deletedOverlay').classList.remove('hidden');
      }
    }
  }

  /* --------------------------------------------------------------- 렌더 */
  function applyTheme() {
    const theme = meta && THEMES.some((t) => t.id === meta.theme) ? meta.theme : 'sunrise';
    document.body.dataset.theme = theme;
    document.title = `${meta ? meta.title : '보드'} — 실시간 협업 보드`;
  }

  function renderOnline() {
    const el = $('onlineCount');
    if (el) el.textContent = String(online || 1);
  }

  function renderHeader() {
    if (!meta) return;
    $('boardTitle').textContent = meta.title || '보드';
    const descEl = $('boardDesc');
    if (meta.desc) { descEl.textContent = meta.desc; descEl.classList.remove('hidden'); }
    else { descEl.textContent = ''; descEl.classList.add('hidden'); }
    $('lockBadge').classList.toggle('hidden', !meta.locked);
    $('approvalBadge').classList.toggle('hidden', !meta.approval);
    const hb = $('btnHostMode');
    hb.classList.toggle('active', host);
    const lbl = hb.querySelector('.lbl');
    if (lbl) lbl.textContent = host ? '호스트 모드 켜짐' : '호스트 모드';
    const locked = !!meta.locked;
    const add = $('btnAdd');
    const addLbl = add.querySelector('.lbl');
    if (addLbl) addLbl.textContent = locked ? '작성 잠금 중' : '글 남기기';
    add.classList.toggle('locked', locked);
    add.setAttribute('title', locked ? '호스트가 작성을 잠가 두었어요' : '새 글 남기기');
    const fab = $('fabAdd');
    fab.textContent = locked ? '🔒' : '＋';
    fab.classList.toggle('locked', locked);
    fab.setAttribute('aria-label', locked ? '지금은 작성이 잠겨 있어요' : '새 글 남기기');
  }

  function renderHostBar() {
    const bar = $('hostBar');
    if (!bar) return;
    bar.classList.toggle('hidden', !host);
    document.body.classList.toggle('is-host', !!host);
    if (!host || !meta) return;
    const seg = $('layoutSeg');
    seg.innerHTML = '';
    LAYOUTS.forEach((l) => {
      const active = meta.layout === l.id;
      seg.appendChild(h('button', {
        class: 'seg-btn' + (active ? ' active' : ''),
        attrs: { type: 'button', title: l.desc, 'aria-pressed': active ? 'true' : 'false', 'data-layout': l.id },
        text: `${l.emoji} ${l.label}`,
        on: { click: () => changeLayout(l.id) },
      }));
    });
    $('btnLock').textContent = meta.locked ? '🔓 잠금 해제' : '🔒 작성 잠금';
    $('btnLock').classList.toggle('active', !!meta.locked);
    $('btnApproval').textContent = meta.approval ? '✅ 승인 모드 ON' : '✅ 승인 모드 OFF';
    $('btnApproval').classList.toggle('active', !!meta.approval);
  }

  function renderPending() {
    const wrap = $('pendingWrap');
    const list = $('pendingList');
    const pending = posts.filter((p) => !p.approved);
    if (!host || !pending.length) {
      wrap.classList.add('hidden');
      list.innerHTML = '';
      return;
    }
    wrap.classList.remove('hidden');
    $('pendingCount').textContent = String(pending.length);
    list.innerHTML = '';
    pending.slice().sort((a, b) => a.createdAt - b.createdAt).forEach((p) => list.appendChild(buildCard(p)));
  }

  function sortFor(layout, list) {
    const pinFirst = (a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0);
    if (layout === 'timeline') return list.slice().sort((a, b) => pinFirst(a, b) || (a.createdAt - b.createdAt));
    return list.slice().sort((a, b) => pinFirst(a, b) || (b.createdAt - a.createdAt));
  }

  function makeCard(p) {
    const c = buildCard(p);
    if (animateIds.has(p.id)) { c.classList.add('anim-in'); animateIds.delete(p.id); }
    return c;
  }

  function estimateCardHeight(p, colW) {
    // 담벼락(메이슨리) 열 배분용 대략 높이 (정확한 픽셀이 아니라 균형 잡기용)
    let hgt = 108; // 헤더 + 푸터 + 여백
    const text = p.text || '';
    if (text) {
      const charsPerLine = Math.max(8, Math.floor((colW - 28) / 15));
      const lines = text.split('\n').reduce((acc, ln) => acc + Math.max(1, Math.ceil(ln.length / charsPerLine)), 0);
      hgt += lines * 23.5;
    }
    if (p.image) {
      const imgW = p.imageW || 1000;
      const imgH = p.imageH || 600;
      hgt += Math.min(420, Math.max(90, (colW - 20) * imgH / imgW)) + 16;
    }
    if (openComments.has(p.id)) {
      hgt += (p.comments ? p.comments.length : 0) * 62 + 56;
    }
    return hgt;
  }

  function renderWall(root, sorted) {
    const width = root.clientWidth || Math.max(300, window.innerWidth - 36);
    let n = Math.max(1, Math.min(5, Math.floor((width + 18) / (290 + 18))));
    if (window.innerWidth <= 720) n = 1;
    const gap = 18;
    const colW = (width - gap * (n - 1)) / n;
    const cols = Array.from({ length: n }, () => ({ hgt: 0, el: h('div', { class: 'wall-col' }) }));
    sorted.forEach((p) => {
      let best = cols[0];
      for (const c of cols) if (c.hgt < best.hgt) best = c;
      best.el.appendChild(makeCard(p));
      best.hgt += estimateCardHeight(p, colW) + gap;
    });
    cols.forEach((c) => root.appendChild(c.el));
  }

  function renderPosts() {
    if (!meta) return;
    renderPending();
    const root = $('postsRoot');
    const layout = ['wall', 'columns', 'timeline'].includes(meta.layout) ? meta.layout : 'wall';
    root.className = 'posts-root layout-' + layout;
    root.innerHTML = '';
    const approved = posts.filter((p) => p.approved);
    const sorted = sortFor(layout, approved);
    $('emptyState').classList.toggle('hidden', approved.length > 0);
    if (!approved.length) return;

    if (layout === 'wall') {
      renderWall(root, sorted);
      return;
    }
    if (layout === 'columns') {
      const cols = (meta.columns && meta.columns.length) ? meta.columns.slice() : ['글'];
      const hasExtra = sorted.some((p) => p.section && !cols.includes(p.section));
      const names = cols.concat(hasExtra ? ['기타'] : []);
      names.forEach((name) => {
        const items = sorted.filter((p) => {
          const sec = p.section && cols.includes(p.section) ? p.section : (p.section ? '기타' : cols[0]);
          return sec === name;
        });
        const body = h('div', { class: 'col-body' });
        if (!items.length) body.appendChild(h('div', { class: 'col-empty', text: '이 열에 첫 카드를 붙여 보세요' }));
        items.forEach((p) => body.appendChild(makeCard(p)));
        root.appendChild(h('section', { class: 'col-col', dataset: { col: name } },
          h('div', { class: 'col-head' },
            h('span', { class: 'col-bar' }),
            h('span', { class: 'col-name', text: name }),
            h('span', { class: 'col-count', text: String(items.length) })),
          body));
      });
      return;
    }
    sorted.forEach((p) => root.appendChild(makeCard(p)));
  }

  function rerenderPost(postId) {
    const p = postById(postId);
    const old = document.querySelector(`.note[data-post-id="${CSS.escape(postId)}"]`);
    if (!p || !old) { renderPosts(); return; }
    const active = document.activeElement;
    const wasCommentInput = !!(active && active.classList && active.classList.contains('comment-input') && old.contains(active));
    const selStart = wasCommentInput ? active.selectionStart : null;
    const fresh = buildCard(p);
    old.replaceWith(fresh);
    if (wasCommentInput) {
      const inp = fresh.querySelector('.comment-input');
      if (inp) {
        inp.focus();
        try { inp.setSelectionRange(selStart, selStart); } catch (e) { /* 무시 */ }
      }
    }
  }

  function renderAll() {
    if (!meta) return;
    applyTheme();
    renderHeader();
    renderHostBar();
    renderPending();
    renderPosts();
    renderOnline();
  }

  /* --------------------------------------------------------------- 카드 */
  function buildCard(post) {
    const pending = !post.approved;
    const canEdit = host || !!post.canEdit;
    const canDelete = host || !!post.canDelete;
    const card = h('article', {
      class: 'note' + (pending ? ' pending' : ''),
      dataset: { postId: post.id, color: post.color || 'yellow' },
    });

    if (post.pinned) card.appendChild(h('div', { class: 'note-pin', text: '📌 고정' }));

    const tools = h('div', { class: 'note-tools' });
    if (pending) {
      if (host) {
        tools.appendChild(h('button', {
          class: 'tool-btn approve', text: '✅ 승인',
          attrs: { type: 'button', title: '승인하고 공개', 'aria-label': '승인' },
          on: { click: () => approvePost(post) },
        }));
        tools.appendChild(h('button', {
          class: 'tool-btn del', text: '🗑',
          attrs: { type: 'button', title: '거절 · 삭제', 'aria-label': '거절 · 삭제' },
          on: { click: () => askDeletePost(post) },
        }));
      }
    } else {
      if (host) {
        tools.appendChild(h('button', {
          class: 'tool-btn' + (post.pinned ? ' on' : ''), text: post.pinned ? '📌' : '📍',
          attrs: { type: 'button', title: post.pinned ? '고정 해제' : '고정', 'aria-label': post.pinned ? '고정 해제' : '고정', 'aria-pressed': post.pinned ? 'true' : 'false' },
          on: { click: () => togglePin(post) },
        }));
      }
      if (canEdit) {
        tools.appendChild(h('button', {
          class: 'tool-btn', text: '✏️',
          attrs: { type: 'button', title: '수정', 'aria-label': '수정' },
          on: { click: () => openComposer('edit', post) },
        }));
      }
      if (canDelete) {
        tools.appendChild(h('button', {
          class: 'tool-btn del', text: '🗑',
          attrs: { type: 'button', title: '삭제', 'aria-label': '삭제' },
          on: { click: () => askDeletePost(post) },
        }));
      }
    }

    const author = post.author || '익명';
    const head = h('header', { class: 'note-head' },
      h('span', { class: 'note-avatar', text: Array.from(author)[0] || '?', style: { '--av-h': String(hueOf(author)) } }),
      h('div', { class: 'note-meta' },
        h('span', { class: 'note-author', text: author }),
        h('span', { class: 'note-time', text: relTime(post.createdAt), attrs: { title: fullTime(post.createdAt), 'data-ts': String(post.createdAt) } })),
      (post.section && meta.columns && meta.columns.length > 1) ? h('span', { class: 'note-section', text: post.section }) : null,
      tools);
    card.appendChild(head);

    if (post.text) card.appendChild(h('div', { class: 'note-text', text: post.text }));

    if (post.image) {
      const img = h('img', { attrs: { src: post.image, alt: `${author} 님이 올린 사진`, loading: 'lazy' } });
      img.addEventListener('click', () => openLightbox(post.image));
      card.appendChild(h('div', { class: 'note-img' }, img));
    }

    if (!pending) {
      const foot = h('footer', { class: 'note-foot' });
      const rbar = h('div', { class: 'reactions' });
      const my = post.myReactions || [];
      const reacts = post.reactions || {};
      REACTIONS.forEach((r) => {
        const count = reacts[r.id] || 0;
        const active = my.includes(r.id);
        rbar.appendChild(h('button', {
          class: 'react-btn' + (active ? ' active' : '') + (count === 0 ? ' zero' : ''),
          attrs: { type: 'button', title: r.label, 'aria-label': `${r.label} ${count}개`, 'aria-pressed': active ? 'true' : 'false', 'data-reaction': r.id },
          on: { click: () => toggleReaction(post, r.id) },
        },
        h('span', { class: 'react-emoji', text: r.emoji }),
        count > 0 ? h('span', { class: 'react-count', text: String(count) }) : null));
      });
      foot.appendChild(rbar);
      const open = openComments.has(post.id);
      foot.appendChild(h('button', {
        class: 'comment-toggle' + (open ? ' open' : ''),
        text: `💬 댓글 ${post.commentCount || 0}`,
        attrs: { type: 'button', 'aria-expanded': open ? 'true' : 'false' },
        on: {
          click: () => {
            if (openComments.has(post.id)) openComments.delete(post.id);
            else openComments.add(post.id);
            rerenderPost(post.id);
          },
        },
      }));
      card.appendChild(foot);
      if (open) card.appendChild(buildComments(post));
    }
    return card;
  }

  function buildComments(post) {
    const wrap = h('section', { class: 'comments' });
    const list = h('div', { class: 'comment-list' });
    const comments = post.comments || [];
    if (!comments.length) list.appendChild(h('div', { class: 'comment-empty', text: '첫 댓글을 남겨 보세요' }));
    comments.forEach((c) => {
      const canDel = host || !!c.canDelete;
      list.appendChild(h('div', { class: 'comment-bubble', dataset: { commentId: c.id } },
        h('div', { class: 'comment-head' },
          h('b', { class: 'comment-author', text: c.author || '익명' }),
          h('span', { class: 'comment-time', text: relTime(c.createdAt), attrs: { title: fullTime(c.createdAt), 'data-ts': String(c.createdAt) } }),
          canDel ? h('button', {
            class: 'comment-del', text: '✕',
            attrs: { type: 'button', title: '댓글 삭제', 'aria-label': '댓글 삭제' },
            on: { click: () => askDeleteComment(post, c) },
          }) : null),
        h('div', { class: 'comment-text', text: c.text })));
    });
    wrap.appendChild(list);

    const input = h('input', {
      class: 'comment-input',
      attrs: { type: 'text', maxlength: String(LIMITS.comment), placeholder: '댓글 달기…', 'aria-label': '댓글 입력', autocomplete: 'off' },
    });
    input.value = commentDrafts.get(post.id) || '';
    input.addEventListener('input', () => commentDrafts.set(post.id, input.value));
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault();
        submitComment(post, input);
      }
    });
    wrap.appendChild(h('div', { class: 'comment-form' }, input,
      h('button', { class: 'btn tiny primary comment-send', text: '등록', attrs: { type: 'button' }, on: { click: () => submitComment(post, input) } })));
    return wrap;
  }

  /* --------------------------------------------------------------- 게시글 액션 */
  async function toggleReaction(post, reaction) {
    if (post._busy) return;
    post._busy = true;
    try {
      const res = await api(`/posts/${encodeURIComponent(post.id)}/react`, { body: { token, reaction } });
      const p = postById(post.id);
      if (p) {
        p.reactions = Object.assign({}, p.reactions, res.reactions || {});
        p.myReactions = Array.isArray(res.myReactions) ? res.myReactions.slice() : p.myReactions;
      }
      rerenderPost(post.id);
    } catch (err) {
      toast(err.message || '반응을 남기지 못했어요');
    } finally {
      post._busy = false;
    }
  }

  async function submitComment(post, input) {
    const text = (input.value || '').trim();
    if (!text) { toast('댓글 내용을 입력해 주세요'); input.focus(); return; }
    const sendBtn = input.parentElement && input.parentElement.querySelector('.comment-send');
    if (sendBtn) sendBtn.disabled = true;
    try {
      const res = await api(`/posts/${encodeURIComponent(post.id)}/comments`, { body: { token, text, author: storedName() || '익명' } });
      commentDrafts.delete(post.id);
      const p = postById(post.id);
      if (p) {
        const c = normalizeComment(res.comment || { id: 'tmp-' + Date.now(), text, author: storedName() || '익명', createdAt: Date.now(), mine: true, canDelete: true });
        c.mine = true; c.canDelete = true;
        if (!p.comments.some((x) => x.id === c.id)) p.comments.push(c);
        p.commentCount = typeof res.commentCount === 'number' ? res.commentCount : p.comments.length;
      }
      rerenderPost(post.id);
      const fresh = document.querySelector(`.note[data-post-id="${CSS.escape(post.id)}"] .comment-input`);
      if (fresh && openComments.has(post.id)) fresh.focus();
    } catch (err) {
      toast(err.message || '댓글을 등록하지 못했어요');
      if (sendBtn) sendBtn.disabled = false;
    }
  }

  function askDeleteComment(post, c) {
    openConfirm({
      emoji: '💬',
      title: '댓글을 삭제할까요?',
      desc: `"${(c.text || '').slice(0, 60)}" 댓글을 삭제하면 되돌릴 수 없어요.`,
      okLabel: '삭제',
      onOk: async () => {
        try {
          const res = await api(`/comments/${encodeURIComponent(c.id)}/delete`, { body: host ? { token, pin } : { token } });
          const p = postById(post.id);
          if (p) {
            p.comments = p.comments.filter((x) => x.id !== c.id);
            p.commentCount = typeof res.commentCount === 'number' ? res.commentCount : p.comments.length;
          }
          rerenderPost(post.id);
          toast('🗑 댓글을 삭제했어요');
        } catch (err) { toast(err.message || '댓글을 삭제하지 못했어요'); }
      },
    });
  }

  function askDeletePost(post) {
    const isPending = !post.approved;
    openConfirm({
      emoji: '🗑',
      title: isPending ? '이 글을 거절할까요?' : '글을 삭제할까요?',
      desc: `"${(post.text || '사진').slice(0, 60)}" ${isPending ? '글을 거절하면 삭제돼요.' : '글을 삭제하면 되돌릴 수 없어요.'}`,
      okLabel: isPending ? '거절 · 삭제' : '삭제',
      onOk: async () => {
        try {
          await api(`/posts/${encodeURIComponent(post.id)}/delete`, { body: host ? { token, pin } : { token } });
          posts = posts.filter((p) => p.id !== post.id);
          openComments.delete(post.id);
          commentDrafts.delete(post.id);
          renderPosts();
          toast(isPending ? '🗑 글을 거절했어요' : '🗑 글을 삭제했어요');
        } catch (err) { toast(err.message || '글을 삭제하지 못했어요'); }
      },
    });
  }

  async function togglePin(post) {
    try {
      const res = await api(`/posts/${encodeURIComponent(post.id)}/pin`, { body: { pin, pinned: !post.pinned } });
      const p = postById(post.id);
      if (p) p.pinned = !!res.pinned;
      renderPosts();
      toast(res.pinned ? '📌 글을 고정했어요' : '고정을 해제했어요');
    } catch (err) { toast(err.message || '고정하지 못했어요'); }
  }

  async function approvePost(post) {
    try {
      const res = await api(`/posts/${encodeURIComponent(post.id)}/approve`, { body: { pin } });
      const p = postById(post.id);
      if (p) {
        p.approved = true;
        if (res.post) Object.assign(p, normalizePost(res.post), { mine: p.mine, canEdit: p.canEdit, canDelete: p.canDelete, myReactions: p.myReactions, comments: p.comments });
      }
      renderPosts();
      toast('✅ 승인했어요');
    } catch (err) { toast(err.message || '승인하지 못했어요'); }
  }

  /* --------------------------------------------------------------- 호스트 액션 */
  async function changeLayout(layout) {
    if (!host || !meta || meta.layout === layout) return;
    try {
      const res = await api('/settings', { body: { pin, layout } });
      applyMeta(res.board);
      renderAll();
    } catch (err) { toast(err.message || '레이아웃을 바꾸지 못했어요'); }
  }

  async function toggleLock() {
    if (!host) return;
    try {
      const res = await api('/settings', { body: { pin, locked: !meta.locked } });
      applyMeta(res.board);
      if (meta.locked && !$('composerModal').classList.contains('hidden')) closeModal($('composerModal'));
      renderAll();
    } catch (err) { toast(err.message || '잠금 상태를 바꾸지 못했어요'); }
  }

  async function toggleApproval() {
    if (!host) return;
    try {
      const res = await api('/settings', { body: { pin, approval: !meta.approval } });
      applyMeta(res.board);
      renderAll();
    } catch (err) { toast(err.message || '승인 모드를 바꾸지 못했어요'); }
  }

  function askClearBoard() {
    openConfirm({
      emoji: '🧹',
      title: '보드의 모든 글을 삭제할까요?',
      desc: '모든 글·사진·댓글·반응이 삭제돼요. 보드 설정과 제목은 그대로 남아요. 되돌릴 수 없어요.',
      okLabel: '전체 삭제',
      onOk: async () => {
        try {
          await api('/clear', { body: { pin } });
          posts = [];
          openComments.clear();
          commentDrafts.clear();
          renderPosts();
          toast('🧹 보드를 비웠어요');
        } catch (err) { toast(err.message || '보드를 비우지 못했어요'); }
      },
    });
  }

  function askDeleteBoard() {
    openConfirm({
      emoji: '🗑',
      title: '보드 자체를 삭제할까요?',
      desc: '보드와 안의 모든 글·사진이 완전히 사라져요. 되돌릴 수 없어요.',
      okLabel: '보드 삭제',
      onOk: async () => {
        try {
          await api('', { method: 'DELETE', body: { pin } });
          window.location.href = '/board';
        } catch (err) { toast(err.message || '보드를 삭제하지 못했어요'); }
      },
    });
  }

  function exportAs(fmt) {
    if (!host) return;
    const a = document.createElement('a');
    a.href = `${API}/export?format=${encodeURIComponent(fmt)}&pin=${encodeURIComponent(pin)}`;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
    toast(fmt === 'csv' ? '⬇️ CSV 파일을 내려받아요' : '⬇️ JSON 파일을 내려받아요');
  }

  /* --------------------------------------------------------------- 호스트 모드 / PIN */
  function openPinModal() {
    $('pinError').classList.add('hidden');
    $('pinError').textContent = '';
    $('pinInput').value = '';
    openModal($('pinModal'));
    setTimeout(() => $('pinInput').focus(), 60);
  }

  function showPinError(msg) {
    const el = $('pinError');
    if (!msg) { el.classList.add('hidden'); el.textContent = ''; return; }
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  function submitPin() {
    const val = $('pinInput').value.trim();
    if (!/^\d{4,8}$/.test(val)) { showPinError('숫자 4~8자리 PIN을 입력해 주세요.'); return; }
    if (!socket.connected) { showPinError('서버 연결을 기다리는 중이에요. 잠시 후 다시 시도해 주세요.'); return; }
    const btn = $('pinSubmit');
    btn.disabled = true;
    socket.emit('board:join', { boardId: BOARD_ID, token, pin: val }, (res) => {
      btn.disabled = false;
      if (res && res.ok && res.host) {
        pin = val;
        try { sessionStorage.setItem(PIN_KEY, pin); } catch (e) { /* 무시 */ }
        closeModal($('pinModal'));
        $('pinInput').value = '';
        showPinError('');
        applySnapshot(res.board);
        toast('🔓 호스트 모드가 켜졌어요');
      } else if (res && res.ok) {
        showPinError('PIN이 맞지 않아요. 다시 확인해 주세요.');
      } else {
        showPinError((res && res.message) || '연결에 문제가 있어요.');
      }
    });
  }

  function exitHostMode() {
    pin = '';
    try { sessionStorage.removeItem(PIN_KEY); } catch (e) { /* 무시 */ }
    if (!socket.connected) { host = false; renderAll(); toast('호스트 모드를 종료했어요'); return; }
    socket.emit('board:join', { boardId: BOARD_ID, token, pin: '' }, (res) => {
      if (res && res.ok) applySnapshot(res.board);
      else { host = false; renderAll(); }
      toast('호스트 모드를 종료했어요');
    });
  }

  /* --------------------------------------------------------------- 설정 모달 */
  function renderSettingsThemes() {
    const tp = $('setThemePick');
    tp.innerHTML = '';
    THEMES.forEach((t) => {
      const active = t.id === settingsTheme;
      tp.appendChild(h('button', {
        class: 'theme-dot' + (active ? ' active' : ''),
        attrs: { type: 'button', role: 'radio', 'aria-checked': active ? 'true' : 'false', 'data-theme': t.id, title: t.label + ' 테마' },
        style: { '--sw': t.swatch },
        on: { click: () => { settingsTheme = t.id; renderSettingsThemes(); } },
      }, h('span', { class: 'sw' }), h('span', { text: `${t.emoji} ${t.label}` })));
    });
  }

  function openSettings() {
    if (!host || !meta) return;
    $('setTitle').value = meta.title || '';
    $('setDesc').value = meta.desc || '';
    $('setColumns').value = (meta.columns || []).join(', ');
    $('setNewPin').value = '';
    settingsTheme = meta.theme || 'sunrise';
    renderSettingsThemes();
    $('settingsError').classList.add('hidden');
    $('settingsError').textContent = '';
    openModal($('settingsModal'));
  }

  async function saveSettings() {
    if (!host || !meta) return;
    const errEl = $('settingsError');
    const showErr = (m) => { errEl.textContent = m; errEl.classList.remove('hidden'); };
    errEl.classList.add('hidden');
    const title = $('setTitle').value.trim();
    if (!title) { showErr('보드 제목을 입력해 주세요.'); return; }
    const desc = $('setDesc').value.trim();
    const columns = $('setColumns').value.split(',').map((s) => s.trim()).filter(Boolean).slice(0, 5);
    const newPin = $('setNewPin').value.trim();
    if (newPin && !/^\d{4,8}$/.test(newPin)) { showErr('새 호스트 PIN은 숫자 4~8자리로 정해 주세요.'); return; }
    const body = { pin, title, desc, theme: settingsTheme, columns };
    if (columns.length) body.columns = columns; else delete body.columns;
    if (newPin) body.newPin = newPin;
    const btn = $('settingsSave');
    btn.disabled = true;
    try {
      const res = await api('/settings', { body });
      applyMeta(res.board);
      if (newPin) {
        pin = newPin;
        try { sessionStorage.setItem(PIN_KEY, pin); } catch (e) { /* 무시 */ }
      }
      closeModal($('settingsModal'));
      renderAll();
      toast('⚙️ 보드 설정을 저장했어요');
    } catch (err) {
      showErr(err.message || '설정을 저장하지 못했어요');
    } finally {
      btn.disabled = false;
    }
  }

  /* --------------------------------------------------------------- 작성 모달 */
  function renderColorRow() {
    const row = $('colorRow');
    row.innerHTML = '';
    CARD_COLORS.forEach((c) => {
      const active = composerColor === c;
      row.appendChild(h('button', {
        class: 'color-swatch' + (active ? ' active' : ''),
        attrs: { type: 'button', role: 'radio', 'aria-checked': active ? 'true' : 'false', 'aria-label': `${c} 색 카드`, 'data-color': c },
        style: { '--sw': COLOR_HEX[c] || '#ffe98a' },
        on: { click: () => { composerColor = c; renderColorRow(); } },
      }));
    });
  }

  function updateComposerCounter() {
    const t = $('composerText');
    $('composerCount').textContent = String((t.value || '').length);
  }

  function showComposerError(msg) {
    const el = $('composerError');
    if (!msg) { el.classList.add('hidden'); el.textContent = ''; return; }
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  function resetComposerImage() {
    composerImage = null;
    $('photoPreview').classList.add('hidden');
    $('photoPreviewImg').removeAttribute('src');
    $('photoPreviewInfo').textContent = '';
    $('photoInput').value = '';
  }

  function openComposer(mode, post) {
    if (isDeleted) return;
    if (!meta) return;
    if (mode === 'create' && meta.locked) {
      toast('🔒 지금은 호스트가 작성을 잠가 두었어요');
      return;
    }
    composerMode = mode === 'edit' ? 'edit' : 'create';
    editingPostId = post ? post.id : null;
    showComposerError('');
    $('composerTitle').textContent = composerMode === 'edit' ? '✏️ 글 수정' : '새 글 남기기';
    $('composerSubmit').textContent = composerMode === 'edit' ? '수정 저장' : '올리기';
    $('composerMax').textContent = String(LIMITS.text);
    const textEl = $('composerText');
    textEl.maxLength = LIMITS.text;
    textEl.value = composerMode === 'edit' && post ? (post.text || '') : '';
    composerColor = composerMode === 'edit' && post ? (post.color || 'yellow') : CARD_COLORS[Math.floor(Math.random() * CARD_COLORS.length)];
    renderColorRow();
    updateComposerCounter();

    const cols = meta.columns || [];
    const secField = $('sectionField');
    const secSel = $('composerSection');
    secSel.innerHTML = '';
    const showSection = cols.length > 1 && meta.layout === 'columns';
    if (composerMode === 'create' && showSection) {
      secField.classList.remove('hidden');
      cols.forEach((c) => secSel.appendChild(h('option', { text: c, attrs: { value: c } })));
      secSel.value = cols[0];
    } else if (composerMode === 'edit' && showSection && post) {
      secField.classList.remove('hidden');
      cols.forEach((c) => secSel.appendChild(h('option', { text: c, attrs: { value: c } })));
      secSel.value = cols.includes(post.section) ? post.section : cols[0];
    } else {
      secField.classList.add('hidden');
    }

    const nameEl = $('composerName');
    nameEl.maxLength = LIMITS.author;
    nameEl.value = storedName();
    nameEl.placeholder = '익명';

    resetComposerImage();
    if (composerMode === 'create') {
      $('photoArea').classList.remove('hidden');
      $('photoHint').textContent = '자동으로 줄여서 올려요 (최대 1.5MB)';
    } else {
      $('photoArea').classList.add('hidden');
    }
    composerBusy = false;
    $('composerSubmit').disabled = false;
    openModal($('composerModal'));
    if (window.innerWidth > 640) setTimeout(() => textEl.focus(), 80);
  }

  function closeComposer() {
    if (composerBusy) return;
    closeModal($('composerModal'));
  }

  function loadImageFile(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('사진을 읽지 못했어요. 다른 사진으로 시도해 주세요.')); };
      img.src = url;
    });
  }

  async function compressImage(file) {
    const img = await loadImageFile(file);
    let w = img.naturalWidth || img.width;
    let hh = img.naturalHeight || img.height;
    if (!w || !hh) throw new Error('사진 크기를 알 수 없어요.');
    const maxSide = 1280;
    const scale = Math.min(1, maxSide / Math.max(w, hh));
    let tw = Math.max(1, Math.round(w * scale));
    let th = Math.max(1, Math.round(hh * scale));
    let quality = 0.82;
    const prefix = 'data:image/jpeg;base64,';
    const byteLen = (d) => Math.floor((d.length - prefix.length) * 3 / 4);
    let dataUrl = '';
    for (let attempt = 0; attempt < 7; attempt++) {
      const canvas = document.createElement('canvas');
      canvas.width = tw; canvas.height = th;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, tw, th);
      ctx.drawImage(img, 0, 0, tw, th);
      dataUrl = canvas.toDataURL('image/jpeg', quality);
      if (byteLen(dataUrl) <= LIMITS.imageBytes) return { dataUrl, w: tw, h: th, bytes: byteLen(dataUrl) };
      quality = Math.max(0.45, quality - 0.12);
      if (attempt >= 3) { tw = Math.max(1, Math.round(tw * 0.8)); th = Math.max(1, Math.round(th * 0.8)); }
    }
    throw new Error('사진이 너무 커요. 1.5MB 이하로 줄여서 다시 시도해 주세요.');
  }

  async function onPhotoPicked(file) {
    if (!file) return;
    if (!file.type || !file.type.startsWith('image/')) { toast('이미지 파일만 올릴 수 있어요'); return; }
    const pick = $('photoPick');
    pick.disabled = true;
    pick.textContent = '⏳ 줄이는 중…';
    try {
      const out = await compressImage(file);
      composerImage = out;
      $('photoPreviewImg').src = out.dataUrl;
      $('photoPreviewInfo').textContent = `약 ${Math.max(1, Math.round(out.bytes / 1024))}KB · ${out.w}×${out.h}`;
      $('photoPreview').classList.remove('hidden');
    } catch (err) {
      resetComposerImage();
      showComposerError(err.message || '사진을 불러오지 못했어요');
    } finally {
      pick.disabled = false;
      pick.textContent = '📷 사진 추가';
    }
  }

  async function submitComposer() {
    if (composerBusy || !meta) return;
    showComposerError('');
    const text = $('composerText').value.trim();
    const author = $('composerName').value.trim().slice(0, LIMITS.author);
    const section = $('composerSection').value;
    const btn = $('composerSubmit');

    if (composerMode === 'create') {
      if (!text && !composerImage) { showComposerError('글 내용이나 사진을 넣어 주세요.'); $('composerText').focus(); return; }
      composerBusy = true;
      btn.disabled = true; btn.textContent = '올리는 중…';
      try {
        const body = { token, text, color: composerColor, author, section };
        if (composerImage) { body.image = composerImage.dataUrl; body.imageW = composerImage.w; body.imageH = composerImage.h; }
        const res = await api('/posts', { body });
        rememberName(author);
        closeModal($('composerModal'));
        composerBusy = false;
        if (res.pending) {
          toast('⏳ 호스트 승인 후 게시돼요');
        } else if (res.post) {
          animateIds.add(res.post.id);
          upsertPost(res.post, null);
          renderPosts();
          toast('📝 글을 남겼어요');
        }
      } catch (err) {
        composerBusy = false;
        btn.disabled = false; btn.textContent = '올리기';
        showComposerError(err.message || '글을 올리지 못했어요');
      }
      return;
    }

    // 수정 모드
    const post = postById(editingPostId);
    if (!post) { closeModal($('composerModal')); return; }
    if (!text && !post.image) { showComposerError('글 내용을 입력해 주세요.'); return; }
    composerBusy = true;
    btn.disabled = true; btn.textContent = '저장 중…';
    try {
      const body = { token, text, color: composerColor };
      if (host) body.pin = pin;
      if (!$('sectionField').classList.contains('hidden') && section) body.section = section;
      const res = await api(`/posts/${encodeURIComponent(post.id)}/edit`, { body });
      rememberName(author);
      const p = postById(post.id);
      if (p) {
        if (res.post) Object.assign(p, normalizePost(res.post), { mine: p.mine, canEdit: p.canEdit, canDelete: p.canDelete, myReactions: p.myReactions, reactions: p.reactions, comments: p.comments, commentCount: p.comments.length });
        p.text = res.post ? res.post.text : text;
        p.color = res.post ? res.post.color : composerColor;
        if (res.post && res.post.section != null) p.section = res.post.section;
        p.updatedAt = res.post ? res.post.updatedAt : Date.now();
      }
      closeModal($('composerModal'));
      composerBusy = false;
      if (meta.layout === 'columns') renderPosts(); else rerenderPost(post.id);
      toast('✏️ 수정했어요');
    } catch (err) {
      composerBusy = false;
      btn.disabled = false; btn.textContent = '수정 저장';
      showComposerError(err.message || '수정하지 못했어요');
    }
  }

  /* --------------------------------------------------------------- QR / 전체화면 / 라이트박스 */
  function openQr() {
    $('qrImg').src = `/api/qr.svg?data=${encodeURIComponent(SHARE_URL)}`;
    $('qrUrl').textContent = SHARE_URL;
    $('qrOpen').href = SHARE_URL;
    openModal($('qrModal'));
  }

  async function copyShareUrl() {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(SHARE_URL);
      } else {
        const ta = document.createElement('textarea');
        ta.value = SHARE_URL;
        ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      toast('🔗 링크를 복사했어요');
    } catch (e) {
      toast('복사가 안 되면 주소를 길게 눌러 복사해 주세요');
    }
  }

  function toggleFullscreen() {
    const de = document.documentElement;
    if (!document.fullscreenElement) {
      const req = de.requestFullscreen || de.webkitRequestFullscreen;
      if (req) { try { req.call(de); } catch (e) { /* 무시 */ } }
    } else {
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      if (exit) { try { exit.call(document); } catch (e) { /* 무시 */ } }
    }
  }

  function openLightbox(src) {
    $('lightboxImg').src = src;
    $('lightbox').classList.remove('hidden');
    document.body.classList.add('modal-open');
  }

  function closeLightbox() {
    $('lightbox').classList.add('hidden');
    $('lightboxImg').removeAttribute('src');
    syncModalOpen();
  }

  /* --------------------------------------------------------------- 이벤트 연결 */
  function bindEvents() {
    $('btnAdd').addEventListener('click', () => openComposer('create'));
    $('fabAdd').addEventListener('click', () => openComposer('create'));
    $('emptyAddBtn').addEventListener('click', () => openComposer('create'));

    $('btnQr').addEventListener('click', openQr);
    $('qrClose').addEventListener('click', () => closeModal($('qrModal')));
    $('qrCopy').addEventListener('click', copyShareUrl);
    $('btnFullscreen').addEventListener('click', toggleFullscreen);
    document.addEventListener('fullscreenchange', () => {
      const on = !!document.fullscreenElement;
      const lbl = $('btnFullscreen').querySelector('.lbl');
      if (lbl) lbl.textContent = on ? '전체화면 해제' : '전체화면';
    });

    $('btnHostMode').addEventListener('click', () => { if (host) toast('🔓 호스트 모드 사용 중이에요'); else openPinModal(); });
    $('pinSubmit').addEventListener('click', submitPin);
    $('pinCancel').addEventListener('click', () => closeModal($('pinModal')));
    $('pinInput').addEventListener('input', () => { $('pinInput').value = $('pinInput').value.replace(/[^0-9]/g, '').slice(0, 8); });
    $('pinInput').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); submitPin(); } });

    $('btnLock').addEventListener('click', toggleLock);
    $('btnApproval').addEventListener('click', toggleApproval);
    $('btnSettings').addEventListener('click', openSettings);
    $('btnExportCsv').addEventListener('click', () => exportAs('csv'));
    $('btnExportJson').addEventListener('click', () => exportAs('json'));
    $('btnClear').addEventListener('click', askClearBoard);
    $('btnHostExit').addEventListener('click', exitHostMode);

    $('settingsClose').addEventListener('click', () => closeModal($('settingsModal')));
    $('settingsCancel').addEventListener('click', () => closeModal($('settingsModal')));
    $('settingsSave').addEventListener('click', saveSettings);
    $('btnDeleteBoard').addEventListener('click', askDeleteBoard);

    // 확인 모달
    $('confirmCancel').addEventListener('click', () => { confirmCallback = null; closeModal($('confirmModal')); });
    $('confirmOk').addEventListener('click', () => {
      const cb = confirmCallback;
      confirmCallback = null;
      closeModal($('confirmModal'));
      if (cb) cb();
    });

    // 작성 모달
    $('composerClose').addEventListener('click', closeComposer);
    $('composerCancel').addEventListener('click', closeComposer);
    $('composerText').addEventListener('input', () => { updateComposerCounter(); showComposerError(''); });
    $('composerSubmit').addEventListener('click', submitComposer);
    $('photoPick').addEventListener('click', () => $('photoInput').click());
    $('photoInput').addEventListener('change', () => {
      const f = $('photoInput').files && $('photoInput').files[0];
      if (f) onPhotoPicked(f);
    });
    $('photoRemove').addEventListener('click', resetComposerImage);

    // 라이트박스
    $('lightboxClose').addEventListener('click', closeLightbox);
    $('lightbox').addEventListener('click', (e) => { if (e.target === $('lightbox')) closeLightbox(); });

    // 모달 바깥 클릭 / ESC
    modalEls.forEach((id) => {
      const el = $(id);
      el.addEventListener('mousedown', (e) => {
        if (e.target !== el) return;
        if (id === 'confirmModal') confirmCallback = null;
        closeModal(el);
      });
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeTopModal();
    });

    // 30초마다 상대 시간 갱신
    setInterval(() => {
      document.querySelectorAll('.note-time[data-ts], .comment-time[data-ts]').forEach((el) => {
        const ts = Number(el.dataset.ts);
        if (ts) el.textContent = relTime(ts);
      });
    }, 30000);

    // 창 크기가 바뀌면 담벼락 열 개수/배분을 다시 계산
    let resizeTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (meta && meta.layout === 'wall' && posts.some((p) => p.approved)) renderPosts();
      }, 180);
    });
  }

  function init() {
    bindEvents();
    renderColorRow();
    initialFetch();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
