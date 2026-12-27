import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Calendar as CalIcon, Download, ExternalLink, Plus, Upload } from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatShortDate, formatTimeDot } from '../lib/i18n';
import { EmptyState, ErrorState, LoadingState } from '../components/StateView';

type ViewMode = 'list' | 'day' | 'week' | 'month';

export function CalendarPage() {
  const { auth, locale, notify } = useApp();
  const qc = useQueryClient();
  // Mobilde varsayılan gündem listesi, masaüstünde de hızlı geçiş (DESIGN.md)
  const [view, setView] = useState<ViewMode>('list');
  const [anchorDate, setAnchorDate] = useState(() => new Date());
  const [icsBusy, setIcsBusy] = useState(false);

  const range = useMemo(() => {
    const start = new Date(anchorDate);
    start.setHours(0, 0, 0, 0);
    const end = new Date(start);
    if (view === 'day') {
      end.setDate(end.getDate() + 1);
    } else if (view === 'week') {
      const day = (start.getDay() + 6) % 7;
      start.setDate(start.getDate() - day);
      end.setTime(start.getTime());
      end.setDate(end.getDate() + 7);
    } else {
      start.setDate(1);
      end.setTime(start.getTime());
      end.setMonth(end.getMonth() + 1);
    }
    return { start, end };
  }, [anchorDate, view]);

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['calendar', range.start.toISOString(), range.end.toISOString()],
    queryFn: () =>
      api.get<{
        items: Array<{
          occurrence_id: string;
          meeting_id: string;
          title: string;
          meeting_type: string;
          location_type: string;
          meeting_url: string | null;
          room_name: string | null;
          start_at: string;
          end_at: string;
          timezone: string;
          status: string;
          is_recurring: boolean;
        }>;
      }>(`/api/v1/calendar/occurrences?start=${encodeURIComponent(range.start.toISOString())}&end=${encodeURIComponent(range.end.toISOString())}`),
  });

  const { data: integrations } = useQuery({
    queryKey: ['calendar-integrations'],
    queryFn: () => api.get<{ google_oauth: any; microsoft_oauth: any; accounts: any[] }>('/api/v1/integrations/calendars'),
  });

  async function onIcsUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    setIcsBusy(true);
    try {
      const fd = new FormData();
      fd.append('file', f);
      const res = await api.upload<{ created: number; updated: number; cancelled: number }>('/api/v1/integrations/ics/import', fd);
      notify(`ICS içe aktarıldı: ${res.created} yeni, ${res.updated} güncellendi.`, 'success');
      qc.invalidateQueries({ queryKey: ['calendar'] });
      qc.invalidateQueries({ queryKey: ['today'] });
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'ICS dosyası aktarılamadı.', 'error');
    } finally {
      setIcsBusy(false);
      e.target.value = '';
    }
  }

  function shiftRange(dir: -1 | 1) {
    const next = new Date(anchorDate);
    if (view === 'day') next.setDate(next.getDate() + dir);
    else if (view === 'week') next.setDate(next.getDate() + dir * 7);
    else next.setMonth(next.getMonth() + dir);
    setAnchorDate(next);
  }

  const tz = auth?.user.timezone || 'Europe/Istanbul';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1>Takvim</h1>
          <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
            Saat dilimi: {tz} · Gün, hafta, ay ve gündem listesi
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="mm-btn-secondary cursor-pointer">
            <Upload className="w-4 h-4" aria-hidden="true" />
            {icsBusy ? 'Yükleniyor...' : 'ICS içe aktar'}
            <input type="file" accept=".ics,text/calendar" onChange={onIcsUpload} className="sr-only" />
          </label>
          <a href="/api/v1/integrations/ics/export" className="mm-btn-secondary">
            <Download className="w-4 h-4" aria-hidden="true" />
            ICS dışa aktar
          </a>
          <Link to="/toplantilar/yeni" className="mm-btn-primary">
            <Plus className="w-4 h-4" aria-hidden="true" />
            Yeni toplantı
          </Link>
        </div>
      </div>

      {/* Görünüm ve tarih kontrol çubuğu */}
      <div className="mm-card p-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => shiftRange(-1)} className="mm-btn-secondary !px-3">
            Önceki
          </button>
          <button type="button" onClick={() => setAnchorDate(new Date())} className="mm-btn-secondary !px-3">
            Bugün
          </button>
          <button type="button" onClick={() => shiftRange(1)} className="mm-btn-secondary !px-3">
            Sonraki
          </button>
        </div>
        <div className="flex items-center gap-1" role="tablist" aria-label="Takvim görünümü">
          {(
            [
              ['list', 'Liste'],
              ['day', 'Gün'],
              ['week', 'Hafta'],
              ['month', 'Ay'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={view === id}
              onClick={() => setView(id)}
              className="min-h-[40px] px-3.5 rounded-[10px] text-[14px] font-medium border"
              style={{
                backgroundColor: view === id ? 'var(--mm-selected)' : 'transparent',
                borderColor: view === id ? 'var(--mm-accent)' : 'transparent',
                color: view === id ? 'var(--mm-accent)' : 'var(--mm-text)',
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error instanceof ApiError ? error.message : 'Takvim yüklenemedi.'} onRetry={() => refetch()} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="Bu aralıkta toplantı yok"
          description="Yeni bir toplantı oluşturabilir veya mevcut takviminizden .ics dosyası içe aktarabilirsiniz."
          actions={
            <Link to="/toplantilar/yeni" className="mm-btn-primary">
              Toplantı planla
            </Link>
          }
        />
      ) : (
        <div className={view === 'week' || view === 'month' ? 'grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3' : 'mm-card divide-y'} style={{ borderColor: 'var(--mm-border)' }}>
          {data.items.map((occ) => (
            <div
              key={occ.occurrence_id}
              className={view === 'week' || view === 'month' ? 'mm-card p-4 flex flex-col justify-between gap-3' : 'p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3'}
            >
              <div className="space-y-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="mm-badge mm-badge-accent mm-tabular">
                    {formatShortDate(occ.start_at, locale)} · {formatTimeDot(occ.start_at, tz)} – {formatTimeDot(occ.end_at, tz)}
                  </span>
                  {occ.is_recurring && <span className="mm-badge mm-badge-success">Tekrarlı</span>}
                  {occ.status === 'cancelled' && <span className="mm-badge mm-badge-danger">İptal</span>}
                </div>
                <div className="font-semibold text-[16px] truncate">{occ.title}</div>
                <div className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                  {occ.location_type === 'physical' ? occ.room_name || 'Fiziksel' : 'Çevrim içi'} · {occ.timezone}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <Link to={`/toplantilar/${occ.meeting_id}/hazirlik`} className="mm-btn-secondary !min-h-[40px] !py-1.5">
                  Hazırlık
                </Link>
                {occ.meeting_url && (
                  <a
                    href={occ.meeting_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mm-btn-secondary !min-h-[40px] !py-1.5"
                    title="Bağlantı yeni sekmede açılır; MindMeet otomatik katılmaz"
                  >
                    <ExternalLink className="w-4 h-4" aria-hidden="true" />
                    Bağlantıyı aç
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Harici Takvim Bağlantıları (Google Calendar & Microsoft Graph — en az yetki) */}
      <section className="mm-card p-5 space-y-3">
        <h2 className="text-[17px] flex items-center gap-2">
          <CalIcon className="w-5 h-5" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
          Takvim bağlantıları (okuma ve yazma izinleri ayrı)
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {[
            { name: 'Google Calendar', info: integrations?.google_oauth },
            { name: 'Microsoft Graph (Outlook / Teams)', info: integrations?.microsoft_oauth },
          ].map((prov) => (
            <div key={prov.name} className="p-4 rounded-[12px] border space-y-2" style={{ borderColor: 'var(--mm-border)' }}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-[15px]">{prov.name}</span>
                <span className={`mm-badge ${prov.info?.configured ? 'mm-badge-success' : 'mm-badge-warning'}`}>
                  {prov.info?.configured ? 'Hazır' : 'Yapılandırma gerekiyor'}
                </span>
              </div>
              <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                {prov.info?.status_note || 'En az yetki (salt okuma) ile PKCE yetkilendirmesi desteklenir.'}
              </p>
              {prov.info?.authorize_url ? (
                <a href={prov.info.authorize_url} className="mm-btn-secondary !min-h-[40px]">
                  Salt okuma ile bağla
                </a>
              ) : (
                <span className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                  Harici OAuth anahtarı (.env) eklenene kadar ICS içe/dışa aktarma kullanılabilir.
                </span>
              )}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
