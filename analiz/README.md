# BUCASU – Final Günü Analiz Araç Seti

2026 KentFest Şehircilik Ideathonu finali ("Tetikli Mekân") için **tamamen çevrimdışı** çalışan, karar/tasarım içermeyen hesaplama araç setidir. Tüm varsayılan parametreler `config.yaml` dosyasından okunur; her çalıştırmada kullanılan varsayımlar ekrana ve `cikti/varsayimlar.txt` dosyasına yazılır.

## Kurulum

```bash
pip install -r requirements.txt
python -m pytest -q tests          # 14 test
python hepsini_calistir.py --yagis-mm 80 --sensor-sayisi 6
```

Buca verisi `veri/` klasöründedir (hücreler, OSM bina ve yolları, 30 m yükseklik, nüfus tahmini). Çıktılar `cikti/` klasörüne yazılır.

### Çevrimdışı Fontlar (`fontlar/`) ve QGIS
- Türkçe karakterleri (`ğ, ş, ı, İ, ö, ü, ç, ³, ≈`) tam destekleyen açık lisanslı fontları (ör. Noto Sans / Noto Sans Display, OFL lisansı) `fontlar/` klasörüne koyun.
- Python görselleri `fontlar/` klasöründen yükler; klasör boşsa uyarı verip `DejaVu Sans` ile devam eder.
- **QGIS için:** QGIS projesini açmadan önce `fontlar/` içindeki `.ttf` dosyalarını Windows'a kurun (sağ tık → Yükle).

## Betikler, Girdiler ve Çıktılar

1. **`akis_hacmi.py` (Betik 1 – Yüzey Akış Hacmi)**
   - **Girdi:** Hücre poligonları (`.gpkg`), binalar, yollar, DEM (`.tif`), yeşil alan CSV, yağış `P` (mm, varsayılan `80.0`), toprak grubu (`C`).
   - **Çıktı:** `akis_hacmi.gpkg`, `akis_hacmi.csv`, `akis_hacmi.png`, `akis_yollari.gpkg`, `vrb_memba_havzasi.gpkg`, `havza_giris_noktalari.gpkg`, `akis_yollari_ve_havza.png`.
   - **Örnek komut:**
     ```bash
     python akis_hacmi.py --yagis-mm 80 --toprak-grubu C --cikti-dizini cikti
     ```

2. **`tutma_kapasitesi.py` (Betik 2 – Önce/Sonra Tutma Kapasitesi)**
   - **Girdi:** Betik 1 çıktısı `akis_hacmi.gpkg` ve kullanıcının final günü çizdiği müdahale poligon katmanı (`tur`, `derinlik_m` veya `kapasite_m3`, `ad`).
   - **Çıktı:** `tutma_kapasitesi.gpkg`, `tutma_kapasitesi.csv`, `tutma_ozet.csv`, `tutma_kapasitesi.png`.
   - **Örnek komut:**
     ```bash
     python tutma_kapasitesi.py --mudahale kullanici_mudahale.gpkg --yagis-mm 80
     ```

3. **`sensor_yerlesimi.py` (Betik 3 – Sensör Yerleşimi)**
   - **Girdi:** Hücreler, yollar, akış birikimi rasterı, `havza_giris_noktalari.gpkg`, sensör sayısı `k`, kapsama yarıçapı (m), opsiyonel `--zorunlu-havza-girisi` / `--zorunlu-noktalar`.
   - **Çıktı:** `sensor_yerlesimi.gpkg`, `sensor_yerlesimi.csv`, `sensor_yerlesimi.png`.
   - **Örnek komut:**
     ```bash
     python sensor_yerlesimi.py --sensor-sayisi 5 --yaricap-m 150 --zorunlu-havza-girisi
     ```

4. **`uyari_kapsama.py` (Betik 4 – Çok Kanallı Uyarı Kapsaması)**
   - **Girdi:** Hücreler, dasimetrik nüfus CSV, SMS/komşu oranları, opsiyonel `--muhtarlik` ve `--bilgi-noktalari` nokta katmanları.
   - **Çıktı:** `uyari_kapsama.gpkg`, `uyari_kapsama.csv`, `uyari_ozet.csv`, `uyari_kapsama.png`.
   - **Örnek komut:**
     ```bash
     python uyari_kapsama.py --sms-penetrasyon 0.85 --komsu-kapsama 0.45
     ```

5. **`pafta_gorsel.py` (Betik 5 – Pafta Görselleri, 200 dpi)**
   - **Girdi:** Betik 1–4 `.gpkg` çıktıları.
   - **Çıktı:** `pafta_01_akis.png`, `pafta_02_tutma.png`, `pafta_03_sensor.png`, `pafta_04_uyari.png`.

6. **`ozet_sayilar.py` (Betik 6 – Sunum Özet Tablosu)**
   - **Girdi:** Betik 1–4 `.csv` çıktıları.
   - **Çıktı:** `ozet_sayilar.csv`, `ozet_sayilar.png`.

7. **`esik_egrisi.py` (Betik 7 – Yağış–Akış Eğrisi)**
   - **Girdi:** Betik 1 çıktısı (`akis_hacmi.gpkg`, `vrb_memba_havzasi.gpkg`), `P = 5–100 mm` (`5 mm` adım), toprak grubu (`C`).
   - **Çıktı:** `esik_egrisi.csv`, `esik_egrisi.png`.
   - **Örnek komut:**
     ```bash
     python esik_egrisi.py --toprak-grubu C --cikti-dizini cikti/analiz
     ```

8. **Kriter Güçlendirme Modülleri (Yalnızca Hesap Aracı)**
   - **`tepe_akis.py`**: Kirpich $T_c$, SCS Tip II 24 saatlik tasarım yağışı ve SCS üçgen birim hidrografı (önce/sonra `tepe_akis_hidrograf.csv`, `tepe_akis_ozet.csv`, `tepe_akis.png`).
   - **`uyari_suresi.py`**: Sensör ve havza giriş noktaları için eğime bağlı yüzey akış hızıyla uyarı süresi (`uyari_suresi.csv`, `uyari_suresi.gpkg`, `uyari_suresi.png`).
   - **`butunlesme_tablosu.py`**: Müdahale katmanındaki kurumsal/mekânsal alanları okur, eksik alan varsa uyarır (`butunlesme_tablosu.csv`, `butunlesme_tablosu.pdf`).
   - **`guvenli_rota.py`**: Yaya ağında risk cezalı güvenli rota ve `%8` eğim kısıtlı engelli rotası (`guvenli_rota.csv`, `guvenli_rota.gpkg`, `guvenli_rota.png`).
   - **`kart_gostergeleri.py`**: `--kart` (`elektrifikasyon` / `sifir_atik` / `yesil_sanayi` / `farkindalik` / `hepsi`).
   - **`maliyet.py`**: `config.yaml`'dan birim maliyetler (boş bırakılabilir, `kaynak` alanı zorunlu) ile müdahale/toplam/`m³` başı maliyet (`maliyet.csv`, `maliyet_ozet.csv`, `maliyet.png`).

## Tümünü Tek Komutla Çalıştırma
```bash
python hepsini_calistir.py --yagis-mm 80 --mudahale kullanici_mudahale.gpkg --sensor-sayisi 5
```

## Kart Çıkınca
Final günü seçilen tema kartına göre hazırlanacak girdi katmanı ve çalıştırılacak tek satırlık komutlar:

1. **Elektrifikasyon**
   - **Girdi katmanı:** Çatı poligon katmanı (`catilar.gpkg`; alanlar: `ad`, `geometry`).
   - **Komut:**
     ```bash
     python kart_gostergeleri.py --kart elektrifikasyon --catilar catilar.gpkg --cikti-dizini cikti
     ```

2. **Sıfır Atık**
   - **Girdi katmanı:** Çalışma alanı yol çizgi katmanı (`yollar.gpkg`; alanlar: `osm_id`, `highway`, `geometry`) ve Betik 1 çıktısı (`akis_hacmi.gpkg`).
   - **Komut:**
     ```bash
     python kart_gostergeleri.py --kart sifir_atik --yollar yollar.gpkg --akis-gpkg cikti/akis_hacmi.gpkg --cikti-dizini cikti
     ```

3. **Yeşil Sanayi**
   - **Girdi katmanı:** Betik 2 çıktısı (`tutma_mudahale_detay.csv`; alanlar: `ad`, `tur`, `alt_katman_m3`).
   - **Komut:**
     ```bash
     python kart_gostergeleri.py --kart yesil_sanayi --cikti-dizini cikti
     ```

4. **Farkındalık**
   - **Girdi katmanı:** Su izi direği nokta katmanı (`direkler.gpkg`; alanlar: `ad`, `geometry`) ve `uyari_kapsama.gpkg` / `nufus.csv`.
   - **Komut:**
     ```bash
     python kart_gostergeleri.py --kart farkindalik --direkler direkler.gpkg --cikti-dizini cikti
     ```

---

## Final günü adım adım

1. **QGIS'te tasarım katmanını açma:**
   - Boş şablon katmanı olan `tasarim.gpkg` (`layer: tasarim`, EPSG:5253) dosyasını sürükleyip bırakın ve **Düzenlemeyi Aç (Toggle Editing)** düğmesine tıklayın.
2. **Alanları girme:**
   - Çizdiğiniz her çokgen için şu alanları doldurun:
     - `tip`: `su_meydani`, `yagmur_bahcesi`, `gecirgen_kaplama`, `yeralti_depo`, `biyo_hendek` veya `biyo_hendek_kademeli`
     - `derinlik_m`: yüzey biriktirme derinliği (metre, örn. `0.30`)
     - `mekan_adi`: mekân adı (örn. `Bahçekapı Parkı`)
     - `mekan_turu` (opsiyonel): `okul`, `park` veya `otopark`
   - Katmanı kaydedin (**Save Layer Edits**).
3. **Tek komutla final akışını çalıştırma:**
   ```bash
   python final_akis.py --tasarim tasarim.gpkg --kart <elektrifikasyon|sifir_atik|yesil_sanayi|farkindalik> --cevrimdisi
   ```
   - Hazırlık kontrolü için:
     ```bash
     python hazirlik_kontrol.py --config config.yaml
     ```
4. **Çıktılar nerede:**
   - Özet tablo: `cikti/final/final_ozet_tablo.csv` (`no, mekan_adi, tip, alan_m2, tutulan_m3, bosalma_saat, maliyet_tl, kim_yapar, kim_oder`)
   - Pafta etiket listesi: `cikti/final/pafta_etiket_listesi.txt`
   - Seçilen tema kartı göstergeleri: `cikti/final/kart_gostergeleri_<kart>.csv` ve `.png`
   - Boş A1 paftalar ve QGIS şablonları: `bos_pafta/A1_pafta_1..2.pdf`, `.svg`, `.qpt`
   - Vektör sembol ve tarama kitaplığı: `kitaplik/*.svg` (`LISANS.txt`: CC0)
   - *Not: Test çıktıları `test_verisi/cikti_tam/` altında tutulur; Buca çıktılarına karışmaz.*

---

## Genel Çizim Araçları (`cizim/`) ve Boş YAML Şablonları

Tüm araçlar `--cevrimdisi` çalışır, `fontlar/` içindeki Noto Sans fontunu ve `cizim/stil.yaml` paletini kullanır.

1. **`cizim/vaziyet_ciz.py`:**
   ```bash
   python cizim/vaziyet_ciz.py --tasarim tasarim.gpkg --final-tablo cikti/final/final_ozet_tablo.csv --cikti cikti/vaziyet --cevrimdisi
   ```
2. **`cizim/kesit_ciz.py`** (boş `kesit.yaml` şablonu):
   ```yaml
   baslik: ""
   genislik_m:
   katmanlar:
     - ad: ""
       kalinlik_m:
       tarama: ""
       renk: ""
   su_seviyeleri:
     kuru_gun_m:
     saganak_m:
   siluetler:
     - x_m:
       tur: ""
       etiket: ""
   ```
   ```bash
   python cizim/kesit_ciz.py --yaml kesit.yaml --cikti cikti/kesit --cevrimdisi
   ```
3. **`cizim/diyagram_ciz.py`** (boş `diyagram.yaml` şablonu):
   ```yaml
   baslik: ""
   duzen: ""  # yatay_zincir | dikey_akis | dongu
   kutular:
     - baslik: ""
       metin: ""
       renk: ""
   ```
   ```bash
   python cizim/diyagram_ciz.py --yaml diyagram.yaml --cikti cikti/diyagram --cevrimdisi
   ```
4. **`cizim/pafta_yerlestir.py`** (boş `duzen.yaml` şablonu):
   ```yaml
   pafta_no: ""
   tarih: ""
   kaynak_satiri: ""
   metinler:
     - baslik: ""
       baslik_pt:
       metin: ""
       metin_pt:
       x_mm:
       y_mm:
   gorseller:
     - yol: ""
       baslik: ""
       x_mm:
       y_mm:
       w_mm:
       h_mm:
   ```
   ```bash
   python cizim/pafta_yerlestir.py --yaml duzen.yaml --cikti cikti/pafta_1 --cevrimdisi
   ```
5. **`cizim/sunum_uret.py`** (boş `sunum.yaml` şablonu):
   ```yaml
   slaytlar:
     - baslik: ""
       gorsel: ""
       kirp: []
   ```
   ```bash
   python cizim/sunum_uret.py --yaml sunum.yaml --cikti cikti/sunum --cevrimdisi
   ```
