import React from 'react';
import { AlertCircle, Inbox, Lock, RefreshCw, WifiOff } from 'lucide-react';

export function LoadingState({ label = 'Yükleniyor...' }: { label?: string }) {
  return (
    <div className="mm-card p-6 flex flex-col gap-3" role="status" aria-live="polite">
      <div className="h-5 w-44 rounded bg-black/10 dark:bg-white/10 animate-pulse" />
      <div className="h-4 w-full rounded bg-black/5 dark:bg-white/5 animate-pulse" />
      <div className="h-4 w-3/4 rounded bg-black/5 dark:bg-white/5 animate-pulse" />
      <span className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
        {label}
      </span>
    </div>
  );
}

export function ErrorState({
  title = 'Bilgiler yüklenemedi',
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      className="mm-card p-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4"
      role="alert"
      style={{ borderColor: 'var(--mm-danger)' }}
    >
      <div className="flex items-start gap-3">
        <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" style={{ color: 'var(--mm-danger)' }} aria-hidden="true" />
        <div>
          <p className="font-semibold text-[15px] m-0">{title}</p>
          <p className="text-[14px] m-0 mt-1" style={{ color: 'var(--mm-text-muted)' }}>
            {message}
          </p>
        </div>
      </div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mm-btn-secondary shrink-0">
          <RefreshCw className="w-4 h-4" aria-hidden="true" />
          Tekrar dene
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mm-card p-8 text-center flex flex-col items-center gap-3">
      <div
        className="w-11 h-11 rounded-[12px] flex items-center justify-center"
        style={{ backgroundColor: 'var(--mm-selected)', color: 'var(--mm-accent)' }}
      >
        <Inbox className="w-5 h-5" aria-hidden="true" />
      </div>
      <h2 className="text-[18px]">{title}</h2>
      <p className="text-[14px] max-w-md m-0" style={{ color: 'var(--mm-text-muted)' }}>
        {description}
      </p>
      {actions && <div className="flex flex-wrap justify-center gap-3 mt-2">{actions}</div>}
    </div>
  );
}

export function ForbiddenState({ message }: { message: string }) {
  return (
    <div className="mm-card p-8 text-center flex flex-col items-center gap-3" role="alert">
      <div
        className="w-11 h-11 rounded-[12px] flex items-center justify-center"
        style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)' }}
      >
        <Lock className="w-5 h-5" aria-hidden="true" />
      </div>
      <h2 className="text-[18px]">Erişim yetkisi gerekli</h2>
      <p className="text-[14px] max-w-md m-0" style={{ color: 'var(--mm-text-muted)' }}>
        {message}
      </p>
    </div>
  );
}

export function OfflineBanner({ text }: { text: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="px-4 py-2 text-[13px] font-medium flex items-center justify-center gap-2"
      style={{ backgroundColor: 'var(--mm-warning-bg)', color: 'var(--mm-warning)' }}
    >
      <WifiOff className="w-4 h-4 shrink-0" aria-hidden="true" />
      <span>{text}</span>
    </div>
  );
}
