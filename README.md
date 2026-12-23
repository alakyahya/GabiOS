# GabiOS

Kişisel çalışma alanı ve yapay zekâ ajanlarının ortak hafızası. Claude, Codex, Antigravity, Hermes, Ollama ve Gemini ile yaptığın bütün konuşmalar tek yerde toplanır. Bu konuşmalardan çıkan kalıcı kararlar ve tercihler, ajanların her yeni çalışmada okuduğu hafızaya dönüşür.

Her şey bilgisayarında çalışır: konuşmaların, kayıtların ve dizinlerin yerel SQLite dosyalarında durur, hiçbir sunucuya gönderilmez. İsteğe bağlı Claude özellikleri (projelerin bulunması, Kâhya, günün çizimi) senin anahtarınla ya da Claude oturumunla çağrı yapar; o iş için gereken kısa alıntılar Claude'a gider, gerisi bilgisayarında kalır. Kâhya'yı Sistem › Kâhya'dan kapatırsan konuşmalar kendiliğinden okunmaz.

Arayüz: <http://127.0.0.1:8790> · Başlatma: `baslat.bat`.

## Kurulum

Gerekenler: **Windows 10/11**, **Python 3.11+** ([python.org](https://www.python.org/downloads/)), **Node.js 20+** ([nodejs.org](https://nodejs.org/)).

```powershell
git clone <repo-adresi> GabiOS
cd GabiOS
.\kurulum.bat
```

`kurulum.bat` sırasıyla:

1. `.venv` içinde Python ortamını kurar ve paketleri yükler.
2. Arayüzü derler (`dist/`).
3. Birkaç soru sorar (`scripts/setup.py`):
   - Sana nasıl hitap edileceği.
   - Çalışma alanı klasörün; dosyaların buradan kataloglanır. Projeler klasörlerden değil, konuşmalarından çıkar.
   - Kasa klasörü; kayıtların Markdown kopyası burada tutulur.
   - Kurulu ajanlara (Codex, Gemini/Antigravity, Hermes) hafıza bağlantısı eklensin mi.
   - Oturum açılınca otomatik başlasın mı.

Sonra `baslat.bat` ile aç. İlk açılışta konuşma geçmişin taranır; bu birkaç dakika sürebilir. Soruları değiştirmek için `scripts/setup.py`'yi yeniden çalıştırman yeter.

Claude Code'u bağlamak için (isteğe bağlı):

```powershell
claude mcp add --scope user gabios -- "<GabiOS klasörü>\.venv\Scripts\python.exe" "<GabiOS klasörü>\scripts\memory_mcp.py"
```

### v1.1.0'dan geçiş

Verilerin yerinde kalır; yeni sürüm ilk açılışta hepsini kendi düzenine taşır. Taşınan veritabanını eski sürüm açamaz, bu yüzden önce bir kopya al.

1. GabiOS penceresini kapat ve `data` klasörünün bir kopyasını al.
2. `git pull` yap, ardından `.\kurulum.bat` dosyasını yeniden çalıştır. Eski cevapların hazır gelir.
3. `baslat.bat` ile aç. Konuşma araması ve dosya dizini ilk dakikalarda arka planda yeniden kurulur.

Ne değişir:

- **Projeler** klasörlerden değil, konuşmalarından çıkar. Claude bağlı ve Kâhya açıksa eski konuşmaların ilk taramadan sonra kendiliğinden okunur (yaklaşık altmış konuşmaya bir çağrı); istemiyorsan önce Kâhya'yı kapat. Claude bağlı değilse eski kartların klasörleri geçerli kalır.
- **Proje kartları:** Ad verdiğin ya da arşivlediğin kartlar olduğu gibi, üzerinde çalıştıkların proje olarak kalır. Hiçbir konuşmanın sözünü etmediği öteki klasör kartları arşive gider; oradan geri alabilirsin. `data/project-aliases.json` ve `data/project-groups.json` artık okunmaz, bir projenin öteki adları kendi kartında durur.
- **Dosya dizini** `data/files.sqlite` olur. Eski `file-catalog.sqlite` ve `unified-search.sqlite` ilk tam taramadan sonra kendiliğinden silinir.
- **Çizimler** olduğu gibi kalır. Hareketli hâllerini istersen Sistem › Ayarlar'dan topluca yeniden çizdirebilirsin.

### Ayar dosyaları

Hepsi `data/` altındadır ve repoya girmez.

| Dosya | Ne işe yarar |
|---|---|
| `data/profile.json` | `{"display_name": "..."}`: arayüzün sana hitabı. |
| `data/paths.json` | `{"home", "workspace", "vault"}`: klasörler. `GABIOS_HOME`, `GABIOS_WORKSPACE`, `GABIOS_VAULT` ortam değişkenleri de olur. |
| `data/anthropic-api-key.txt` | İsteğe bağlı API anahtarı. Sistem › Ayarlar ekranından girilir. |
| `data/api-token.txt` | Yerel yazma uçlarının anahtarı. İlk açılışta kendiliğinden oluşur. |

## Arayüz

Altı alan var; geri kalan her şey bu alanların içinde bir sekme, filtre ya da sağ paneldir.

| Alan | Ne var |
|---|---|
| **Bugün** (`/`, `/gun/AAAA-GG-GG`) | Günün çizimi ve tarihi, hafta şeridi, ne üzerinde çalışıldığı, alınan kararlar, mesaj akışı, günlük notu ve ruh hâli, işler, kaldığın yer. |
| **Takvim** (`/takvim`) | Ay, her günün çizimiyle; günün mesajları ajanlara göre, haftanın projeleri, yılın aylara göre dağılımı. |
| **Projeler** (`/projeler`) | Konuşmalarından bulunan projeler; proje merkezinde özet, iş panosu (sürükle-bırak), kararlar, konuşmalar, geçmiş. Bir projenin adını değiştirebilir, onu başka bir projeyle birleştirebilir ya da "Bu bir proje değil" diyebilirsin; hepsi geri alınır. |
| **Hafıza** (`/hafiza`) | Gelen kutusu (otomatik ayıklama sonrası kalan belirsiz kayıtlar, klavyeyle karar: A onayla, R alma, E düzenle, J/K gezin), filtreli kayıt listesi, bağlantı atlası. |
| **Arşiv** (`/arsiv`) | Konuşmalar (anlamlı başlıklarla) ve okuyucu, dosya kataloğu, kişiler, arşivlenenler. |
| **Sistem** (`/sistem`) | Ajanlar, Kâhya, hafıza sağlığı, depolama, kaynaklar, ayarlar. |

`Ctrl K` her yerden komut paletini açar: gezinme, oluşturma ve kayıt, konuşma ve dosya genelinde arama.

Görsel dil "duvar takvimi" fikrine dayanır: günün büyük rakamı, günün çizimi ve o çizimin renkleri. Üst bant ve vurgular her gün o günün çiziminden gelir; açık ve koyu tema aynı düzenin iki hâlidir. Her ajanın her yerde aynı kalan tek bir rengi vardır. Yazı tipleri: Schibsted Grotesk (arayüz), Newsreader (okuma), IBM Plex Mono (veri).

## Hafıza nasıl dolar

1. **Toplayıcı** izin verilen köklerdeki ajan geçmişlerini okur (`.claude`, `.codex`, `.gemini`, `.ollama`, `Documents/antigravity`, `Documents/Codex`, çalışma alanı, `AppData/Local/hermes`, `AppData/Local/Ollama`). Her ajan oturumu **tek satırda** tutulur. Oturum büyüdükçe satır güncellenir, eski sürümün kimliği `conversation_aliases` tablosunda yeni sürüme yönlenir. Bu sayede eski kaynak bağlantıları kırılmaz.
2. **Projeler** klasörlerden değil, konuşmalardan bulunur:
   - Claude Opus 5.6 senin yaptığın konuşmaları sırayla okur (`backend/project_reader.py`): hangisi hangi projeye ait, hangi proje yeni, hangisinin adı değişmiş. Klasör onun için yalnız bir ipucudur. Yeri belli olmayan yeni bir konuşma birkaç dakika içinde okunur.
   - Ajanların ve betiklerin açtığı konuşmalar Claude'a sorulmadan, anında yerleşir (`backend/links.py`): onları başlatan konuşmaya, aynı klasörde yapılan konuşmalara, andıkları klasörlere ve aynı emrin daha önce gittiği yere bakılır. Hiçbiri yetmezse proje boş kalır.
   - Senin kararın (bir konuşmanın yeri, bir projenin adı, neyin proje olmadığı) her zaman geçerlidir ve Claude'a da söylenir. Kendiliğinden yapılan her ad değişikliği, birleştirme ve çıkarma Kâhya günlüğünde durur ve geri alınır.
   - Claude hiç bağlanmadıysa konuşmanın yapıldığı klasör projeye adını verir; bağlanınca hepsi okunup yeniden yerleşir.
3. **Aday çıkarımı:** Kullanıcı mesajlarındaki kalıcı görünen ifadeler (her zaman, asla, bundan sonra…) aday kayıt olur. Başka bir oturumun, zamanlanmış bir görevin ya da bir programın yazdığı ileti senin sözün sayılmaz: ondan ne kayıt çıkar ne de senin kararın. Kayıt, çıktığı konuşmanın projesine gider ve onunla birlikte taşınır; senin ya da bir ajanın seçtiği proje değişmez. Codex'in kendi hafıza dosyasına yazdığı tercihler de kayıt olur, ama yalnız projesi belliyse: her projede geçerli olanı sen söylersin.
4. **Otomatik ayıklama** (`backend/triage.py`) her adayı gerekçesiyle değerlendirir:
   - Tek seferlik talimatları, soruları, yapıştırılmış görev tariflerini ve ajan günlüklerini arşivler.
   - Benzer ifadeleri tek kayıtta birleştirir.
   - Senin yazdığın kısa ve kalıcı kuralları onaylar.
   - Kalanları gelen kutusuna bırakır. Her karar geri alınabilir; geri aldığın kayıt bir daha otomatik değerlendirilmez.
5. **Kâhya** (`backend/steward.py`) üç saatte bir arka planda çalışır:
   - Gelen kutusunda kalan belirsiz kayıtlara Claude Opus 5.6 ile karar verir.
   - Aynı kararı tekrarlayan kayıtları birleştirir; bir projeye ancak kayıtları değiştiyse yeniden bakar.
   - Boş proje kartlarını son konuşmalardan doldurur, kendi yazdıklarını en fazla günde bir günceller.
   - Senin yazdığın metne dokunmaz. Her işlem Sistem › Kâhya'da gerekçesiyle durur ve tek tıkla geri alınır.

Onaylı (`Geçerli`) kayıtlar ajan bağlamına girer; incelemedekiler girmez. Kayıtlar Obsidian ile düzenlenebilen Markdown dosyalarında da tutulur (kasa klasörü). Dışarıdaki bir değişiklik yaklaşık iki saniyede gelir; eski bir ekranın yazması 409 ile reddedilir.

## Günün çizimi

Her gün için bir çizim yapılır:

- **Plan:** Claude Opus 5.6, o günün gerçek izlerinden (çalışmalar, kararlar, biten işler, günlük notu ve ruh hâli) bir sahne planlar.
- **Çizim:** Claude Opus 5.6 bu planı hareketli bir SVG olarak çizer. Döngü sahneye uyuyorsa kurulur, zorlanmaz.
- **Film:** Çizim bir kez gizli bir tarayıcıda (Chrome, Edge ya da Brave) kısa bir filme alınır; arayüz filmi oynatır, çünkü bir film hareketli bir SVG'den daha az yorar. Kapakta film döner, takvimde açılışta bir tur ve üzerine gelince oynar. Pencere yarım dakika odak dışında kalınca ya da beş dakika dokunulmayınca durur. Hareket, çizimin yanındaki düğmeyle ya da Windows'un "animasyon efektleri" ayarıyla kapanır. Tarayıcı bulunamazsa SVG'nin kendisi oynar.
- **Yeniden çizim:** Eski modelin çizimleri Sistem › Ayarlar'daki düğmeyle topluca, API'nin toplu işlem indirimiyle yarı fiyata yenilenir. Öncekiler `data/day-art-before-*.json.gz` dosyasında saklanır.
- **Güvenlik:** Çizim betik, dış bağlantı ve olay özniteliklerinden temizlenir ve resim olarak sunulur.
- **Zamanlama:** Geçmiş günler arka planda sırayla çizilir. Her gün, bittiği an (gece 00:00) otomatik çizilir ve sıranın en önüne geçer; Bugün ekranındaki düğmeyle istediğin an çizdirebilirsin.

## Claude bağlantısı

Arka plan işleri (projelerin bulunması, Kâhya, çizim) Claude'a şu sırayla ulaşır:

1. **API anahtarı:** `ANTHROPIC_API_KEY` ortam değişkeni ya da `data/anthropic-api-key.txt`. Sistem › Ayarlar ekranından da kaydedilebilir. Kredi biterse, kullanım sınırına ulaşılırsa ya da anahtar reddedilirse bir saat dinlenir.
2. **Claude oturumu:** Claude masaüstü uygulamasıyla gelen Claude Code (`claude -p`), açık oturumunla çalışır. Anahtar yoksa ya da dinlenmedeyse bu kullanılır.

Çağrılar sırayla yapılır; arka plan işleri oturumu aynı anda zorlamaz.

## Depolama

| Dosya | İçerik |
|---|---|
| `data/gabios.sqlite` | Kayıtlar, oturum başına güncel konuşma (sıkıştırılmış), eski kimlik eşlemeleri, konuşmaların kelime dizini, olaylar, çizimler, Kâhya günlüğü |
| `data/files.sqlite` | İzin verilen köklerdeki dosyalar ve hangi dosyanın hangi bölümünde hangi kelimelerin geçtiği. Metnin kopyası tutulmaz, sonuç gösterilirken dosyanın kendisinden okunur. Teknik klasörler (node_modules, .venv, .git…) hiç kaydedilmez; üretilmiş ya da 2 MB üstü metinler yalnızca adıyla durur. Türetilmiştir, silinirse yeniden kurulur. |
| `data/calendar.sqlite` | Tarihli mesajlar (türetilmiş, oturum başına güncellenir) |
| `data/vault-revisions` | Markdown sayfalarının önceki sürümleri, sayfa başına son 40 |
| `archive/conversations` (kasanın yanında) | Her konuşmanın veritabanı dışındaki kopyası, sıkıştırılmış JSON olarak |

Klasörler sürekli taranmaz; neyin değiştiğini Windows'un kendi değişiklik günlüğü (NTFS) söyler. Yazılan bir konuşma birkaç saniye içinde, değişen bir dosya beş dakika içinde dizine girer. Bütün klasörler yalnız günde bir kez baştan sona gezilir.

Bakım her saat kendiliğinden çalışır. Değişen konuşmaların kopyasını yeniler, eksik kopyayı tamamlar, eski tarama olaylarını budar, Markdown sürümlerini sınırlar ve SQLite günlüklerini küçültür. Sistem › Depolama her dosyanın boyutunu gösterir.

## Ajanların işleyişi

Ajanlar MCP (`scripts/memory_mcp.py`, 10 araç) ya da komut satırıyla bağlanır. Protokol: [docs/AGENT-PROTOCOL-v2.md](docs/AGENT-PROTOCOL-v2.md).

```powershell
& '.\.venv\Scripts\python.exe' 'scripts\memory_cli.py' context 'proje ve görev'
```

Bağlam en fazla 1.800 tahmini token döndürür. "Genel" altındaki kural ve tercihlerin başlıkları her cevabın başında gelir (`general_rules`); bir kuralın tamamı yalnız soru onunla ilgiliyse eklenir. Geçmiş ifadeler güncel yetki değildir; güncel kullanıcı talimatı önceliklidir. Yazma uçları `data/api-token.txt` anahtarını ister. Arayüz anahtarı yalnızca aynı kökenden sunulan sayfaya gömülü olarak alır.

## Geliştirme

```powershell
pnpm install
pnpm build                     # dist/ baştan kurulur: hash'li dosyalar, kod bölme, yerel fontlar
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests -p "test_*.py"
& '.\.venv\Scripts\python.exe' tests\verify_mcp.py     # canlı servis gerekir
```

Ön yüz React 19 ve esbuild ile yazılı; ek kütüphane olarak yalnızca lucide-react kullanılır. Kaynak yapısı:

- `src/lib`: API, önbellek ve SSE canlı güncellemeler, yönlendirici, biçimlendirme.
- `src/ui`: Bileşenler.
- `src/shell`: Kabuk, komut paleti, inceleme paneli, oluşturma formu.
- `src/screens/*`: Alanların ekranları.
- `src/film`: Çizimi filme çeviren ve gizli tarayıcıda açılan sayfa.
- `src/styles`: Token'lar, temel, bileşen, kabuk ve ekran stilleri.

Arayüz yoklama yapmaz; servis bir değişiklik olduğunda SSE ile bildirir.

## Lisans

MIT. Ayrıntı için [LICENSE](LICENSE).
