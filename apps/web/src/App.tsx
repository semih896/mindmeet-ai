import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AppProvider, useApp } from './lib/auth';
import { AppShell } from './components/AppShell';
import { LoadingState } from './components/StateView';
import { LandingPage } from './pages/LandingPage';
import { InviteAcceptPage, LoginPage, OnboardingPage, PasswordResetPage, RegisterPage } from './pages/AuthPages';
import { TodayPage } from './pages/TodayPage';
import { CalendarPage } from './pages/CalendarPage';
import { MeetingsArchivePage, NewMeetingPage } from './pages/MeetingsPages';
import { PrepBriefPage } from './pages/PrepBriefPage';
import { LiveMeetingPage } from './pages/LiveMeetingPage';
import { SummaryPage } from './pages/SummaryPage';
import { DevicesPage } from './pages/DevicesPage';
import { DecisionsPage, MemoryPage, TasksPage } from './pages/TasksDecisionsMemoryPages';
import { ComparePage, InterviewsPage, OrganizationDetailPage, OrganizationsPage, ReportsPage } from './pages/SpecialistsPages';
import { NotificationsPage, SettingsPage } from './pages/NotificationsSettingsPages';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function ProtectedRoute({ children, bare = false }: { children: React.ReactNode; bare?: boolean }) {
  const { auth, loading } = useApp();
  if (loading) {
    return (
      <div className="min-h-[100dvh] flex items-center justify-center p-6">
        <div className="w-full max-w-[420px]">
          <LoadingState label="Oturum doğrulanıyor..." />
        </div>
      </div>
    );
  }
  if (!auth) {
    return <Navigate to="/giris" replace />;
  }
  return bare ? <>{children}</> : <AppShell>{children}</AppShell>;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/giris" element={<LoginPage />} />
      <Route path="/kayit" element={<RegisterPage />} />
      <Route path="/parola-sifirla" element={<PasswordResetPage />} />
      <Route path="/davet/:token" element={<InviteAcceptPage />} />
      <Route
        path="/kurulum"
        element={
          <ProtectedRoute bare>
            <OnboardingPage />
          </ProtectedRoute>
        }
      />

      <Route path="/bugun" element={<ProtectedRoute><TodayPage /></ProtectedRoute>} />
      <Route path="/takvim" element={<ProtectedRoute><CalendarPage /></ProtectedRoute>} />
      <Route path="/toplantilar" element={<ProtectedRoute><MeetingsArchivePage /></ProtectedRoute>} />
      <Route path="/toplantilar/yeni" element={<ProtectedRoute><NewMeetingPage /></ProtectedRoute>} />
      <Route path="/toplantilar/:id/hazirlik" element={<ProtectedRoute><PrepBriefPage /></ProtectedRoute>} />
      {/* Canlı toplantı: ana menü gizli, gece mavisi odak ekranı (DESIGN.md) */}
      <Route path="/toplantilar/:id/canli" element={<ProtectedRoute bare><LiveMeetingPage /></ProtectedRoute>} />
      <Route path="/toplantilar/:id/ozet" element={<ProtectedRoute><SummaryPage /></ProtectedRoute>} />

      <Route path="/gorevler" element={<ProtectedRoute><TasksPage /></ProtectedRoute>} />
      <Route path="/kararlar" element={<ProtectedRoute><DecisionsPage /></ProtectedRoute>} />
      <Route path="/hafiza" element={<ProtectedRoute><MemoryPage /></ProtectedRoute>} />
      <Route path="/kurumlar" element={<ProtectedRoute><OrganizationsPage /></ProtectedRoute>} />
      <Route path="/kurumlar/:id" element={<ProtectedRoute><OrganizationDetailPage /></ProtectedRoute>} />
      <Route path="/karsilastir" element={<ProtectedRoute><ComparePage /></ProtectedRoute>} />
      <Route path="/mulakatlar" element={<ProtectedRoute><InterviewsPage /></ProtectedRoute>} />
      <Route path="/raporlar" element={<ProtectedRoute><ReportsPage /></ProtectedRoute>} />
      <Route path="/cihazlar" element={<ProtectedRoute><DevicesPage /></ProtectedRoute>} />
      <Route path="/bildirimler" element={<ProtectedRoute><NotificationsPage /></ProtectedRoute>} />
      <Route path="/ayarlar" element={<ProtectedRoute><SettingsPage /></ProtectedRoute>} />

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AppProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </AppProvider>
    </QueryClientProvider>
  );
}
