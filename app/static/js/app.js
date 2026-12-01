/* LMS Manajemen Risiko: interaksi kecil di sisi browser (tanpa framework). */
(function () {
  'use strict';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const CSRF = ($('meta[name="csrf-token"]') || {}).content || '';
  const simpan = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
  const ambil = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const hapus = k => { try { localStorage.removeItem(k); } catch (e) {} };

  function toast(t) { const d = document.createElement('div'); d.className = 'toast'; d.textContent = t; document.body.append(d); setTimeout(() => d.remove(), 3400); }

  /* ---------- dialog konfirmasi (pengganti confirm() bawaan) ---------- */
  function konfirmasi(teks, label) {
    return new Promise(res => {
      const lay = $('#layer');
      lay.innerHTML = '<div class="overlay"><div class="modal" role="alertdialog" aria-modal="true" style="max-width:460px"><p style="margin:0 0 18px;font-size:16px"></p><div class="row" style="justify-content:flex-end"><button type="button" class="sec" data-t="0">Batal</button><button type="button" data-t="1"></button></div></div></div>';
      $('p', lay).textContent = teks;
      $('[data-t="1"]', lay).textContent = label || 'Lanjutkan';
      const tutup = v => { lay.innerHTML = ''; document.removeEventListener('keydown', esc); res(v); };
      const esc = e => { if (e.key === 'Escape') tutup(false); };
      document.addEventListener('keydown', esc);
      lay.addEventListener('click', function f(e) {
        const b = e.target.closest('[data-t]');
        if (b) { lay.removeEventListener('click', f); tutup(b.dataset.t === '1'); }
        else if (e.target.classList.contains('overlay')) { lay.removeEventListener('click', f); tutup(false); }
      });
      $('[data-t="1"]', lay).focus();
    });
  }
  document.addEventListener('submit', async e => {
    const f = e.target;
    if (f.dataset.konfirmasi && !f.dataset.ok) {
      e.preventDefault();
      let teks = f.dataset.konfirmasi;
      if (f.dataset.konfirmasiKosong && f._kosong && f._kosong()) teks = f.dataset.konfirmasiKosong;
      if (await konfirmasi(teks)) { f.dataset.ok = '1'; if (f.dataset.draf) hapus(f.dataset.draf); f.requestSubmit ? f.requestSubmit(e.submitter) : f.submit(); }
      return;
    }
    if (f.dataset.draf && f.dataset.ok) hapus(f.dataset.draf);
    if (f.dataset.sibuk) {
      const b = f.querySelector('[type=submit]');
      if (b) { b.disabled = true; b.textContent = 'Memproses…'; }
      const n = document.createElement('p'); n.className = 'note'; n.textContent = f.dataset.sibuk; f.append(n);
    }
  });

  /* ---------- menu, notifikasi, password, baris tabel ---------- */
  hapus('lmsr_skala'); // tombol A-/A+ sudah dihapus; ukuran mengikuti lebar layar
  const panel = $('#nPanel');
  const tutupNotif = () => { if (panel) panel.hidden = true; };
  document.addEventListener('keydown', e => { if (e.key === 'Escape') tutupNotif(); });
  document.addEventListener('click', e => {
    const t = e.target.closest('[data-bukamenu],[data-tutupmenu],[data-bukanotif],[data-tutupnotif],[data-batalsert],[data-tutuplayer],[data-lihatpw],tr[data-href]');
    if (panel && !panel.hidden && e.target === panel) return tutupNotif();
    if (!t) return;
    if (t.matches('[data-bukamenu]')) $('#shell').classList.add('open');
    else if (t.matches('[data-tutupmenu]')) $('#shell').classList.remove('open');
    else if (t.matches('[data-bukanotif]')) {
      if (!panel) return;
      $('#shell') && $('#shell').classList.remove('open');
      panel.hidden = false;
      if (+panel.dataset.baru > 0) {
        panel.dataset.baru = '0';
        fetch(panel.dataset.url, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': CSRF } })
          .then(r => { if (r.ok) $$('.bel .nbadge').forEach(b => b.remove()); }).catch(() => {});
      }
    } else if (t.matches('[data-tutupnotif]')) tutupNotif();
    else if (t.matches('[data-batalsert]')) {
      const tpl = $('#tBatal'), lay = $('#layer');
      lay.innerHTML = tpl.innerHTML;
      $('input[name=no]', lay).value = t.dataset.batalsert;
      $('[data-no]', lay).textContent = t.dataset.batalsert;
      $('#bsAlasan', lay).focus();
    } else if (t.matches('[data-tutuplayer]')) $('#layer').innerHTML = '';
    else if (t.matches('[data-lihatpw]')) {
      const inp = document.getElementById(t.dataset.lihatpw), lihat = inp.type === 'password';
      inp.type = lihat ? 'text' : 'password';
      t.setAttribute('aria-label', lihat ? 'Sembunyikan password' : 'Tampilkan password');
      t.style.color = lihat ? 'var(--navy)' : '';
    } else if (t.matches('tr[data-href]') && !e.target.closest('a,button,form')) location.href = t.dataset.href;
  });
  $$('[data-autosubmit]').forEach(s => s.addEventListener('change', () => s.form.submit()));
  $$('[data-tipe-buku]').forEach(s => s.addEventListener('change', () => $$('[data-tp]').forEach(d => { d.hidden = d.dataset.tp !== s.value; })));
  $$('[data-ganti-prov]').forEach(s => s.addEventListener('change', () => { location.search = '?prov=' + encodeURIComponent(s.value); }));
  setTimeout(() => $$('.flash.ok,.flash.info').forEach(f => { f.style.transition = 'opacity .4s'; f.style.opacity = '.75'; }), 6000);

  /* ---------- pencatat waktu baca ---------- */
  const tm = $('#timer');
  if (tm) {
    const dur = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return s > 0 && s < 60 ? '< 1 m' : h ? h + ' j ' + m + ' m' : m + ' m'; };
    const TR = { pending: 0, total: +tm.dataset.awal || 0, last: Date.now() };
    ['pointermove', 'pointerdown', 'keydown', 'scroll', 'wheel', 'touchstart'].forEach(ev => addEventListener(ev, () => { TR.last = Date.now(); }, { passive: true, capture: true }));
    addEventListener('blur', () => { TR.last = Date.now(); });
    const kirim = () => {
      if (TR.pending <= 0) return;
      const n = TR.pending; TR.pending = 0;
      fetch(tm.dataset.url, { method: 'POST', keepalive: true, credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF }, body: JSON.stringify({ buku: tm.dataset.buku, detik: n }) })
        .then(r => { if (!r.ok) throw 0; }).catch(() => { TR.pending += n; });
    };
    setInterval(() => {
      if ($$('video').some(v => !v.paused && !v.ended)) TR.last = Date.now();
      if (document.activeElement && document.activeElement.tagName === 'IFRAME') TR.last = Math.max(TR.last, Date.now() - 60000);
      const aktif = document.visibilityState === 'visible' && Date.now() - TR.last < 120000;
      if (aktif) { TR.pending++; TR.total++; }
      tm.classList.toggle('pause', !aktif);
      $('#timerTxt').textContent = (aktif ? (tm.dataset.label || 'Waktu baca tercatat: ') : 'Dijeda, tidak aktif: ') + dur(TR.total);
      if (TR.pending >= 120) kirim();
    }, 1000);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') kirim(); });
    addEventListener('pagehide', kirim);
  }

  /* ---------- tes & kuesioner: pilihan, progres, draf ---------- */
  const f = $('#fTes') || $('#fRA');
  if (f) {
    const grup = () => Array.from(new Set($$('input[type=radio]', f).map(r => r.name)));
    const terisi = () => grup().filter(n => f.querySelector('input[name="' + CSS.escape(n) + '"]:checked'));
    const draf = f.dataset.draf;
    try { const d = JSON.parse(ambil(draf) || '{}'); Object.keys(d).forEach(n => { const r = f.querySelector('input[name="' + CSS.escape(n) + '"][value="' + CSS.escape(String(d[n])) + '"]'); if (r && !f.querySelector('input[name="' + CSS.escape(n) + '"]:checked')) r.checked = true; }); } catch (e) {}
    const segar = () => {
      $$('label.opt, .likert label', f).forEach(l => l.classList.toggle('sel', !!(l.querySelector('input') || {}).checked));
      const g = grup(), t = terisi();
      $('#nTerjawab').textContent = t.length + ' dari ' + g.length + ' terjawab';
      $('#progTes').style.width = (g.length ? t.length / g.length * 100 : 0) + '%';
      $$('.pills [data-ke]', f).forEach(b => { const q = $$('.tq', f)[+b.dataset.ke]; b.classList.toggle('ans', !!(q && q.querySelector('input:checked'))); });
      const o = {}; t.forEach(n => { o[n] = f.querySelector('input[name="' + CSS.escape(n) + '"]:checked').value; }); simpan(draf, JSON.stringify(o));
    };
    f._kosong = () => terisi().length < grup().length;
    f.addEventListener('change', segar);
    const qs = $$('.tq', f);
    if (qs.length) {
      let i = 0;
      const ke = n => { i = Math.max(0, Math.min(qs.length - 1, n)); qs.forEach((q, k) => { q.hidden = k !== i; }); $$('.pills [data-ke]', f).forEach(b => b.classList.toggle('cur', +b.dataset.ke === i)); $('[data-geser="-1"]', f).disabled = i === 0; $('[data-geser="1"]', f).disabled = i === qs.length - 1; };
      f.addEventListener('click', e => { const b = e.target.closest('[data-ke],[data-geser]'); if (!b) return; ke(b.dataset.ke != null ? +b.dataset.ke : i + (+b.dataset.geser)); });
      f.addEventListener('change', e => { if (e.target.type === 'radio' && i < qs.length - 1) setTimeout(() => ke(i + 1), 250); });
      ke(0);
    }
    if (f.id === 'fRA') f.addEventListener('submit', e => { if (f._kosong() && !f.dataset.ok) { e.preventDefault(); e.stopImmediatePropagation(); toast('Semua pernyataan wajib dijawab.'); const x = $$('.ra-item', f).find(it => !it.querySelector('input:checked')); if (x) x.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }, true);
    segar();
  }
})();
