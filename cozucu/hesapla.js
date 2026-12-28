#!/usr/bin/env node
/* Kullanım: node hesapla.js [--yagis 80] [--sure 60] [--mazgal 20] [--tikanma 30] [--proje] [--karsilastir] [--cikti sonuc.json] */
const fs = require('fs'), yol = require('path'), C = require('./cozucu.js'), D = yol.join(__dirname, 'girdi');
const a = process.argv.slice(2), al = (k, v) => { const i = a.indexOf('--' + k); return i < 0 ? v : a[i + 1]; };
const ham = f => { const b = fs.readFileSync(yol.join(D, f)); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); };
const g = JSON.parse(fs.readFileSync(yol.join(D, 'grid.json'))), sen = JSON.parse(fs.readFileSync(yol.join(D, 'senaryo.json')));
const girdi = { nx: g.nx, ny: g.ny, dx: g.dx, dem: new Float32Array(ham('dem.f32')), bina: new Uint8Array(ham('building.u8')), arazi: new Uint8Array(ham('landcover.u8')) };
const kos = proje => C.calistir(girdi, { total_mm: +al('yagis', 80), duration_min: +al('sure', 60), inlet_lps: +al('mazgal', 20), clog_pct: +al('tikanma', 30), proje, hazneler: sen.tanks });
const ozet = r => { const l = r.series[r.series.length - 1]; return { en_genis_sel_alani_m2: r.meta.flooded_area_max_m2, akisa_gecen_m3: Math.round(r.meta.cum_rain_m3), kenardan_cikan_m3: Math.round(l.out_m3), mazgala_giren_m3: Math.round(l.drain_m3), hazneye_giren_m3: Math.round(l.tank_in_m3), en_derin_m: +Math.max(...r.series.map(x => x.max_depth_m)).toFixed(2), denge_hatasi_m3: +r.meta.final_balance_err_m3.toFixed(4) }; };
if (a.includes('--karsilastir')) {
  const K = JSON.parse(fs.readFileSync(yol.join(D, 'kayit_ozeti.json')));
  for (const [ad, p] of [['mevcut', false], ['proje', true]]) { const r = ozet(kos(p)), t = {}; for (const k in K[ad]) t[k] = { kayit: K[ad][k], acik_cozucu: r[k], 'fark_%': +((r[k] / K[ad][k] - 1) * 100).toFixed(1) }; console.log('\n' + ad); console.table(t); }
} else { const r = ozet(kos(a.includes('--proje'))); console.log(r); if (al('cikti')) fs.writeFileSync(al('cikti'), JSON.stringify(r, null, 1)); }
