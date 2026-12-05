# GabiOS

Kişisel çalışma alanı ve yapay zekâ ajanlarının ortak hafızası. Claude, Codex, Antigravity, Hermes, Ollama ve Gemini ile yaptığın bütün konuşmalar tek yerde toplanır. Bu konuşmalardan çıkan kalıcı kararlar ve tercihler, ajanların her yeni çalışmada okuduğu hafızaya dönüşür.

Her şey bilgisayarında çalışır: konuşmaların, kayıtların ve dizinlerin yerel SQLite dosyalarında durur, hiçbir sunucuya gönderilmez. İsteğe bağlı Claude özellikleri (Kâhya, günün çizimi) yalnızca senin anahtarınla ya da Claude oturumunla çağrı yapar.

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
   - Çalışma alanı klasörün; buradaki her üst klasör bir proje sayılır.
   - Kasa klasörü; kayıtların Markdown kopyası burada tutulur.
   - Kurulu ajanlara (Codex, Gemini/Antigravity, Hermes) hafıza bağlantısı eklensin mi.
   - Oturum açılınca otomatik başlasın mı.

Sonra `baslat.bat` ile aç. İlk açılışta konuşma geçmişin taranır; bu birkaç dakika sürebilir. Soruları değiştirmek için `scripts/setup.py`'yi yeniden çalıştırman yeter.

Claude Code'u bağlamak için (isteğe bağlı):

```powershell
claude mcp add --scope user gabios -- "<GabiOS klasörü>\.venv\Scripts\python.exe" "<GabiOS klasörü>\scripts\memory_mcp.py"
```

### Ayar dosyaları

Hepsi `data/` altındadır ve repoya girmez.

| Dosya | Ne işe yarar |
|---|---|
| `data/profile.json` | `{"display_name": "..."}`: arayüzün sana hitabı. |
| `data/paths.json` | `{"home", "workspace", "vault"}`: klasörler. `GABIOS_HOME`, `GABIOS_WORKSPACE`, `GABIOS_VAULT` ortam değişkenleri de olur. |
| `data/project-aliases.json` | Proje takma adları: `{"aliases": [{"match": "gelir gider", "project": "Bütçe"}], "common_words": ["kalan"]}`. Klasörü olmayan ya da farklı adla anılan projeler için. `common_words`, aynı zamanda gündelik kelime olan takma adlardır; bunlar metinde ancak bir dosya yolunda ya da "projesi", "uygulaması" gibi bir kelimeyle geçerse sayılır. |
| `data/anthropic-api-key.txt` | İsteğe bağlı API anahtarı. Sistem › Kâhya ekranından girilir. |
| `data/api-token.txt` | Yerel yazma uçlarının anahtarı. İlk açılışta kendiliğinden oluşur. |

## Arayüz

Beş alan var; geri kalan her şey bu alanların içinde bir sekme, filtre ya da sağ paneldir.

| Alan | Ne var |
|---|---|
| **Bugün** (`/`, `/gun/AAAA-GG-GG`, `/takvim`) | Hafta şeridi, günün çizimi, günden kalan çalışma oturumları, alınan kararlar, mesaj akışı, günlük notu ve ruh hâli, işler, kaldığın yer. Takvim sekmesi ayı çizimlerle gösterir. |
| **Projeler** (`/projeler`) | Konuşmalardan çıkarılan etkinlikle proje kartları; proje merkezinde özet, iş panosu (sürükle-bırak), kararlar, konuşmalar, geçmiş. |
| **Hafıza** (`/hafiza`) | Gelen kutusu (otomatik ayıklama sonrası kalan belirsiz kayıtlar, klavyeyle karar: A onayla, R alma, E düzenle, J/K gezin), filtreli kayıt listesi, bağlantı atlası. |
| **Arşiv** (`/arsiv`) | Konuşmalar (anlamlı başlıklarla) ve okuyucu, dosya kataloğu, kişiler, arşivlenenler. |
| **Sistem** (`/sistem`) | Ajanlar, Kâhya, hafıza sağlığı, depolama, kaynaklar, ayarlar. |

`Ctrl K` her yerden komut paletini açar: gezinme, oluşturma ve kayıt, konuşma ve dosya genelinde arama.

Görsel dil "arşiv masası" fikrine dayanır: serin kâğıt griler, mürekkep siyahı ve tarih damgası moru. Her ajanın tek bir rengi vardır (Claude kil turuncusu, Codex yeşil, Hermes eflatun, Antigravity mavi, Ollama arduvaz, Gemini camgöbeği). Açık ve koyu tema aynı özenle tasarlandı. Yazı tipleri: Schibsted Grotesk (arayüz), Newsreader (okuma), IBM Plex Mono (veri).

## Hafıza nasıl dolar

1. **Toplayıcı** izin verilen köklerdeki ajan geçmişlerini okur (`.claude`, `.codex`, `.gemini`, `.ollama`, `Documents/antigravity`, `Documents/Codex`, çalışma alanı, `AppData/Local/hermes`, `AppData/Local/Ollama`). Her ajan oturumu **tek satırda** tutulur. Oturum büyüdükçe satır güncellenir, eski sürümün kimliği `conversation_aliases` tablosunda yeni sürüme yönlenir. Bu sayede eski kaynak bağlantıları kırılmaz.
2. **Aday çıkarımı:** Kullanıcı mesajlarındaki kalıcı görünen ifadeler (her zaman, asla, bundan sonra…) aday kayıt olur.
3. **Otomatik ayıklama** (`backend/triage.py`) her adayı gerekçesiyle değerlendirir:
   - Tek seferlik talimatları, soruları, yapıştırılmış görev tariflerini ve ajan günlüklerini arşivler.
   - Benzer ifadeleri tek kayıtta birleştirir.
   - Senin yazdığın kısa ve kalıcı kuralları onaylar.
   - Kalanları gelen kutusuna bırakır. Her karar geri alınabilir; geri aldığın kayıt bir daha otomatik değerlendirilmez.
4. **Kâhya** (`backend/steward.py`) altı saatte bir arka planda çalışır:
   - Gelen kutusunda kalan belirsiz kayıtlara Claude Haiku 5.5 ile karar verir.
   - Aynı kararı tekrarlayan kayıtları birleştirir.
   - Boş proje kartlarını son konuşmalardan doldurur.
   - Senin yazdığın metne dokunmaz. Her işlem Sistem › Kâhya'da gerekçesiyle durur ve tek tıkla geri alınır.

Onaylı (`Geçerli`) kayıtlar ajan bağlamına girer; incelemedekiler girmez. Kayıtlar Obsidian ile düzenlenebilen Markdown dosyalarında da tutulur (kasa klasörü). Dışarıdaki bir değişiklik yaklaşık iki saniyede gelir; eski bir ekranın yazması 409 ile reddedilir.

## Günün çizimi

Her gün için bir çizim yapılır:

- **Plan:** Claude Haiku 5.5, o günün gerçek izlerinden (çalışmalar, kararlar, biten işler, günlük notu ve ruh hâli) bir sahne planlar.
- **Çizim:** Claude Sonnet 5.5 bu planı SVG olarak çizer.
- **Güvenlik:** Çizim betik, dış bağlantı ve olay özniteliklerinden temizlenir ve resim olarak sunulur.
- **Zamanlama:** Geçmiş günler arka planda sırayla çizilir. Her gün, bittiği an (gece 00:00) otomatik çizilir ve sıranın en önüne geçer; Bugün ekranındaki düğmeyle istediğin an çizdirebilirsin.

## Claude bağlantısı

Arka plan işleri (çizim, Kâhya) Claude'a şu sırayla ulaşır:

1. **API anahtarı:** `ANTHROPIC_API_KEY` ortam değişkeni ya da `data/anthropic-api-key.txt`. Sistem › Kâhya ekranından da kaydedilebilir. Kredi biterse, kullanım sınırına ulaşılırsa ya da anahtar reddedilirse bir saat dinlenir.
2. **Claude oturumu:** Claude masaüstü uygulamasıyla gelen Claude Code (`claude -p`), açık oturumunla çalışır. Anahtar yoksa ya da dinlenmedeyse bu kullanılır.

Çağrılar sırayla yapılır; arka plan işleri oturumu aynı anda zorlamaz.

## Depolama

| Dosya | İçerik |
|---|---|
| `data/gabios.sqlite` | Kayıtlar, oturum başına güncel konuşma, eski kimlik eşlemeleri, konuşma arama dizini, olaylar, çizimler, Kâhya günlüğü |
| `data/file-catalog.sqlite` | İzin verilen köklerdeki dosyalar. Teknik klasörler (node_modules, .venv, .git…) hiç kaydedilmez. Üretilmiş ya da 2 MB üstü metinler yalnızca adıyla tutulur. |
| `data/unified-search.sqlite` | Dosya metinlerinin tam metin dizini (türetilmiş, silinirse yeniden kurulur) |
| `data/calendar.sqlite` | Tarihli mesajlar (türetilmiş, oturum başına güncellenir) |
| `data/vault-revisions` | Markdown sayfalarının önceki sürümleri, sayfa başına son 40 |

Bakım her saat kendiliğinden çalışır. Eski tarama olaylarını budar, Markdown sürümlerini sınırlar ve SQLite günlüklerini küçültür. Sistem › Depolama her dosyanın boyutunu gösterir.

## Ajanların işleyişi

Ajanlar MCP (`scripts/memory_mcp.py`, 10 araç) ya da komut satırıyla bağlanır. Protokol: [docs/AGENT-PROTOCOL-v2.md](docs/AGENT-PROTOCOL-v2.md).

```powershell
& '.\.venv\Scripts\python.exe' 'scripts\memory_cli.py' context 'proje ve görev'
```

Bağlam en fazla 1.800 tahmini token döndürür. Geçmiş ifadeler güncel yetki değildir; güncel kullanıcı talimatı önceliklidir. Yazma uçları `data/api-token.txt` anahtarını ister. Arayüz anahtarı yalnızca aynı kökenden sunulan sayfaya gömülü olarak alır.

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
- `src/screens/*`: Beş alanın ekranları.
- `src/styles`: Token'lar, temel, bileşen, kabuk ve ekran stilleri.

Arayüz yoklama yapmaz; servis bir değişiklik olduğunda SSE ile bildirir.

## Lisans

MIT. Ayrıntı için [LICENSE](LICENSE).
