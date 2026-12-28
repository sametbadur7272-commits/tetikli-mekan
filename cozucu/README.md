# BUCASU açık sel çözücüsü

Buca'daki 800×800 m alanda, 4 m hücrelerle, yağmur suyunun sokaklardaki akışını hesaplar. Aynı `cozucu.js` dosyası hem Node'da hem [sel ikizinde](https://sametbadur.vercel.app/bucasu-ikizi/) çalışır.

**Neden yeniden yazıldı:** Yarışmada sunulan sonucu üreten ilk çözücünün kaynağı elde yok. Bu kod, ikizde anlatılan yöntemi sıfırdan uygular. Özgün kod değildir.

## Yöntem

1. Yağışın akışa geçen kısmı: SCS-CN. Yol ve çatı 98, açık alan 85, yeşil alan 74; yağış üçgen dağılır, tepe sürenin %40'ında.
2. Akış: iki boyutlu sığ su denklemlerinin yerel ataletli biçimi (Bates, Horritt ve Fewtrell, 2010, *Journal of Hydrology* 387; LISFLOOD-FP).
3. Binalar suyu geçirmez; çatı suyu en yakın açık hücreye verilir.
4. Mazgal: 20 yol hücresine (320 m² yol) bir mazgal; kapasite yol yüzeyine yayılır. Kenardan su dışarı akar.
5. Projeli durum: 9 hazne, CN %8 düşük, tıkanma en çok %10.

## Kayıtlı sonuçla karşılaştırma (60 dakikada 80 mm)

| Gösterge | Mevcut: kayıt | Mevcut: bu kod | Proje: kayıt | Proje: bu kod |
|---|---:|---:|---:|---:|
| En geniş sel alanı, 15 cm üstü (m²) | 24.784 | 25.824 | 19.440 | 19.728 |
| Akışa geçen yağış (m³) | 37.094 | 37.094 | 27.086 | 27.086 |
| Kenardan çıkan (m³) | 13.605 | 14.413 | 8.282 | 8.742 |
| Mazgala giren (m³) | 8.271 | 8.596 | 6.991 | 7.782 |
| Hazneye giren (m³) | – | – | 2.875 | 3.210 |
| En derin nokta (m) | 4,55 | 4,70 | 3,34 | 3,12 |

15 cm üstü su basan hücrelerin örtüşmesi (kesişim / birleşim) mevcut durumda 0,85, projeli durumda 0,84.

**Bu bağımsız bir doğrulama değildir.** CN değerleri, yağış biçimi, hazne alanları ve mazgal giriş kuralı aynı kayda bakılarak belirlendi. Karşılaştırma yalnızca yeniden yazımın ilk çözücüye ne kadar benzediğini gösterir; sahadaki gerçek sele uygunluğu göstermez.

## Sınırlılıklar

- Boru ağı ve mahalle dışından gelen su yok. Mazgal yerleri varsayım.
- Yükseklik verisi (Terrarium) sokak ayrıntısını tam yakalamaz; çukurlarda derinlik abartılı olabilir.
- Ön analizdir; mühendislik kararı ya da uyarı için kullanılamaz.

Kod: MIT, yapay zekâ desteğiyle yazıldı. Yükseklik: Terrarium (AWS). Bina ve yol: © OpenStreetMap katkıcıları (ODbL).
