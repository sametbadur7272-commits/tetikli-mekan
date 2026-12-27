# Tetikli Mekân (yarışma rumuzu: BUCASU)

Buca'da ani sağanak selini mahallede tutan ve erken uyaran öneri. **KentFest 2026 Şehircilik Ideathonu ikincisi.** Takım lideri: Samet Badur.

- **Sel dijital ikizi (canlı):** https://sametbadur.vercel.app/bucasu-ikizi/
- **Proje sayfası:** https://sametbadur.vercel.app/projeler/tetikli-mekan/
- **Aynı yöntemi başka mahallede çalıştıran araç:** [mahallem-sel](https://github.com/sametbadur7272-commits/mahallem-sel)

## İçerik

| Klasör | Ne var |
|---|---|
| `ikiz/` | Tek dosyalık 3B sel ikizi: mevcut durum ile proje, aynı yağmurda yan yana |
| `analiz/` | Akış hacmi, su tutma, sensör yeri, uyarı süresi, güvenli rota ve maliyet betikleri; Buca verisi ve 14 test |
| `gorsel/` | Yarışma paftaları |

```bash
cd analiz
pip install -r requirements.txt
python -m pytest -q tests
python hepsini_calistir.py --yagis-mm 80 --sensor-sayisi 6
```

## Sınırlılıklar

- İkiz, 60 dakikada 80 mm yağmurun **kayıtlı** sonucunu gösterir. Sonucu hesaplayan çözücünün kaynağı bu depoda yok.
- Boru ağı ve mahalle dışından gelen akış ikizde yok; mazgal yerleri varsayım.
- Sel yöntemi tek bir olayla (Gaziemir, Akçay Caddesi) karşılaştırıldı. Sonuçlar ön analizdir, resmî uyarı için kullanılamaz.

## Kaynaklar ve lisans

Kod: MIT. Bina ve yollar: © OpenStreetMap katkıcıları (ODbL). Yükseklik: Terrarium (AWS) ve Copernicus DEM GLO-30. Nüfus: TÜİK ADNKS 2025. Çizim sembolleri: CC0. İkizde three.js (MIT) kullanılır. Pilot lise modeli ve paftalar BUCASU ekibinindir. Kod yapay zekâ desteğiyle yazıldı.

**In English:** Flood digital twin and analysis scripts for two neighbourhoods in Buca, İzmir. Second place at the KentFest 2026 Urbanism Ideathon.
