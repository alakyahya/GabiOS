"""Automatic review of memory candidates.

Candidates come from a coarse keyword scan of past conversations, so most of them are
one-off task instructions, pasted prompts, questions or agents' dated progress logs.
Each candidate gets one of three verdicts, always with a human-readable reason:

  dismiss  -> archived as out of scope (excluded_curation); the source stays intact
  approve  -> becomes a valid record; only short, durable, first-person rules or
              preferences written by the user, never agent claims
  review   -> stays in the inbox, ranked by how likely it is to matter

Every automatic decision is reversible from the interface; a record the user has
touched is never re-triaged.
"""
import re
import unicodedata
from .core import now, source_key

VERSION = 3
DURABLE = re.compile(r'\b(her zaman|daima|hep|bundan sonra|bundan böyle|artık hep|asla|hiçbir zaman|hiç bir zaman|kesinlikle|her konuşmada|her seferinde|varsayılan olarak|unutma)\b', re.I)
PREFERENCE = re.compile(r'(istiyorum|istemiyorum|sevmiyorum|seviyorum|tercih|olmalı|olsun|kullan|kullanma|dokunma|yapma|konuş|yaz\b|cevap ver|sor\b|sorma)', re.I)
QUESTION = re.compile(r'\?|\b(mı|mi|mu|mü|mısın|misin|musun|müsün|mıyız|miyiz|muyuz|müyüz)\b\s*[.!]*\s*$|\b(neden|nasıl|ne yapabiliriz|sence|ne dersin|olur mu|yapabilir miyiz|mümkün mü)\b', re.I)
ONE_OFF = re.compile(r'\b(şimdi|şu an|şuan|hemen|bugün|bu gece|yarın sabah|bu sefer|bu seferlik|şimdilik|devam et|kaldığı yerden|kaldığın yerden|bitirmeden durma|başla|dene|test et|kontrol et|düzelt|onar|çalıştır|kur\b|yükle|indir|bak\b|incele|oku|uyuyor olacağım|işin bitince)\b', re.I)
TASK_SPEC = re.compile(r'^\s*(##|#|\[|\{|<|```|- id:|id:|Üretilecekler|Story:|GÖREV|Görev \d|Kural \d|Sağ panel|Sol panel|Adım \d|\d+\.\s*\*\*)', re.I)
DATED_LOG = re.compile(r'^\s*(\d{1,2}\s*(Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|Ağustos|Eylül|Ekim|Kasım|Aralık|Oct|Sep|Nov)|\d{4}-\d{2}-\d{2}|\d{1,2}\s*(Oct|Sep)\b|hourly|operator QA)', re.I)
PATH = re.compile(r'[A-Za-z]:\\|\\\\|/[\w.-]+/[\w.-]+|`[^`]+\.(py|js|jsx|ts|css|md|json|bat)`')
MARKUP = re.compile(r'(\n\s*[-*]\s+.*){3,}|\n\s*\d+\.\s+.*\n\s*\d+\.\s+', re.M)
BROKEN = re.compile('�')
# Words that tie an instruction to one moment, file or object; such text is never auto-approved.
SPECIFIC = re.compile(r'\b(onu|bunu|şunu|bunları|onları|bunun|onun|böyle|şöyle|öyle|bu kanka|hepsini|lütfen|yeniden yap|tekrar yap|ekle|revize|güncelle|ayarla|yerleştir|kaydet|linki|görsel \d|sahne\d|ekranın|şu kısım|bu dosya|bu klasör|şuraya|buraya)\b|%|x:|@\[', re.I)
# A reply such as "tabi ki böyle yapalım" only makes sense next to the message it answers.
REPLY = re.compile(r'^\W*(tabi|tabii|tamam|okey|ok|evet|hayır|olur|peki|aynen|süper|harika|güzel|anladım|tamamdır)\b', re.I)
GENERATED_VOICE = re.compile(r'^\s*(Primary Request|Kullanıcı (tekrar )?(hatırlattı|istedi|belirtti)|Önceki kullanıcı kuralı|SON İNSAN|Kurallar:|ÖNEMLİ:)|\b(Kullanıcının|kullanıcı kararı|bu sohbetin|hedefinin|kalıcı çalışma alanı|olağan ilerlemede)\b', re.I)
AGENT_CLAIM_KINDS = {'result', 'verified_result', 'Sonuç', 'decision'}


def normalized(text):
    text = unicodedata.normalize('NFKC', str(text)).casefold().replace('ı', 'i')
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    return re.sub(r'[^\w]+', ' ', text).strip()


_CODEX = {'meta': None}


def is_human(source):
    """Codex marks subagent prompts as role=user; native thread metadata tells them apart."""
    origin = (source.get('source_origin') or {}).get('kind')
    if origin:
        return origin in ('human', 'user_role')
    if source.get('agent') != 'Codex':
        return True
    if _CODEX['meta'] is None:
        try:
            from .sources import codex_metadata
            _CODEX['meta'] = codex_metadata()
        except Exception:
            _CODEX['meta'] = {}
    meta = _CODEX['meta'].get(source.get('session_id'))
    if not meta:
        return False
    from .sources import codex_origin
    return codex_origin(meta)['kind'] == 'human'


def human_sources(n):
    return [s for s in n.get('sources', []) if s.get('role') == 'user' and is_human(s)]


def assess(n):
    """Return (verdict, reason, score, kind)."""
    body = (n.get('body') or '').strip()
    quote = (n.get('quote') or body).strip()
    text = quote or body
    origin = n.get('origin') or 'history_candidate'
    sessions = {(s.get('agent'), s.get('session_id')) for s in n.get('sources', []) if s.get('session_id')}

    if BROKEN.search(text):
        return 'dismiss', 'Karakter kodlaması bozuk bir kopya; düzgün hâli ayrıca değerlendiriliyor.', 0, None
    if origin == 'agent_record':
        if DATED_LOG.search(body) or n.get('kind') in AGENT_CLAIM_KINDS:
            return 'dismiss', 'Ajanın tarihli çalışma günlüğü. Geçmiş olarak arşivde kalır, kalıcı hafıza değildir.', 0, None
        return 'review', 'Ajan önerisi; kaynaklı ama insan onayı yok.', 40, None
    if DATED_LOG.search(text):
        return 'dismiss', 'Tarihli durum notu; o günkü işi anlatıyor, kalıcı bir kural değil.', 0, None
    if TASK_SPEC.search(text) or (MARKUP.search(text) and len(text) > 220):
        return 'dismiss', 'Yapıştırılmış görev tarifi veya istem şablonu; tek bir işe ait.', 0, None
    if GENERATED_VOICE.search(text):
        return 'dismiss', 'Ajanın kullanıcı adına yazdığı özet veya talimat; senin kendi ifaden değil.', 0, None
    if len(text) > 600:
        return 'dismiss', 'Çok uzun talimat; tek bir göreve ait ayrıntılı istek.', 0, None
    if QUESTION.search(text):
        return 'dismiss', 'Soru veya fikir alışverişi; karar değil.', 0, None

    durable = bool(DURABLE.search(text))
    preference = bool(PREFERENCE.search(text))
    one_off = bool(ONE_OFF.search(text))
    path = bool(PATH.search(text))
    if one_off and not durable:
        return 'dismiss', 'O anki işe dair tek seferlik talimat.', 0, None
    if not durable and not preference:
        return 'dismiss', 'Kalıcı bir kural veya tercih ifadesi içermiyor.', 0, None

    score = 20 + 25 * durable + 10 * preference + 15 * min(len(sessions) - 1, 2) - 15 * one_off - 10 * path - max(0, len(text) - 250) // 25
    kind = 'Kural' if re.search(r'\b(asla|hiçbir zaman|hiç bir zaman|dokunma|yapma|kullanma)\b', text, re.I) else 'Tercih'
    # Auto-approval is reserved for short, durable, user-written statements without one-off context.
    specific = bool(SPECIFIC.search(text)) or bool(REPLY.search(text))
    score -= 15 * specific
    if score < 35:
        return 'dismiss', 'Kalıcı olduğu belirsiz ve tek bir işe bağlı görünüyor; düşük öncelikli olarak arşivlendi.', score, kind
    protective = bool(re.search(r'\b(dokunma|değişiklik yapma|çalışma)\b', text, re.I))
    if durable and not one_off and not specific and (not path or protective) and len(text) <= 220 and human_sources(n) and score >= 40:
        where = f' {len(sessions)} ayrı konuşmada tekrarlandı.' if len(sessions) > 1 else ''
        return 'approve', f'Senin yazdığın kısa ve kalıcı bir {kind.lower()} ifadesi.{where}', score, kind
    return 'review', ('Kalıcı olabilir ama bağlamı belirsiz.' if durable else 'Tercih gibi görünüyor ama süresi belirsiz.'), score, kind


def candidates(store):
    for n in store.all_notes():
        if n.get('entity_type') or n.get('archived') or n.get('superseded_by'):
            continue
        triage = n.get('triage') or {}
        if n.get('triage_locked') or triage.get('undone_at') or triage.get('version') == VERSION:
            continue
        if triage.get('verdict') in ('approve', 'dismiss', 'review') and (n.get('reviewed_by') in ('auto_triage', '', None)):
            # Earlier automatic decisions are re-evaluated when the rules change; user decisions never are.
            n['status'] = triage.get('previous_status') or 'İncelemede'
            n['excluded_curation'] = False
            n['exclude_reason'] = ''
            if n.get('reviewed_by') == 'auto_triage':
                n['reviewed_by'] = ''
                n.pop('evidence_class', None)
                n['kind'] = triage.get('previous_kind') or n.get('kind')
            yield n
            continue
        if n.get('reviewed_by') in ('user', 'explicit_user_evidence', 'Obsidian kullanıcı düzenlemesi'):
            continue
        if n.get('status') == 'İncelemede' and not n.get('excluded_curation'):
            yield n


STOP = {'ve', 'bir', 'bu', 'şu', 'da', 'de', 'ile', 'için', 'kanka', 'aga', 'arada', 'olarak', 'ama', 'ki', 'vs', 'ya', 'çok', 'daha', 'gibi'}


def words(text):
    return {w for w in normalized(text).split() if len(w) > 2 and w not in STOP}


def similar(a, b):
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= .55


def merge_duplicates(store, notes):
    """The same statement in several conversations becomes one record with all its evidence."""
    groups = []
    for n in sorted(notes, key=lambda x: -len(x.get('sources', []))):
        tokens = words(n.get('quote') or n.get('body'))
        for group in groups:
            if group['project'] == n.get('project') and similar(group['tokens'], tokens):
                group['items'].append(n)
                break
        else:
            groups.append({'project': n.get('project'), 'tokens': tokens, 'items': [n]})
    groups = {i: g['items'] for i, g in enumerate(groups)}
    merged = 0
    survivors = []
    for group in groups.values():
        group.sort(key=lambda x: (-len(x.get('sources', [])), x.get('createdAt') or x.get('date') or ''))
        keep = group[0]
        known = {source_key(s) for s in keep.get('sources', [])}
        for other in group[1:]:
            for s in other.get('sources', []):
                if source_key(s) not in known:
                    keep.setdefault('sources', []).append(s)
                    known.add(source_key(s))
            other['superseded_by'] = keep['id']
            other['triage'] = {'version': VERSION, 'verdict': 'merged', 'reason': 'Aynı ifadenin tekrarı; tek kayıtta birleştirildi.', 'at': now(), 'into': keep['id']}
            store._index_note(other)
            merged += 1
        survivors.append(keep)
    return survivors, merged


def run(store):
    """Triage pending candidates in place. Returns counts per verdict."""
    with store.lock:
        _CODEX['meta'] = None
        pending = list(candidates(store))
        if not pending:
            return {'pending': 0}
        survivors, merged = merge_duplicates(store, pending)
        counts = {'pending': len(pending), 'merged': merged, 'approve': 0, 'dismiss': 0, 'review': 0}
        for n in survivors:
            verdict, reason, score, kind = assess(n)
            n['triage'] = {'version': VERSION, 'verdict': verdict, 'reason': reason, 'score': score, 'at': now(),
                           'previous_status': n.get('status'), 'previous_kind': n.get('kind')}
            if verdict == 'dismiss':
                n['excluded_curation'] = True
                n['exclude_reason'] = reason
            elif verdict == 'approve':
                n['status'] = 'Geçerli'
                n['reviewed_by'] = 'auto_triage'
                n['evidence_class'] = 'auto_triaged'
                if kind:
                    n['kind'] = kind
            n['revision'] = n.get('revision', 1) + 1
            n['updatedAt'] = now()
            n['_revision_actor'] = 'GabiOS otomatik ayıklama'
            store._index_note(n)
            counts[verdict] += 1
        store.db.commit()
        store._dirty = True
        store.flush()
        store.event('memory_triaged', counts)
        return counts


def undo(store, identifier, expected):
    """Return an automatically triaged record to the inbox and keep it out of later passes."""
    n = store.note(identifier)
    triage = n.get('triage') or {}
    if not triage:
        raise ValueError('Bu kayıt otomatik ayıklanmamış.')
    patch = {'id': identifier, 'status': 'İncelemede', 'excluded_curation': False, 'exclude_reason': '', 'superseded_by': None,
             'reviewed_by': '', 'triage_locked': True, 'kind': triage.get('previous_kind') or n.get('kind'),
             'triage': {**triage, 'undone_at': now()}}
    return store.put_note(patch, expected=expected, actor='user')
