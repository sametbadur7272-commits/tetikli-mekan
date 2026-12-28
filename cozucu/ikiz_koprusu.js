/* İkizin "Simülasyonu çalıştır" düğmesini açık çözücüye bağlar. İki senaryo ayrı işçide hesaplanır. */
(() => {
  const temel = window.fetch, sonuc = {}, kaynak = document.getElementById('cozucu').textContent +
    "\nonmessage=e=>{const r=self.BucasuCozucu.calistir(e.data.girdi,e.data.secim,p=>postMessage({p}));postMessage({r},[r.frames.buffer,r.dmax.buffer,r.hzmax.buffer]);};";
  const url = URL.createObjectURL(new Blob([kaynak], { type: 'text/javascript' }));
  const js = async u => (await temel(u)).json(), bin = async (u, T) => new T(await (await temel(u)).arrayBuffer());
  let girdi = null, ilk = null;
  const hazneler = m3 => { // pilot lisedeki üç alan önce dolar, kalanı altı okul/park alanına eşit bölünür
    const p = ilk.tanks.slice(0, 3), d = ilk.tanks.slice(3), s = p.reduce((a, b) => a + b.m3, 0), o = Math.min(1, m3 / s), k = Math.max(0, m3 - s) / d.length;
    return [...p.map(t => ({ ...t, m3: t.m3 * o })), ...d.map(t => ({ ...t, m3: k }))];
  };
  const isci = (secim, bildir) => new Promise((ok, ret) => {
    const w = new Worker(url);
    w.onmessage = e => { if (e.data.r) { w.terminate(); ok(e.data.r); } else bildir(e.data.p); };
    w.onerror = e => { w.terminate(); ret(new Error(e.message || 'hesap durdu')); };
    w.postMessage({ girdi, secim });
  });
  async function hesapla(b) {
    ilk ||= await js('out/panel.json');
    if (!girdi) { const g = await js('input/4/grid.json'); girdi = { nx: g.nx, ny: g.ny, dx: g.dx, dem: await bin('input/4/dem.f32', Float32Array), bina: await bin('input/4/building.u8', Uint8Array), arazi: await bin('input/4/landcover.u8', Uint8Array) }; }
    const pay = [0, 0], yazi = document.getElementById('status'), hz = hazneler(b.tank_m3);
    const goster = i => p => { pay[i] = p; yazi.textContent = ` Tarayıcında hesaplanıyor: %${Math.round((pay[0] + pay[1]) * 50)}. Telefonda birkaç dakika sürebilir.`; };
    const ort = { total_mm: b.total_mm, duration_min: b.duration_min, inlet_lps: b.inlet_lps, clog_pct: b.clog_pct, hazneler: hz };
    const r = await Promise.all([isci({ ...ort, proje: false }, goster(0)), isci({ ...ort, proje: true }, goster(1))]);
    ['out', 'outp'].forEach((d, i) => {
      sonuc[d + '/meta.json'] = JSON.stringify(r[i].meta); sonuc[d + '/stats.json'] = JSON.stringify({ series: r[i].series });
      sonuc[d + '/frames.bin'] = r[i].frames; sonuc[d + '/dmax.f32'] = r[i].dmax; sonuc[d + '/hzmax.f32'] = r[i].hzmax;
    });
    const { cell, ...params } = b; sonuc['out/panel.json'] = JSON.stringify({ cell: '4', tanks: hz, params });
    return { ok: true };
  }
  window.fetch = async (u, o) => {
    if (u === 'run') { try { return Response.json(await hesapla(JSON.parse(o.body))); } catch (e) { return Response.json({ error: e.message }, { status: 500 }); } }
    return u in sonuc ? new Response(sonuc[u]) : temel(u, o);
  };
})();
