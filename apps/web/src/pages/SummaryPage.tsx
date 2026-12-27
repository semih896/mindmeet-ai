import React, { useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  Download,
  FileUp,
  Link2,
  Mail,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatMsClock, formatShortDate } from '../lib/i18n';
import { ErrorState, LoadingState } from '../components/StateView';

type SummaryTab = 'ozet' | 'tutanak' | 'kararlar' | 'gorevler' | 'riskler' | 'sorular' | 'metin' | 'ekler';

export function SummaryPage() {
  const { id = '' } = useParams();
  const [searchParams] = useSearchParams();
  const { locale, notify } = useApp();
  const qc = useQueryClient();

  const initialSeg = searchParams.get('segment');
  const [tab, setTab] = useState<SummaryTab>(initialSeg ? 'metin' : 'ozet');
  const [highlightedSeg, setHighlightedSeg] = useState<string | null>(initialSeg);
  const [proposalDrafts, setProposalDrafts] = useState<Record<string, { text: string; owner_id: string; due_at: string }>>({});
  const [emailTo, setEmailTo] = useState('');
  const [emailPreview, setEmailPreview] = useState<any>(null);
  const [shareResult, setShareResult] = useState<any>(null);
  const [importing, setImporting] = useState(false);

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['summary', id],
    queryFn: () => api.get<any>(`/api/v1/meetings/${id}/summary`),
    enabled: Boolean(id),
  });

  const { data: membersData } = useQuery({
    queryKey: ['workspace-members'],
    queryFn: () => api.get<{ members: Array<{ user_id: string; full_name: string }> }>('/api/v1/workspaces/members'),
  });

  const { data: sharesData, refetch: refetchShares } = useQuery({
    queryKey: ['shares', id],
    queryFn: () => api.get<{ shares: any[] }>(`/api/v1/meetings/${id}/shares`),
    enabled: Boolean(id),
  });

  useEffect(() => {
    if (initialSeg) {
      setHighlightedSeg(initialSeg);
      setTab('metin');
    }
  }, [initialSeg]);

  const runAnalysis = useMutation({
    mutationFn: () => api.post(`/api/v1/meetings/${id}/analysis-runs`, { run_inline_if_dev: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['summary', id] });
      notify('AI analizi tamamlandı. Önerileri kaynaklarıyla inceleyebilirsiniz.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Analiz çalıştırılamadı.', 'error'),
  });

  const approveProposal = useMutation({
    mutationFn: (p: any) => {
      const draft = proposalDrafts[p.id];
      return api.post(`/api/v1/proposals/${p.id}/approve`, {
        text: draft?.text || undefined,
        owner_id: draft?.owner_id || p.owner_id || undefined,
        due_at: draft?.due_at ? new Date(draft.due_at).toISOString() : undefined,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['summary', id] });
      qc.invalidateQueries({ queryKey: ['tasks'] });
      qc.invalidateQueries({ queryKey: ['decisions'] });
      qc.invalidateQueries({ queryKey: ['today'] });
      notify('Öneri onaylandı ve kalıcı kayda eklendi.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Onaylanamadı.', 'error'),
  });

  const rejectProposal = useMutation({
    mutationFn: (pid: string) => api.post(`/api/v1/proposals/${pid}/reject`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['summary', id] });
      notify('Taslak öneri reddedildi.', 'info');
    },
  });

  async function onImportFile(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    setImporting(true);
    try {
      const fd = new FormData();
      fd.append('file', f);
      await api.upload(`/api/v1/meetings/${id}/import`, fd);
      notify('Dosya içe aktarıldı. Şimdi AI analizini çalıştırabilirsiniz.', 'success');
      refetch();
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Dosya aktarılamadı.', 'error');
    } finally {
      setImporting(false);
      e.target.value = '';
    }
  }

  function jumpToSource(segId?: string) {
    if (!segId) return;
    setHighlightedSeg(segId);
    setTab('metin');
  }

  async function createShare() {
    try {
      const res = await api.post(`/api/v1/meetings/${id}/shares`, { expires_hours: 72 });
      setShareResult(res);
      refetchShares();
      notify('72 saatlik özel paylaşım bağlantısı oluşturuldu.', 'success');
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Paylaşım oluşturulamadı.', 'error');
    }
  }

  async function previewEmail(confirmed: boolean) {
    const recips = emailTo.split(',').map((s) => s.trim()).filter(Boolean);
    if (!recips.length) {
      notify('En az bir alıcı e-postası girin.', 'warning');
      return;
    }
    try {
      const res = await api.post(`/api/v1/meetings/${id}/email-draft`, { recipients: recips, confirmed });
      setEmailPreview(res);
      if (confirmed) notify(res.message || 'İşlem tamamlandı.', 'info');
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Taslak hazırlanamadı.', 'error');
    }
  }

  if (isLoading) return <LoadingState label="Toplantı özeti yükleniyor..." />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Özet yüklenemedi.'} onRetry={() => refetch()} />;
  if (!data) return null;

  const draftProposals = (data.proposals || []).filter((p: any) => p.status === 'draft');
  const members = membersData?.members || [];

  return (
    <div className="space-y-6">
      {/* Başlık ve ana eylemler */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="text-[12px] font-bold tracking-wider uppercase" style={{ color: 'var(--mm-accent)' }}>
            03 · İNCELEME VE ÖZET
          </div>
          <h1>{data.title}</h1>
          <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
            Kaynakları açıp içeriği doğrulayın. Taslak öneriler onaylanmadan kesin karar sayılmaz.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <label className="mm-btn-secondary cursor-pointer">
            <FileUp className="w-4 h-4" />
            {importing ? 'Yükleniyor...' : 'SRT / Ses ekle'}
            <input type="file" accept=".srt,.vtt,.txt,.wav,.mp3,.m4a,.webm" onChange={onImportFile} className="sr-only" />
          </label>
          <button type="button" onClick={() => runAnalysis.mutate()} disabled={runAnalysis.isPending} className="mm-btn-primary">
            <Sparkles className="w-4 h-4" />
            {runAnalysis.isPending ? 'Analiz çalışıyor...' : 'AI analizini çalıştır'}
          </button>
        </div>
      </div>

      {/* İnceleme Bekleyen Taslak Öneriler — MindMeet_Tasarim.pdf Sayfa 2 Ekran 03 ile uyumlu */}
      {draftProposals.length > 0 && (
        <section className="space-y-3" aria-label="İnceleme bekleyen öneriler">
          <div className="flex items-center justify-between">
            <h2 className="text-[18px]">{draftProposals.length} öneri inceleme bekliyor</h2>
            <span className="mm-badge mm-badge-warning">Taslak — henüz onaylanmadı</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {draftProposals.map((p: any) => {
              const src = p.sources?.[0];
              const editState = proposalDrafts[p.id] || {
                text: p.text,
                owner_id: p.owner_id || '',
                due_at: p.due_at ? p.due_at.slice(0, 10) : '',
              };
              const kindLabel: Record<string, string> = {
                decision: 'Karar adayı',
                proposal: 'Teklif',
                task: 'Görev taslağı',
                question: 'Açık soru',
                risk: 'Risk',
                change: 'Değişiklik',
              };
              return (
                <div key={p.id} className="mm-card p-5 space-y-3.5 flex flex-col justify-between">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className={`mm-badge ${p.kind === 'proposal' ? 'mm-badge-warning' : 'mm-badge-accent'}`}>
                          {kindLabel[p.kind] || p.kind}
                        </span>
                        {p.needs_review && (
                          <span className="mm-badge mm-badge-danger">
                            <AlertTriangle className="w-3.5 h-3.5" /> Yeniden incele
                          </span>
                        )}
                      </div>
                      {src && (
                        <button
                          type="button"
                          onClick={() => jumpToSource(src.segment_id)}
                          className="text-[13px] font-semibold bg-transparent border-0 inline-flex items-center gap-1 mm-tabular"
                          style={{ color: 'var(--mm-accent)' }}
                        >
                          {formatMsClock(src.start_ms)} <ArrowUpRight className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>

                    <textarea
                      aria-label="Öneri metnini düzelt"
                      rows={2}
                      value={editState.text}
                      onChange={(e) => setProposalDrafts((prev) => ({ ...prev, [p.id]: { ...editState, text: e.target.value } }))}
                    />

                    {p.kind === 'proposal' && (
                      <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                        Henüz onaylanmadı. Onaylamazsanız mevcut onaylı karar korunur.
                      </p>
                    )}

                    {p.kind === 'task' && (
                      <div className="grid grid-cols-2 gap-2.5">
                        <div>
                          <label className="block text-[12px] mb-1" style={{ color: 'var(--mm-text-muted)' }}>
                            Sorumlu {p.owner_name_raw && !p.owner_id ? `(aday: ${p.owner_name_raw})` : ''}
                          </label>
                          <select
                            value={editState.owner_id}
                            onChange={(e) => setProposalDrafts((prev) => ({ ...prev, [p.id]: { ...editState, owner_id: e.target.value } }))}
                          >
                            <option value="">Seçilmedi</option>
                            {members.map((m) => (
                              <option key={m.user_id} value={m.user_id}>
                                {m.full_name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label className="block text-[12px] mb-1" style={{ color: 'var(--mm-text-muted)' }}>
                            Son tarih
                          </label>
                          <input
                            type="date"
                            value={editState.due_at}
                            onChange={(e) => setProposalDrafts((prev) => ({ ...prev, [p.id]: { ...editState, due_at: e.target.value } }))}
                          />
                        </div>
                      </div>
                    )}

                    {src && (
                      <div className="p-2.5 rounded-[10px] text-[13px]" style={{ backgroundColor: 'var(--mm-page)', color: 'var(--mm-text-muted)' }}>
                        Kaynak alıntı: “{src.quote}”
                      </div>
                    )}
                  </div>

                  <div className="flex items-center gap-2 pt-2 border-t" style={{ borderColor: 'var(--mm-border)' }}>
                    <button
                      type="button"
                      onClick={() => approveProposal.mutate(p)}
                      disabled={approveProposal.isPending}
                      className="mm-btn-primary flex-1 !min-h-[42px]"
                    >
                      <Check className="w-4 h-4" />
                      {p.kind === 'task' ? 'Görevi onayla' : 'Onayla'}
                    </button>
                    <button
                      type="button"
                      onClick={() => rejectProposal.mutate(p.id)}
                      className="mm-btn-secondary !min-h-[42px]"
                      aria-label="Öneriyi reddet"
                    >
                      <X className="w-4 h-4" /> Reddet
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Sekmeler (URUN.md: yönetici özeti, ayrıntılı tutanak, kararlar, görevler, riskler, açık sorular, metin ve ekler) */}
      <div className="flex flex-wrap gap-1.5 border-b pb-2" role="tablist" style={{ borderColor: 'var(--mm-border)' }}>
        {(
          [
            ['ozet', 'Yönetici özeti'],
            ['tutanak', 'Ayrıntılı tutanak'],
            ['kararlar', `Kararlar (${data.decisions?.length || 0})`],
            ['gorevler', `Görevler (${data.tasks?.length || 0})`],
            ['riskler', `Riskler (${data.risks?.length || 0})`],
            ['sorular', `Açık sorular (${data.questions?.length || 0})`],
            ['metin', `Metin (${data.segments?.length || 0})`],
            ['ekler', 'Dışa aktar & Paylaş'],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className="min-h-[40px] px-3.5 rounded-[10px] text-[14px] font-medium border"
            style={{
              backgroundColor: tab === k ? 'var(--mm-selected)' : 'transparent',
              borderColor: tab === k ? 'var(--mm-accent)' : 'transparent',
              color: tab === k ? 'var(--mm-accent)' : 'var(--mm-text)',
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Sekme içerikleri */}
      <div className="mm-card p-5 md:p-6">
        {tab === 'ozet' && (
          <div className="space-y-3">
            <h2>Yönetici özeti</h2>
            <p className="m-0 leading-7">
              {data.analysis_run?.executive_summary || 'Henüz AI analizi çalıştırılmadı. Üstteki "AI analizini çalıştır" düğmesiyle kaynaklı özet üretebilirsiniz.'}
            </p>
            {data.analysis_run && (
              <div className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                Sağlayıcı: {data.analysis_run.provider} ({data.analysis_run.model_name}) · Her iddia kaynak segmentine bağlıdır.
              </div>
            )}
          </div>
        )}

        {tab === 'tutanak' && (
          <pre className="whitespace-pre-wrap font-sans text-[15px] leading-7 m-0">
            {data.analysis_run?.detailed_minutes || 'Ayrıntılı tutanak için konuşma metni ekleyin.'}
          </pre>
        )}

        {tab === 'kararlar' && (
          <div className="space-y-3">
            {data.decisions?.length === 0 ? (
              <p className="m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Bu toplantıda onaylı karar yok.
              </p>
            ) : (
              data.decisions.map((d: any) => (
                <div key={d.id} className="p-4 rounded-[12px] border flex flex-wrap justify-between gap-3" style={{ borderColor: 'var(--mm-border)' }}>
                  <div>
                    <span className="mm-badge mm-badge-success mb-1">Onaylı v{d.current_version}</span>
                    <div className="font-semibold text-[16px]">{d.title}</div>
                    {d.source_quote && (
                      <div className="text-[13px] mt-1" style={{ color: 'var(--mm-text-muted)' }}>
                        “{d.source_quote}”
                      </div>
                    )}
                  </div>
                  {d.source_segment_id && (
                    <button type="button" onClick={() => jumpToSource(d.source_segment_id)} className="mm-btn-secondary !min-h-[38px]">
                      Metinde göster ({formatMsClock(d.source_start_ms || 0)})
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'gorevler' && (
          <div className="space-y-3">
            {data.tasks?.length === 0 ? (
              <p className="m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Onaylı görev yok.
              </p>
            ) : (
              data.tasks.map((t: any) => (
                <div key={t.id} className="p-4 rounded-[12px] border flex flex-wrap justify-between gap-2" style={{ borderColor: 'var(--mm-border)' }}>
                  <div>
                    <div className="font-semibold">{t.title}</div>
                    <div className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                      Sorumlu: {t.owner_name || 'Belirsiz'} · Son tarih: {t.due_at ? formatShortDate(t.due_at, locale) : 'Belirtilmedi'} · Durum: {t.status}
                    </div>
                  </div>
                  <Link to="/gorevler" className="mm-btn-secondary !min-h-[38px]">
                    Görevlerde aç
                  </Link>
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'riskler' && (
          <div className="space-y-2.5">
            {data.risks?.length === 0 ? (
              <p className="m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Kayıtlı risk yok.
              </p>
            ) : (
              data.risks.map((r: any) => (
                <div key={r.id} className="p-3.5 rounded-[10px] border" style={{ borderColor: 'var(--mm-border)' }}>
                  <span className="mm-badge mm-badge-danger mr-2">{r.severity}</span>
                  <span className="font-medium">{r.title}</span>
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'sorular' && (
          <div className="space-y-2.5">
            {data.questions?.length === 0 ? (
              <p className="m-0" style={{ color: 'var(--mm-text-muted)' }}>
                Kayıtlı açık soru yok.
              </p>
            ) : (
              data.questions.map((q: any) => (
                <div key={q.id} className="p-3.5 rounded-[10px] border flex flex-wrap items-center justify-between gap-3" style={{ borderColor: 'var(--mm-border)' }}>
                  <div>
                    <div className="font-medium">{q.text}</div>
                    <div className="text-[12px]" style={{ color: 'var(--mm-text-muted)' }}>
                      Durum: {q.status} · {q.ask_count} kez soruldu
                    </div>
                  </div>
                  {q.status === 'open' && (
                    <button
                      type="button"
                      onClick={async () => {
                        const ans = window.prompt('Bu sorunun yanıtını girin (kapatılınca sonraki brifingde tekrar sorulmaz):');
                        if (ans && ans.trim()) {
                          await api.post(`/api/v1/questions/${q.id}/answer`, { answer_text: ans.trim(), answered_in_meeting_id: id });
                          refetch();
                          notify('Soru yanıtlandı ve kapatıldı.', 'success');
                        }
                      }}
                      className="mm-btn-secondary !min-h-[38px]"
                    >
                      Yanıtla ve kapat
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'metin' && (
          <div className="space-y-2.5">
            {(data.segments || []).map((s: any) => {
              const active = highlightedSeg === s.id;
              return (
                <div
                  key={s.id}
                  className="p-3.5 rounded-[12px] border flex items-start justify-between gap-3"
                  style={{
                    backgroundColor: active ? 'var(--mm-selected)' : 'var(--mm-page)',
                    borderColor: active ? 'var(--mm-accent)' : 'var(--mm-border)',
                  }}
                >
                  <div>
                    <div className="text-[12px] font-semibold mm-tabular mb-0.5" style={{ color: 'var(--mm-accent)' }}>
                      {formatMsClock(s.start_ms)} · {s.speaker_label}
                    </div>
                    <div className="text-[15px]">{s.text}</div>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      const edited = window.prompt('Metni düzenle (etkilenen öneriler "Yeniden incele" olarak işaretlenir):', s.text);
                      if (edited && edited.trim() && edited.trim() !== s.text) {
                        await api.patch(`/api/v1/segments/${s.id}`, { text: edited.trim() });
                        refetch();
                        notify('Metin güncellendi; bağlı önerilere "Yeniden incele" eklendi.', 'warning');
                      }
                    }}
                    className="mm-btn-secondary !min-h-[36px] !py-1 !px-2.5 !text-[12px] shrink-0"
                  >
                    Düzenle
                  </button>
                </div>
              );
            })}
          </div>
        )}

        {tab === 'ekler' && (
          <div className="space-y-6">
            <div>
              <h3 className="text-[16px] mb-2">Dışa aktarma (kişisel özel notlar otomatik çıkarılır)</h3>
              <div className="flex flex-wrap gap-2.5">
                {(['pdf', 'docx', 'md', 'csv'] as const).map((fmt) => (
                  <a key={fmt} href={`/api/v1/meetings/${id}/export?format=${fmt}`} className="mm-btn-secondary">
                    <Download className="w-4 h-4" aria-hidden="true" />
                    {fmt.toUpperCase()} indir
                  </a>
                ))}
              </div>
            </div>

            <div className="pt-4 border-t space-y-3" style={{ borderColor: 'var(--mm-border)' }}>
              <h3 className="text-[16px] flex items-center gap-2">
                <Mail className="w-4 h-4" /> E-posta özeti taslağı (önizleme ve onay zorunlu)
              </h3>
              <div className="flex flex-wrap gap-2">
                <input
                  value={emailTo}
                  onChange={(e) => setEmailTo(e.target.value)}
                  placeholder="Alıcı e-postaları (virgülle ayırın)"
                  className="max-w-[380px]"
                />
                <button type="button" onClick={() => previewEmail(false)} className="mm-btn-secondary">
                  Taslağı önizle
                </button>
              </div>
              {emailPreview && (
                <div className="p-4 rounded-[12px] border space-y-2.5" style={{ borderColor: 'var(--mm-border-strong)' }}>
                  <div className="text-[13px] font-semibold">Konu: {emailPreview.subject}</div>
                  {emailPreview.body_preview && (
                    <pre className="text-[12px] whitespace-pre-wrap max-h-[180px] overflow-y-auto p-2.5 rounded" style={{ backgroundColor: 'var(--mm-page)' }}>
                      {emailPreview.body_preview}
                    </pre>
                  )}
                  <div className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                    {emailPreview.notice || emailPreview.message}
                  </div>
                  {emailPreview.requires_confirmation && (
                    <button type="button" onClick={() => previewEmail(true)} className="mm-btn-primary">
                      Gönderimi onayla
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="pt-4 border-t space-y-3" style={{ borderColor: 'var(--mm-border)' }}>
              <h3 className="text-[16px] flex items-center gap-2">
                <Link2 className="w-4 h-4" /> Süreli özel paylaşım bağlantıları
              </h3>
              <button type="button" onClick={createShare} className="mm-btn-secondary">
                72 saatlik bağlantı oluştur
              </button>
              {shareResult && (
                <div className="p-3.5 rounded-[10px] text-[13px] space-y-1" style={{ backgroundColor: 'var(--mm-selected)' }}>
                  <div className="font-semibold">Paylaşım bağlantısı hazır (yalnız bu toplantı, özel notlar hariç):</div>
                  <code className="block break-all">{window.location.origin + shareResult.share_url}</code>
                </div>
              )}
              {(sharesData?.shares || []).length > 0 && (
                <div className="space-y-2">
                  {sharesData!.shares.map((sh: any) => (
                    <div key={sh.id} className="p-3 rounded-[10px] border flex items-center justify-between gap-2 text-[13px]" style={{ borderColor: 'var(--mm-border)' }}>
                      <div>
                        <span>Bitiş: {formatShortDate(sh.expires_at, locale)}</span> · <span>{sh.access_count} görüntüleme</span>
                        {sh.revoked_at && <span className="mm-badge mm-badge-danger ml-2">İptal edildi</span>}
                      </div>
                      {!sh.revoked_at && (
                        <button
                          type="button"
                          onClick={async () => {
                            await api.delete(`/api/v1/shares/${sh.id}`);
                            refetchShares();
                            notify('Paylaşım bağlantısı iptal edildi.', 'info');
                          }}
                          className="mm-btn-secondary !min-h-[34px] !py-1 !px-2.5 !text-[12px]"
                        >
                          <Trash2 className="w-3.5 h-3.5" /> İptal et
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
