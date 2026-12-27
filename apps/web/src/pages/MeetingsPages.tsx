import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, FileText, Plus, Search, Trash2 } from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatShortDate } from '../lib/i18n';
import { EmptyState, ErrorState, LoadingState } from '../components/StateView';

export function MeetingsArchivePage() {
  const { locale, notify } = useApp();
  const qc = useQueryClient();
  const [q, setQ] = useState('');
  const [meetingType, setMeetingType] = useState('');
  const [onlyOpenTasks, setOnlyOpenTasks] = useState(false);
  const [onlyDecisions, setOnlyDecisions] = useState(false);

  const params = new URLSearchParams();
  if (q.trim()) params.set('q', q.trim());
  if (meetingType) params.set('meeting_type', meetingType);
  if (onlyOpenTasks) params.set('has_open_tasks', 'true');
  if (onlyDecisions) params.set('has_decisions', 'true');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['meetings', params.toString()],
    queryFn: () => api.get<{ total: number; items: any[] }>(`/api/v1/meetings?${params.toString()}`),
  });

  async function cancelMeeting(id: string) {
    try {
      await api.post(`/api/v1/meetings/${id}/cancel?scope=all`);
      notify('Toplantı iptal edildi ve masa cihazına yansıtıldı.', 'info');
      qc.invalidateQueries({ queryKey: ['meetings'] });
      qc.invalidateQueries({ queryKey: ['today'] });
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'İptal işlemi başarısız.', 'error');
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1>Toplantılar</h1>
          <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
            Başlık, kurum, tür, açık görev ve karara göre toplantı arşivi
          </p>
        </div>
        <Link to="/toplantilar/yeni" className="mm-btn-primary">
          <Plus className="w-4 h-4" aria-hidden="true" />
          Yeni toplantı
        </Link>
      </div>

      {/* Filtre çubuğu */}
      <div className="mm-card p-4 grid grid-cols-1 md:grid-cols-12 gap-3 items-center">
        <div className="md:col-span-5 relative">
          <label htmlFor="mtg-search" className="sr-only">
            Toplantı ara
          </label>
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2" style={{ color: 'var(--mm-text-muted)' }} aria-hidden="true" />
          <input
            id="mtg-search"
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Başlık veya açıklama ara..."
            className="!pl-9"
          />
        </div>
        <div className="md:col-span-3">
          <label htmlFor="mtg-type" className="sr-only">
            Toplantı türü
          </label>
          <select id="mtg-type" value={meetingType} onChange={(e) => setMeetingType(e.target.value)}>
            <option value="">Tüm türler</option>
            <option value="tedarik">Tedarik</option>
            <option value="haftalik">Haftalık plan</option>
            <option value="genel">Genel</option>
            <option value="musteri">Müşteri</option>
            <option value="mulakat">Mülakat (İK)</option>
          </select>
        </div>
        <div className="md:col-span-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setOnlyOpenTasks((v) => !v)}
            className="min-h-[40px] px-3 rounded-[10px] border text-[13px] font-medium"
            style={{
              backgroundColor: onlyOpenTasks ? 'var(--mm-selected)' : 'transparent',
              borderColor: onlyOpenTasks ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
              color: onlyOpenTasks ? 'var(--mm-accent)' : 'var(--mm-text)',
            }}
          >
            Açık görevli
          </button>
          <button
            type="button"
            onClick={() => setOnlyDecisions((v) => !v)}
            className="min-h-[40px] px-3 rounded-[10px] border text-[13px] font-medium"
            style={{
              backgroundColor: onlyDecisions ? 'var(--mm-selected)' : 'transparent',
              borderColor: onlyDecisions ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
              color: onlyDecisions ? 'var(--mm-accent)' : 'var(--mm-text)',
            }}
          >
            Kararlı
          </button>
        </div>
      </div>

      {isLoading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error instanceof ApiError ? error.message : 'Arşiv yüklenemedi.'} onRetry={() => refetch()} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="Eşleşen toplantı bulunamadı"
          description="Filtreleri temizleyin veya yeni bir görüşme oluşturun."
          actions={
            <Link to="/toplantilar/yeni" className="mm-btn-primary">
              Yeni toplantı oluştur
            </Link>
          }
        />
      ) : (
        <div className="mm-card divide-y" style={{ borderColor: 'var(--mm-border)' }}>
          {data.items.map((m) => (
            <div key={m.id} className="p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-[16px]">{m.title}</span>
                  {m.organization_name && <span className="mm-badge mm-badge-accent">{m.organization_name}</span>}
                  {m.visibility === 'private' && <span className="mm-badge mm-badge-warning">Özel</span>}
                  {m.is_hr_interview && <span className="mm-badge mm-badge-danger">İK Mülakat</span>}
                </div>
                <div className="text-[13px] flex flex-wrap gap-x-3 gap-y-1 mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                  <span>{formatShortDate(m.occurrences?.[0]?.start_at || m.created_at, locale)}</span>
                  <span>· {m.duration_minutes} dk</span>
                  <span>· {m.decision_count} karar</span>
                  <span>· {m.open_task_count} açık görev</span>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <Link to={`/toplantilar/${m.id}/hazirlik`} className="mm-btn-secondary !min-h-[40px] !py-1.5">
                  Hazırlık
                </Link>
                <Link to={`/toplantilar/${m.id}/canli`} className="mm-btn-secondary !min-h-[40px] !py-1.5">
                  Canlı
                </Link>
                <Link to={`/toplantilar/${m.id}/ozet`} className="mm-btn-primary !min-h-[40px] !py-1.5">
                  <FileText className="w-4 h-4" aria-hidden="true" />
                  Özet
                </Link>
                <button
                  type="button"
                  onClick={() => cancelMeeting(m.id)}
                  className="min-w-[40px] min-h-[40px] inline-flex items-center justify-center rounded-[10px] border bg-transparent"
                  style={{ borderColor: 'var(--mm-border-strong)', color: 'var(--mm-danger)' }}
                  aria-label={`Toplantıyı iptal et: ${m.title}`}
                  title="İptal et"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function NewMeetingPage() {
  const { auth, notify } = useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const defaultLocal = () => {
    const d = new Date(Date.now() + 20 * 60000);
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  const [title, setTitle] = useState('');
  const [lcdAlias, setLcdAlias] = useState('');
  const [organizationId, setOrganizationId] = useState('');
  const [projectId, setProjectId] = useState('');
  const [meetingType, setMeetingType] = useState('tedarik');
  const [locationType, setLocationType] = useState<'online' | 'physical' | 'hybrid'>('online');
  const [meetingUrl, setMeetingUrl] = useState('');
  const [roomName, setRoomName] = useState('');
  const [visibility, setVisibility] = useState<'workspace' | 'private' | 'hr_interview'>('workspace');
  const [localStart, setLocalStart] = useState(defaultLocal);
  const [tz, setTz] = useState(auth?.user.timezone || 'Europe/Istanbul');
  const [duration, setDuration] = useState(30);
  const [recurrence, setRecurrence] = useState('');
  const [description, setDescription] = useState('');
  const [agendaRaw, setAgendaRaw] = useState('');
  const [attendeesRaw, setAttendeesRaw] = useState('');
  const [conflictInfo, setConflictInfo] = useState<{ has_conflicts: boolean; conflicts: any[]; timezone_diff: any } | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const { data: orgsData } = useQuery({
    queryKey: ['organizations'],
    queryFn: () => api.get<{ items: Array<{ id: string; name: string; projects: Array<{ id: string; name: string }> }> }>('/api/v1/organizations'),
  });

  const selectedOrg = orgsData?.items.find((o) => o.id === organizationId);

  // Kaydetmeden önce çakışma ve saat dilimi farkı ön kontrolü (URUN.md)
  useEffect(() => {
    if (!localStart) return;
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.post<typeof conflictInfo>('/api/v1/meetings/check-conflicts', {
          local_start: localStart.length === 16 ? `${localStart}:00` : localStart,
          timezone: tz,
          duration_minutes: duration,
          recurrence_rule: recurrence || null,
        });
        setConflictInfo(res);
      } catch {
        setConflictInfo(null);
      }
    }, 300);
    return () => window.clearTimeout(timer);
  }, [localStart, tz, duration, recurrence]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      const agenda_items = agendaRaw
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean)
        .map((t) => ({ title: t, duration_minutes: 10 }));
      const attendees = attendeesRaw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .map((name) => ({ display_name: name }));

      const res = await api.post<{ id: string }>('/api/v1/meetings', {
        title: title.trim(),
        lcd_alias: lcdAlias.trim() || null,
        organization_id: organizationId || null,
        project_id: projectId || null,
        meeting_type: meetingType,
        location_type: locationType,
        meeting_url: meetingUrl.trim() || null,
        room_name: roomName.trim() || null,
        visibility,
        is_hr_interview: visibility === 'hr_interview',
        local_start: localStart.length === 16 ? `${localStart}:00` : localStart,
        timezone: tz,
        duration_minutes: duration,
        recurrence_rule: recurrence || null,
        description: description.trim(),
        agenda_items,
        attendees,
      });
      qc.invalidateQueries({ queryKey: ['today'] });
      qc.invalidateQueries({ queryKey: ['meetings'] });
      qc.invalidateQueries({ queryKey: ['calendar'] });
      notify('Toplantı kaydedildi ve masa cihazı programı güncellendi.', 'success');
      navigate(`/toplantilar/${res.id}/hazirlik`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Toplantı kaydedilemedi. Form verileriniz korundu.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="max-w-[780px] space-y-5">
      <div>
        <h1>Yeni toplantı planla</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          Çevrim içi veya fiziksel görüşme oluşturun; çakışmalar ve saat dilimi farkı kaydetmeden gösterilir.
        </p>
      </div>

      {error && (
        <div role="alert" className="p-3.5 rounded-[12px] border text-[14px]" style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)', borderColor: 'var(--mm-danger)' }}>
          {error}
        </div>
      )}

      {conflictInfo?.has_conflicts && (
        <div role="status" className="p-3.5 rounded-[12px] border flex items-start gap-2.5 text-[14px]" style={{ backgroundColor: 'var(--mm-warning-bg)', color: 'var(--mm-warning)', borderColor: 'var(--mm-warning)' }}>
          <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" aria-hidden="true" />
          <div>
            <strong>Saat çakışması uyarısı:</strong> Bu aralıkta başka bir toplantınız var (
            {conflictInfo.conflicts[0]?.conflicts?.[0]?.title}). İsterseniz saati değiştirin veya yine de kaydedin.
          </div>
        </div>
      )}

      {conflictInfo?.timezone_diff?.has_diff && (
        <div role="status" className="p-3 rounded-[10px] text-[13px]" style={{ backgroundColor: 'var(--mm-selected)', color: 'var(--mm-accent)' }}>
          Saat dilimi farkı: Seçilen saat dilimi ({conflictInfo.timezone_diff.meeting_timezone}) profilinizden (
          {conflictInfo.timezone_diff.user_timezone}) {conflictInfo.timezone_diff.offset_diff_minutes} dk farklı.
        </div>
      )}

      <form onSubmit={onSubmit} className="mm-card p-5 md:p-6 space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="md:col-span-2">
            <label htmlFor="nm-title" className="block text-[14px] font-medium mb-1">
              Toplantı başlığı *
            </label>
            <input id="nm-title" required value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Örn. Atlas Teknik · Tedarik görüşmesi" />
          </div>

          <div>
            <label htmlFor="nm-start" className="block text-[14px] font-medium mb-1">
              Tarih ve saat *
            </label>
            <input id="nm-start" type="datetime-local" required value={localStart} onChange={(e) => setLocalStart(e.target.value)} />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="nm-dur" className="block text-[14px] font-medium mb-1">
                Süre (dk)
              </label>
              <input id="nm-dur" type="number" min={5} max={720} value={duration} onChange={(e) => setDuration(Number(e.target.value))} />
            </div>
            <div>
              <label htmlFor="nm-tz" className="block text-[14px] font-medium mb-1">
                Saat dilimi
              </label>
              <select id="nm-tz" value={tz} onChange={(e) => setTz(e.target.value)}>
                <option value="Europe/Istanbul">Europe/Istanbul</option>
                <option value="Europe/Berlin">Europe/Berlin</option>
                <option value="Europe/London">Europe/London</option>
                <option value="America/New_York">America/New_York</option>
                <option value="UTC">UTC</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="nm-org" className="block text-[14px] font-medium mb-1">
              İlgili kurum (isteğe bağlı)
            </label>
            <select id="nm-org" value={organizationId} onChange={(e) => { setOrganizationId(e.target.value); setProjectId(''); }}>
              <option value="">Kurum seçilmedi</option>
              {orgsData?.items.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="nm-proj" className="block text-[14px] font-medium mb-1">
              Proje (geçmiş bağlamı için)
            </label>
            <select id="nm-proj" value={projectId} onChange={(e) => setProjectId(e.target.value)} disabled={!selectedOrg}>
              <option value="">Proje seçilmedi</option>
              {selectedOrg?.projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="nm-type" className="block text-[14px] font-medium mb-1">
              Toplantı türü
            </label>
            <select id="nm-type" value={meetingType} onChange={(e) => setMeetingType(e.target.value)}>
              <option value="tedarik">Tedarik görüşmesi</option>
              <option value="haftalik">Haftalık ekip planı</option>
              <option value="genel">Genel</option>
              <option value="musteri">Müşteri görüşmesi</option>
              <option value="mulakat">İK Mülakatı</option>
            </select>
          </div>

          <div>
            <label htmlFor="nm-vis" className="block text-[14px] font-medium mb-1">
              Erişim seviyesi
            </label>
            <select id="nm-vis" value={visibility} onChange={(e) => setVisibility(e.target.value as any)}>
              <option value="workspace">Çalışma alanı ortak</option>
              <option value="private">Özel (yalnız yetkili liste)</option>
              {auth?.active_workspace.is_hr_authorized && <option value="hr_interview">İK Mülakatı (izole)</option>}
            </select>
          </div>

          <div>
            <label htmlFor="nm-loc" className="block text-[14px] font-medium mb-1">
              Konum türü
            </label>
            <select id="nm-loc" value={locationType} onChange={(e) => setLocationType(e.target.value as any)}>
              <option value="online">Çevrim içi</option>
              <option value="physical">Fiziksel oda</option>
              <option value="hybrid">Hibrit</option>
            </select>
          </div>

          <div>
            <label htmlFor="nm-rec" className="block text-[14px] font-medium mb-1">
              Tekrar serisi
            </label>
            <select id="nm-rec" value={recurrence} onChange={(e) => setRecurrence(e.target.value)}>
              <option value="">Tek seferlik</option>
              <option value="FREQ=DAILY;COUNT=5">Her gün (5 kez)</option>
              <option value="FREQ=WEEKLY;COUNT=4">Haftalık (4 kez)</option>
              <option value="FREQ=MONTHLY;COUNT=3">Aylık (3 kez)</option>
            </select>
          </div>

          {locationType !== 'physical' && (
            <div>
              <label htmlFor="nm-url" className="block text-[14px] font-medium mb-1">
                Toplantı bağlantısı (Meet / Teams / Zoom)
              </label>
              <input id="nm-url" type="url" value={meetingUrl} onChange={(e) => setMeetingUrl(e.target.value)} placeholder="https://meet.google.com/..." />
            </div>
          )}

          {locationType !== 'online' && (
            <div>
              <label htmlFor="nm-room" className="block text-[14px] font-medium mb-1">
                Toplantı odası
              </label>
              <input id="nm-room" value={roomName} onChange={(e) => setRoomName(e.target.value)} placeholder="Örn. Toplantı odası 2" />
            </div>
          )}

          <div>
            <label htmlFor="nm-lcd" className="block text-[14px] font-medium mb-1">
              LCD kısa rumuz (en çok 16 karakter)
            </label>
            <input id="nm-lcd" maxLength={16} value={lcdAlias} onChange={(e) => setLcdAlias(e.target.value)} placeholder="Örn. Tedarik" />
          </div>

          <div>
            <label htmlFor="nm-att" className="block text-[14px] font-medium mb-1">
              Katılımcılar (virgülle ayırın)
            </label>
            <input id="nm-att" value={attendeesRaw} onChange={(e) => setAttendeesRaw(e.target.value)} placeholder="Selin Yılmaz, Kerem Demir" />
          </div>

          <div className="md:col-span-2">
            <label htmlFor="nm-desc" className="block text-[14px] font-medium mb-1">
              Görüşme hedefi / beklenen çıktı
            </label>
            <textarea id="nm-desc" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Örn. Teslim süresi ve nakliye şartlarını kesinleştirmek." />
          </div>

          <div className="md:col-span-2">
            <label htmlFor="nm-ag" className="block text-[14px] font-medium mb-1">
              Gündem maddeleri (her satıra bir madde)
            </label>
            <textarea id="nm-ag" rows={3} value={agendaRaw} onChange={(e) => setAgendaRaw(e.target.value)} placeholder={'Teslim süresi farkını değerlendir\nNakliye fiyata dahil mi?'} />
          </div>
        </div>

        <div className="flex flex-wrap justify-end gap-3 pt-2 border-t" style={{ borderColor: 'var(--mm-border)' }}>
          <Link to="/bugun" className="mm-btn-secondary">
            Vazgeç
          </Link>
          <button type="submit" disabled={saving} className="mm-btn-primary">
            {saving ? 'Kaydediliyor...' : 'Toplantıyı kaydet'}
          </button>
        </div>
      </form>
    </div>
  );
}
