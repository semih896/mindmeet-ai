import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowUpRight,
  Check,
  Columns,
  GitBranch,
  List,
  Pin,
  Plus,
  RotateCcw,
  Send,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatMsClock, formatShortDate } from '../lib/i18n';
import { EmptyState, ErrorState, LoadingState } from '../components/StateView';

// =============================================================================
// 1. GÖREVLER (/gorevler) — LİSTE VE PANO
// =============================================================================

export function TasksPage() {
  const { locale, notify } = useApp();
  const qc = useQueryClient();
  const [view, setView] = useState<'list' | 'board'>('list');
  const [statusFilter, setStatusFilter] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [newDue, setNewDue] = useState('');
  const [newPrio, setNewPrio] = useState<'low' | 'medium' | 'high' | 'urgent'>('medium');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['tasks', statusFilter],
    queryFn: () => api.get<{ items: any[] }>(`/api/v1/tasks${statusFilter ? `?status=${statusFilter}` : ''}`),
  });

  const { data: mtgsData } = useQuery({
    queryKey: ['meetings-short'],
    queryFn: () => api.get<{ items: any[] }>('/api/v1/meetings?limit=10'),
  });

  const createTask = useMutation({
    mutationFn: () =>
      api.post('/api/v1/tasks', {
        title: newTitle.trim(),
        due_at: newDue ? new Date(newDue).toISOString() : null,
        priority: newPrio,
      }),
    onSuccess: () => {
      setNewTitle('');
      setNewDue('');
      qc.invalidateQueries({ queryKey: ['tasks'] });
      qc.invalidateQueries({ queryKey: ['today'] });
      notify('Görev oluşturuldu.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Görev oluşturulamadı.', 'error'),
  });

  const updateTask = useMutation({
    mutationFn: ({ id, body }: { id: string; body: any }) => api.patch(`/api/v1/tasks/${id}`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['tasks'] });
      qc.invalidateQueries({ queryKey: ['today'] });
      notify('Görev güncellendi.', 'success');
    },
  });

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Görevler yüklenemedi.'} onRetry={() => refetch()} />;

  const items = data?.items || [];
  const nextScheduledMtg = (mtgsData?.items || []).find((m) => m.status === 'scheduled');

  const columns = [
    { key: 'pending_acceptance', label: 'Kabul bekliyor' },
    { key: 'todo', label: 'Yapılacak' },
    { key: 'in_progress', label: 'Sürüyor' },
    { key: 'done', label: 'Tamamlandı' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1>Görevler</h1>
          <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
            Sorumlu, son tarih, kabul, erteleme, kaynak alıntı ve sonraki gündeme önerme
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setView('list')}
            aria-pressed={view === 'list'}
            className="mm-btn-secondary !min-h-[40px]"
            style={{ backgroundColor: view === 'list' ? 'var(--mm-selected)' : undefined }}
          >
            <List className="w-4 h-4" /> Liste
          </button>
          <button
            type="button"
            onClick={() => setView('board')}
            aria-pressed={view === 'board'}
            className="mm-btn-secondary !min-h-[40px]"
            style={{ backgroundColor: view === 'board' ? 'var(--mm-selected)' : undefined }}
          >
            <Columns className="w-4 h-4" /> Pano
          </button>
        </div>
      </div>

      {/* Yeni görev oluşturma */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!newTitle.trim()) return;
          createTask.mutate();
        }}
        className="mm-card p-4 grid grid-cols-1 md:grid-cols-12 gap-3 items-end"
      >
        <div className="md:col-span-5">
          <label htmlFor="nt-title" className="block text-[13px] font-medium mb-1">
            Yeni görev
          </label>
          <input id="nt-title" value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="Örn. Revize teklifi gönder" />
        </div>
        <div className="md:col-span-3">
          <label htmlFor="nt-due" className="block text-[13px] font-medium mb-1">
            Son tarih
          </label>
          <input id="nt-due" type="date" value={newDue} onChange={(e) => setNewDue(e.target.value)} />
        </div>
        <div className="md:col-span-2">
          <label htmlFor="nt-prio" className="block text-[13px] font-medium mb-1">
            Öncelik
          </label>
          <select id="nt-prio" value={newPrio} onChange={(e) => setNewPrio(e.target.value as any)}>
            <option value="low">Düşük</option>
            <option value="medium">Orta</option>
            <option value="high">Yüksek</option>
            <option value="urgent">Acil</option>
          </select>
        </div>
        <div className="md:col-span-2">
          <button type="submit" disabled={createTask.isPending} className="mm-btn-primary w-full">
            <Plus className="w-4 h-4" /> Ekle
          </button>
        </div>
      </form>

      {items.length === 0 ? (
        <EmptyState title="Henüz görev yok" description="Yukarıdan görev ekleyebilir veya bir toplantı özetinden taslak görev onaylayabilirsiniz." />
      ) : view === 'board' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
          {columns.map((col) => {
            const colItems = items.filter((t) => t.status === col.key);
            return (
              <section key={col.key} className="mm-card p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="!text-[15px]">{col.label}</h2>
                  <span className="mm-badge mm-badge-accent">{colItems.length}</span>
                </div>
                <div className="space-y-2.5">
                  {colItems.map((t) => (
                    <div key={t.id} className="p-3 rounded-[10px] border space-y-2" style={{ borderColor: 'var(--mm-border)' }}>
                      <div className="font-medium text-[14px]">{t.title}</div>
                      <div className="text-[12px]" style={{ color: t.overdue ? 'var(--mm-danger)' : 'var(--mm-text-muted)' }}>
                        {t.owner_name || 'Belirsiz'} · {t.due_at ? formatShortDate(t.due_at, locale) : 'Tarihsiz'}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {t.status !== 'done' ? (
                          <button type="button" onClick={() => updateTask.mutate({ id: t.id, body: { status: 'done' } })} className="mm-btn-secondary !min-h-[32px] !py-0.5 !px-2 !text-[12px]">
                            <Check className="w-3.5 h-3.5" /> Kapat
                          </button>
                        ) : (
                          <button type="button" onClick={() => updateTask.mutate({ id: t.id, body: { status: 'todo' } })} className="mm-btn-secondary !min-h-[32px] !py-0.5 !px-2 !text-[12px]">
                            <RotateCcw className="w-3.5 h-3.5" /> Yeniden aç
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      ) : (
        <div className="mm-card divide-y" style={{ borderColor: 'var(--mm-border)' }}>
          {items.map((t) => (
            <div key={t.id} className="p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
              <div className="space-y-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`font-semibold text-[15px] ${t.status === 'done' ? 'line-through opacity-70' : ''}`}>{t.title}</span>
                  <span className={`mm-badge ${t.overdue ? 'mm-badge-danger' : t.status === 'done' ? 'mm-badge-success' : 'mm-badge-accent'}`}>
                    {t.overdue ? 'Gecikti' : t.status}
                  </span>
                </div>
                <div className="text-[13px] flex flex-wrap gap-x-3" style={{ color: 'var(--mm-text-muted)' }}>
                  <span>Sorumlu: {t.owner_name || 'Belirsiz'}</span>
                  <span>Son tarih: {t.due_at ? formatShortDate(t.due_at, locale) : 'Belirtilmedi'}</span>
                  <span>Öncelik: {t.priority}</span>
                </div>
                {t.source_quote && (
                  <div className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                    Kaynak: “{t.source_quote}”
                  </div>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {t.status === 'pending_acceptance' && (
                  <button type="button" onClick={() => updateTask.mutate({ id: t.id, body: { status: 'todo' } })} className="mm-btn-primary !min-h-[36px] !py-1 !text-[13px]">
                    Görevi kabul et
                  </button>
                )}
                {t.status !== 'done' ? (
                  <button type="button" onClick={() => updateTask.mutate({ id: t.id, body: { status: 'done' } })} className="mm-btn-secondary !min-h-[36px] !py-1 !text-[13px]">
                    <Check className="w-4 h-4" /> Tamamla
                  </button>
                ) : (
                  <button type="button" onClick={() => updateTask.mutate({ id: t.id, body: { status: 'todo' } })} className="mm-btn-secondary !min-h-[36px] !py-1 !text-[13px]">
                    <RotateCcw className="w-4 h-4" /> Yeniden aç
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    const next = new Date(Date.now() + 2 * 86400000).toISOString();
                    updateTask.mutate({ id: t.id, body: { due_at: next } });
                  }}
                  className="mm-btn-secondary !min-h-[36px] !py-1 !text-[13px]"
                >
                  +2 gün ertele
                </button>
                {t.overdue && nextScheduledMtg && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.post(`/api/v1/tasks/${t.id}/suggest-to-agenda?meeting_id=${nextScheduledMtg.id}`);
                      notify(`Geciken görev '${nextScheduledMtg.title}' gündemine eklendi.`, 'success');
                    }}
                    className="mm-btn-secondary !min-h-[36px] !py-1 !text-[13px]"
                  >
                    Sonraki gündeme öner
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// =============================================================================
// 2. KARARLAR (/kararlar) — SÜRÜMLÜ KARAR GEÇMİŞİ VE 7/30 GÜN SONUÇ TAKİBİ
// =============================================================================

export function DecisionsPage() {
  const { locale, notify } = useApp();
  const qc = useQueryClient();
  const [title, setTitle] = useState('');
  const [what, setWhat] = useState('');
  const [why, setWhy] = useState('');
  const [alt, setAlt] = useState('');
  const [obj, setObj] = useState('');
  const [expected, setExpected] = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['decisions'],
    queryFn: () => api.get<{ items: any[] }>('/api/v1/decisions'),
  });

  const createDec = useMutation({
    mutationFn: () =>
      api.post('/api/v1/decisions', {
        title: title.trim(),
        what_decided: what.trim(),
        why_decided: why.trim(),
        alternatives: alt.trim(),
        objections: obj.trim(),
        expected_impact: expected.trim() || null,
      }),
    onSuccess: () => {
      setTitle('');
      setWhat('');
      setWhy('');
      setAlt('');
      setObj('');
      setExpected('');
      qc.invalidateQueries({ queryKey: ['decisions'] });
      notify('Karar v1 olarak kaydedildi.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Karar kaydedilemedi.', 'error'),
  });

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Kararlar yüklenemedi.'} onRetry={() => refetch()} />;

  return (
    <div className="space-y-6">
      <div>
        <h1>Kararlar</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          Önceki sürümler korunur; 7 veya 30 gün sonra gerçekleşen sonuç sorulur. Beklenen etkisi girilmemiş karar başarısız sayılmaz.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!title.trim() || !what.trim()) return;
          createDec.mutate();
        }}
        className="mm-card p-5 grid grid-cols-1 md:grid-cols-2 gap-3"
      >
        <div>
          <label htmlFor="dc-title" className="block text-[13px] font-medium mb-1">
            Karar başlığı *
          </label>
          <input id="dc-title" required value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Örn. İlk sipariş adedi 500" />
        </div>
        <div>
          <label htmlFor="dc-what" className="block text-[13px] font-medium mb-1">
            Ne kararlaştırıldı? *
          </label>
          <input id="dc-what" required value={what} onChange={(e) => setWhat(e.target.value)} placeholder="Örn. Teslim süresi 30 gün olacak." />
        </div>
        <div>
          <label htmlFor="dc-why" className="block text-[13px] font-medium mb-1">
            Neden?
          </label>
          <input id="dc-why" value={why} onChange={(e) => setWhy(e.target.value)} />
        </div>
        <div>
          <label htmlFor="dc-alt" className="block text-[13px] font-medium mb-1">
            Alternatifler ve itirazlar
          </label>
          <input id="dc-alt" value={alt} onChange={(e) => setAlt(e.target.value)} />
        </div>
        <div className="md:col-span-2 flex flex-wrap gap-3 items-end">
          <div className="flex-1 min-w-[220px]">
            <label htmlFor="dc-exp" className="block text-[13px] font-medium mb-1">
              Beklenen etki (isteğe bağlı — boş bırakılırsa başarısız sayılmaz)
            </label>
            <input id="dc-exp" value={expected} onChange={(e) => setExpected(e.target.value)} />
          </div>
          <button type="submit" disabled={createDec.isPending} className="mm-btn-primary">
            <Plus className="w-4 h-4" /> Karar ekle
          </button>
        </div>
      </form>

      <div className="space-y-4">
        {(data?.items || []).map((d) => (
          <article key={d.id} className="mm-card p-5 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2 mb-1">
                  <span className="mm-badge mm-badge-success">v{d.current_version}</span>
                  {d.metric_value && <span className="mm-badge mm-badge-accent">{d.metric_value}</span>}
                  <span className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                    Onaylayan: {d.approver_name || '—'} · Gözden geçirme: {formatShortDate(d.review_date, locale)}
                  </span>
                </div>
                <h2 className="text-[18px]">{d.title}</h2>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={async () => {
                    const nextWhat = window.prompt('Yeni karar sürümünü girin (önceki sürüm korunur):', d.title);
                    if (nextWhat && nextWhat.trim()) {
                      await api.post(`/api/v1/decisions/${d.id}/versions`, { what_decided: nextWhat.trim() });
                      qc.invalidateQueries({ queryKey: ['decisions'] });
                      notify('Yeni karar sürümü eklendi.', 'success');
                    }
                  }}
                  className="mm-btn-secondary !min-h-[38px]"
                >
                  <GitBranch className="w-4 h-4" /> Yeni sürüm ekle
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    const actual = window.prompt('Gerçekleşen sonucu kaydedin:', d.actual_outcome || '');
                    if (actual && actual.trim()) {
                      await api.post(`/api/v1/decisions/${d.id}/outcome`, { actual_outcome: actual.trim() });
                      qc.invalidateQueries({ queryKey: ['decisions'] });
                      notify('Karar sonucu kaydedildi.', 'success');
                    }
                  }}
                  className="mm-btn-secondary !min-h-[38px]"
                >
                  Sonucu kaydet
                </button>
              </div>
            </div>

            {d.actual_outcome && (
              <div className="p-3 rounded-[10px] text-[13px]" style={{ backgroundColor: 'var(--mm-success-bg)', color: 'var(--mm-success)' }}>
                Gerçekleşen sonuç: {d.actual_outcome}
              </div>
            )}

            <div className="space-y-2 pt-2 border-t" style={{ borderColor: 'var(--mm-border)' }}>
              {(d.versions || []).map((v: any) => (
                <div key={v.version_num} className="text-[13px] flex flex-wrap justify-between gap-2">
                  <div>
                    <strong>v{v.version_num}:</strong> {v.what_decided}
                    {v.source_quote && (
                      <span style={{ color: 'var(--mm-text-muted)' }}> · “{v.source_quote}”</span>
                    )}
                  </div>
                  <span className="mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                    {formatShortDate(v.created_at, locale)}
                  </span>
                </div>
              ))}
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}

// =============================================================================
// 3. KURUMSAL HAFIZA (/hafiza) — YETKİ FİLTRELİ HİBRİT ARAMA VE SOHBET
// =============================================================================

export function MemoryPage() {
  const { notify } = useApp();
  const qc = useQueryClient();
  const [query, setQuery] = useState('');
  const [speaker, setSpeaker] = useState('');
  const [orgId, setOrgId] = useState('');
  const [answer, setAnswer] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  const { data: orgs } = useQuery({
    queryKey: ['organizations'],
    queryFn: () => api.get<{ items: Array<{ id: string; name: string }> }>('/api/v1/organizations'),
  });

  const { data: pinsData, refetch: refetchPins } = useQuery({
    queryKey: ['memory-pins'],
    queryFn: () => api.get<{ pins: any[] }>('/api/v1/assistant/pins'),
  });

  async function ask(qText: string) {
    if (!qText.trim()) return;
    setBusy(true);
    try {
      const res = await api.post('/api/v1/assistant/query', {
        query: qText.trim(),
        organization_id: orgId || null,
        speaker: speaker.trim() || null,
      });
      setAnswer(res);
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Sorgu çalıştırılamadı.', 'error');
    } finally {
      setBusy(false);
    }
  }

  async function pinCurrent() {
    if (!answer) return;
    await api.post('/api/v1/assistant/pins', {
      query_text: query,
      answer_text: answer.answer,
      citations: answer.citations || [],
    });
    refetchPins();
    notify('Yanıt kişisel sabitlerinize eklendi (yalnız size görünür).', 'success');
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
      <div className="lg:col-span-8 space-y-5">
        <div>
          <h1>Kurumsal hafıza ve asistan</h1>
          <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
            Türkçe tam metin + vektör hibrit arama. Yalnız erişebildiğiniz toplantı kayıtlarından kaynaklı yanıt üretir; bilgi yoksa uydurmaz.
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            ask(query);
          }}
          className="mm-card p-5 space-y-3"
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <select aria-label="Kuruma göre daralt" value={orgId} onChange={(e) => setOrgId(e.target.value)}>
              <option value="">Tüm kurumlar</option>
              {(orgs?.items || []).map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
            <input aria-label="Konuşmacıya göre daralt" value={speaker} onChange={(e) => setSpeaker(e.target.value)} placeholder="Kişi / konuşmacı filtresi..." />
          </div>

          <div className="flex gap-2">
            <input
              aria-label="Kurumsal hafızaya soru sor"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Örn. İlk sipariş kaç adetti? / Bunu ne zaman değiştirdik? / Garanti kaç yıl?"
            />
            <button type="submit" disabled={busy} className="mm-btn-primary shrink-0">
              <Send className="w-4 h-4" />
              {busy ? 'Aranıyor...' : 'Sor'}
            </button>
          </div>

          <div className="flex flex-wrap gap-2">
            {['İlk sipariş kaç adetti?', 'Teslim süresi ne zaman değişti?', 'Nakliye fiyata dahil mi?', 'Garanti kaç yıl?'].map((sample) => (
              <button
                key={sample}
                type="button"
                onClick={() => {
                  setQuery(sample);
                  ask(sample);
                }}
                className="px-3 min-h-[34px] rounded-full border text-[12px] font-medium bg-transparent"
                style={{ borderColor: 'var(--mm-border-strong)', color: 'var(--mm-text)' }}
              >
                {sample}
              </button>
            ))}
          </div>
        </form>

        {answer && (
          <section className="mm-card p-5 space-y-4" aria-live="polite">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2 font-semibold text-[16px]">
                <Sparkles className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} />
                {answer.found ? 'Kaynaklı yanıt' : 'Kayıtlarda bulunamadı'}
              </div>
              <button type="button" onClick={pinCurrent} className="mm-btn-secondary !min-h-[36px] !py-1 !text-[13px]">
                <Pin className="w-3.5 h-3.5" /> Kendime sabitle
              </button>
            </div>

            <p className="text-[16px] leading-7 m-0">{answer.answer}</p>

            {answer.contradictions?.length > 0 && (
              <div className="p-3.5 rounded-[12px] border space-y-1 text-[14px]" style={{ backgroundColor: 'var(--mm-warning-bg)', borderColor: 'var(--mm-warning)' }}>
                <strong style={{ color: 'var(--mm-warning)' }}>Çelişki / Fark tespit edildi:</strong>
                {answer.contradictions.map((c: any, idx: number) => (
                  <div key={idx}>
                    Onaylı: <strong>{c.approved_value}</strong> vs Teklif: <strong>{c.proposed_value}</strong>
                  </div>
                ))}
              </div>
            )}

            {answer.citations?.length > 0 && (
              <div className="space-y-2">
                <div className="text-[12px] font-bold uppercase" style={{ color: 'var(--mm-text-muted)' }}>
                  Dayanak alıntıları ({answer.citations.length})
                </div>
                {answer.citations.map((c: any) => (
                  <Link
                    key={c.segment_id}
                    to={`/toplantilar/${c.meeting_id}/ozet?segment=${c.segment_id}`}
                    className="block p-3.5 rounded-[12px] border no-underline"
                    style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text)' }}
                  >
                    <div className="flex items-center justify-between text-[12px] font-semibold" style={{ color: 'var(--mm-accent)' }}>
                      <span>{c.meeting_title} · {c.speaker_label}</span>
                      <span className="inline-flex items-center gap-1 mm-tabular">
                        {formatMsClock(c.start_ms)} <ArrowUpRight className="w-3.5 h-3.5" />
                      </span>
                    </div>
                    <div className="text-[14px] mt-1">“{c.quote}”</div>
                  </Link>
                ))}
              </div>
            )}

            <p className="text-[12px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
              {answer.notice}
            </p>
          </section>
        )}
      </div>

      {/* Sağ 4/12: Kişisel Sabitler */}
      <aside className="lg:col-span-4 mm-card p-5 space-y-3">
        <h2 className="text-[17px] flex items-center gap-2">
          <Pin className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} />
          Sabitlenmiş sorgularım (özel)
        </h2>
        {(pinsData?.pins || []).length === 0 ? (
          <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
            Sabitlediğiniz yanıtlar yalnızca size görünür; erişiminiz kalkarsa alıntılar otomatik gizlenir.
          </p>
        ) : (
          <div className="space-y-2.5">
            {pinsData!.pins.map((p: any) => (
              <div key={p.id} className="p-3 rounded-[10px] border space-y-1 text-[13px]" style={{ borderColor: 'var(--mm-border)' }}>
                <div className="flex items-start justify-between gap-2">
                  <strong>{p.query_text}</strong>
                  <button
                    type="button"
                    aria-label="Sabiti kaldır"
                    onClick={async () => {
                      await api.delete(`/api/v1/assistant/pins/${p.id}`);
                      qc.invalidateQueries({ queryKey: ['memory-pins'] });
                    }}
                    className="bg-transparent border-0 p-0.5"
                    style={{ color: 'var(--mm-text-muted)' }}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <p className="m-0" style={{ color: 'var(--mm-text-muted)' }}>
                  {p.answer_text}
                </p>
              </div>
            ))}
          </div>
        )}
      </aside>
    </div>
  );
}
