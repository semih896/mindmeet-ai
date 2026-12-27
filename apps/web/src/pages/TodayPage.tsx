import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Clock,
  Plus,
  Sparkles,
  Upload,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatTimeDot, formatTrDateHeader } from '../lib/i18n';
import { LcdPreview } from '../components/LcdPreview';
import { EmptyState, ErrorState, LoadingState } from '../components/StateView';

interface TodayData {
  date: string;
  timezone: string;
  now_utc: string;
  next_meeting: {
    occurrence_id: string;
    meeting_id: string;
    title: string;
    start_at: string;
    end_at: string;
    duration_minutes: number;
    location_type: string;
    meeting_url: string | null;
    room_name: string | null;
    attendee_count: number;
    status: string;
    minutes_until: number;
    highlight: { title: string; body: string } | null;
  } | null;
  conflicts: Array<{ occurrence_a: string; title_a: string; occurrence_b: string; title_b: string }>;
  schedule: Array<{
    occurrence_id: string;
    meeting_id: string;
    title: string;
    start_at: string;
    end_at: string;
    duration_minutes: number;
    location_type: string;
    room_name: string | null;
    status: string;
    has_agenda: boolean;
    is_next: boolean;
  }>;
  tasks: Array<{
    id: string;
    title: string;
    due_at: string | null;
    overdue: boolean;
    priority: string;
    status: string;
    meeting_id: string | null;
  }>;
  overdue_count: number;
  device: {
    id: string;
    name: string;
    online: boolean;
    muted: boolean;
    last_seen_at: string | null;
    last_schedule_delivered_at: string | null;
    schedule_revision: number;
    last_applied_revision: number;
    clock_valid: boolean;
    lcd_present: boolean;
  } | null;
}

export function TodayPage() {
  const { locale, notify } = useApp();
  const qc = useQueryClient();

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['today'],
    queryFn: () => api.get<TodayData>('/api/v1/today'),
    refetchInterval: 30000,
  });

  const completeTask = useMutation({
    mutationFn: (taskId: string) => api.patch(`/api/v1/tasks/${taskId}`, { status: 'done' }),
    onSuccess: (_res, taskId) => {
      qc.invalidateQueries({ queryKey: ['today'] });
      qc.invalidateQueries({ queryKey: ['tasks'] });
      notify('Görev tamamlandı.', 'success', 'Geri al', async () => {
        await api.patch(`/api/v1/tasks/${taskId}`, { status: 'todo' });
        qc.invalidateQueries({ queryKey: ['today'] });
      });
    },
    onError: (err) => {
      notify(err instanceof ApiError ? err.message : 'Görev güncellenemedi.', 'error');
    },
  });

  if (isLoading) return <LoadingState label="Günün akışı hazırlanıyor..." />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof ApiError ? error.message : 'Bugün verisi alınamadı.'}
        onRetry={() => refetch()}
      />
    );
  }
  if (!data) return null;

  const nm = data.next_meeting;
  const countdownText = nm
    ? nm.status === 'live'
      ? 'Canlı'
      : nm.minutes_until <= 0
      ? 'Başlıyor'
      : nm.minutes_until < 60
      ? `${nm.minutes_until} dk kaldı`
      : `${Math.floor(nm.minutes_until / 60)} sa ${nm.minutes_until % 60} dk`
    : '';

  const lcdLine1 = nm ? nm.title.split('·')[0].trim().slice(0, 16) : 'Bugun';
  const lcdLine2 = nm
    ? nm.status === 'live'
      ? 'Toplanti suruyor'
      : nm.minutes_until <= 0
      ? 'Basliyor'
      : `${String(Math.min(99, nm.minutes_until)).padStart(2, '0')} dk kaldi`
    : 'Plan yok';

  return (
    <div className="space-y-6">
      {/* Üst başlık: tarih-saat, "Bugün", "+ Toplantı planla" (ikinci düzey düğme) */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[14px] m-0 mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
            {formatTrDateHeader(data.now_utc, locale)}
          </p>
          <h1 className="mt-0.5">Bugün</h1>
        </div>
        <Link to="/toplantilar/yeni" className="mm-btn-secondary">
          <Plus className="w-4 h-4" aria-hidden="true" />
          Toplantı planla
        </Link>
      </div>

      {/* 8/12 Ana Alan + 4/12 Sağ Sütun (DESIGN.md & MindMeet_Tasarim.pdf Sayfa 1) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-8 space-y-5">
          {/* Çakışma uyarısı */}
          {data.conflicts.length > 0 && (
            <div
              role="alert"
              className="mm-card p-4 flex items-start gap-3"
              style={{ backgroundColor: 'var(--mm-warning-bg)', borderColor: 'var(--mm-warning)' }}
            >
              <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" style={{ color: 'var(--mm-warning)' }} aria-hidden="true" />
              <div className="text-[14px]">
                <strong style={{ color: 'var(--mm-warning)' }}>Program çakışması tespit edildi:</strong>{' '}
                {data.conflicts.map((c) => `${c.title_a} ile ${c.title_b}`).join(' · ')}
              </div>
            </div>
          )}

          {/* Sıradaki Toplantı Kartı */}
          {nm ? (
            <section
              aria-label="Sıradaki toplantı"
              className="mm-card p-5 md:p-6 border-t-[3px] space-y-4"
              style={{ borderTopColor: 'var(--mm-primary-btn)' }}
            >
              <div className="flex items-center justify-between gap-3">
                <span className="text-[12px] font-bold tracking-wider uppercase" style={{ color: 'var(--mm-accent)' }}>
                  SIRADAKİ TOPLANTI
                </span>
                <span className="mm-badge mm-badge-accent mm-tabular">{countdownText}</span>
              </div>

              <div>
                <h2 className="!text-[22px] !leading-[30px]">{nm.title}</h2>
                <p className="text-[14px] mt-1.5 mb-0 flex flex-wrap items-center gap-x-2 gap-y-1 mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                  <Clock className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>
                    {formatTimeDot(nm.start_at, data.timezone)} – {formatTimeDot(nm.end_at, data.timezone)}
                  </span>
                  <span>·</span>
                  <span>{nm.location_type === 'physical' ? nm.room_name || 'Fiziksel oda' : 'Çevrim içi'}</span>
                  {nm.attendee_count > 0 && (
                    <>
                      <span>·</span>
                      <span>{nm.attendee_count} katılımcı</span>
                    </>
                  )}
                </p>
              </div>

              {nm.highlight && (
                <div
                  className="p-4 rounded-[12px] flex items-start gap-3"
                  style={{ backgroundColor: 'var(--mm-selected)' }}
                >
                  <Sparkles className="w-4 h-4 mt-1 shrink-0" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
                  <div className="text-[14px]">
                    <div className="font-semibold">{nm.highlight.title}</div>
                    <p className="m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
                      {nm.highlight.body}
                    </p>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap gap-3 pt-1">
                <Link to={`/toplantilar/${nm.meeting_id}/hazirlik`} className="mm-btn-primary">
                  Hazırlığı aç
                  <ArrowRight className="w-4 h-4" aria-hidden="true" />
                </Link>
                <Link to={`/toplantilar/${nm.meeting_id}/canli`} className="mm-btn-secondary">
                  Toplantıya katıl
                </Link>
              </div>
            </section>
          ) : (
            <EmptyState
              title="Bugün için planlı toplantı yok"
              description="Yeni bir görüşme planlayın veya önceki bir toplantının metin/ses kaydını içe aktarıp kararları çıkarın."
              actions={
                <>
                  <Link to="/toplantilar/yeni" className="mm-btn-primary">
                    <Plus className="w-4 h-4" aria-hidden="true" />
                    Toplantı planla
                  </Link>
                  <Link to="/toplantilar" className="mm-btn-secondary">
                    <Upload className="w-4 h-4" aria-hidden="true" />
                    Notları içe aktar
                  </Link>
                </>
              }
            />
          )}

          {/* Günün Programı */}
          <section className="mm-card p-5 md:p-6">
            <div className="flex items-center justify-between gap-2 mb-4">
              <h2>Günün programı</h2>
              <Link to="/takvim" className="text-[14px] font-semibold no-underline inline-flex items-center gap-1" style={{ color: 'var(--mm-accent)' }}>
                Takvimi aç <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </Link>
            </div>

            {data.schedule.length === 0 ? (
              <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Bugün programınız boş görünüyor.
              </p>
            ) : (
              <div className="divide-y" style={{ borderColor: 'var(--mm-border)' }}>
                {data.schedule.map((item) => (
                  <Link
                    key={item.occurrence_id}
                    to={`/toplantilar/${item.meeting_id}/hazirlik`}
                    className="py-3.5 first:pt-1 last:pb-1 flex items-center justify-between gap-3 no-underline hover:opacity-90"
                    style={{ color: 'var(--mm-text)' }}
                  >
                    <div className="flex items-center gap-4 min-w-0">
                      <span className="mm-tabular font-semibold text-[15px] w-[52px] shrink-0">
                        {formatTimeDot(item.start_at, data.timezone)}
                      </span>
                      <span
                        className="w-0.5 h-8 rounded-full shrink-0"
                        style={{ backgroundColor: item.is_next ? 'var(--mm-primary-btn)' : 'var(--mm-border-strong)' }}
                        aria-hidden="true"
                      />
                      <div className="min-w-0">
                        <div className="font-semibold text-[15px] truncate">{item.title}</div>
                        <div className="text-[13px] mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                          {item.duration_minutes} dk · {item.location_type === 'physical' ? item.room_name || 'Fiziksel' : 'Çevrim içi'}
                        </div>
                      </div>
                    </div>
                    <span
                      className={`mm-badge shrink-0 ${
                        item.is_next ? 'mm-badge-accent' : item.has_agenda ? 'mm-badge-success' : 'mm-badge-warning'
                      }`}
                    >
                      {item.is_next ? 'Sıradaki' : item.has_agenda ? 'Hazır' : 'Gündem eksik'}
                    </span>
                  </Link>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Sağ Sütun 4/12: Masa saati + Takip listem */}
        <div className="lg:col-span-4 space-y-5">
          {/* Masa saati kartı */}
          <section className="mm-card p-5 space-y-3.5">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="!text-[18px]">Masa saati</h2>
                <p className="text-[13px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
                  {data.device ? `Deneyap Kart · ${data.device.name}` : 'Henüz cihaz eşleştirilmedi'}
                </p>
              </div>
              <span className={`mm-badge ${data.device?.online ? 'mm-badge-success' : 'mm-badge-warning'}`}>
                {data.device ? (data.device.online ? 'Bağlı' : 'Çevrimdışı') : 'Bağlı değil'}
              </span>
            </div>

            <LcdPreview
              line1={lcdLine1}
              line2={lcdLine2}
              greenOn={Boolean(nm && nm.minutes_until <= 15 && nm.minutes_until > 5)}
              greenBlink={Boolean(nm && nm.minutes_until <= 5 && nm.minutes_until > 1)}
              redBlink={Boolean(nm && nm.minutes_until <= 1 && nm.minutes_until > 0)}
              redOn={Boolean(nm && (nm.minutes_until <= 0 || nm.status === 'live'))}
              compact
            />

            <div className="flex items-center justify-between text-[13px] pt-0.5">
              <span className="mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                {data.device?.last_seen_at
                  ? `Son eşitleme ${formatTimeDot(data.device.last_seen_at, data.timezone)}`
                  : 'Eşitleme bekleniyor'}
              </span>
              <Link to="/cihazlar" className="font-semibold no-underline inline-flex items-center gap-1" style={{ color: 'var(--mm-accent)' }}>
                Cihazı aç <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
              </Link>
            </div>
          </section>

          {/* Takip listem kartı */}
          <section className="mm-card p-5 space-y-3.5">
            <div className="flex items-center justify-between">
              <h2 className="!text-[18px]">Takip listem</h2>
              <span className="mm-badge mm-badge-accent mm-tabular">{data.tasks.length}</span>
            </div>

            {data.overdue_count > 0 && (
              <div className="text-[13px] font-medium px-3 py-2 rounded-[8px]" style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)' }}>
                {data.overdue_count} geciken iş bulunuyor.
              </div>
            )}

            {data.tasks.length === 0 ? (
              <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Açık takip görevi bulunmuyor.
              </p>
            ) : (
              <div className="divide-y" style={{ borderColor: 'var(--mm-border)' }}>
                {data.tasks.slice(0, 5).map((task) => (
                  <div key={task.id} className="py-3 first:pt-0 flex items-start gap-3">
                    <button
                      type="button"
                      onClick={() => completeTask.mutate(task.id)}
                      aria-label={`Görevi tamamla: ${task.title}`}
                      className="mt-0.5 w-6 h-6 min-w-[24px] rounded-[6px] border flex items-center justify-center bg-transparent hover:border-[var(--mm-accent)]"
                      style={{ borderColor: 'var(--mm-border-strong)' }}
                    >
                      <Check className="w-3.5 h-3.5 opacity-0 hover:opacity-100" aria-hidden="true" />
                    </button>
                    <div className="min-w-0 flex-1">
                      <div className="text-[14px] font-medium leading-5">{task.title}</div>
                      <div className="text-[12px] mt-0.5 mm-tabular" style={{ color: task.overdue ? 'var(--mm-danger)' : 'var(--mm-text-muted)' }}>
                        {task.due_at ? (task.overdue ? `Gecikti · ${formatTimeDot(task.due_at, data.timezone)}` : `Bugün ${formatTimeDot(task.due_at, data.timezone)}`) : 'Tarih belirtilmedi'}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="pt-1">
              <Link to="/gorevler" className="text-[14px] font-semibold no-underline inline-flex items-center gap-1" style={{ color: 'var(--mm-accent)' }}>
                Tüm görevlere git <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </Link>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
