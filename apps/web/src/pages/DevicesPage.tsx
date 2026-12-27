import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Clock,
  Cpu,
  Play,
  Plus,
  Trash2,
  Volume2,
  VolumeX,
  WifiOff,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatTimeDot } from '../lib/i18n';
import { LcdPreview } from '../components/LcdPreview';
import { ErrorState, LoadingState } from '../components/StateView';

const SIM_STEPS = [
  { t: '00 sn · 15 dk kala', l1: 'Tedarik', l2: '15 dk kaldi', gOn: true, gBlink: false, rOn: false, rBlink: false, sound: 'Sessiz' },
  { t: '12 sn · 5 dk kala', l1: 'Tedarik', l2: '05 dk kaldi', gOn: false, gBlink: true, rOn: false, rBlink: false, sound: '1 kısa bip' },
  { t: '24 sn · 1 dk kala', l1: 'Tedarik', l2: '01 dk kaldi', gOn: false, gBlink: false, rOn: false, rBlink: true, sound: '2 kısa bip' },
  { t: '36 sn · Başlangıç', l1: 'Tedarik', l2: 'Basliyor', gOn: false, gBlink: false, rOn: true, rBlink: false, sound: '3 kısa bip (tek sefer)' },
  { t: '46 sn · Canlı', l1: 'Toplanti suruyor', l2: 'Kalan 18 dk', gOn: false, gBlink: false, rOn: true, rBlink: false, sound: 'Sessiz (canlı görüşme)' },
  { t: '55 sn · Bitti', l1: 'Toplanti bitti', l2: 'Ozeti incele', gOn: true, gBlink: false, rOn: false, rBlink: false, sound: 'Kısa yeşil LED' },
];

export function DevicesPage() {
  const { auth, notify } = useApp();
  const qc = useQueryClient();
  const [showPair, setShowPair] = useState(false);
  const [userCode, setUserCode] = useState('');
  const [devName, setDevName] = useState('Çalışma masası');
  const [lcdAlias, setLcdAlias] = useState(true);
  const [inspectPayload, setInspectPayload] = useState<any>(null);

  // İzole 60 sn hızlandırılmış simülasyon (DENEYAP.md: gerçek cihazlardan izole, daima "Simülasyon" etiketli!)
  const [simRunning, setSimRunning] = useState(false);
  const [simIdx, setSimIdx] = useState(0);

  useEffect(() => {
    if (!simRunning) return;
    const t = window.setInterval(() => {
      setSimIdx((prev) => {
        if (prev >= SIM_STEPS.length - 1) {
          setSimRunning(false);
          return prev;
        }
        return prev + 1;
      });
    }, 2200);
    return () => window.clearInterval(t);
  }, [simRunning]);

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['devices'],
    queryFn: () => api.get<{ devices: any[] }>('/api/v1/devices'),
    refetchInterval: 15000,
  });

  const claimDevice = useMutation({
    mutationFn: () => api.post('/api/v1/devices/claim', { user_code: userCode, name: devName, lcd_show_alias: lcdAlias }),
    onSuccess: () => {
      setShowPair(false);
      setUserCode('');
      qc.invalidateQueries({ queryKey: ['devices'] });
      notify('Cihaz eşleştirildi! Kart sonraki yoklamada kimliğini otomatik alacak.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Eşleştirme başarısız.', 'error'),
  });

  const sendAction = useMutation({
    mutationFn: async ({ devId, action, payload }: { devId: string; action: 'test' | 'snooze' | 'dismiss' | 'mute'; payload?: any }) => {
      if (action === 'mute') return api.post(`/api/v1/devices/${devId}/mute?muted=${payload.muted}`);
      return api.post(`/api/v1/devices/${devId}/${action}`, payload || {});
    },
    onSuccess: (res: any) => {
      qc.invalidateQueries({ queryKey: ['devices'] });
      notify(res.message || 'Komut cihaza sıraya alındı.', 'success');
    },
    onError: (err) => notify(err instanceof ApiError ? err.message : 'Cihaz komutu gönderilemedi.', 'error'),
  });

  const revokeDevice = useMutation({
    mutationFn: (devId: string) => api.delete(`/api/v1/devices/${devId}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['devices'] });
      notify('Cihaz erişimi iptal edildi.', 'info');
    },
  });

  if (isLoading) return <LoadingState label="Cihaz durumu yükleniyor..." />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Cihazlar yüklenemedi.'} onRetry={() => refetch()} />;

  const tz = auth?.user.timezone || 'Europe/Istanbul';
  const devices = data?.devices || [];
  const activeDev = devices[0] || null;
  const preview = activeDev?.current_schedule_preview;
  const nextEv = preview?.events?.[0];

  const simStep = SIM_STEPS[simIdx];

  return (
    <div className="space-y-6">
      {/* Başlık — MindMeet_Tasarim.pdf Sayfa 3 ile birebir uyumlu */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
            Cihazlar / Deneyap Kart
          </p>
          <h1 className="mt-0.5">{activeDev ? activeDev.name : 'Masa saati'}</h1>
        </div>
        <button type="button" onClick={() => setShowPair((v) => !v)} className="mm-btn-secondary">
          <Plus className="w-4 h-4" aria-hidden="true" />
          Cihaz eşleştir
        </button>
      </div>

      {/* 8 karakterli kodla eşleştirme formu */}
      {showPair && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            claimDevice.mutate();
          }}
          className="mm-card p-5 space-y-4"
        >
          <h2 className="text-[17px]">Deneyap Kart veya simülatör eşleştir</h2>
          <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
            Kartın LCD ekranında veya terminal simülatöründe görünen 8 karakterli kodu girin (5 dk geçerlidir).
          </p>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label htmlFor="pair-code" className="block text-[13px] font-medium mb-1">
                8 Karakterli Kullanıcı Kodu *
              </label>
              <input id="pair-code" required maxLength={10} value={userCode} onChange={(e) => setUserCode(e.target.value.toUpperCase())} placeholder="Örn. 7K4M9P2X" className="mm-mono uppercase" />
            </div>
            <div>
              <label htmlFor="pair-name" className="block text-[13px] font-medium mb-1">
                Cihaz adı
              </label>
              <input id="pair-name" required value={devName} onChange={(e) => setDevName(e.target.value)} />
            </div>
            <label className="flex items-center gap-2.5 self-end min-h-[44px] cursor-pointer text-[14px]">
              <input type="checkbox" checked={lcdAlias} onChange={(e) => setLcdAlias(e.target.checked)} className="!w-5 !h-5 !min-h-0" />
              <span>LCD’de kısa rumuz göster</span>
            </label>
          </div>
          <div className="flex gap-2">
            <button type="submit" disabled={claimDevice.isPending} className="mm-btn-primary">
              Eşleştirmeyi onayla
            </button>
            <button type="button" onClick={() => setShowPair(false)} className="mm-btn-secondary">
              Vazgeç
            </button>
          </div>
        </form>
      )}

      {activeDev ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Sol 8/12: LCD Önizlemesi + Toplantı Uyarıları */}
          <div className="lg:col-span-8 space-y-5">
            <section className="mm-card p-5 md:p-6 space-y-5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-[18px]">LCD önizlemesi</h2>
                <span className={`mm-badge ${activeDev.online ? 'mm-badge-success' : 'mm-badge-warning'}`}>
                  {activeDev.online ? `Bağlı · ${activeDev.last_seen_at ? formatTimeDot(activeDev.last_seen_at, tz) : ''}` : 'Çevrimdışı'}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-12 gap-5 items-center">
                <div className="md:col-span-7">
                  <LcdPreview
                    line1={nextEv ? nextEv.label : 'Bugun'}
                    line2={nextEv ? (nextEv.state === 'live' ? 'Toplanti suruyor' : 'Plan aktif') : 'Plan yok'}
                    greenOn={Boolean(nextEv && !activeDev.muted)}
                    redOn={Boolean(nextEv?.state === 'live')}
                  />
                </div>
                <div className="md:col-span-5 space-y-1">
                  <div className="text-[11px] font-bold tracking-wider uppercase" style={{ color: 'var(--mm-text-muted)' }}>
                    SONRAKİ ALARM
                  </div>
                  <div className="mm-heading text-[32px] leading-10 mm-tabular">
                    {nextEv?.alerts?.[1] ? formatTimeDot(new Date(nextEv.alerts[1].at * 1000).toISOString(), tz) : '--.--'}
                  </div>
                  <div className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                    {activeDev.muted ? 'Cihaz susturuldu' : 'Yeşil/Kırmızı LED · 1-3 kısa bip'}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t" style={{ borderColor: 'var(--mm-border)' }}>
                <button
                  type="button"
                  onClick={() => sendAction.mutate({ devId: activeDev.id, action: 'snooze', payload: { minutes: 5 } })}
                  className="mm-btn-primary"
                >
                  5 dk ertele
                </button>
                <button
                  type="button"
                  onClick={() => sendAction.mutate({ devId: activeDev.id, action: 'dismiss' })}
                  className="mm-btn-secondary"
                >
                  Bu alarmı sustur
                </button>
                <button
                  type="button"
                  onClick={() => sendAction.mutate({ devId: activeDev.id, action: 'mute', payload: { muted: !activeDev.muted } })}
                  className="mm-btn-secondary"
                >
                  {activeDev.muted ? <Volume2 className="w-4 h-4" /> : <VolumeX className="w-4 h-4" />}
                  {activeDev.muted ? 'Sesi aç' : 'Tümünü sustur'}
                </button>
                <button
                  type="button"
                  onClick={() => sendAction.mutate({ devId: activeDev.id, action: 'test' })}
                  className="mm-btn-secondary ml-auto"
                  title="Yalnız açık kullanıcı eylemiyle 1 kısa bip (sessiz saatte engellenir)"
                >
                  Cihazı test et
                </button>
              </div>
            </section>

            {/* Toplantı uyarıları tablosu — MindMeet_Tasarim.pdf Sayfa 3 */}
            <section className="mm-card p-5 md:p-6 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-[18px]">Toplantı uyarıları</h2>
                <span className="text-[13px]" style={{ color: 'var(--mm-text-muted)' }}>
                  Firmware: {activeDev.firmware_version || '—'} · Revizyon {activeDev.schedule_revision}
                </span>
              </div>
              <div className="divide-y" style={{ borderColor: 'var(--mm-border)' }}>
                {[
                  { time: '15 dk kala', dot: '#087454', led: 'Yeşil sürekli yanar', sound: 'Sessiz' },
                  { time: '5 dk kala', dot: '#087454', led: 'Yeşil yanıp söner', sound: '1 kısa bip' },
                  { time: '1 dk kala', dot: '#B5273C', led: 'Kırmızı yanıp söner', sound: '2 kısa bip' },
                  { time: 'Başlangıçta', dot: '#B5273C', led: 'Kırmızı sürekli yanar', sound: '3 kısa bip' },
                ].map((row) => (
                  <div key={row.time} className="py-3 flex flex-wrap items-center justify-between gap-2 text-[14px]">
                    <span className="font-semibold w-[110px]">{row.time}</span>
                    <span className="inline-flex items-center gap-2 flex-1" style={{ color: 'var(--mm-text-muted)' }}>
                      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: row.dot }} aria-hidden="true" />
                      {row.led}
                    </span>
                    <span className="font-medium mm-tabular">{row.sound}</span>
                  </div>
                ))}
              </div>
              <div className="pt-2 flex justify-end">
                <button
                  type="button"
                  onClick={() => revokeDevice.mutate(activeDev.id)}
                  className="mm-btn-secondary !text-[var(--mm-danger)]"
                >
                  <Trash2 className="w-4 h-4" /> Cihazı kaldır / erişimi iptal et
                </button>
              </div>
            </section>
          </div>

          {/* Sağ 4/12: İletim geçmişi + Bağlantı kesilirse */}
          <div className="lg:col-span-4 space-y-5">
            <section className="mm-card p-5 space-y-4">
              <div>
                <h2 className="text-[18px]">İletim geçmişi</h2>
                <p className="text-[13px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
                  Son görülme: {activeDev.last_seen_at ? formatTimeDot(activeDev.last_seen_at, tz) : '—'} · Program teslimi:{' '}
                  {activeDev.last_schedule_delivered_at ? formatTimeDot(activeDev.last_schedule_delivered_at, tz) : '—'}
                </p>
              </div>

              <div className="space-y-3">
                {(activeDev.receipts || []).slice(0, 6).map((rc: any) => (
                  <div key={rc.id} className="flex items-start gap-2.5 text-[14px]">
                    <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" style={{ color: 'var(--mm-success)' }} aria-hidden="true" />
                    <div>
                      <div className="font-semibold">
                        {rc.kind === 'received'
                          ? 'Kart programı aldı'
                          : rc.kind === 'played'
                          ? 'Buzzer komutu çalıştı'
                          : rc.kind === 'snoozed'
                          ? '5 dk ertelendi'
                          : rc.kind === 'dismissed'
                          ? 'Olay susturuldu'
                          : rc.kind === 'marked'
                          ? 'Zaman damgası eklendi'
                          : rc.kind}
                      </div>
                      <div className="text-[12px] mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                        {formatTimeDot(rc.received_at, tz)} · Sürüm {rc.revision}
                      </div>
                    </div>
                  </div>
                ))}
                {(activeDev.receipts || []).length === 0 && (
                  <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                    Henüz kart makbuzu gelmedi.
                  </p>
                )}
              </div>

              <p className="text-[12px] m-0 pt-2 border-t" style={{ borderColor: 'var(--mm-border)', color: 'var(--mm-text-muted)' }}>
                {activeDev.receipt_disclaimer}
              </p>
            </section>

            <section className="mm-card p-5 space-y-2.5">
              <div className="flex items-center gap-2 font-semibold text-[16px]">
                <WifiOff className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
                Bağlantı kesilirse
              </div>
              <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                {activeDev.offline_limitation_notice}
              </p>
              <button
                type="button"
                onClick={() => setInspectPayload(activeDev.current_schedule_preview)}
                className="text-[13px] font-semibold bg-transparent border-0 p-0"
                style={{ color: 'var(--mm-accent)' }}
              >
                Son programı incele →
              </button>
            </section>
          </div>
        </div>
      ) : (
        <div className="mm-card p-6 space-y-2">
          <div className="font-semibold text-[16px] flex items-center gap-2">
            <Cpu className="w-5 h-5" style={{ color: 'var(--mm-accent)' }} /> Henüz bağlı Deneyap Kart yok
          </div>
          <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
            Üstteki “Cihaz eşleştir” düğmesinden kart kodunu girin veya aşağıdan izole 60 saniyelik simülasyonu deneyin.
          </p>
        </div>
      )}

      {/* İzole 60 sn Hızlandırılmış Masa Saati Simülatörü (DENEYAP.md & KABUL.md 90 sn sunum akışı!) */}
      <section className="mm-card p-5 md:p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-[18px]">Hızlandırılmış Masa Saati Simülatörü</h2>
              <span className="mm-badge mm-badge-warning">Simülasyon (izole)</span>
            </div>
            <p className="text-[13px] m-0 mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
              Gerçek zamanlı cihazlardan tamamen ayrıdır; 15 dk → 5 dk → 1 dk → Başlangıç → Canlı → Bitti akışını gösterir.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setSimIdx(0);
              setSimRunning(true);
            }}
            className="mm-btn-primary"
          >
            <Play className="w-4 h-4" />
            {simRunning ? 'Simülasyon sürüyor...' : 'Simülasyonu oynat'}
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-center">
          <div className="md:col-span-6">
            <LcdPreview
              line1={simStep.l1}
              line2={simStep.l2}
              greenOn={simStep.gOn}
              greenBlink={simStep.gBlink}
              redOn={simStep.rOn}
              redBlink={simStep.rBlink}
            />
          </div>
          <div className="md:col-span-6 space-y-2">
            <div className="text-[14px] font-semibold flex items-center gap-2">
              <Clock className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} />
              {simStep.t} · {simStep.sound}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {SIM_STEPS.map((st, i) => (
                <button
                  key={st.t}
                  type="button"
                  onClick={() => {
                    setSimRunning(false);
                    setSimIdx(i);
                  }}
                  className="px-2.5 min-h-[34px] rounded-[8px] border text-[12px] font-medium"
                  style={{
                    backgroundColor: simIdx === i ? 'var(--mm-selected)' : 'transparent',
                    borderColor: simIdx === i ? 'var(--mm-accent)' : 'var(--mm-border-strong)',
                    color: simIdx === i ? 'var(--mm-accent)' : 'var(--mm-text)',
                  }}
                >
                  {st.l2}
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Son programı JSON inceleme penceresi */}
      {inspectPayload && (
        <div className="mm-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-[16px]">Cihaza iletilen son JSON program (kişisel/İK sırrı içermez)</h3>
            <button type="button" onClick={() => setInspectPayload(null)} className="mm-btn-secondary !min-h-[36px]">
              Kapat
            </button>
          </div>
          <pre className="mm-mono text-[12px] overflow-x-auto p-3 rounded-[10px]" style={{ backgroundColor: 'var(--mm-page)' }}>
            {JSON.stringify(inspectPayload, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
