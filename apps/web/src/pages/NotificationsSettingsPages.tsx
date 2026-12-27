import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, Check, Download, KeyRound, ShieldCheck, Sliders, Trash2 } from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatShortDate } from '../lib/i18n';
import { ErrorState, LoadingState } from '../components/StateView';

// =============================================================================
// 1. BİLDİRİMLER (/bildirimler)
// =============================================================================

export function NotificationsPage() {
  const { locale, notify } = useApp();
  const qc = useQueryClient();
  const [pushStatus, setPushStatus] = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['notifications'],
    queryFn: () => api.get<{ vapid_public_key: string | null; preferences: any; items: any[] }>('/api/v1/notifications'),
  });

  const updatePref = useMutation({
    mutationFn: (patch: Record<string, any>) => api.patch('/api/v1/notifications/preferences', patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['notifications'] });
      notify('Bildirim kanal tercihleri kaydedildi.', 'success');
    },
  });

  const markRead = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/notifications/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['notifications'] }),
  });

  async function requestWebPush() {
    if (!('Notification' in window)) {
      setPushStatus('Bu tarayıcı Web Push bildirimlerini desteklemiyor.');
      return;
    }
    const perm = await Notification.requestPermission();
    if (perm !== 'granted') {
      setPushStatus('Bildirim izni reddedildi; uygulama içi ve masa saati kanalları çalışmaya devam eder.');
      updatePref.mutate({ web_push_enabled: false });
      return;
    }
    setPushStatus('Tarayıcı bildirim izni verildi.');
    updatePref.mutate({ web_push_enabled: true });
  }

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Bildirimler yüklenemedi.'} onRetry={() => refetch()} />;

  const pref = data?.preferences || {};
  const statusMap: Record<string, string> = {
    sent: 'Gönderildi',
    device_received: 'Cihaz aldı',
    user_seen: 'Kullanıcı gördü',
    failed: 'İletilemedi',
  };

  return (
    <div className="space-y-6 max-w-[960px]">
      <div>
        <h1>Bildirimler</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          Uygulama içi, e-posta, Web Push ve Deneyap Masa Saati kanallarını bağımsız yönetin. Gönderildi, cihaz aldı ve kullanıcı gördü durumları ayrı izlenir.
        </p>
      </div>

      <section className="mm-card p-5 space-y-4">
        <h2 className="text-[17px]">Bağımsız kanal tercihleri</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3 text-[14px]">
          {[
            { key: 'in_app_enabled', label: 'Uygulama içi' },
            { key: 'email_enabled', label: 'E-posta' },
            { key: 'web_push_enabled', label: 'Web Push' },
            { key: 'device_enabled', label: 'Masa saati (Deneyap)' },
          ].map((ch) => (
            <label key={ch.key} className="flex items-center gap-2.5 p-3 rounded-[10px] border cursor-pointer" style={{ borderColor: 'var(--mm-border)' }}>
              <input
                type="checkbox"
                checked={Boolean(pref[ch.key])}
                onChange={(e) => updatePref.mutate({ [ch.key]: e.target.checked })}
                className="!w-5 !h-5 !min-h-0"
              />
              <span>{ch.label}</span>
            </label>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" onClick={requestWebPush} className="mm-btn-secondary !min-h-[40px]">
            <Bell className="w-4 h-4" /> Web Push iznini iste
          </button>
          {pushStatus && (
            <span className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
              {pushStatus}
            </span>
          )}
        </div>
      </section>

      <section className="mm-card divide-y" style={{ borderColor: 'var(--mm-border)' }}>
        {(data?.items || []).length === 0 ? (
          <div className="p-6 text-[14px]" style={{ color: 'var(--mm-text-muted)' }}>
            Henüz bildirim yok.
          </div>
        ) : (
          data!.items.map((n) => (
            <div key={n.id} className="p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-0.5">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-[15px]">{n.title}</span>
                  <span className="mm-badge mm-badge-accent">{n.channel}</span>
                  <span className={`mm-badge ${n.delivery_status === 'user_seen' ? 'mm-badge-success' : 'mm-badge-warning'}`}>
                    {statusMap[n.delivery_status] || n.delivery_status}
                  </span>
                </div>
                <div className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                  {n.body} · {formatShortDate(n.created_at, locale)}
                </div>
              </div>
              {!n.read_at && (
                <button type="button" onClick={() => markRead.mutate(n.id)} className="mm-btn-secondary !min-h-[36px] !py-1 !text-[13px]">
                  <Check className="w-4 h-4" /> Okundu
                </button>
              )}
            </div>
          ))
        )}
      </section>
    </div>
  );
}

// =============================================================================
// 2. AYARLAR (/ayarlar) — TERCİHLER (YETKİDEN BAĞIMSIZ), TOTP, OTURUMLAR, GİZLİLİK
// =============================================================================

export function SettingsPage() {
  const { auth, theme, locale, setTheme, setLocale, notify } = useApp();
  const qc = useQueryClient();
  const [totpSetup, setTotpSetup] = useState<{ secret: string; provisioning_uri: string } | null>(null);
  const [totpCode, setTotpCode] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('editor');
  const [inviteToken, setInviteToken] = useState('');

  const { data: pref } = useQuery({
    queryKey: ['preferences'],
    queryFn: () => api.get<any>('/api/v1/preferences'),
  });

  const { data: sessionsData, refetch: refetchSessions } = useQuery({
    queryKey: ['sessions'],
    queryFn: () => api.get<{ sessions: any[] }>('/api/v1/auth/sessions'),
  });

  const { data: membersData } = useQuery({
    queryKey: ['workspace-members'],
    queryFn: () => api.get<{ members: any[] }>('/api/v1/workspaces/members'),
  });

  const updatePref = useMutation({
    mutationFn: (body: any) => api.patch('/api/v1/preferences', body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['preferences'] });
      notify('Kişiselleştirme tercihleri güncellendi.', 'success');
    },
  });

  return (
    <div className="space-y-6 max-w-[960px]">
      <div>
        <h1>Ayarlar ve kişiselleştirme</h1>
        <p className="text-[14px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
          {auth?.user.full_name} ({auth?.user.email}) · Aktif rol: {auth?.active_workspace.role}
        </p>
      </div>

      {/* Görünüm, dil ve tema */}
      <section className="mm-card p-5 space-y-4">
        <h2 className="text-[17px] flex items-center gap-2">
          <Sliders className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} /> Görünüm, dil ve kişiselleştirme
        </h2>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="st-theme" className="block text-[13px] font-medium mb-1">
              Tema
            </label>
            <select
              id="st-theme"
              value={theme}
              onChange={(e) => {
                const next = e.target.value as 'light' | 'dark';
                setTheme(next);
                api.patch('/api/v1/auth/onboarding', { theme: next }).catch(() => {});
              }}
            >
              <option value="light">Açık tema (#F5F7FB)</option>
              <option value="dark">Koyu tema (#0B1326)</option>
            </select>
          </div>
          <div>
            <label htmlFor="st-lang" className="block text-[13px] font-medium mb-1">
              Dil (Language)
            </label>
            <select
              id="st-lang"
              value={locale}
              onChange={(e) => {
                const next = e.target.value as 'tr-TR' | 'en-US';
                setLocale(next);
                api.patch('/api/v1/auth/onboarding', { locale: next }).catch(() => {});
              }}
            >
              <option value="tr-TR">Türkçe (tr-TR)</option>
              <option value="en-US">English (en-US)</option>
            </select>
          </div>
          <div>
            <label htmlFor="st-prof" className="block text-[13px] font-medium mb-1">
              Öncelik profili
            </label>
            <select
              id="st-prof"
              value={pref?.view_profile || 'member'}
              onChange={(e) => updatePref.mutate({ view_profile: e.target.value })}
            >
              <option value="member">Ekip üyesi (görevler önde)</option>
              <option value="manager">Yönetici (maliyet ve risk önde)</option>
              <option value="hr">İK uzmanı (iş gerekleri önde)</option>
            </select>
          </div>
        </div>

        <div className="p-3.5 rounded-[12px] text-[13px] space-y-2" style={{ backgroundColor: 'var(--mm-page)' }}>
          <div>
            <strong>Neden gösterildi?</strong> {pref?.why_shown_explanation}
          </div>
          <div style={{ color: 'var(--mm-text-muted)' }}>{pref?.security_notice}</div>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(pref?.opt_in_ranking)}
                onChange={(e) => updatePref.mutate({ opt_in_ranking: e.target.checked })}
                className="!w-4 !h-4 !min-h-0"
              />
              <span>Onaylanan önerilere göre basit sıralama öğren (açık katılım)</span>
            </label>
            <button type="button" onClick={() => updatePref.mutate({ feedback_action: 'reset' })} className="mm-btn-secondary !min-h-[34px] !py-1 !text-[12px]">
              Öğrenmeyi sıfırla / unut
            </button>
          </div>
        </div>
      </section>

      {/* İki adımlı doğrulama (TOTP) ve aktif oturumlar */}
      <section className="mm-card p-5 space-y-4">
        <h2 className="text-[17px] flex items-center gap-2">
          <KeyRound className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} /> Güvenlik, TOTP ve aktif oturumlar
        </h2>

        <div className="flex flex-wrap items-center gap-3">
          <span className={`mm-badge ${auth?.user.totp_enabled ? 'mm-badge-success' : 'mm-badge-warning'}`}>
            TOTP 2FA: {auth?.user.totp_enabled ? 'Etkin' : 'Kapalı'}
          </span>
          {!auth?.user.totp_enabled ? (
            <button
              type="button"
              onClick={async () => {
                const res = await api.post<{ secret: string; provisioning_uri: string }>('/api/v1/auth/totp/setup');
                setTotpSetup(res);
              }}
              className="mm-btn-secondary !min-h-[38px]"
            >
              TOTP kurulumunu başlat
            </button>
          ) : (
            <button
              type="button"
              onClick={async () => {
                await api.post('/api/v1/auth/totp/disable');
                notify('TOTP devre dışı bırakıldı.', 'info');
              }}
              className="mm-btn-secondary !min-h-[38px]"
            >
              TOTP kapat
            </button>
          )}
        </div>

        {totpSetup && (
          <div className="p-4 rounded-[12px] border space-y-2.5 text-[13px]" style={{ borderColor: 'var(--mm-border-strong)' }}>
            <div>
              Doğrulayıcı uygulamanıza şu anahtarı ekleyin: <code className="mm-mono font-bold">{totpSetup.secret}</code>
            </div>
            <div className="flex gap-2">
              <input value={totpCode} onChange={(e) => setTotpCode(e.target.value)} placeholder="6 haneli kod" maxLength={6} className="!w-[160px]" />
              <button
                type="button"
                onClick={async () => {
                  try {
                    await api.post('/api/v1/auth/totp/enable', { code: totpCode });
                    setTotpSetup(null);
                    notify('TOTP etkinleştirildi.', 'success');
                  } catch (err) {
                    notify(err instanceof ApiError ? err.message : 'Kod geçersiz.', 'error');
                  }
                }}
                className="mm-btn-primary !min-h-[40px]"
              >
                Doğrula ve etkinleştir
              </button>
            </div>
          </div>
        )}

        <div className="space-y-2">
          <div className="text-[13px] font-semibold">Aktif oturumlar</div>
          {(sessionsData?.sessions || []).map((s) => (
            <div key={s.id} className="p-3 rounded-[10px] border flex items-center justify-between gap-2 text-[13px]" style={{ borderColor: 'var(--mm-border)' }}>
              <div className="truncate">
                {s.is_current && <span className="mm-badge mm-badge-success mr-2">Bu oturum</span>}
                <span>{s.user_agent || 'Tarayıcı oturumu'}</span>
              </div>
              {!s.is_current && (
                <button
                  type="button"
                  onClick={async () => {
                    await api.delete(`/api/v1/auth/sessions/${s.id}`);
                    refetchSessions();
                    notify('Oturum sonlandırıldı.', 'info');
                  }}
                  className="mm-btn-secondary !min-h-[34px] !py-1 !text-[12px]"
                >
                  <Trash2 className="w-3.5 h-3.5" /> Kapat
                </button>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Ekip üyeleri ve davet (admin/owner) */}
      {(auth?.active_workspace.role === 'owner' || auth?.active_workspace.role === 'admin') && (
        <section className="mm-card p-5 space-y-4">
          <h2 className="text-[17px]">Çalışma alanı üyeleri ve davet</h2>
          <div className="divide-y text-[14px]" style={{ borderColor: 'var(--mm-border)' }}>
            {(membersData?.members || []).map((m) => (
              <div key={m.user_id} className="py-2.5 flex items-center justify-between gap-2">
                <div>
                  <strong>{m.full_name}</strong> <span style={{ color: 'var(--mm-text-muted)' }}>({m.email})</span>
                </div>
                <div className="flex gap-2">
                  <span className="mm-badge mm-badge-accent">{m.role}</span>
                  {m.is_hr_authorized && <span className="mm-badge mm-badge-success">İK Yetkili</span>}
                </div>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap gap-2 pt-2">
            <input type="email" value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} placeholder="Davet edilecek e-posta" className="max-w-[260px]" />
            <select value={inviteRole} onChange={(e) => setInviteRole(e.target.value)} className="!w-[140px]">
              <option value="editor">Editör</option>
              <option value="reader">Okuyucu</option>
              <option value="admin">Yönetici</option>
              <option value="guest">Sadece davetli</option>
            </select>
            <button
              type="button"
              onClick={async () => {
                if (!inviteEmail.trim()) return;
                const res = await api.post<{ invite_token: string }>('/api/v1/workspaces/invitations', { email: inviteEmail.trim(), role: inviteRole });
                setInviteToken(res.invite_token);
                setInviteEmail('');
                notify('Davet bağlantısı üretildi (otomatik dış e-posta gönderilmez).', 'success');
              }}
              className="mm-btn-secondary"
            >
              Davet bağlantısı üret
            </button>
          </div>
          {inviteToken && (
            <div className="p-3 rounded-[10px] text-[12px]" style={{ backgroundColor: 'var(--mm-selected)' }}>
              Davet yolu: <code>{`${window.location.origin}/davet/${inviteToken}`}</code>
            </div>
          )}
        </section>
      )}

      {/* Veri dışa aktarımı ve gizlilik */}
      <section className="mm-card p-5 space-y-3">
        <h2 className="text-[17px] flex items-center gap-2">
          <ShieldCheck className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} /> Veri dışa aktarımı ve saklama
        </h2>
        <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
          Ham ses kayıtları varsayılan olarak saklanmaz. Kurumsal hukuki ve KVKK/GDPR değerlendirmesi kurumunuz tarafından yapılmalıdır; uygulama otomatik mevzuat uyumu iddia etmez.
        </p>
        <a href="/api/v1/privacy/export" download="mindmeet-verilerim.json" className="mm-btn-secondary">
          <Download className="w-4 h-4" /> Verilerimi JSON olarak indir
        </a>
      </section>
    </div>
  );
}
