import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Plus,
  RefreshCw,
  Sparkles,
  ThumbsUp,
  X,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatMsClock, formatShortDate, formatTimeDot } from '../lib/i18n';
import { ErrorState, LoadingState } from '../components/StateView';

export function PrepBriefPage() {
  const { id = '' } = useParams();
  const { auth, locale, notify } = useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const [newAgendaTitle, setNewAgendaTitle] = useState('');
  const [newAgendaDur, setNewAgendaDur] = useState(10);
  const [dismissedPqs, setDismissedPqs] = useState<string[]>([]);
  const [editingPqId, setEditingPqId] = useState<string | null>(null);
  const [editingPqText, setEditingPqText] = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['prep', id],
    queryFn: () => api.get<any>(`/api/v1/meetings/${id}/prep`),
    enabled: Boolean(id),
  });

  const refreshBrief = useMutation({
    mutationFn: () => api.get<any>(`/api/v1/meetings/${id}/prep?refresh=true`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['prep', id] });
      notify('60 saniyelik hazırlık brifingi yenilendi.', 'success');
    },
  });

  const addAgenda = useMutation({
    mutationFn: (payload: { title: string; duration_minutes: number; source_type?: string }) =>
      api.post(`/api/v1/meetings/${id}/agenda`, payload),
    onSuccess: () => {
      setNewAgendaTitle('');
      qc.invalidateQueries({ queryKey: ['prep', id] });
      notify('Gündem maddesi eklendi.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Gündeme eklenemedi.', 'error'),
  });

  const voteAgenda = useMutation({
    mutationFn: (itemId: string) => api.post(`/api/v1/agenda/${itemId}/vote`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['prep', id] }),
  });

  const startMeeting = useMutation({
    mutationFn: () => api.post(`/api/v1/meetings/${id}/start`),
    onSuccess: () => {
      notify('Toplantı başlatıldı. Kayıt yalnızca açık onay ve eyleminizle başlar.', 'info');
      navigate(`/toplantilar/${id}/canli`);
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Toplantı başlatılamadı.', 'error'),
  });

  if (isLoading) return <LoadingState label="60 saniyelik brifing hazırlanıyor..." />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Hazırlık açılamadı.'} onRetry={() => refetch()} />;
  if (!data) return null;

  const mtg = data.meeting;
  const brief = data.brief;
  const tz = auth?.user.timezone || 'Europe/Istanbul';
  const occ = mtg.occurrences?.[0];
  const visiblePqs = (brief?.priority_questions || []).filter((q: any) => !dismissedPqs.includes(q.id));

  return (
    <div className="max-w-[1040px] space-y-6">
      {/* Üst başlık — MindMeet_Tasarim.pdf Sayfa 2 Ekran 01 ile uyumlu */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-[12px] font-bold tracking-wider uppercase" style={{ color: 'var(--mm-accent)' }}>
            <Link to="/bugun" className="inline-flex items-center gap-1 no-underline" style={{ color: 'var(--mm-text-muted)' }}>
              <ArrowLeft className="w-4 h-4" aria-hidden="true" /> Bugün
            </Link>
            <span>/</span>
            <span>01 · GÖRÜŞMEDEN ÖNCE</span>
          </div>
          <h1>{mtg.title}</h1>
          <p className="text-[14px] m-0 mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
            {occ ? `${formatShortDate(occ.start_at, locale)} · ${formatTimeDot(occ.start_at, tz)} – ${formatTimeDot(occ.end_at, tz)}` : mtg.local_start} · {mtg.meeting_type}
            {mtg.organization_name ? ` · ${mtg.organization_name}` : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button type="button" onClick={() => refreshBrief.mutate()} disabled={refreshBrief.isPending} className="mm-btn-secondary">
            <RefreshCw className="w-4 h-4" aria-hidden="true" />
            Brifingi yenile
          </button>
          <button type="button" onClick={() => startMeeting.mutate()} disabled={startMeeting.isPending} className="mm-btn-primary">
            Toplantıyı başlat
            <ArrowRight className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Asenkron yazılı güncelleme önerisi (çıktı yoksa) */}
      {brief?.async_update_suggestion?.recommended && (
        <div className="mm-card p-4 flex flex-wrap items-center justify-between gap-3" style={{ backgroundColor: 'var(--mm-warning-bg)', borderColor: 'var(--mm-warning)' }}>
          <div className="text-[14px]">
            <strong style={{ color: 'var(--mm-warning)' }}>Asenkron yazılı güncelleme önerisi:</strong>{' '}
            {brief.async_update_suggestion.reason}
          </div>
          <Link to={`/toplantilar/${id}/ozet`} className="mm-btn-secondary !min-h-[38px]">
            Yazılı güncelleme yaz
          </Link>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Sol 7/12: Önceki kararlar, Geçen görüşmeden bu yana farklar, Öncelikli 3 soru */}
        <div className="lg:col-span-7 space-y-5">
          {/* Önceki Onaylı Kararlar */}
          <section className="mm-card p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-[17px] flex items-center gap-2">
                <Sparkles className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
                Önceki onaylı kararlar
              </h2>
              <span className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                {brief?.has_history ? 'İzinli proje geçmişinden' : 'Geçmiş yok — şablon'}
              </span>
            </div>

            {brief?.last_decisions?.length > 0 ? (
              <div className="space-y-2.5">
                {brief.last_decisions.map((dec: any) => (
                  <div key={dec.decision_id} className="p-3.5 rounded-[12px]" style={{ backgroundColor: 'var(--mm-selected)' }}>
                    <div className="font-semibold text-[15px]">{dec.title}</div>
                    <div className="flex flex-wrap items-center justify-between gap-2 mt-1.5 text-[13px]">
                      <span style={{ color: 'var(--mm-text-muted)' }}>
                        Sürüm v{dec.version} · {formatShortDate(dec.decided_at, locale)}
                      </span>
                      {dec.meeting_id && (
                        <Link
                          to={`/toplantilar/${dec.meeting_id}/ozet?segment=${dec.source_segment_id || ''}`}
                          className="inline-flex items-center gap-1 font-semibold no-underline mm-tabular"
                          style={{ color: 'var(--mm-accent)' }}
                        >
                          {formatShortDate(dec.decided_at, locale)} · {formatMsClock(dec.source_start_ms || 0)}
                          <ArrowUpRight className="w-3.5 h-3.5" aria-hidden="true" />
                        </Link>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Bu kurum/proje için daha önce onaylanmış karar kaydı yok. Hedef: {brief?.goal}
              </p>
            )}
          </section>

          {/* Geçen görüşmeden bu yana — önceki onaylı vs yeni teklif ayrı tutulur! */}
          {brief?.since_last_meeting?.length > 0 && (
            <section className="mm-card p-5 space-y-3" aria-label="Geçen görüşmeden bu yana farklar">
              <h2 className="text-[17px]">Geçen görüşmeden bu yana</h2>
              {brief.since_last_meeting.map((diff: any, idx: number) => (
                <div key={idx} className="p-4 rounded-[12px] border space-y-3" style={{ borderColor: 'var(--mm-border-strong)' }}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[15px]">{diff.label}</span>
                    <button
                      type="button"
                      onClick={() => addAgenda.mutate({ title: diff.suggested_question, duration_minutes: 10, source_type: 'diff' })}
                      className="mm-btn-secondary !min-h-[36px] !py-1 !px-3 !text-[13px]"
                    >
                      <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                      Gündeme ekle
                    </button>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[13px]">
                    <div className="p-3 rounded-[10px]" style={{ backgroundColor: 'var(--mm-success-bg)' }}>
                      <div className="font-semibold" style={{ color: 'var(--mm-success)' }}>
                        {diff.previous_status}
                      </div>
                      <div className="text-[16px] font-bold mt-0.5">{diff.previous_value}</div>
                      <div className="mt-1" style={{ color: 'var(--mm-text-muted)' }}>
                        “{diff.previous_source?.quote || diff.previous_text}”
                      </div>
                      {diff.previous_source?.meeting_id && (
                        <Link
                          to={`/toplantilar/${diff.previous_source.meeting_id}/ozet?segment=${diff.previous_source.segment_id || ''}`}
                          className="inline-flex items-center gap-1 mt-1.5 font-semibold no-underline"
                          style={{ color: 'var(--mm-accent)' }}
                        >
                          Kaynağa git ({formatMsClock(diff.previous_source.start_ms || 0)}) <ArrowUpRight className="w-3.5 h-3.5" />
                        </Link>
                      )}
                    </div>
                    <div className="p-3 rounded-[10px]" style={{ backgroundColor: 'var(--mm-warning-bg)' }}>
                      <div className="font-semibold" style={{ color: 'var(--mm-warning)' }}>
                        {diff.current_status}
                      </div>
                      <div className="text-[16px] font-bold mt-0.5">{diff.current_value}</div>
                      <div className="mt-1" style={{ color: 'var(--mm-text-muted)' }}>
                        “{diff.current_source?.quote || diff.current_text}”
                      </div>
                      {diff.current_source?.meeting_id && (
                        <Link
                          to={`/toplantilar/${diff.current_source.meeting_id}/ozet?segment=${diff.current_source.segment_id || ''}`}
                          className="inline-flex items-center gap-1 mt-1.5 font-semibold no-underline"
                          style={{ color: 'var(--mm-accent)' }}
                        >
                          Kaynağa git ({formatMsClock(diff.current_source.start_ms || 0)}) <ArrowUpRight className="w-3.5 h-3.5" />
                        </Link>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </section>
          )}

          {/* Bugün sorulacak öncelikli 3 soru */}
          <section className="mm-card p-5 space-y-3">
            <h2 className="text-[17px]">Bugün sorulacak öncelikli sorular</h2>
            {visiblePqs.length === 0 ? (
              <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Tüm önerilen sorular işlendi veya yok sayıldı.
              </p>
            ) : (
              <div className="space-y-3">
                {visiblePqs.map((pq: any) => (
                  <div key={pq.id} className="p-3.5 rounded-[12px] border space-y-2" style={{ borderColor: 'var(--mm-border)' }}>
                    {editingPqId === pq.id ? (
                      <div className="flex gap-2">
                        <input value={editingPqText} onChange={(e) => setEditingPqText(e.target.value)} />
                        <button
                          type="button"
                          onClick={() => {
                            addAgenda.mutate({ title: editingPqText, duration_minutes: 8, source_type: 'priority_question' });
                            setEditingPqId(null);
                          }}
                          className="mm-btn-primary !min-h-[44px]"
                        >
                          Ekle
                        </button>
                      </div>
                    ) : (
                      <div className="font-semibold text-[15px]">{pq.question}</div>
                    )}
                    <div className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                      Gerekçe: {pq.rationale}
                    </div>
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => addAgenda.mutate({ title: pq.question, duration_minutes: 8, source_type: 'priority_question' })}
                        className="mm-btn-secondary !min-h-[36px] !py-1 !px-3 !text-[13px]"
                      >
                        <Plus className="w-3.5 h-3.5" /> Gündeme ekle
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingPqId(pq.id);
                          setEditingPqText(pq.question);
                        }}
                        className="mm-btn-secondary !min-h-[36px] !py-1 !px-3 !text-[13px]"
                      >
                        Düzenle
                      </button>
                      <button
                        type="button"
                        onClick={() => setDismissedPqs((prev) => [...prev, pq.id])}
                        className="mm-btn-secondary !min-h-[36px] !py-1 !px-3 !text-[13px]"
                      >
                        <X className="w-3.5 h-3.5" /> Yok say
                      </button>
                      {pq.source_meeting_id && (
                        <Link
                          to={`/toplantilar/${pq.source_meeting_id}/ozet?segment=${pq.source_segment_id || ''}`}
                          className="text-[13px] font-semibold no-underline inline-flex items-center gap-1 ml-auto"
                          style={{ color: 'var(--mm-accent)' }}
                        >
                          Kaynak <ArrowUpRight className="w-3.5 h-3.5" />
                        </Link>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Sağ 5/12: Ortak Gündem & Oylama + Geciken taahhütler */}
        <div className="lg:col-span-5 space-y-5">
          <section className="mm-card p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-[17px]">Gündem ve ön oylama</h2>
              <span className="mm-badge mm-badge-accent">{data.agenda_items?.length || 0} madde</span>
            </div>

            <div className="divide-y" style={{ borderColor: 'var(--mm-border)' }}>
              {(data.agenda_items || []).map((item: any) => (
                <div key={item.id} className="py-3 first:pt-0 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="font-medium text-[15px]">{item.title}</div>
                    <div className="text-[12px] mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                      {item.duration_minutes} dk
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => voteAgenda.mutate(item.id)}
                    aria-pressed={item.voted_by_me}
                    className="min-h-[36px] px-2.5 rounded-[8px] border inline-flex items-center gap-1.5 text-[13px] font-semibold shrink-0"
                    style={{
                      backgroundColor: item.voted_by_me ? 'var(--mm-selected)' : 'transparent',
                      borderColor: item.voted_by_me ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
                      color: item.voted_by_me ? 'var(--mm-accent)' : 'var(--mm-text)',
                    }}
                  >
                    <ThumbsUp className="w-3.5 h-3.5" aria-hidden="true" />
                    <span className="mm-tabular">{item.vote_count}</span>
                  </button>
                </div>
              ))}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!newAgendaTitle.trim()) return;
                addAgenda.mutate({ title: newAgendaTitle.trim(), duration_minutes: newAgendaDur });
              }}
              className="space-y-2 pt-2 border-t"
              style={{ borderColor: 'var(--mm-border)' }}
            >
              <label htmlFor="new-ag-title" className="text-[13px] font-medium block">
                Gündem maddesi ekle
              </label>
              <div className="flex gap-2">
                <input
                  id="new-ag-title"
                  value={newAgendaTitle}
                  onChange={(e) => setNewAgendaTitle(e.target.value)}
                  placeholder="Yeni başlık..."
                />
                <input
                  type="number"
                  aria-label="Süre (dakika)"
                  min={1}
                  max={120}
                  value={newAgendaDur}
                  onChange={(e) => setNewAgendaDur(Number(e.target.value))}
                  className="!w-[78px] shrink-0"
                />
              </div>
              <button type="submit" disabled={addAgenda.isPending} className="mm-btn-secondary w-full">
                <Plus className="w-4 h-4" aria-hidden="true" /> Gündem maddesi ekle
              </button>
            </form>
            <p className="text-[12px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
              Özel notlarınız asla ortak gündeme veya ekip brifingine taşınmaz.
            </p>
          </section>

          {brief?.overdue_commitments?.length > 0 && (
            <section className="mm-card p-5 space-y-2.5">
              <h2 className="text-[17px]">Önceki görüşmeden açık taahhütler</h2>
              {brief.overdue_commitments.map((t: any) => (
                <div key={t.task_id} className="p-3 rounded-[10px] border flex items-start gap-2.5 text-[14px]" style={{ borderColor: 'var(--mm-border)' }}>
                  <CheckCircle2 className="w-4 h-4 mt-1 shrink-0" style={{ color: t.overdue ? 'var(--mm-danger)' : 'var(--mm-accent)' }} aria-hidden="true" />
                  <div>
                    <div className="font-medium">{t.title}</div>
                    <div className="text-[12px]" style={{ color: t.overdue ? 'var(--mm-danger)' : 'var(--mm-text-muted)' }}>
                      {t.owner_name_raw || 'Sorumlu atanmadı'} · {t.due_at ? formatShortDate(t.due_at, locale) : 'Tarih belirtilmedi'}
                    </div>
                  </div>
                </div>
              ))}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
