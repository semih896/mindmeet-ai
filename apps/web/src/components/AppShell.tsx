import React, { useEffect, useState } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import * as Dialog from '@radix-ui/react-dialog';
import {
  BarChart3,
  Bell,
  Building2,
  Calendar,
  CheckSquare,
  Cpu,
  FileText,
  GitCompare,
  Home,
  Link2,
  LogOut,
  Menu,
  Moon,
  MoreHorizontal,
  Plus,
  Scale,
  Search,
  Settings,
  Sparkles,
  Sun,
  UserCheck,
  X,
} from 'lucide-react';
import { useApp } from '../lib/auth';
import { t } from '../lib/i18n';
import { BrandMark } from './BrandMark';
import { OfflineBanner } from './StateView';
import { api } from '../api/client';

interface NavEntry {
  to: string;
  labelKey: string;
  icon: React.ComponentType<{ className?: string }>;
}

const WORKSPACE_NAV: NavEntry[] = [
  { to: '/bugun', labelKey: 'nav.today', icon: Home },
  { to: '/takvim', labelKey: 'nav.calendar', icon: Calendar },
  { to: '/toplantilar', labelKey: 'nav.meetings', icon: FileText },
  { to: '/gorevler', labelKey: 'nav.tasks', icon: CheckSquare },
  { to: '/hafiza', labelKey: 'nav.assistant', icon: Sparkles },
];

const MEMORY_NAV: NavEntry[] = [
  { to: '/kurumlar', labelKey: 'nav.organizations', icon: Building2 },
  { to: '/kararlar', labelKey: 'nav.decisions', icon: Link2 },
  { to: '/raporlar', labelKey: 'nav.reports', icon: BarChart3 },
  { to: '/karsilastir', labelKey: 'nav.compare', icon: Scale },
  { to: '/mulakatlar', labelKey: 'nav.interviews', icon: UserCheck },
];

const CONNECTION_NAV: NavEntry[] = [
  { to: '/cihazlar', labelKey: 'nav.devices', icon: Cpu },
  { to: '/bildirimler', labelKey: 'nav.notifications', icon: Bell },
  { to: '/ayarlar', labelKey: 'nav.settings', icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { auth, online, theme, locale, setTheme, logout, switchWorkspace, toasts, dismissToast } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState('');
  const [cmdResults, setCmdResults] = useState<Array<{ segment_id: string; meeting_id: string; meeting_title: string; quote: string }>>([]);

  // Ctrl/Cmd + K hızlı arama ve eylem paleti (URUN.md)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    setDrawerOpen(false);
    setMoreOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!cmdOpen || cmdQuery.trim().length < 2) {
      setCmdResults([]);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.post<{ results: typeof cmdResults }>('/api/v1/search', { query: cmdQuery.trim() });
        setCmdResults(res.results.slice(0, 6));
      } catch {
        setCmdResults([]);
      }
    }, 220);
    return () => window.clearTimeout(timer);
  }, [cmdOpen, cmdQuery]);

  const initials = (auth?.user.full_name || 'MM')
    .split(/\s+/)
    .map((p) => p[0])
    .join('')
    .slice(0, 2)
    .toLocaleUpperCase('tr-TR');

  const wsInitials = (auth?.active_workspace.name || 'ST')
    .split(/\s+/)
    .map((p) => p[0])
    .join('')
    .slice(0, 2)
    .toLocaleUpperCase('tr-TR');

  const renderSidebarLinks = (entries: NavEntry[], sectionLabel: string) => (
    <div className="mb-5">
      <div
        className="px-3 mb-1.5 text-[11px] font-semibold tracking-wider uppercase"
        style={{ color: 'var(--mm-text-muted)' }}
      >
        {sectionLabel}
      </div>
      <div className="flex flex-col gap-0.5">
        {entries.map((entry) => {
          const Icon = entry.icon;
          return (
            <NavLink
              key={entry.to}
              to={entry.to}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 min-h-[40px] rounded-[10px] text-[14px] font-medium no-underline transition-colors ${
                  isActive ? 'font-semibold' : ''
                }`
              }
              style={({ isActive }) => ({
                backgroundColor: isActive ? 'var(--mm-selected)' : 'transparent',
                color: isActive ? 'var(--mm-accent)' : 'var(--mm-text)',
              })}
            >
              <Icon className="w-[18px] h-[18px] shrink-0" aria-hidden="true" />
              <span className="truncate">{t(locale, entry.labelKey)}</span>
            </NavLink>
          );
        })}
      </div>
    </div>
  );

  const sidebarContent = (
    <div className="flex flex-col h-full">
      <div className="h-[64px] px-5 flex items-center justify-between shrink-0">
        <Link to="/bugun" className="no-underline" aria-label="MindMeet AI Bugün sayfası">
          <BrandMark />
        </Link>
        <button
          type="button"
          className="xl:hidden p-2 rounded-[10px]"
          aria-label="Menüyü kapat"
          onClick={() => setDrawerOpen(false)}
          style={{ color: 'var(--mm-text)' }}
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-2" aria-label="Ana gezinme">
        {renderSidebarLinks(WORKSPACE_NAV, t(locale, 'nav.workspace'))}
        {renderSidebarLinks(MEMORY_NAV, t(locale, 'nav.memory'))}
        {renderSidebarLinks(CONNECTION_NAV, t(locale, 'nav.connections'))}
      </nav>

      {/* Çalışma alanı değiştirici (MindMeet_Tasarim.pdf sol alt) */}
      <div className="p-3 border-t" style={{ borderColor: 'var(--mm-border)' }}>
        <div className="flex items-center gap-2.5 px-2 py-1.5">
          <span
            className="w-8 h-8 rounded-full flex items-center justify-center text-[12px] font-bold shrink-0"
            style={{ backgroundColor: 'var(--mm-selected)', color: 'var(--mm-accent)' }}
          >
            {wsInitials}
          </span>
          <div className="min-w-0 flex-1">
            <label htmlFor="ws-switcher" className="sr-only">
              Çalışma alanı seç
            </label>
            <select
              id="ws-switcher"
              value={auth?.active_workspace.id || ''}
              onChange={(e) => switchWorkspace(e.target.value)}
              className="!min-h-[34px] !py-1 !px-2 !text-[13px] !font-semibold !border-transparent hover:!border-[var(--mm-border-strong)]"
            >
              {auth?.workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
            <div className="px-2 text-[12px] truncate" style={{ color: 'var(--mm-text-muted)' }}>
              {auth?.active_workspace.kind === 'private' ? 'Özel alan' : 'Proje ekibi'} · {auth?.active_workspace.role}
            </div>
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-[100dvh] flex flex-col" style={{ backgroundColor: 'var(--mm-page)' }}>
      <a
        href="#ana-icerik"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 mm-btn-primary"
      >
        Ana içeriğe atla
      </a>

      {!online && <OfflineBanner text={t(locale, 'offline.banner')} />}

      {auth?.active_workspace.is_demo && (
        <div
          role="status"
          className="px-4 py-1.5 text-[13px] font-medium text-center border-b"
          style={{
            backgroundColor: 'var(--mm-selected)',
            color: 'var(--mm-accent)',
            borderColor: 'var(--mm-border)',
          }}
        >
          İzole örnek alandasınız (Sınır Tanımazlar). Gerçek e-posta gönderimi ve fiziksel cihaz test çıkışı kapalıdır.
        </div>
      )}

      <div className="flex flex-1 min-w-0">
        {/* Masaüstü sabit 232px sol menü (>=1200px) */}
        <aside
          className="hidden xl:flex xl:flex-col xl:w-[232px] xl:shrink-0 border-r sticky top-0 h-[100dvh]"
          style={{ backgroundColor: 'var(--mm-surface)', borderColor: 'var(--mm-border)' }}
        >
          {sidebarContent}
        </aside>

        {/* Tablet/mobil çekmece menü (<1200px) */}
        {drawerOpen && (
          <div className="fixed inset-0 z-50 xl:hidden flex" role="dialog" aria-modal="true" aria-label="Gezinme menüsü">
            <div className="fixed inset-0 bg-black/40" onClick={() => setDrawerOpen(false)} />
            <div
              className="relative w-[270px] max-w-[85vw] h-full z-10 border-r"
              style={{ backgroundColor: 'var(--mm-surface)', borderColor: 'var(--mm-border)' }}
            >
              {sidebarContent}
            </div>
          </div>
        )}

        <div className="flex-1 flex flex-col min-w-0">
          {/* 64px Üst Çubuk (MindMeet_Tasarim.pdf) */}
          <header
            className="h-[64px] sticky top-0 z-30 border-b px-4 md:px-6 xl:px-8 flex items-center justify-between gap-3"
            style={{ backgroundColor: 'var(--mm-surface)', borderColor: 'var(--mm-border)' }}
          >
            <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0 overflow-hidden">
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                className="xl:hidden min-w-[44px] min-h-[44px] shrink-0 inline-flex items-center justify-center rounded-[10px] border"
                style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text)' }}
                aria-label="Menüyü aç"
              >
                <Menu className="w-5 h-5" />
              </button>

              <button
                type="button"
                onClick={() => setCmdOpen(true)}
                className="flex items-center justify-between gap-2 flex-1 min-w-0 max-w-[420px] min-h-[44px] px-3 rounded-[10px] border text-left text-[14px]"
                style={{
                  backgroundColor: 'var(--mm-page)',
                  borderColor: 'var(--mm-border)',
                  color: 'var(--mm-text-muted)',
                }}
                aria-label="Hızlı arama ve eylemler (Ctrl+K)"
              >
                <span className="flex items-center gap-2 min-w-0 flex-1">
                  <Search className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span className="truncate">{t(locale, 'search.placeholder')}</span>
                </span>
                <kbd
                  className="hidden sm:inline-block shrink-0 px-1.5 py-0.5 text-[11px] font-semibold rounded border"
                  style={{ borderColor: 'var(--mm-border-strong)', backgroundColor: 'var(--mm-surface)' }}
                >
                  Ctrl K
                </kbd>
              </button>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <span
                className="hidden lg:inline-block text-[13px] font-medium px-2.5 py-1 rounded-[8px]"
                style={{ color: 'var(--mm-text-muted)', backgroundColor: 'var(--mm-page)' }}
              >
                {auth?.active_workspace.is_demo ? 'Örnek alan' : auth?.active_workspace.name}
              </span>

              <button
                type="button"
                onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
                className="min-w-[44px] min-h-[44px] inline-flex items-center justify-center rounded-[10px] border"
                style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text)' }}
                aria-label={theme === 'light' ? 'Koyu temaya geç' : 'Açık temaya geç'}
              >
                {theme === 'light' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
              </button>

              <Link
                to="/bildirimler"
                className="min-w-[44px] min-h-[44px] inline-flex items-center justify-center rounded-[10px] border no-underline"
                style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text)' }}
                aria-label="Bildirimler"
              >
                <Bell className="w-4 h-4" />
              </Link>

              <Link
                to="/ayarlar"
                className="min-w-[44px] min-h-[44px] inline-flex items-center justify-center rounded-full text-[13px] font-bold no-underline"
                style={{ backgroundColor: 'var(--mm-selected)', color: 'var(--mm-accent)' }}
                aria-label={`Profil ve ayarlar (${auth?.user.full_name || ''})`}
              >
                {initials}
              </Link>

              <button
                type="button"
                onClick={async () => {
                  await logout();
                  navigate('/giris');
                }}
                className="hidden sm:inline-flex min-w-[44px] min-h-[44px] items-center justify-center rounded-[10px] border"
                style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text-muted)' }}
                aria-label="Oturumu kapat"
                title="Oturumu kapat"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          </header>

          {/* Ana içerik: maks 1480px, masaüstünde 32px, mobilde 16px kenar */}
          <main
            id="ana-icerik"
            className="flex-1 w-full max-w-[1480px] mx-auto px-4 md:px-6 xl:px-8 py-5 xl:py-7 pb-24 md:pb-8"
          >
            {children}
          </main>
        </div>
      </div>

      {/* Mobil Alt Gezinme Çubuğu (320-767px): Bugün, Takvim, Asistan, İşler, Diğer (DESIGN.md) */}
      <nav
        aria-label="Mobil alt menü"
        className="md:hidden fixed bottom-0 inset-x-0 z-40 border-t grid grid-cols-5 mm-safe-bottom"
        style={{ backgroundColor: 'var(--mm-surface)', borderColor: 'var(--mm-border)' }}
      >
        {[
          { to: '/bugun', label: t(locale, 'nav.today'), icon: Home },
          { to: '/takvim', label: t(locale, 'nav.calendar'), icon: Calendar },
          { to: '/hafiza', label: t(locale, 'nav.assistant'), icon: Sparkles },
          { to: '/gorevler', label: t(locale, 'nav.tasksShort'), icon: CheckSquare },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className="flex flex-col items-center justify-center min-h-[56px] gap-1 text-[11px] font-medium no-underline"
              style={({ isActive }) => ({
                color: isActive ? 'var(--mm-accent)' : 'var(--mm-text-muted)',
                fontWeight: isActive ? 700 : 500,
              })}
            >
              <Icon className="w-5 h-5" aria-hidden="true" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
        <button
          type="button"
          onClick={() => setMoreOpen(true)}
          className="flex flex-col items-center justify-center min-h-[56px] gap-1 text-[11px] font-medium border-0 bg-transparent"
          style={{ color: moreOpen ? 'var(--mm-accent)' : 'var(--mm-text-muted)' }}
          aria-label="Diğer ekranları aç"
        >
          <MoreHorizontal className="w-5 h-5" aria-hidden="true" />
          <span>{t(locale, 'nav.more')}</span>
        </button>
      </nav>

      {/* Mobil "Diğer" Alt Çekmecesi */}
      <Dialog.Root open={moreOpen} onOpenChange={setMoreOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 bg-black/45 z-50" />
          <Dialog.Content
            className="fixed bottom-0 inset-x-0 z-50 rounded-t-[16px] p-5 border-t max-h-[80dvh] overflow-y-auto mm-safe-bottom"
            style={{
              backgroundColor: 'var(--mm-surface)',
              borderColor: 'var(--mm-border)',
              boxShadow: 'var(--mm-shadow-overlay)',
            }}
          >
            <div className="flex items-center justify-between mb-4">
              <Dialog.Title className="mm-heading text-[18px]">Diğer ekranlar</Dialog.Title>
              <Dialog.Close asChild>
                <button type="button" className="min-w-[44px] min-h-[44px] inline-flex items-center justify-center rounded-[10px]" aria-label="Kapat">
                  <X className="w-5 h-5" />
                </button>
              </Dialog.Close>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              {[
                { to: '/toplantilar', label: 'Toplantı arşivi', icon: FileText },
                { to: '/toplantilar/yeni', label: 'Yeni toplantı', icon: Plus },
                { to: '/kararlar', label: 'Kararlar', icon: Link2 },
                { to: '/kurumlar', label: 'Kurumlar', icon: Building2 },
                { to: '/karsilastir', label: 'Karşılaştır', icon: GitCompare },
                { to: '/mulakatlar', label: 'Mülakatlar (İK)', icon: UserCheck },
                { to: '/raporlar', label: 'Raporlar', icon: BarChart3 },
                { to: '/cihazlar', label: 'Masa saati', icon: Cpu },
                { to: '/bildirimler', label: 'Bildirimler', icon: Bell },
                { to: '/ayarlar', label: 'Ayarlar ve profil', icon: Settings },
              ].map((it) => {
                const Icon = it.icon;
                return (
                  <Link
                    key={it.to}
                    to={it.to}
                    className="flex items-center gap-2.5 p-3 rounded-[10px] border no-underline min-h-[48px] text-[14px] font-medium"
                    style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text)' }}
                  >
                    <Icon className="w-4 h-4 shrink-0" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
                    <span className="truncate">{it.label}</span>
                  </Link>
                );
              })}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      {/* Ctrl/Cmd+K Hızlı Arama ve Eylem Paleti (Radix Dialog) */}
      <Dialog.Root open={cmdOpen} onOpenChange={setCmdOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 bg-black/45 z-50" />
          <Dialog.Content
            className="fixed top-[12vh] left-1/2 -translate-x-1/2 w-[92vw] max-w-[580px] z-50 rounded-[16px] border overflow-hidden"
            style={{
              backgroundColor: 'var(--mm-surface)',
              borderColor: 'var(--mm-border)',
              boxShadow: 'var(--mm-shadow-overlay)',
            }}
          >
            <Dialog.Title className="sr-only">Hızlı arama ve eylemler</Dialog.Title>
            <div className="p-3 border-b flex items-center gap-2" style={{ borderColor: 'var(--mm-border)' }}>
              <Search className="w-5 h-5 shrink-0 ml-1" style={{ color: 'var(--mm-text-muted)' }} aria-hidden="true" />
              <input
                autoFocus
                type="search"
                value={cmdQuery}
                onChange={(e) => setCmdQuery(e.target.value)}
                placeholder="Toplantı, karar, kişi ara veya eylem seç..."
                className="!border-0 !bg-transparent focus:!outline-none"
              />
              <Dialog.Close asChild>
                <button type="button" className="min-w-[36px] min-h-[36px] inline-flex items-center justify-center rounded-[8px]" aria-label="Aramayı kapat">
                  <X className="w-4 h-4" />
                </button>
              </Dialog.Close>
            </div>
            <div className="p-3 max-h-[60vh] overflow-y-auto space-y-3">
              <div>
                <div className="text-[11px] font-semibold uppercase px-2 mb-1.5" style={{ color: 'var(--mm-text-muted)' }}>
                  Hızlı eylemler
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                  {[
                    { label: 'Yeni toplantı planla', to: '/toplantilar/yeni' },
                    { label: 'Kurumsal hafızaya sor', to: '/hafiza' },
                    { label: 'Masa saatini yönet', to: '/cihazlar' },
                    { label: 'Teklif karşılaştır', to: '/karsilastir' },
                  ].map((act) => (
                    <button
                      key={act.to}
                      type="button"
                      onClick={() => {
                        setCmdOpen(false);
                        navigate(act.to);
                      }}
                      className="text-left px-3 py-2.5 rounded-[10px] text-[14px] font-medium border-0 min-h-[44px]"
                      style={{ backgroundColor: 'var(--mm-page)', color: 'var(--mm-text)' }}
                    >
                      {act.label}
                    </button>
                  ))}
                </div>
              </div>

              {cmdResults.length > 0 && (
                <div>
                  <div className="text-[11px] font-semibold uppercase px-2 mb-1.5" style={{ color: 'var(--mm-text-muted)' }}>
                    Kayıtlardan eşleşmeler
                  </div>
                  <div className="space-y-1">
                    {cmdResults.map((hit) => (
                      <button
                        key={hit.segment_id}
                        type="button"
                        onClick={() => {
                          setCmdOpen(false);
                          navigate(`/toplantilar/${hit.meeting_id}/ozet?segment=${hit.segment_id}`);
                        }}
                        className="w-full text-left p-2.5 rounded-[10px] border bg-transparent"
                        style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text)' }}
                      >
                        <div className="text-[13px] font-semibold" style={{ color: 'var(--mm-accent)' }}>
                          {hit.meeting_title}
                        </div>
                        <div className="text-[13px] truncate" style={{ color: 'var(--mm-text-muted)' }}>
                          “{hit.quote}”
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      {/* Erişilebilir aria-live bildirim (toast) alanı */}
      <div
        aria-live="polite"
        aria-atomic="true"
        className="fixed bottom-20 md:bottom-5 right-4 z-50 flex flex-col gap-2 max-w-[360px]"
      >
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className="mm-card px-4 py-3 flex items-center justify-between gap-3 text-[14px]"
            style={{
              boxShadow: 'var(--mm-shadow-overlay)',
              borderColor:
                toast.kind === 'error'
                  ? 'var(--mm-danger)'
                  : toast.kind === 'success'
                  ? 'var(--mm-success)'
                  : 'var(--mm-border-strong)',
            }}
          >
            <span>{toast.title}</span>
            <div className="flex items-center gap-2 shrink-0">
              {toast.actionLabel && toast.onAction && (
                <button
                  type="button"
                  onClick={() => {
                    toast.onAction?.();
                    dismissToast(toast.id);
                  }}
                  className="text-[13px] font-semibold bg-transparent border-0"
                  style={{ color: 'var(--mm-accent)' }}
                >
                  {toast.actionLabel}
                </button>
              )}
              <button
                type="button"
                onClick={() => dismissToast(toast.id)}
                className="p-1 bg-transparent border-0"
                aria-label="Bildirimi kapat"
                style={{ color: 'var(--mm-text-muted)' }}
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
