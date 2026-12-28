/* BUCASU sel çözücüsü (açık yeniden yazım, MIT).
   Yağış -> SCS-CN ile yüzey akışı -> iki boyutlu sığ su denklemlerinin yerel ataletli biçimi
   (Bates, Horritt ve Fewtrell 2010; LISFLOOD-FP "ACC" şeması) -> mazgal, hazne ve kenar çıkışı.
   Tarayıcıda ve Node'da aynı dosya çalışır. Birimler: m, s, m³. */
(function (kok) {
  'use strict';
  const G = 9.81, HMIN = 1e-4;
  // Arazi sınıfı -> eğri numarası (CN) ve Manning pürüzlülüğü (n). 0 açık alan, 1 yol, 2 yeşil, 5 bina
  const VARSAYILAN = {
    cn: { 0: 85, 1: 98, 2: 74, 5: 98 },
    n: { 0: 0.035, 1: 0.016, 2: 0.06, 5: 0.02 },
    tepe: 0.4,          // yağışın en şiddetli anı, sürenin yüzde 40'ında (üçgen dağılım)
    alfa: 0.7,          // zaman adımı güvenlik katsayısı (CFL)
    enCokAdim: 1.0,
    kuyruk_s: 3600,     // yağmur bittikten sonra izlenen süre
    kare_s: 60,
    sel_esigi: 0.15,
    mazgal_hucre: 20,     // 20 yol hücresine (320 m² yola) bir mazgal; kapasite yol yüzeyine yayılır (varsayım)
    mazgal_esik: 0.0035,  // m; bundan sığ su mazgala girmez
    mazgal_giris: 0.27,   // m²/s; sığ suda giriş hızı
    hazne_yaricap: 3,   // 7x7 hücre
    proje_cn: 0.92, proje_tikanma: 10,
  };

  function yagisPayi(x, tepe) { // birikimli yağışın payı, 0-1
    if (x <= 0) return 0; if (x >= 1) return 1;
    return x < tepe ? x * x / tepe : 1 - (1 - x) * (1 - x) / (1 - tepe);
  }
  function scs(P, cn) { // P mm, dönüş mm
    const S = 25400 / cn - 254, d = P - 0.2 * S;
    return d > 0 ? d * d / (d + S) : 0;
  }
  // Binanın suyunu en yakın açık hücreye verir (çatı suyu sokağa iner)
  function catiHedefi(bina, nx, ny) {
    const N = nx * ny, hedef = new Int32Array(N).fill(-1), kuyruk = new Int32Array(N); let a = 0, b = 0;
    for (let k = 0; k < N; k++) if (!bina[k]) { hedef[k] = k; kuyruk[b++] = k; }
    while (a < b) {
      const k = kuyruk[a++], i = k % nx, j = (k / nx) | 0;
      if (i > 0 && hedef[k - 1] < 0) { hedef[k - 1] = hedef[k]; kuyruk[b++] = k - 1; }
      if (i < nx - 1 && hedef[k + 1] < 0) { hedef[k + 1] = hedef[k]; kuyruk[b++] = k + 1; }
      if (j > 0 && hedef[k - nx] < 0) { hedef[k - nx] = hedef[k]; kuyruk[b++] = k - nx; }
      if (j < ny - 1 && hedef[k + nx] < 0) { hedef[k + nx] = hedef[k]; kuyruk[b++] = k + nx; }
    }
    return hedef;
  }
  /* girdi: {nx, ny, dx, dem, bina, arazi}
     secim: {total_mm, duration_min, inlet_lps, clog_pct, proje, hazneler:[{i,j,m3}], ...VARSAYILAN} */
  function calistir(girdi, secim, ilerleme) {
    const o = Object.assign({}, VARSAYILAN, secim), { nx, ny, dx, dem, bina, arazi } = girdi, N = nx * ny, A = dx * dx;
    const cnK = o.proje ? o.proje_cn : 1, tik = o.proje ? Math.min(o.clog_pct, o.proje_tikanma) : o.clog_pct;
    const T = o.duration_min * 60, son = T + o.kuyruk_s, nkare = Math.floor(son / o.kare_s);
    const h = new Float64Array(N), qx = new Float64Array(N), qy = new Float64Array(N); // qx[k]: k ile k+1 arası, m²/s
    const hedef = catiHedefi(bina, nx, ny), sinif = [0, 1, 2, 5], pay = {};
    for (const c of sinif) pay[c] = new Float64Array(N);
    for (let k = 0; k < N; k++) if (hedef[k] >= 0) (pay[arazi[k]] || pay[0])[hedef[k]] += 1;
    const n2 = new Float64Array(N); for (let k = 0; k < N; k++) { const n = o.n[arazi[k]] || o.n[0]; n2[k] = n * n; }
    const mq = o.inlet_lps / 1000 * (1 - tik / 100) / o.mazgal_hucre, ml = []; for (let k = 0; k < N; k++) if (arazi[k] === 1 && !bina[k]) ml.push(k);
    const hz = o.proje ? (o.hazneler || []) : [], hv = new Float64Array(hz.length), hh = hz.map(t => {
      const l = [], r = o.hazne_yaricap;
      for (let j = Math.max(0, t.j - r); j <= Math.min(ny - 1, t.j + r); j++) for (let i = Math.max(0, t.i - r); i <= Math.min(nx - 1, t.i + r); i++) if (!bina[j * nx + i]) l.push(j * nx + i);
      return l;
    });
    const frames = new Uint16Array(nkare * N), dmax = new Float32Array(N), hzmax = new Float32Array(N), series = [];
    let t = 0, kare = 0, adim = 0, yagis = 0, mazgal = 0, cikis = 0, hazne = 0, enBuyuk = 0, onceki = {}; for (const c of sinif) onceki[c] = 0;
    let alanMax = 0;
    const yaz = () => {
      let s = 0, al = 0, mx = 0; const o0 = kare * N;
      for (let k = 0; k < N; k++) { const d = h[k]; s += d; if (d > o.sel_esigi) al++; if (d > mx) mx = d; frames[o0 + k] = Math.min(65535, Math.round(d * 1000)); }
      s *= A; al *= A; if (al > alanMax) alanMax = al;
      series.push({ t_s: t, rain_m3: yagis, storage_m3: s, out_m3: cikis, drain_m3: mazgal, inflow_m3: 0, tank_in_m3: hazne, tank_vol_m3: Array.from(hv), flooded_area_m2: al, max_depth_m: mx, sensors: [], balance_err_m3: yagis - s - cikis - mazgal - hazne });
      kare++; if (ilerleme) ilerleme(kare / nkare);
    };
    let gdt = 0, ust = 0;
    const yuz = (q0, zk, hk, ek, zm, hm, nn) => { // iki hücre arasındaki birim debi, m²/s
      const em = zm + hm, hf = (ek > em ? ek : em) - (zk > zm ? zk : zm);
      if (hf <= HMIN) return 0;
      let v = q0 - gdt * hf * (em - ek) / dx;
      if (q0 !== 0) v /= 1 + gdt * 0.5 * nn * Math.abs(q0) / (hf * hf * Math.cbrt(hf));
      const f = hf * Math.sqrt(G * hf); if (v > f) v = f; else if (v < -f) v = -f;       // Froude <= 1
      const lk = hk * ust, lm = hm * ust; return v > lk ? lk : v < -lm ? -lm : v;       // hücredeki sudan fazlası çıkamaz
    };
    yaz();
    while (kare < nkare) {
      const dt = Math.min(o.enCokAdim, o.alfa * dx / Math.sqrt(G * Math.max(enBuyuk, 0.01)));
      // 1) yağış
      if (t < T) {
        const P = yagisPayi((t + dt) / T, o.tepe) * o.total_mm, d = {}; let var_ = false;
        for (const c of sinif) { const q = scs(P, o.cn[c] * cnK); d[c] = (q - onceki[c]) / 1000; onceki[c] = q; if (d[c] > 0) var_ = true; }
        if (var_) { const p0 = pay[0], p1 = pay[1], p2 = pay[2], p5 = pay[5], a = d[0], b = d[1], c = d[2], e = d[5]; let s = 0;
          for (let k = 0; k < N; k++) { const g = p0[k] * a + p1[k] * b + p2[k] * c + p5[k] * e; h[k] += g; s += g; } yagis += s * A; }
      }
      // 2) debiler (yerel ataletli denklem, sürtünme örtük)
      gdt = G * dt; ust = dx / dt / 4;
      for (let j = 0, k = 0; j < ny; j++) for (let i = 0; i < nx; i++, k++) {
        if (bina[k]) { qx[k] = qy[k] = 0; continue; }
        const zk = dem[k], hk = h[k], ek = zk + hk;
        qx[k] = i < nx - 1 && !bina[k + 1] ? yuz(qx[k], zk, hk, ek, dem[k + 1], h[k + 1], n2[k] + n2[k + 1]) : 0;
        qy[k] = j < ny - 1 && !bina[k + nx] ? yuz(qy[k], zk, hk, ek, dem[k + nx], h[k + nx], n2[k] + n2[k + nx]) : 0;
      }
      // 3) süreklilik ve kenar çıkışı
      const r = dt / dx; let c = 0; enBuyuk = 0;
      for (let j = 0, k = 0; j < ny; j++) for (let i = 0; i < nx; i++, k++) {
        if (bina[k]) continue;
        let d = h[k] + r * ((i ? qx[k - 1] : 0) - qx[k] + (j ? qy[k - nx] : 0) - qy[k]);
        if (d < 0) d = 0;
        if (d > HMIN && (i === 0 || j === 0 || i === nx - 1 || j === ny - 1)) { const g = Math.min(d, r * d * Math.sqrt(G * d)); d -= g; c += g; }
        h[k] = d; if (d > enBuyuk) enBuyuk = d;
      }
      cikis += c * A;
      // 4) mazgallar ve hazneler
      const md = mq * dt / A, mg = o.mazgal_giris * dt / A, me = o.mazgal_esik; let s = 0;
      for (let a = 0; a < ml.length; a++) { const k = ml[a], u = h[k] - me; if (u <= 0) continue; const g = Math.min(u, md, mg * u); h[k] -= g; s += g; } mazgal += s * A;
      for (let a = 0; a < hz.length; a++) for (const k of hh[a]) { const bos = (hz[a].m3 - hv[a]) / A; if (bos <= 0) break; const g = h[k] < bos ? h[k] : bos; h[k] -= g; hv[a] += g * A; hazne += g * A; }
      // 5) en büyük derinlik ve tehlike (derinlik x (hız + 0,5))
      if (++adim % 4 === 0) for (let k = 0; k < N; k++) { const d = h[k]; if (d < 0.005) continue; if (d > dmax[k]) dmax[k] = d;
        const u = ((k % nx ? qx[k - 1] : 0) + qx[k]) / 2, w = ((k >= nx ? qy[k - nx] : 0) + qy[k]) / 2, z = Math.sqrt(u * u + w * w) + 0.5 * d; if (z > hzmax[k]) hzmax[k] = z; }
      t += dt; if (t >= kare * o.kare_s) yaz();
    }
    const L = series[series.length - 1];
    return { meta: { nx, ny, dx, nframes: nkare, depth_unit: 'u16 mm', times_s: series.map(x => x.t_s), sim_end_s: t, adim, cum_rain_m3: yagis, flooded_area_max_m2: alanMax, final_balance_err_m3: L.balance_err_m3 }, series, frames, dmax, hzmax };
  }
  const api = { calistir, scs, yagisPayi, catiHedefi, VARSAYILAN };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else kok.BucasuCozucu = api;
})(typeof self !== 'undefined' ? self : this);
