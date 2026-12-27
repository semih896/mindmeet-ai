/* MindMeet AI • Türkçe (varsayılan) ve İngilizce dil altyapısı */
export type Locale = 'tr-TR' | 'en-US';

const dicts: Record<Locale, Record<string, string>> = {
  'tr-TR': {
    'nav.workspace': 'ÇALIŞMA ALANI',
    'nav.memory': 'KURUMSAL HAFIZA',
    'nav.connections': 'BAĞLANTILAR',
    'nav.today': 'Bugün',
    'nav.calendar': 'Takvim',
    'nav.meetings': 'Toplantılar',
    'nav.tasks': 'Görevler',
    'nav.tasksShort': 'İşler',
    'nav.assistant': 'Asistan',
    'nav.organizations': 'Kurumlar',
    'nav.decisions': 'Kararlar',
    'nav.reports': 'Raporlar',
    'nav.devices': 'Cihazlar',
    'nav.compare': 'Karşılaştır',
    'nav.interviews': 'Mülakatlar',
    'nav.notifications': 'Bildirimler',
    'nav.settings': 'Ayarlar',
    'nav.more': 'Diğer',
    'search.placeholder': 'Toplantı, karar veya kişi ara',
    'action.planMeeting': 'Toplantı planla',
    'action.openPrep': 'Hazırlığı aç',
    'action.joinMeeting': 'Toplantıya katıl',
    'action.importNotes': 'Notları içe aktar',
    'offline.banner': 'Çevrimdışısınız. Mevcut görünüm korunuyor; yeni kayıtlar bağlantı gelince gönderilebilir.',
  },
  'en-US': {
    'nav.workspace': 'WORKSPACE',
    'nav.memory': 'INSTITUTIONAL MEMORY',
    'nav.connections': 'CONNECTIONS',
    'nav.today': 'Today',
    'nav.calendar': 'Calendar',
    'nav.meetings': 'Meetings',
    'nav.tasks': 'Tasks',
    'nav.tasksShort': 'Tasks',
    'nav.assistant': 'Assistant',
    'nav.organizations': 'Organizations',
    'nav.decisions': 'Decisions',
    'nav.reports': 'Reports',
    'nav.devices': 'Devices',
    'nav.compare': 'Compare',
    'nav.interviews': 'Interviews',
    'nav.notifications': 'Notifications',
    'nav.settings': 'Settings',
    'nav.more': 'More',
    'search.placeholder': 'Search meetings, decisions, or people',
    'action.planMeeting': 'Plan meeting',
    'action.openPrep': 'Open brief',
    'action.joinMeeting': 'Join meeting',
    'action.importNotes': 'Import notes',
    'offline.banner': 'You are offline. Current view is preserved; new changes require a connection.',
  },
};

export function t(locale: Locale, key: string): string {
  return dicts[locale]?.[key] ?? dicts['tr-TR'][key] ?? key;
}

export function toTrUpper(value: string): string {
  return value.toLocaleUpperCase('tr-TR');
}

export function formatTrDateHeader(isoOrDate: Date | string, locale: Locale = 'tr-TR'): string {
  const d = typeof isoOrDate === 'string' ? new Date(isoOrDate) : isoOrDate;
  if (Number.isNaN(d.getTime())) return '';
  const datePart = new Intl.DateTimeFormat(locale, {
    day: 'numeric',
    month: 'long',
    weekday: 'long',
  }).format(d);
  const timePart = new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(d);
  return `${datePart} · ${timePart.replace(':', '.')}`;
}

export function formatTimeDot(iso: string, tz?: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '--.--';
  try {
    return new Intl.DateTimeFormat('tr-TR', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: tz || 'Europe/Istanbul',
    })
      .format(d)
      .replace(':', '.');
  } catch {
    return d.toISOString().slice(11, 16).replace(':', '.');
  }
}

export function formatShortDate(iso: string | null | undefined, locale: Locale = 'tr-TR'): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(locale, {
    day: 'numeric',
    month: 'short',
  }).format(d);
}

export function formatMsClock(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function formatDurationHms(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}
