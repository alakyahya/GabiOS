// One vocabulary for the whole interface. Stored values from older tools are mapped here.
export const KINDS = {
  Karar: 'Karar', decision: 'Karar',
  Tercih: 'Tercih', preference: 'Tercih',
  Kural: 'Kural', rule: 'Kural',
  Plan: 'Plan', plan: 'Plan',
  Sonuç: 'Sonuç', result: 'Sonuç', verified_result: 'Doğrulanmış sonuç',
  Engel: 'Engel', blocker: 'Engel',
  Not: 'Not', note: 'Not',
  project: 'Proje',
};
export const kindLabel = (kind) => KINDS[kind] || kind || 'Not';
export const KIND_OPTIONS = ['Karar', 'Tercih', 'Kural', 'Plan', 'Sonuç', 'Engel', 'Not'];

export const STATUSES = {
  Geçerli: { label: 'Geçerli', tone: 'ok' },
  İncelemede: { label: 'İncelemede', tone: 'warn' },
  Taslak: { label: 'Taslak', tone: 'muted' },
};

export const LIFECYCLE = {
  current: 'Güncel', archived: 'Arşivde', superseded: 'Yerine yenisi geçti', excluded: 'Kapsam dışı', all: 'Tümü',
};

export const VALIDITY = { current: 'Geçerlilik süresinde', scheduled: 'İleride başlayacak', expired: 'Süresi doldu', invalid_date: 'Tarih hatalı' };

export const TASK_STATUS = {
  todo: { label: 'Yapılacak', tone: 'muted' },
  doing: { label: 'Sürüyor', tone: 'info' },
  blocked: { label: 'Engelli', tone: 'risk' },
  done: { label: 'Bitti', tone: 'ok' },
};
export const TASK_ORDER = ['todo', 'doing', 'blocked', 'done'];
export const PRIORITY = { high: 'Yüksek', normal: 'Normal', low: 'Düşük' };

export const PROJECT_STATE = {
  unknown: 'Belirtilmedi', planned: 'Planlandı', active: 'Aktif', paused: 'Duraklatıldı', completed: 'Tamamlandı',
};

/** Why a conversation is filed where it is. */
export function whyThere(rule, project) {
  if (!rule) return 'Henüz belli değil; Claude sıradaki okumada bakacak.';
  if (rule === 'user') return project ? 'Bu projeyi sen seçtin.' : 'Projesiz olduğunu sen söyledin.';
  if (rule === 'claude') return project ? 'Claude konuşmayı okuyup bu projeye bağladı.' : 'Claude konuşmayı okudu; bir projeye ait değil.';
  if (!project) return 'Onunla ilgili konuşmalar da projesiz.';
  return {
    agent: 'Projeyi konuşmadaki ajan bildirdi.', folder: 'Çalışma klasörünün adından anlaşıldı.', parent: 'Bu konuşmayı başlatan konuşmanın projesi.',
    place: 'Aynı klasördeki öteki konuşmalardan anlaşıldı.', named: 'Konuşmada geçen klasörlerden anlaşıldı.', order: 'Aynı görevin önceki konuşmalarından anlaşıldı.',
  }[rule];
}
/** Why a card counts as no project. */
export const NO_PROJECT = {
  unspoken: 'Yalnız bir klasörün adıydı', merged: 'Başka bir projeyle birleşti', dropped: 'Kâhya listeden çıkardı', user: 'Proje olmadığını sen söyledin',
};

export const RELATION_TYPES = {
  references: 'Kaynak gösterir', supports: 'Destekler', contradicts: 'Çelişir', supersedes: 'Yerine geçer',
  belongs_to: 'Parçasıdır', mentions: 'Bahseder', related_to: 'İlişkili', depends_on: 'Bağlıdır', produced: 'Üretti',
};

export const MOODS = ['Sakin', 'Odaklı', 'Enerjik', 'Yorgun', 'Kaygılı', 'Mutlu', 'Dağınık'];

// Agents keep one color everywhere: badges, quote rules, charts.
const AGENTS = {
  Claude: 'claude', Codex: 'codex', Hermes: 'hermes', Antigravity: 'antigravity', Ollama: 'ollama', Gemini: 'gemini',
  GabiOS: 'self', Kullanıcı: 'self', user: 'self',
};
export const agentKey = (name = '') => AGENTS[name] || 'other';
// Records the owner wrote carry their name as author; they read as the owner's own, like "Kullanıcı".
export function setOwnerName(name) { if (name && !(name in AGENTS)) AGENTS[name] = 'self'; }
export const AGENT_NOTES = {
  Claude: 'Claude Code oturumları',
  Codex: 'Codex masaüstü ve CLI',
  Antigravity: 'Antigravity ve Gemini CLI',
  Hermes: 'Hermes ajan geçidi',
  Ollama: 'Yerel Ollama modelleri',
  Gemini: 'Gemini dökümleri',
  'Komut satırı': 'memory_cli.py ile yapılan bağlam okumaları',
};

export const FILE_STATUS = {
  text_indexed: 'Metni okundu', partial_text: 'Metni kısmen okundu', asset_metadata: 'Yalnız adı ve boyutu',
  binary_metadata: 'İkili dosya', generated_metadata: 'Üretilmiş dosya', protected_metadata: 'Korunan dosya',
  conversation_source: 'Konuşma kaynağı', database_metadata: 'Veritabanı', empty_file: 'Boş dosya', error: 'Okunamadı',
};

export const ROLE = { user: 'Sen', assistant: 'Ajan' };
