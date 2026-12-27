import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api, ApiError } from '../api/client';
import { useApp, type AuthState } from '../lib/auth';
import { BrandMark } from '../components/BrandMark';

function AuthCard({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <div className="min-h-[100dvh] flex flex-col items-center justify-center px-4 py-8" style={{ backgroundColor: 'var(--mm-page)' }}>
      <div className="w-full max-w-[440px] space-y-6">
        <div className="flex justify-center">
          <Link to="/" className="no-underline">
            <BrandMark />
          </Link>
        </div>
        <div className="mm-card p-6 md:p-7 space-y-5">
          <div>
            <h1 className="!text-[24px] !leading-[32px]">{title}</h1>
            <p className="text-[14px] mt-1 mb-0" style={{ color: 'var(--mm-text-muted)' }}>
              {subtitle}
            </p>
          </div>
          {children}
        </div>
      </div>
    </div>
  );
}

export function LoginPage() {
  const { applyAuth, notify } = useApp();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [totpCode, setTotpCode] = useState('');
  const [needsTotp, setNeedsTotp] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError('');
    try {
      const data = await api.post<AuthState>('/api/v1/auth/login', {
        email,
        password,
        totp_code: needsTotp ? totpCode : undefined,
      });
      applyAuth(data);
      notify('Hoş geldiniz.', 'success');
      navigate(data.user.onboarding_completed ? '/bugun' : '/kurulum');
    } catch (err) {
      if (err instanceof ApiError && err.code === 'TOTP_REQUIRED') {
        setNeedsTotp(true);
        setError('İki adımlı doğrulama (TOTP) kodunuzu girin.');
      } else {
        setError(err instanceof ApiError ? err.message : 'Giriş yapılamadı.');
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function onDemo() {
    setSubmitting(true);
    setError('');
    try {
      const data = await api.post<AuthState>('/api/v1/auth/demo/enter');
      applyAuth(data);
      navigate('/bugun');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Örnek alan açılamadı.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCard title="Giriş yap" subtitle="MindMeet AI çalışma alanınıza erişin.">
      {error && (
        <div role="alert" className="p-3 rounded-[10px] text-[14px] border" style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)', borderColor: 'var(--mm-danger)' }}>
          {error}
        </div>
      )}
      <form onSubmit={onSubmit} className="space-y-4">
        <div>
          <label htmlFor="login-email" className="block text-[14px] font-medium mb-1">
            E-posta
          </label>
          <input id="login-email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label htmlFor="login-pass" className="block text-[14px] font-medium mb-1">
            Parola
          </label>
          <input id="login-pass" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {needsTotp && (
          <div>
            <label htmlFor="login-totp" className="block text-[14px] font-medium mb-1">
              6 Haneli TOTP Kodu
            </label>
            <input id="login-totp" type="text" inputMode="numeric" maxLength={6} required value={totpCode} onChange={(e) => setTotpCode(e.target.value)} />
          </div>
        )}
        <button type="submit" disabled={submitting} className="mm-btn-primary w-full">
          {submitting ? 'Giriş yapılıyor...' : 'Giriş yap'}
        </button>
      </form>
      <div className="pt-2 border-t flex flex-col gap-2 text-[14px]" style={{ borderColor: 'var(--mm-border)' }}>
        <button type="button" onClick={onDemo} disabled={submitting} className="mm-btn-secondary w-full">
          İzole örnek alanı dene (Atlas Teknik)
        </button>
        <div className="flex justify-between pt-1">
          <Link to="/kayit" style={{ color: 'var(--mm-accent)' }}>
            Hesap oluştur
          </Link>
          <Link to="/parola-sifirla" style={{ color: 'var(--mm-text-muted)' }}>
            Parolamı unuttum
          </Link>
        </div>
      </div>
    </AuthCard>
  );
}

export function RegisterPage() {
  const { applyAuth, notify } = useApp();
  const navigate = useNavigate();
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [workspaceName, setWorkspaceName] = useState('');
  const [workspaceKind, setWorkspaceKind] = useState<'team' | 'private'>('team');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError('');
    try {
      const data = await api.post<AuthState>('/api/v1/auth/register', {
        full_name: fullName,
        email,
        password,
        workspace_name: workspaceName || undefined,
        workspace_kind: workspaceKind,
        timezone: 'Europe/Istanbul',
      });
      applyAuth(data);
      notify('Hesabınız ve çalışma alanınız oluşturuldu.', 'success');
      navigate('/kurulum');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Kayıt tamamlanamadı.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCard title="Hesap oluştur" subtitle="Ekip alanınızı veya kişisel özel alanınızı başlatın.">
      {error && (
        <div role="alert" className="p-3 rounded-[10px] text-[14px] border" style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)', borderColor: 'var(--mm-danger)' }}>
          {error}
        </div>
      )}
      <form onSubmit={onSubmit} className="space-y-4">
        <div>
          <label htmlFor="reg-name" className="block text-[14px] font-medium mb-1">
            Ad Soyad
          </label>
          <input id="reg-name" type="text" required value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Örn. Selin Yılmaz" />
        </div>
        <div>
          <label htmlFor="reg-email" className="block text-[14px] font-medium mb-1">
            E-posta
          </label>
          <input id="reg-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label htmlFor="reg-pass" className="block text-[14px] font-medium mb-1">
            Parola (en az 8 karakter)
          </label>
          <input id="reg-pass" type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <div>
          <label htmlFor="reg-ws" className="block text-[14px] font-medium mb-1">
            Çalışma alanı adı
          </label>
          <input id="reg-ws" type="text" value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} placeholder="Örn. Sınır Tanımazlar" />
        </div>
        <fieldset className="border-0 p-0 m-0">
          <legend className="text-[14px] font-medium mb-1.5">Alan türü</legend>
          <div className="grid grid-cols-2 gap-2">
            {[
              { id: 'team' as const, label: 'Ekip alanı' },
              { id: 'private' as const, label: 'Kişisel özel alan' },
            ].map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setWorkspaceKind(opt.id)}
                className="min-h-[44px] rounded-[10px] border text-[14px] font-medium"
                style={{
                  backgroundColor: workspaceKind === opt.id ? 'var(--mm-selected)' : 'var(--mm-surface)',
                  borderColor: workspaceKind === opt.id ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
                  color: workspaceKind === opt.id ? 'var(--mm-accent)' : 'var(--mm-text)',
                }}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </fieldset>
        <button type="submit" disabled={submitting} className="mm-btn-primary w-full">
          {submitting ? 'Oluşturuluyor...' : 'Kayıt ol ve devam et'}
        </button>
      </form>
      <div className="text-center text-[14px]">
        Zaten hesabınız var mı?{' '}
        <Link to="/giris" style={{ color: 'var(--mm-accent)' }}>
          Giriş yap
        </Link>
      </div>
    </AuthCard>
  );
}

export function PasswordResetPage() {
  const [email, setEmail] = useState('');
  const [token, setToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [step, setStep] = useState<'request' | 'confirm'>('request');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  async function onRequest(e: React.FormEvent) {
    e.preventDefault();
    setErr('');
    try {
      const res = await api.post<{ message: string; dev_reset_token?: string }>('/api/v1/auth/password-reset/request', { email });
      setMsg(res.message);
      if (res.dev_reset_token) setToken(res.dev_reset_token);
      setStep('confirm');
    } catch (error) {
      setErr(error instanceof ApiError ? error.message : 'İstek gönderilemedi.');
    }
  }

  async function onConfirm(e: React.FormEvent) {
    e.preventDefault();
    setErr('');
    try {
      const res = await api.post<{ message: string }>('/api/v1/auth/password-reset/confirm', { token, new_password: newPassword });
      setMsg(res.message);
    } catch (error) {
      setErr(error instanceof ApiError ? error.message : 'Parola güncellenemedi.');
    }
  }

  return (
    <AuthCard title="Parola sıfırlama" subtitle="Tek kullanımlık sıfırlama belirteci ile yeni parola belirleyin.">
      {msg && (
        <div role="status" className="p-3 rounded-[10px] text-[14px]" style={{ backgroundColor: 'var(--mm-success-bg)', color: 'var(--mm-success)' }}>
          {msg}
        </div>
      )}
      {err && (
        <div role="alert" className="p-3 rounded-[10px] text-[14px]" style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)' }}>
          {err}
        </div>
      )}
      {step === 'request' ? (
        <form onSubmit={onRequest} className="space-y-4">
          <div>
            <label htmlFor="rst-email" className="block text-[14px] font-medium mb-1">
              Kayıtlı e-posta
            </label>
            <input id="rst-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <button type="submit" className="mm-btn-primary w-full">
            Sıfırlama belirteci oluştur
          </button>
        </form>
      ) : (
        <form onSubmit={onConfirm} className="space-y-4">
          <div>
            <label htmlFor="rst-tok" className="block text-[14px] font-medium mb-1">
              Sıfırlama belirteci
            </label>
            <input id="rst-tok" type="text" required value={token} onChange={(e) => setToken(e.target.value)} />
          </div>
          <div>
            <label htmlFor="rst-pass" className="block text-[14px] font-medium mb-1">
              Yeni parola (en az 8 karakter)
            </label>
            <input id="rst-pass" type="password" required minLength={8} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
          </div>
          <button type="submit" className="mm-btn-primary w-full">
            Parolayı güncelle
          </button>
        </form>
      )}
      <div className="text-center text-[14px]">
        <Link to="/giris" style={{ color: 'var(--mm-accent)' }}>
          Giriş ekranına dön
        </Link>
      </div>
    </AuthCard>
  );
}

export function InviteAcceptPage() {
  const { token = '' } = useParams();
  const { auth, refreshAuth, notify } = useApp();
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function accept() {
    setBusy(true);
    setError('');
    try {
      await api.post('/api/v1/workspaces/invitations/accept', { token });
      await refreshAuth();
      notify('Çalışma alanı daveti kabul edildi.', 'success');
      navigate('/bugun');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Davet kabul edilemedi.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Çalışma alanı daveti" subtitle="Ekibe katılmak için daveti onaylayın.">
      {error && (
        <div role="alert" className="p-3 rounded-[10px] text-[14px]" style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)' }}>
          {error}
        </div>
      )}
      {auth ? (
        <button type="button" onClick={accept} disabled={busy} className="mm-btn-primary w-full">
          {busy ? 'Katılınıyor...' : 'Daveti kabul et'}
        </button>
      ) : (
        <p className="text-[14px]" style={{ color: 'var(--mm-text-muted)' }}>
          Daveti kabul etmek için önce <Link to="/giris">giriş yapın</Link> veya <Link to="/kayit">hesap oluşturun</Link>.
        </p>
      )}
    </AuthCard>
  );
}

export function OnboardingPage() {
  const { auth, applyAuth, notify } = useApp();
  const navigate = useNavigate();
  const [tz, setTz] = useState(auth?.user.timezone || 'Europe/Istanbul');
  const [startH, setStartH] = useState(auth?.user.office_hours_start || '09:00');
  const [endH, setEndH] = useState(auth?.user.office_hours_end || '18:00');
  const [profile, setProfile] = useState<'manager' | 'member' | 'hr'>('member');
  const [types, setTypes] = useState<string[]>(['tedarik', 'haftalik']);
  const [saving, setSaving] = useState(false);

  async function finish(skip: boolean) {
    setSaving(true);
    try {
      const data = await api.patch<AuthState>('/api/v1/auth/onboarding', {
        timezone: skip ? 'Europe/Istanbul' : tz,
        office_hours_start: startH,
        office_hours_end: endH,
        view_profile: profile,
        preferred_meeting_types: types,
        onboarding_completed: true,
      });
      applyAuth(data);
      notify(skip ? 'Varsayılan ayarlarla devam edildi.' : 'Tercihleriniz kaydedildi.', 'success');
      navigate('/bugun');
    } finally {
      setSaving(false);
    }
  }

  return (
    <AuthCard title="Hızlı başlangıç" subtitle="Ofis saatleri, saat dilimi ve görünüm önceliğinizi seçin. İsterseniz atlayabilirsiniz.">
      <div className="space-y-4">
        <div>
          <label htmlFor="ob-tz" className="block text-[14px] font-medium mb-1">
            Saat dilimi
          </label>
          <select id="ob-tz" value={tz} onChange={(e) => setTz(e.target.value)}>
            <option value="Europe/Istanbul">Europe/Istanbul (UTC+3)</option>
            <option value="Europe/Berlin">Europe/Berlin (CET/CEST)</option>
            <option value="Europe/London">Europe/London (GMT/BST)</option>
            <option value="America/New_York">America/New_York (EST/EDT)</option>
            <option value="UTC">UTC</option>
          </select>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="ob-start" className="block text-[14px] font-medium mb-1">
              Ofis başlangıç
            </label>
            <input id="ob-start" type="time" value={startH} onChange={(e) => setStartH(e.target.value)} />
          </div>
          <div>
            <label htmlFor="ob-end" className="block text-[14px] font-medium mb-1">
              Ofis bitiş
            </label>
            <input id="ob-end" type="time" value={endH} onChange={(e) => setEndH(e.target.value)} />
          </div>
        </div>
        <div>
          <span className="block text-[14px] font-medium mb-1.5">Öncelikli görünüm (erişim yetkilerini değiştirmez)</span>
          <div className="grid grid-cols-3 gap-2">
            {[
              { id: 'member' as const, label: 'Ekip üyesi' },
              { id: 'manager' as const, label: 'Yönetici' },
              { id: 'hr' as const, label: 'İK uzmanı' },
            ].map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setProfile(p.id)}
                className="min-h-[44px] rounded-[10px] border text-[13px] font-medium"
                style={{
                  backgroundColor: profile === p.id ? 'var(--mm-selected)' : 'var(--mm-surface)',
                  borderColor: profile === p.id ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
                  color: profile === p.id ? 'var(--mm-accent)' : 'var(--mm-text)',
                }}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
        <div>
          <span className="block text-[14px] font-medium mb-1.5">Sık toplantı türleri</span>
          <div className="flex flex-wrap gap-2">
            {['tedarik', 'haftalik', 'musteri', 'tasarim', 'yonetim'].map((tp) => {
              const active = types.includes(tp);
              return (
                <button
                  key={tp}
                  type="button"
                  onClick={() => setTypes((prev) => (active ? prev.filter((x) => x !== tp) : [...prev, tp]))}
                  className="px-3 min-h-[38px] rounded-full border text-[13px] font-medium capitalize"
                  style={{
                    backgroundColor: active ? 'var(--mm-selected)' : 'var(--mm-surface)',
                    borderColor: active ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
                    color: active ? 'var(--mm-accent)' : 'var(--mm-text)',
                  }}
                >
                  {tp}
                </button>
              );
            })}
          </div>
        </div>
        <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
          Mikrofon izni burada istenmez; yalnızca ilk canlı kaydı başlattığınızda istenir.
        </p>
        <div className="flex gap-2.5 pt-2">
          <button type="button" onClick={() => finish(false)} disabled={saving} className="mm-btn-primary flex-1">
            Kaydet ve başla
          </button>
          <button type="button" onClick={() => finish(true)} disabled={saving} className="mm-btn-secondary">
            Şimdi atla
          </button>
        </div>
      </div>
    </AuthCard>
  );
}
