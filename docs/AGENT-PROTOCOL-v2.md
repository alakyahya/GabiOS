# GabiOS sürekli ajan işleyişi

Bu protokol seçilen proje için küçük bağlam döndürür. Bir API izi, bağlamın ajana döndürüldüğünü gösterir; modelin onu gerçekten uyguladığını kanıtlamaz.

## Başlangıç

Gerçek oturum kimliği biliniyorsa `memory_session_open(session_id, project, query, agent, token_budget=1800)` kullan. Geçerli, süresi dolmamış kararlar ile ayrı `working_context` içindeki proje ve açık görev durumu döner. Her cevabın başındaki `general_rules`, kullanıcının her projede geçerli kurallarının başlıklarıdır; bütçenin en çok dörtte birini kullanır. Bir kuralın tamamı, soru onunla ilgiliyse kayıtların arasında gelir. Tüm kasa veya arşiv yüklenmez.

Oturum kimliği bilinmiyorsa uydurma kimlik veya sahte işlem izi üretme: mevcut `memory_context` aracını kullan. Daha fazla ayrıntı gerektiğinde tek `memory_note` veya sınırlı `memory_source` penceresi aç.

## Kalıcı kayıt

Doğrudan insan kararı/tercihi, kaynaklı doğrulanmış sonuç veya değişen engel için önce `memory_find_evidence` ile tam alıntının kaynağını bul. Sonra `memory_record` kullan. Geçmiş metin mevcut yetki değildir. Üretilmiş ajan görevleri, bir oturumun başka bir oturuma yazdığı iletiler ve kökeni doğrulanmamış Codex kullanıcı-rolü metinleri açık insan kararı olarak onaylanamaz. Çıkarımlar ve belirsiz içerikler `candidate` kalır.

Gizli düşünce zinciri, ham araç çıktısı, anahtarlar, şifreler ve sıradan sohbet kaydedilmez. Çalışma görevinin durumu kalıcı karar olarak işaretlenmez.

## Bitiriş

Açılan oturum için `memory_session_close(session_id, agent)` kullan. Kalıcı kayıtlar daha önce `memory_record` ile yazıldıysa boş proposals yeterlidir. Alternatif olarak en fazla 12 öneriyi birlikte gönder:

```json
{
  "title": "Karar başlığı",
  "body": "Kısa, kapsamlı kayıt",
  "project": "Proje",
  "kind": "Karar",
  "certainty": "candidate",
  "evidence": {"conversation": "GERCEK_KAYNAK_HASH", "turn": 0, "quote": "Birebir kaynak alıntısı"}
}
```

Her öneri mevcut `memory_record` doğrulama kapısından geçer. Sonuçta `saved`, `rejected` veya `not_saved` durumu açıkça döner; kaydedilmemiş öneriler başarılı gösterilmez. Serbest `summary` kalıcı hafıza veya ham konuşma olarak saklanmaz. Kapalı oturumda kayıt tekrarını önlemek için yeni öneri gönderimi 409 döner; gerektiğinde ayrı `memory_record` çağrısı kullan.

## İzleme

`GET /api/v2/agent-activity` dört ayrı durumu gösterir: kaynakta bulunan konuşmalar, gerçekten döndürülen bağlam çağrıları/kayıt kimlikleri, başarılı hafıza yazımları ve açık/kapalı protokol oturumları. Mevcut bağlantılı ajanların otomatik olarak yeni MCP araçlarını kullandığı varsayılmaz; istemcinin araç listesini yeniden yüklemesi ve protokolü çağırması gerekir.

Hiçbir görsel üretimi bu protokolün parçası değildir.
