// node --test test.js
const t = require('node:test'), e = require('node:assert'), C = require('./cozucu.js');
const alan = (n, f) => { const N = n * n, dem = new Float32Array(N); for (let k = 0; k < N; k++) dem[k] = f(k % n, (k / n) | 0); return { nx: n, ny: n, dx: 4, dem, bina: new Uint8Array(N), arazi: new Uint8Array(N).fill(1) }; };
const o = { total_mm: 60, duration_min: 30, inlet_lps: 0, clog_pct: 0, kuyruk_s: 1800 };
t('SCS-CN elle hesapla aynı', () => { const S = 25400 / 85 - 254; e.ok(Math.abs(C.scs(80, 85) - (80 - .2 * S) ** 2 / (80 + .8 * S)) < 1e-12); e.equal(C.scs(5, 74), 0); });
t('yağış payı 0 ile 1 arasında ve tepede sürekli', () => { e.equal(C.yagisPayi(0, .4), 0); e.equal(C.yagisPayi(1, .4), 1); e.ok(Math.abs(C.yagisPayi(.3999999, .4) - C.yagisPayi(.4, .4)) < 1e-6); });
t('çanakta su dibe toplanır, yüzey düzleşir, kütle korunur', () => {
  const g = alan(31, (i, j) => 0.05 * Math.hypot(i - 15, j - 15) + (i % 30 && j % 30 ? 0 : 5)), r = C.calistir(g, o), f = r.frames.subarray(r.frames.length - 961);
  e.ok(Math.abs(r.meta.final_balance_err_m3) < 1e-6 * r.meta.cum_rain_m3);
  const y = [[15, 15], [17, 15], [15, 12]].map(([i, j]) => g.dem[j * 31 + i] + f[j * 31 + i] / 1000); e.ok(Math.max(...y) - Math.min(...y) < 0.01, String(y));
});
t('bina suyu geçirmez, çatı suyu dışarı verilir', () => { const g = alan(21, (i) => i * 0.02); for (let j = 5; j < 15; j++) { g.bina[j * 21 + 10] = 1; g.arazi[j * 21 + 10] = 5; } const r = C.calistir(g, o); for (let f = 0; f < r.meta.nframes; f++) e.equal(r.frames[f * 441 + 10 * 21 + 10], 0); e.ok(Math.abs(r.meta.cum_rain_m3 - C.scs(60, 98) / 1000 * 441 * 16) < 1e-6); });
t('hazne hacmini aşmaz', () => { const r = C.calistir(alan(21, i => i * 0.02), { ...o, proje: true, hazneler: [{ i: 5, j: 10, m3: 20 }] }); e.ok(r.series.at(-1).tank_vol_m3[0] <= 20 + 1e-9); e.ok(r.series.at(-1).tank_in_m3 > 0); });
t('Buca: 80 mm yağmurda kayıtlı sonuca yakın', () => {
  const fs = require('fs'), h = f => { const b = fs.readFileSync(__dirname + '/girdi/' + f); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); };
  const K = JSON.parse(fs.readFileSync(__dirname + '/girdi/kayit_ozeti.json')).mevcut, r = C.calistir({ nx: 201, ny: 201, dx: 4, dem: new Float32Array(h('dem.f32')), bina: new Uint8Array(h('building.u8')), arazi: new Uint8Array(h('landcover.u8')) }, { total_mm: 80, duration_min: 60, inlet_lps: 20, clog_pct: 30 });
  e.ok(Math.abs(r.meta.cum_rain_m3 / K.akisa_gecen_m3 - 1) < 0.001); e.ok(Math.abs(r.meta.flooded_area_max_m2 / K.en_genis_sel_alani_m2 - 1) < 0.06);
});
