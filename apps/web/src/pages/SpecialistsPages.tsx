import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, ArrowLeft, Building2, Plus, Scale, ShieldAlert, UserCheck } from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatShortDate } from '../lib/i18n';
import { EmptyState, ErrorState, ForbiddenState, LoadingState } from '../components/StateView';

// =============================================================================
// 1. KURUMLAR (/kurumlar ve /kurumlar/:id)
// =============================================================================

export function OrganizationsPage() {
  const { notify } = useApp();
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [domain, setDomain] = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['organizations'],
    queryFn: () => api.get<{ items: any[] }>('/api/v1/organizations'),
  });

  const createOrg = useMutation({
    mutationFn: () => api.post('/api/v1/organizations', { name: name.trim(), domain: domain.trim() || null }),
    onSuccess: () => {
      setName('');
      setDomain('');
      qc.invalidateQueries({ queryKey: ['organizations'] });
      notify('Kurum oluşturuldu. Benzer isimli kurumlar otomatik birleştirilmez.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Kurum eklenemedi.', 'error'),
  });

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Kurumlar yüklenemedi.'} onRetry={() => refetch()} />;

  return (
    <div className="space-y-6">
      <div>
        <h1>Kurumlar</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          İlişki geçmişi, karşılıklı taahhütler ve tekrarlanan açık sorular. Benzer isimli firmalar otomatik birleştirilmez.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) return;
          createOrg.mutate();
        }}
        className="mm-card p-4 grid grid-cols-1 md:grid-cols-12 gap-3 items-end"
      >
        <div className="md:col-span-5">
          <label htmlFor="org-name" className="block text-[13px] font-medium mb-1">
            Kurum adı *
          </label>
          <input id="org-name" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Örn. Atlas Teknik" />
        </div>
        <div className="md:col-span-4">
          <label htmlFor="org-dom" className="block text-[13px] font-medium mb-1">
            Alan adı (isteğe bağlı)
          </label>
          <input id="org-dom" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="atlasteknik.example" />
        </div>
        <div className="md:col-span-3">
          <button type="submit" disabled={createOrg.isPending} className="mm-btn-primary w-full">
            <Plus className="w-4 h-4" /> Kurum ekle
          </button>
        </div>
      </form>

      {(data?.items || []).length === 0 ? (
        <EmptyState title="Henüz kurum kaydı yok" description="İlk tedarikçi, müşteri veya iş ortağınızı yukarıdan ekleyin." />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {data!.items.map((o) => (
            <Link key={o.id} to={`/kurumlar/${o.id}`} className="mm-card p-5 space-y-2.5 no-underline block" style={{ color: 'var(--mm-text)' }}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold text-[17px] flex items-center gap-2">
                  <Building2 className="w-4 h-4 shrink-0" style={{ color: 'var(--mm-accent)' }} />
                  {o.name}
                </span>
                {o.open_question_count > 0 && <span className="mm-badge mm-badge-warning">{o.open_question_count} açık soru</span>}
              </div>
              {o.latest_proposal_summary && (
                <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                  {o.latest_proposal_summary}
                </p>
              )}
              <div className="text-[12px] flex gap-3 pt-1" style={{ color: 'var(--mm-text-muted)' }}>
                <span>{o.project_count} proje</span>
                <span>· {o.open_task_count} açık taahhüt</span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

export function OrganizationDetailPage() {
  const { id = '' } = useParams();
  const { locale } = useApp();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['organization', id],
    queryFn: () => api.get<any>(`/api/v1/organizations/${id}`),
    enabled: Boolean(id),
  });

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Kurum detayı alınamadı.'} onRetry={() => refetch()} />;
  if (!data) return null;

  const org = data.organization;
  return (
    <div className="space-y-6">
      <div>
        <Link to="/kurumlar" className="text-[13px] inline-flex items-center gap-1 no-underline mb-1" style={{ color: 'var(--mm-text-muted)' }}>
          <ArrowLeft className="w-4 h-4" /> Kurumlar
        </Link>
        <h1>{org.name}</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          {org.domain || 'Alan adı girilmedi'} · Takip tarihi: {formatShortDate(org.follow_up_date, locale)}
        </p>
      </div>

      {org.latest_proposal_summary && (
        <div className="mm-card p-4" style={{ backgroundColor: 'var(--mm-selected)' }}>
          <div className="text-[12px] font-bold uppercase" style={{ color: 'var(--mm-accent)' }}>
            Son teklif özeti
          </div>
          <div className="text-[15px] mt-1">{org.latest_proposal_summary}</div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <section className="mm-card p-5 space-y-3">
          <h2 className="text-[17px]">Cevapsız kalan sorular</h2>
          {data.unanswered_questions.length === 0 ? (
            <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
              Cevapsız açık soru yok (kapanmış sorular tekrar hatırlatılmaz).
            </p>
          ) : (
            data.unanswered_questions.map((q: any) => (
              <div key={q.id} className="p-3 rounded-[10px] border space-y-1" style={{ borderColor: 'var(--mm-border)' }}>
                <div className="font-medium">{q.text}</div>
                <div className="text-[12px]" style={{ color: q.recurring_warning ? 'var(--mm-warning)' : 'var(--mm-text-muted)' }}>
                  {q.ask_count} kez soruldu · İlk sorulma: {formatShortDate(q.first_asked_at, locale)}
                </div>
              </div>
            ))
          )}
        </section>

        <section className="mm-card p-5 space-y-3">
          <h2 className="text-[17px]">Karşılıklı taahhütler ve kararlar</h2>
          {data.decisions.map((d: any) => (
            <div key={d.id} className="p-3 rounded-[10px]" style={{ backgroundColor: 'var(--mm-success-bg)' }}>
              <strong style={{ color: 'var(--mm-success)' }}>Karar v{d.current_version}:</strong> {d.title}
            </div>
          ))}
          {data.commitments.map((t: any) => (
            <div key={t.id} className="p-3 rounded-[10px] border text-[14px]" style={{ borderColor: 'var(--mm-border)' }}>
              [{t.status}] {t.title} · {formatShortDate(t.due_at, locale)}
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}

// =============================================================================
// 2. TEKLİF KARŞILAŞTIRMA (/karsilastir) — SUNUCU TARAFI 0-100 & DUYARLILIK
// =============================================================================

export function ComparePage() {
  const { notify } = useApp();
  const [weightOverrides, setWeightOverrides] = useState<Record<string, number>>({});
  const [liveEval, setLiveEval] = useState<any>(null);

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['comparisons'],
    queryFn: () => api.get<{ items: any[] }>('/api/v1/comparisons'),
  });

  const active = liveEval || data?.items?.[0] || null;
  const activeSource = data?.items?.[0] || null;

  async function recalcSensitivity(compId: string, nextWeights: Record<string, number>) {
    setWeightOverrides(nextWeights);
    try {
      const res = await api.post(`/api/v1/comparisons/${compId}/evaluate`, { weight_overrides: nextWeights });
      setLiveEval(res);
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Yeniden hesaplama hatası.', 'error');
    }
  }

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Karşılaştırmalar yüklenemedi.'} onRetry={() => refetch()} />;

  return (
    <div className="space-y-6">
      <div>
        <h1>Teklif ve seçenek karşılaştırma</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          Tüm 0–100 normalizasyon ve ağırlıklı ortalama hesapları sunucuda yapılır. Tarihli kur veya kritik veri eksikse sıralama durdurulur.
        </p>
      </div>

      {!active ? (
        <EmptyState title="Henüz karşılaştırma matrisi yok" description="Örnek alanı yükleyerek veya API üzerinden yeni tedarikçi/ortaklık karşılaştırması ekleyebilirsiniz." />
      ) : (
        <div className="space-y-5">
          <section className="mm-card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[19px] flex items-center gap-2">
                <Scale className="w-5 h-5" style={{ color: 'var(--mm-accent)' }} />
                {active.title}
              </h2>
              <span className="mm-badge mm-badge-accent">Baz para birimi: {active.base_currency}</span>
            </div>

            {active.ranking_halted && (
              <div role="alert" className="p-4 rounded-[12px] border flex items-start gap-2.5" style={{ backgroundColor: 'var(--mm-danger-bg)', borderColor: 'var(--mm-danger)', color: 'var(--mm-danger)' }}>
                <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
                <div>
                  <strong>Sıralama durduruldu:</strong>{' '}
                  {active.blocking_reasons.map((b: any) => b.message).join(' · ')}
                </div>
              </div>
            )}

            {/* Duyarlılık kaydırıcıları */}
            {activeSource?.criteria && (
              <div className="p-4 rounded-[12px] border space-y-3" style={{ borderColor: 'var(--mm-border)', backgroundColor: 'var(--mm-page)' }}>
                <div className="text-[13px] font-bold uppercase" style={{ color: 'var(--mm-accent)' }}>
                  Duyarlılık kaydırıcısı (öncelik ağırlıklarını değiştirip sunucu sonucunu gör)
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  {activeSource.criteria.map((cr: any) => {
                    const val = weightOverrides[cr.id] ?? cr.weight;
                    return (
                      <div key={cr.id}>
                        <label htmlFor={`w-${cr.id}`} className="flex justify-between text-[13px] font-medium mb-1">
                          <span>{cr.name}</span>
                          <span className="mm-tabular font-bold">{val}</span>
                        </label>
                        <input
                          id={`w-${cr.id}`}
                          type="range"
                          min={0}
                          max={100}
                          step={5}
                          value={val}
                          onChange={(e) => recalcSensitivity(active.comparison_id, { ...weightOverrides, [cr.id]: Number(e.target.value) })}
                          className="!min-h-0 !p-0 !border-0"
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Sonuç kartları */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {(active.results || []).map((opt: any) => (
                <div key={opt.option_id} className="p-4 rounded-[12px] border space-y-3" style={{ borderColor: opt.rank === 1 ? 'var(--mm-accent)' : 'var(--mm-border)' }}>
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-[17px]">{opt.option_name}</span>
                    <span className={`mm-badge ${opt.rank === 1 ? 'mm-badge-success' : 'mm-badge-accent'} mm-tabular`}>
                      {opt.score !== null ? `#${opt.rank} · ${opt.score} / 100` : 'Hesap durduruldu'}
                    </span>
                  </div>
                  <div className="divide-y text-[13px]" style={{ borderColor: 'var(--mm-border)' }}>
                    {(opt.criteria_scores || []).map((cs: any) => (
                      <div key={cs.criterion_id} className="py-2 flex items-center justify-between gap-2">
                        <div>
                          <div className="font-medium">{cs.criterion_name}</div>
                          {cs.source_quote && (
                            <div className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                              “{cs.source_quote}”
                            </div>
                          )}
                        </div>
                        <div className="text-right mm-tabular shrink-0">
                          <div className="font-semibold">
                            {cs.raw_value !== null ? `${cs.raw_value} ${cs.currency || ''}` : 'Eksik'}
                          </div>
                          <div className="text-[12px]" style={{ color: 'var(--mm-accent)' }}>
                            {cs.normalized_score !== null ? `0-100: ${cs.normalized_score}` : '—'}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>

            <p className="text-[12px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
              Formül: {active.formula_explanation}
            </p>
          </section>
        </div>
      )}
    </div>
  );
}

// =============================================================================
// 3. İK MÜLAKATLARI (/mulakatlar) — YALNIZ YETKİLİ İK GRUBU, SIFIR OTOMATİK PUAN
// =============================================================================

export function InterviewsPage() {
  const { notify } = useApp();
  const qc = useQueryClient();
  const [cand, setCand] = useState('');
  const [role, setRole] = useState('');
  const [notes, setNotes] = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['interviews'],
    queryFn: () => api.get<{ policy_notice: string; items: any[] }>('/api/v1/interviews'),
    retry: false,
  });

  const createRev = useMutation({
    mutationFn: () =>
      api.post('/api/v1/interviews', {
        candidate_label: cand.trim(),
        role_title: role.trim(),
        interviewer_notes: notes.trim(),
        unasked_topics: [],
        technical_followups: [],
      }),
    onSuccess: () => {
      setCand('');
      setRole('');
      setNotes('');
      qc.invalidateQueries({ queryKey: ['interviews'] });
      notify('Mülakat inceleme kaydı oluşturuldu (yalnız İK grubu görür).', 'success');
    },
  });

  if (isLoading) return <LoadingState />;
  if (error instanceof ApiError && error.status === 403) {
    return <ForbiddenState message={error.message} />;
  }
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Mülakatlar yüklenemedi.'} onRetry={() => refetch()} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2">
          <UserCheck className="w-7 h-7" style={{ color: 'var(--mm-accent)' }} /> Mülakatlar (İzole İK Alanı)
        </h1>
        <p className="text-[14px] m-0 mt-1" style={{ color: 'var(--mm-text-muted)' }}>
          {data?.policy_notice}
        </p>
      </div>

      <div className="mm-card p-4 flex items-start gap-2.5 text-[13px]" style={{ backgroundColor: 'var(--mm-selected)' }}>
        <ShieldAlert className="w-5 h-5 shrink-0 mt-0.5" style={{ color: 'var(--mm-accent)' }} />
        <span>
          İK verileri genel kurumsal arama, ekip raporları ve Deneyap Masa Saati LCD ekranından tamamen ayrı tutulur.
          Otomatik aday puanı, sıralama, eleme veya kişilik/dürüstlük çıkarımı üretilmez.
        </span>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!cand.trim() || !role.trim()) return;
          createRev.mutate();
        }}
        className="mm-card p-5 grid grid-cols-1 md:grid-cols-3 gap-3 items-end"
      >
        <div>
          <label htmlFor="hr-cand" className="block text-[13px] font-medium mb-1">
            Aday kodu / etiketi *
          </label>
          <input id="hr-cand" required value={cand} onChange={(e) => setCand(e.target.value)} placeholder="Örn. Aday #B-21" />
        </div>
        <div>
          <label htmlFor="hr-role" className="block text-[13px] font-medium mb-1">
            Rol başlığı *
          </label>
          <input id="hr-role" required value={role} onChange={(e) => setRole(e.target.value)} placeholder="Örn. Backend Mühendisi" />
        </div>
        <div>
          <button type="submit" disabled={createRev.isPending} className="mm-btn-primary w-full">
            <Plus className="w-4 h-4" /> Görüşmeci kaydı ekle
          </button>
        </div>
        <div className="md:col-span-3">
          <label htmlFor="hr-notes" className="block text-[13px] font-medium mb-1">
            İnsan görüşmeci notları
          </label>
          <textarea id="hr-notes" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
      </form>

      <div className="space-y-4">
        {(data?.items || []).map((item) => (
          <article key={item.id} className="mm-card p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[18px]">{item.candidate_label} · {item.role_title}</h2>
              <span className="mm-badge mm-badge-accent">Yalnız İK</span>
            </div>
            {(item.stated_experiences || []).length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[12px] font-bold uppercase" style={{ color: 'var(--mm-text-muted)' }}>
                  Adayın kendi anlattığı somut deneyim (dayanak alıntılı)
                </div>
                {item.stated_experiences.map((ex: any, i: number) => (
                  <div key={i} className="p-3 rounded-[10px] text-[14px]" style={{ backgroundColor: 'var(--mm-page)' }}>
                    <strong>{ex.topic}:</strong> “{ex.quote}”
                  </div>
                ))}
              </div>
            )}
            {(item.unasked_topics || []).length > 0 && (
              <div className="text-[13px]">
                <strong>Henüz sorulmayan konular:</strong> {item.unasked_topics.join(', ')}
              </div>
            )}
            {(item.technical_followups || []).length > 0 && (
              <div className="text-[13px]">
                <strong>Teknik takip soruları:</strong> {item.technical_followups.join(' · ')}
              </div>
            )}
            {item.interviewer_notes && (
              <div className="text-[14px] pt-2 border-t" style={{ borderColor: 'var(--mm-border)' }}>
                <strong>Görüşmeci notu:</strong> {item.interviewer_notes}
              </div>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}

// =============================================================================
// 4. RAPORLAR (/raporlar) — PAY/PAYDA, KAYNAK LİSTE, "VERİ YOK", KİŞİSEL SIRALAMA YOK
// =============================================================================

export function ReportsPage() {
  const [days, setDays] = useState(7);
  const [hourlyRate, setHourlyRate] = useState('');

  const params = new URLSearchParams({ days: String(days) });
  if (hourlyRate.trim()) params.set('team_hourly_rate', hourlyRate.trim());

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['reports', days, hourlyRate],
    queryFn: () => api.get<any>(`/api/v1/reports/overview?${params.toString()}`),
  });

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Raporlar yüklenemedi.'} onRetry={() => refetch()} />;
  if (!data) return null;

  const m = data.metrics;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>Raporlar</h1>
          <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
            {data.policy_notice}
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2.5">
          <div>
            <label htmlFor="rep-days" className="block text-[12px] mb-1" style={{ color: 'var(--mm-text-muted)' }}>
              Dönem
            </label>
            <select id="rep-days" value={days} onChange={(e) => setDays(Number(e.target.value))} className="!w-[140px]">
              <option value={7}>Son 7 gün</option>
              <option value={30}>Son 30 gün</option>
              <option value={90}>Son 90 gün</option>
            </select>
          </div>
          <div>
            <label htmlFor="rep-rate" className="block text-[12px] mb-1" style={{ color: 'var(--mm-text-muted)' }}>
              Ekip saat maliyeti ({m.team_cost_estimate.currency})
            </label>
            <input id="rep-rate" type="number" min={0} value={hourlyRate} onChange={(e) => setHourlyRate(e.target.value)} placeholder="İsteğe bağlı" className="!w-[150px]" />
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {[
          { item: m.meeting_duration, link: '/toplantilar' },
          { item: m.on_time_tasks, link: '/gorevler' },
          { item: m.decision_follow_up, link: '/kararlar' },
          { item: m.open_question_age, link: '/toplantilar' },
        ].map(({ item, link }) => (
          <section key={item.label} className="mm-card p-5 space-y-2">
            <div className="text-[13px] font-semibold" style={{ color: 'var(--mm-text-muted)' }}>
              {item.label}
            </div>
            <div className="mm-heading text-[26px] mm-tabular">{item.display}</div>
            <div className="text-[12px] mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
              Pay / Payda: {item.numerator} / {item.denominator} · Dönem: {days} gün
            </div>
            {item.note && (
              <div className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                {item.note}
              </div>
            )}
            <Link to={link} className="text-[13px] font-semibold no-underline inline-block pt-1" style={{ color: 'var(--mm-accent)' }}>
              Kaynak listeye git →
            </Link>
          </section>
        ))}

        <section className="mm-card p-5 space-y-2">
          <div className="text-[13px] font-semibold" style={{ color: 'var(--mm-text-muted)' }}>
            Tahmini ekip toplantı maliyeti
          </div>
          <div className="mm-heading text-[26px] mm-tabular">{m.team_cost_estimate.display}</div>
          <div className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
            Toplu ekip saat oranı üzerinden hesaplanır; bireysel sıralama yapılmaz.
          </div>
        </section>

        <section className="mm-card p-5 space-y-2">
          <div className="text-[13px] font-semibold" style={{ color: 'var(--mm-text-muted)' }}>
            Tekrar gündeme gelen başlıklar
          </div>
          {m.recurring_topics.length === 0 ? (
            <div className="text-[14px]" style={{ color: 'var(--mm-text-muted)' }}>
              Tekrarlanan açık soru yok.
            </div>
          ) : (
            <ul className="m-0 pl-4 text-[14px] space-y-1">
              {m.recurring_topics.map((rt: any) => (
                <li key={rt.question_id}>
                  {rt.text} ({rt.ask_count} kez)
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
