import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  Bookmark,
  Eye,
  EyeOff,
  FileUp,
  Lock,
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  Pause,
  Play,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Users,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp } from '../lib/auth';
import { formatDurationHms, formatMsClock } from '../lib/i18n';
import { ErrorState, LoadingState } from '../components/StateView';

export function LiveMeetingPage() {
  const { id = '' } = useParams();
  const { notify } = useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();

  // Onay ve kayıt durumu (Toplantıyı başlat ≠ Kaydı başlat — URUN.md!)
  const [noticeShown, setNoticeShown] = useState(true);
  const [processingMode, setProcessingMode] = useState<'local' | 'external_ai' | 'manual_only'>('local');
  const [retainAudio, setRetainAudio] = useState(false);
  const [retentionDays, setRetentionDays] = useState(30);
  const [consentId, setConsentId] = useState<string | null>(null);
  const [recordingId, setRecordingId] = useState<string | null>(null);
  const [recState, setRecState] = useState<'idle' | 'recording' | 'paused'>('idle');
  const [elapsedSec, setElapsedSec] = useState(0);
  const [micDevices, setMicDevices] = useState<MediaDeviceInfo[]>([]);
  const [selectedMicId, setSelectedMicId] = useState('');
  const [micError, setMicError] = useState('');
  const [bars, setBars] = useState<number[]>(() => Array(24).fill(8));
  const [wsStatus, setWsStatus] = useState<'kapalı' | 'bağlı' | 'yeniden bağlanıyor'>('kapalı');
  const [lostChunks, setLostChunks] = useState<number[]>([]);

  // Canlı UI modları
  const [focusMode, setFocusMode] = useState(false);
  const [presentationMode, setPresentationMode] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [transcriptFilter, setTranscriptFilter] = useState('');
  const [manualText, setManualText] = useState('');
  const [manualSpeaker, setManualSpeaker] = useState('Konuşmacı 1');
  const [privateNote, setPrivateNote] = useState('');
  const [showClosing, setShowClosing] = useState(false);
  const [closingDecision, setClosingDecision] = useState('');
  const [closingTask, setClosingTask] = useState('');
  const [closingDue, setClosingDue] = useState('');
  const [uploading, setUploading] = useState(false);

  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const seqRef = useRef(0);
  const transcriptBoxRef = useRef<HTMLDivElement | null>(null);

  const { data: mtg, isLoading, error, refetch } = useQuery({
    queryKey: ['meeting', id],
    queryFn: () => api.get<any>(`/api/v1/meetings/${id}`),
    enabled: Boolean(id),
  });

  const { data: segData, refetch: refetchSegs } = useQuery({
    queryKey: ['segments', id],
    queryFn: () => api.get<{ segments: any[]; recordings: any[] }>(`/api/v1/meetings/${id}/segments`),
    enabled: Boolean(id),
    refetchInterval: recState === 'recording' ? 4000 : false,
  });

  const { data: liveAi, refetch: refetchAi } = useQuery({
    queryKey: ['live-ai', id],
    queryFn: () => api.get<any>(`/api/v1/meetings/${id}/live-assistant`),
    enabled: Boolean(id),
  });

  // Süre sayacı ve bitişe 2 dk kala kapanış ekranı
  useEffect(() => {
    if (recState !== 'recording') return;
    const t = window.setInterval(() => {
      setElapsedSec((prev) => {
        const next = prev + 1;
        const durSec = (mtg?.duration_minutes || 30) * 60;
        if (durSec > 180 && next === durSec - 120) {
          setShowClosing(true);
        }
        return next;
      });
    }, 1000);
    return () => window.clearInterval(t);
  }, [recState, mtg?.duration_minutes]);

  // Ekran kapanınca mikrofon track'lerini KESİNLİKLE kapat (MIMARI.md!)
  useEffect(() => {
    return () => {
      stopMediaTracks();
      wsRef.current?.close();
    };
  }, []);

  // Otomatik akış
  useEffect(() => {
    if (autoScroll && transcriptBoxRef.current) {
      transcriptBoxRef.current.scrollTop = transcriptBoxRef.current.scrollHeight;
    }
  }, [segData?.segments?.length, autoScroll]);

  function stopMediaTracks() {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((tr) => tr.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    setBars(Array(24).fill(8));
  }

  async function refreshMicDevices() {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const devs = await navigator.mediaDevices.enumerateDevices();
      const mics = devs.filter((d) => d.kind === 'audioinput');
      setMicDevices(mics);
      if (mics[0] && !selectedMicId) setSelectedMicId(mics[0].deviceId);
    } catch {
      // ignore
    }
  }

  async function handleStartRecording() {
    setMicError('');
    if (!noticeShown) {
      setMicError('Kayıt başlamadan önce katılımcı bilgilendirmesini onaylayın veya elle notla devam edin.');
      return;
    }

    // 1. Onay kaydı
    let cid = consentId;
    try {
      const con = await api.post<{ id: string }>(`/api/v1/meetings/${id}/consents`, {
        participant_notice_shown: noticeShown,
        processing_mode: processingMode,
        retain_audio: retainAudio,
        retention_days: retentionDays,
        consent_status: 'granted',
      });
      cid = con.id;
      setConsentId(cid);
    } catch (err) {
      setMicError(err instanceof ApiError ? err.message : 'Onay kaydedilemedi.');
      return;
    }

    // 2. Mikrofon iznini YALNIZ bu açık kullanıcı eylemiyle iste (URUN.md / MIMARI.md)
    if (!navigator.mediaDevices?.getUserMedia) {
      setMicError('Bu tarayıcı mikrofon erişimini desteklemiyor. Elle not ekleyerek veya dosya yükleyerek devam edebilirsiniz.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: selectedMicId ? { deviceId: { exact: selectedMicId } } : true,
      });
      streamRef.current = stream;
      await refreshMicDevices();

      const rec = await api.post<{ recording_id: string; ws_url: string }>(`/api/v1/meetings/${id}/recordings`, {
        consent_id: cid,
        source_type: 'live_pcm',
        sample_rate: 16000,
      });
      setRecordingId(rec.recording_id);
      setRecState('recording');

      // Gerçek ses verisinden dalga formu (DESIGN.md: "Ses dalgası gerçek ses verisinden gelsin")
      const ctx = new AudioContext({ sampleRate: 16000 });
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 64;
      source.connect(analyser);

      const freqData = new Uint8Array(analyser.frequencyBinCount);
      const draw = () => {
        if (!audioCtxRef.current || audioCtxRef.current.state === 'closed') return;
        analyser.getByteFrequencyData(freqData);
        const nextBars = Array.from({ length: 24 }, (_, idx) => Math.max(8, Math.round((freqData[idx % freqData.length] / 255) * 64)));
        setBars(nextBars);
        requestAnimationFrame(draw);
      };
      requestAnimationFrame(draw);

      // WebSocket bağlantısı + AudioWorklet mono PCM gönderimi
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(`${proto}//${window.location.host}${rec.ws_url}`);
      wsRef.current = ws;
      ws.onopen = () => setWsStatus('bağlı');
      ws.onclose = () => setWsStatus('kapalı');
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'ack' && Array.isArray(msg.missing_seqs)) {
            setLostChunks(msg.missing_seqs);
          }
        } catch {
          // ignore
        }
      };

      if (ctx.audioWorklet) {
        try {
          await ctx.audioWorklet.addModule('/pcm-worklet.js');
          const node = new AudioWorkletNode(ctx, 'mindmeet-pcm-processor');
          source.connect(node);
          node.port.onmessage = (e) => {
            if (e.data?.type === 'pcm' && ws.readyState === WebSocket.OPEN) {
              const bytes = new Uint8Array(e.data.pcm16.buffer);
              let bin = '';
              for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
              const seq = seqRef.current++;
              ws.send(
                JSON.stringify({
                  type: 'chunk',
                  seq,
                  start_ms: seq * 1000,
                  end_ms: (seq + 1) * 1000,
                  pcm_base64: btoa(bin),
                })
              );
            }
          };
        } catch {
          // AudioWorklet desteklenmiyorsa yerel medya seviye göstergesi çalışır
        }
      }

      notify('Kayıt başlatıldı. Mobil ekran kilidinde tarayıcı akışı duraklayabilir.', 'success');
    } catch {
      setMicError('Mikrofona erişemedik. Tarayıcı iznini kontrol et veya aşağıdan elle notlarla / dosya yükleyerek devam et.');
    }
  }

  async function handlePauseOrResume() {
    if (!recordingId) return;
    const nextAction = recState === 'recording' ? 'pause' : 'resume';
    try {
      await api.post(`/api/v1/recordings/${recordingId}/action`, { action: nextAction, duration_ms: elapsedSec * 1000 });
      setRecState(nextAction === 'pause' ? 'paused' : 'recording');
      notify(nextAction === 'pause' ? 'Kayıt duraklatıldı.' : 'Kayıt sürdürülüyor.', 'info');
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'İşlem başarısız.', 'error');
    }
  }

  async function handleParticipantChanged() {
    if (!recordingId) return;
    await api.post(`/api/v1/recordings/${recordingId}/action`, { action: 'participant_changed' });
    setRecState('paused');
    setConsentId(null);
    notify('Katılımcı değişikliği nedeniyle kayıt duraklatıldı. Devam etmek için onayı yeniden doğrulayın.', 'warning');
  }

  async function handleFinishRecording() {
    stopMediaTracks();
    wsRef.current?.close();
    if (recordingId) {
      await api.post(`/api/v1/recordings/${recordingId}/action`, { action: 'stop', duration_ms: elapsedSec * 1000 }).catch(() => {});
    }
    setRecState('idle');
    setShowClosing(true);
  }

  async function handleAddManualSegment(e: React.FormEvent) {
    e.preventDefault();
    if (!manualText.trim()) return;
    try {
      await api.post(`/api/v1/meetings/${id}/segments`, {
        speaker_label: manualSpeaker.trim() || 'Konuşmacı 1',
        start_ms: elapsedSec * 1000,
        end_ms: (elapsedSec + 5) * 1000,
        text: manualText.trim(),
      });
      setManualText('');
      refetchSegs();
      refetchAi();
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Satır eklenemedi.', 'error');
    }
  }

  async function handleAddBookmark() {
    await api.post(`/api/v1/meetings/${id}/bookmarks`, { at_ms: elapsedSec * 1000, label: 'Önemli an işareti' });
    notify(`Zaman damgalı işaret eklendi (${formatMsClock(elapsedSec * 1000)}).`, 'success');
  }

  async function handleAddPrivateNote(e: React.FormEvent) {
    e.preventDefault();
    if (!privateNote.trim()) return;
    await api.post(`/api/v1/meetings/${id}/notes`, { content: privateNote.trim(), is_private: true });
    setPrivateNote('');
    notify('Özel not kaydedildi (yalnız size görünür, dışa aktarılmaz).', 'success');
  }

  async function handleFileImport(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', f);
      fd.append('retain_audio', String(retainAudio));
      const res = await api.upload<any>(`/api/v1/meetings/${id}/import`, fd);
      notify(`İçe aktarıldı: ${res.filename} (${res.segment_count} satır).`, 'success');
      refetchSegs();
      refetchAi();
    } catch (err) {
      notify(err instanceof ApiError ? err.message : 'Dosya içe aktarılamadı.', 'error');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  }

  async function handleCompleteClosing(skip: boolean) {
    if (!skip) {
      if (closingDecision.trim()) {
        await api.post(`/api/v1/decisions`, { title: closingDecision.trim(), what_decided: closingDecision.trim(), meeting_id: id }).catch(() => {});
      }
      if (closingTask.trim()) {
        await api.post(`/api/v1/tasks`, { title: closingTask.trim(), due_at: closingDue ? new Date(closingDue).toISOString() : null, meeting_id: id }).catch(() => {});
      }
    }
    await api.post(`/api/v1/meetings/${id}/end`).catch(() => {});
    // Otomatik analiz başlat
    await api.post(`/api/v1/meetings/${id}/analysis-runs`, { run_inline_if_dev: true }).catch(() => {});
    qc.invalidateQueries({ queryKey: ['today'] });
    navigate(`/toplantilar/${id}/ozet`);
  }

  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState message={error instanceof ApiError ? error.message : 'Canlı toplantı açılamadı.'} onRetry={() => refetch()} />;

  const segments = (segData?.segments || []).filter(
    (s) => !transcriptFilter.trim() || s.text.toLowerCase().includes(transcriptFilter.toLowerCase()) || s.speaker_label.toLowerCase().includes(transcriptFilter.toLowerCase())
  );

  // Gece mavisi (#0B1326) odak ekranı — ana menü gizli (DESIGN.md & MindMeet_Tasarim.pdf Sayfa 2 Ekran 02)
  return (
    <div className="min-h-[100dvh] flex flex-col" style={{ backgroundColor: '#0B1326', color: '#F4F7FF' }}>
      {/* Üst sabit durum çubuğu — kayıt işareti ve süre HER ZAMAN görünür */}
      <header className="h-[64px] px-4 md:px-6 border-b flex items-center justify-between gap-3 sticky top-0 z-30" style={{ backgroundColor: '#0B1326', borderColor: '#2C3C59' }}>
        <div className="flex items-center gap-3 min-w-0">
          <Link to={`/toplantilar/${id}/hazirlik`} className="min-w-[44px] min-h-[44px] inline-flex items-center justify-center rounded-[10px] border no-underline" style={{ borderColor: '#2C3C59', color: '#F4F7FF' }} aria-label="Hazırlığa dön">
            <ArrowLeft className="w-5 h-5" />
          </Link>
          <div className="min-w-0">
            <div className="text-[11px] font-bold tracking-wider uppercase" style={{ color: '#9DBAFF' }}>
              02 · CANLI TOPLANTI
            </div>
            <div className="font-bold text-[16px] truncate">{mtg?.title}</div>
          </div>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          <span
            role="status"
            aria-live="polite"
            className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-[13px] font-semibold mm-mono"
            style={{
              backgroundColor: recState === 'recording' ? '#3A1621' : '#1B3260',
              color: recState === 'recording' ? '#FF9BA8' : '#9DBAFF',
            }}
          >
            <span className={`w-2.5 h-2.5 rounded-full ${recState === 'recording' ? 'animate-pulse' : ''}`} style={{ backgroundColor: recState === 'recording' ? '#FF6B7F' : '#9DBAFF' }} />
            {recState === 'recording' ? 'Kayıt sürüyor' : recState === 'paused' ? 'Duraklatıldı' : 'Hazır'} · {formatDurationHms(elapsedSec)}
          </span>

          <button
            type="button"
            onClick={() => setPresentationMode((v) => !v)}
            className="min-h-[40px] px-3 rounded-[10px] border text-[13px] font-medium inline-flex items-center gap-1.5 bg-transparent"
            style={{ borderColor: '#2C3C59', color: '#F4F7FF' }}
            aria-pressed={presentationMode}
          >
            {presentationMode ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
            <span className="hidden sm:inline">{presentationMode ? 'Sunum modu açık' : 'Sunum modu'}</span>
          </button>

          <button
            type="button"
            onClick={() => setFocusMode((v) => !v)}
            className="min-w-[40px] min-h-[40px] inline-flex items-center justify-center rounded-[10px] border bg-transparent"
            style={{ borderColor: '#2C3C59', color: '#F4F7FF' }}
            aria-label={focusMode ? 'Odak modundan çık' : 'Odak modu'}
          >
            {focusMode ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>
        </div>
      </header>

      <main className="flex-1 w-full max-w-[1360px] mx-auto px-4 md:px-6 py-5 grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Ana kayıt ve canlı metin sütunu */}
        <div className={`${focusMode ? 'lg:col-span-12' : 'lg:col-span-8'} space-y-5`}>
          {/* Kayıt öncesi onay ve mikrofon kapsamı paneli */}
          {recState === 'idle' && (
            <section className="rounded-[16px] p-5 border space-y-4" style={{ backgroundColor: '#131F36', borderColor: '#2C3C59' }}>
              <div className="flex items-start gap-3">
                <ShieldAlert className="w-5 h-5 mt-0.5 shrink-0" style={{ color: '#FFD089' }} aria-hidden="true" />
                <div>
                  <h2 className="text-[17px] text-[#F4F7FF]">Kayıt öncesi katılımcı onayı ve ses kapsamı</h2>
                  <p className="text-[13px] m-0 mt-1" style={{ color: '#B7C5DC' }}>
                    Tarayıcı yalnızca bu cihazdaki seçili mikrofonu yakalar; uzaktaki tüm katılımcıların sesi otomatik alınmaz.
                    İzin verilmezse elle not ekleyerek veya SRT/WAV yükleyerek tüm akışı sürdürebilirsiniz.
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-[14px]">
                <label className="flex items-center gap-2.5 p-3 rounded-[10px] border cursor-pointer" style={{ borderColor: '#2C3C59' }}>
                  <input type="checkbox" checked={noticeShown} onChange={(e) => setNoticeShown(e.target.checked)} className="!w-5 !h-5 !min-h-0" />
                  <span>Katılımcılar bilgilendirildi</span>
                </label>

                <div>
                  <label htmlFor="live-mode" className="block text-[12px] mb-1" style={{ color: '#B7C5DC' }}>
                    İşleme tercihi
                  </label>
                  <select id="live-mode" value={processingMode} onChange={(e) => setProcessingMode(e.target.value as any)} style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }}>
                    <option value="local">Yerel işleme (varsayılan)</option>
                    <option value="manual_only">Yalnız elle not</option>
                    <option value="external_ai">Dış AI (izinli sunucu gerekir)</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="live-ret" className="block text-[12px] mb-1" style={{ color: '#B7C5DC' }}>
                    Ham ses saklama
                  </label>
                  <select
                    id="live-ret"
                    value={retainAudio ? String(retentionDays) : '0'}
                    onChange={(e) => {
                      const v = Number(e.target.value);
                      setRetainAudio(v > 0);
                      if (v > 0) setRetentionDays(v);
                    }}
                    style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }}
                  >
                    <option value="0">Saklama (varsayılan)</option>
                    <option value="30">30 gün sakla</option>
                    <option value="90">90 gün sakla</option>
                  </select>
                </div>
              </div>

              {micDevices.length > 0 && (
                <div>
                  <label htmlFor="live-mic" className="block text-[12px] mb-1" style={{ color: '#B7C5DC' }}>
                    Seçili mikrofon
                  </label>
                  <select id="live-mic" value={selectedMicId} onChange={(e) => setSelectedMicId(e.target.value)} style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }}>
                    {micDevices.map((d, idx) => (
                      <option key={d.deviceId || idx} value={d.deviceId}>
                        {d.label || `Mikrofon ${idx + 1}`}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {micError && (
                <div role="alert" className="p-3 rounded-[10px] text-[14px]" style={{ backgroundColor: '#3A1621', color: '#FF9BA8' }}>
                  {micError}
                </div>
              )}

              <div className="flex flex-wrap gap-3">
                <button type="button" onClick={handleStartRecording} className="mm-btn-primary">
                  <Mic className="w-4 h-4" aria-hidden="true" />
                  Kaydı başlat
                </button>
                <label className="mm-btn-secondary cursor-pointer !bg-transparent !text-[#F4F7FF]" style={{ borderColor: '#43577A' }}>
                  <FileUp className="w-4 h-4" aria-hidden="true" />
                  {uploading ? 'İçe aktarılıyor...' : 'Ses / SRT / VTT / TXT yükle'}
                  <input type="file" accept=".srt,.vtt,.txt,.wav,.mp3,.m4a,.webm" onChange={handleFileImport} className="sr-only" />
                </label>
                <button type="button" onClick={() => setShowClosing(true)} className="mm-btn-secondary !bg-transparent !text-[#F4F7FF]" style={{ borderColor: '#43577A' }}>
                  Kapanış ve özet ekranına geç
                </button>
              </div>
            </section>
          )}

          {/* Gerçek ses dalgası ve kayıt kontrol çubuğu */}
          <section className="rounded-[16px] p-5 border text-center space-y-4" style={{ backgroundColor: '#131F36', borderColor: '#2C3C59' }}>
            <div className="mm-mono text-[38px] md:text-[44px] font-bold tracking-tight">{formatDurationHms(elapsedSec)}</div>
            <div className="h-[68px] flex items-center justify-center gap-1.5" aria-hidden="true">
              {bars.map((h, i) => (
                <span
                  key={i}
                  className="w-1.5 rounded-full transition-all duration-100"
                  style={{ height: `${h}px`, backgroundColor: recState === 'recording' ? '#5A8BFF' : '#2C3C59' }}
                />
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-center gap-3 text-[12px]" style={{ color: '#B7C5DC' }}>
              <span>Akış: {wsStatus}</span>
              {lostChunks.length > 0 && <span style={{ color: '#FFD089' }}>Eksik paket aralığı: {lostChunks.join(', ')}</span>}
            </div>
            <div className="flex flex-wrap items-center justify-center gap-3">
              {recState !== 'idle' && (
                <>
                  <button type="button" onClick={handlePauseOrResume} className="mm-btn-secondary !bg-[#1B3260] !text-[#F4F7FF] !border-[#43577A]">
                    {recState === 'recording' ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                    {recState === 'recording' ? 'Duraklat' : 'Devam ettir'}
                  </button>
                  <button type="button" onClick={handleParticipantChanged} className="mm-btn-secondary !bg-transparent !text-[#FFD089] !border-[#43577A]">
                    <Users className="w-4 h-4" />
                    Katılımcı değişti
                  </button>
                </>
              )}
              <button type="button" onClick={handleAddBookmark} className="mm-btn-secondary !bg-transparent !text-[#F4F7FF] !border-[#43577A]">
                <Bookmark className="w-4 h-4" />
                İşaret ekle
              </button>
              <button type="button" onClick={handleFinishRecording} className="mm-btn-danger">
                <Square className="w-4 h-4" />
                Kaydı bitir
              </button>
            </div>
          </section>

          {/* Canlı metin akışı + arama + elle satır ekleme (mikrofon reddi kurtarma!) */}
          <section className="rounded-[16px] p-5 border space-y-4" style={{ backgroundColor: '#131F36', borderColor: '#2C3C59' }}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[17px] text-[#F4F7FF]">Konuşma akışı</h2>
              <div className="flex items-center gap-2">
                {!autoScroll && (
                  <button type="button" onClick={() => setAutoScroll(true)} className="mm-btn-primary !min-h-[36px] !py-1 !px-3 !text-[13px]">
                    Canlıya dön
                  </button>
                )}
                <div className="relative">
                  <Search className="w-4 h-4 absolute left-2.5 top-1/2 -translate-y-1/2" style={{ color: '#B7C5DC' }} />
                  <input
                    type="search"
                    aria-label="Metin içinde ara"
                    value={transcriptFilter}
                    onChange={(e) => setTranscriptFilter(e.target.value)}
                    placeholder="Metinde ara..."
                    className="!min-h-[36px] !py-1 !pl-8 !w-[180px] !bg-[#0B1326] !text-[#F4F7FF] !border-[#43577A]"
                  />
                </div>
              </div>
            </div>

            <div
              ref={transcriptBoxRef}
              onScroll={(e) => {
                const el = e.currentTarget;
                const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 30;
                setAutoScroll(atBottom);
              }}
              className="max-h-[300px] overflow-y-auto space-y-2.5 pr-1"
            >
              {segments.length === 0 ? (
                <p className="text-[14px] m-0" style={{ color: '#B7C5DC' }}>
                  Henüz konuşma satırı yok. Aşağıdan elle not/konuşma satırı girebilir veya SRT/ses dosyası yükleyebilirsiniz.
                </p>
              ) : (
                segments.map((s) => (
                  <div key={s.id} className="p-3.5 rounded-[12px]" style={{ backgroundColor: '#1B2B4B' }}>
                    <div className="flex items-center justify-between text-[12px] mb-1" style={{ color: '#9DBAFF' }}>
                      <button
                        type="button"
                        onClick={async () => {
                          const nextName = window.prompt('Konuşmacı etiketini düzelt (ör. Selin):', s.speaker_label);
                          if (nextName && nextName.trim()) {
                            await api.patch(`/api/v1/segments/${s.id}`, { speaker_label: nextName.trim() });
                            refetchSegs();
                          }
                        }}
                        className="bg-transparent border-0 p-0 font-semibold text-[#9DBAFF] underline"
                      >
                        {s.speaker_label}
                      </button>
                      <span className="mm-mono">{formatMsClock(s.start_ms)}</span>
                    </div>
                    <div className="text-[15px] text-[#F4F7FF]">“{s.text}”</div>
                  </div>
                ))
              )}
            </div>

            <form onSubmit={handleAddManualSegment} className="grid grid-cols-1 sm:grid-cols-12 gap-2 pt-2 border-t" style={{ borderColor: '#2C3C59' }}>
              <input
                aria-label="Konuşmacı"
                value={manualSpeaker}
                onChange={(e) => setManualSpeaker(e.target.value)}
                className="sm:col-span-3 !bg-[#0B1326] !text-[#F4F7FF] !border-[#43577A]"
              />
              <input
                aria-label="Konuşma veya canlı not metni"
                value={manualText}
                onChange={(e) => setManualText(e.target.value)}
                placeholder="Konuşma satırı yaz (örn. Selin revize teklifi gönderecek.)"
                className="sm:col-span-7 !bg-[#0B1326] !text-[#F4F7FF] !border-[#43577A]"
              />
              <button type="submit" className="sm:col-span-2 mm-btn-primary">
                Ekle
              </button>
            </form>
          </section>
        </div>

        {/* Sağ 4/12: Özel Asistana Sor paneli + Kişisel Özel Not (sunum modunda gizli!) */}
        {!focusMode && (
          <div className="lg:col-span-4 space-y-5">
            <section className="rounded-[16px] p-5 border space-y-3" style={{ backgroundColor: '#131F36', borderColor: '#2C3C59' }}>
              <div className="flex items-center justify-between">
                <h2 className="text-[17px] text-[#F4F7FF] flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-[#9DBAFF]" />
                  Asistana sor (özel)
                </h2>
                <button type="button" onClick={() => refetchAi()} className="text-[12px] bg-transparent border-0 text-[#9DBAFF] underline">
                  Yenile
                </button>
              </div>

              {presentationMode ? (
                <div className="p-4 rounded-[12px] text-[13px] flex items-center gap-2" style={{ backgroundColor: '#1B3260', color: '#B7C5DC' }}>
                  <EyeOff className="w-4 h-4 shrink-0" />
                  Sunum modu aktif: Hassas asistan önerileri ve özel notlar gizlendi.
                </div>
              ) : (
                <div className="space-y-3">
                  {(liveAi?.missing_info_prompts || []).map((mp: any, idx: number) => (
                    <div key={idx} className="p-3.5 rounded-[12px]" style={{ backgroundColor: '#1B3260' }}>
                      <div className="text-[12px] font-bold text-[#9DBAFF] mb-1">{mp.title}</div>
                      <div className="text-[14px] text-[#F4F7FF]">{mp.prompt}</div>
                    </div>
                  ))}
                  {(liveAi?.open_questions || []).length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-[12px] font-semibold uppercase" style={{ color: '#B7C5DC' }}>
                        Önceki açık sorular
                      </div>
                      {liveAi.open_questions.map((oq: any) => (
                        <div key={oq.id} className="p-2.5 rounded-[10px] text-[13px]" style={{ backgroundColor: '#0B1326' }}>
                          {oq.text}
                        </div>
                      ))}
                    </div>
                  )}
                  {(liveAi?.detected_candidates || []).length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-[12px] font-semibold uppercase" style={{ color: '#B7C5DC' }}>
                        Yakalanan taslaklar (onay gerektirir)
                      </div>
                      {liveAi.detected_candidates.slice(0, 4).map((cand: any, i: number) => (
                        <div key={i} className="p-2.5 rounded-[10px] text-[13px] border" style={{ borderColor: '#2C3C59' }}>
                          <span className="text-[11px] uppercase font-bold text-[#9DBAFF] mr-1.5">[{cand.kind}]</span>
                          {cand.text}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

            {!presentationMode && (
              <section className="rounded-[16px] p-5 border space-y-3" style={{ backgroundColor: '#131F36', borderColor: '#2C3C59' }}>
                <h2 className="text-[16px] text-[#F4F7FF] flex items-center gap-2">
                  <Lock className="w-4 h-4 text-[#9DBAFF]" />
                  Özel not (yalnız size görünür)
                </h2>
                <form onSubmit={handleAddPrivateNote} className="space-y-2.5">
                  <textarea
                    rows={3}
                    value={privateNote}
                    onChange={(e) => setPrivateNote(e.target.value)}
                    placeholder="Kişisel notunuz (dışa aktarmaya ve ekip özetine girmez)..."
                    style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }}
                  />
                  <button type="submit" className="mm-btn-secondary w-full !bg-[#1B3260] !text-[#F4F7FF] !border-[#43577A]">
                    Özel notu kaydet
                  </button>
                </form>
              </section>
            )}
          </div>
        )}
      </main>

      {/* Toplantı bitimi kısa kapanış ekranı ("Karar neydi? Kim yapacak? Hangi tarihe kadar?" — tamamen atlanabilir!) */}
      {showClosing && (
        <div className="fixed inset-0 z-50 bg-black/65 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="Toplantı kapanışı">
          <div className="w-full max-w-[500px] rounded-[16px] p-6 border space-y-4" style={{ backgroundColor: '#131F36', borderColor: '#43577A' }}>
            <h2 className="text-[20px] text-[#F4F7FF]">Kısa kapanış</h2>
            <p className="text-[13px] m-0" style={{ color: '#B7C5DC' }}>
              Belirsiz alanları boş bırakabilir veya tamamını atlayıp özet inceleme ekranına geçebilirsiniz.
            </p>
            <div className="space-y-3">
              <div>
                <label htmlFor="cl-dec" className="block text-[13px] mb-1 text-[#B7C5DC]">
                  Karar neydi?
                </label>
                <input id="cl-dec" value={closingDecision} onChange={(e) => setClosingDecision(e.target.value)} placeholder="Kesinleşen karar (isteğe bağlı)" style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }} />
              </div>
              <div>
                <label htmlFor="cl-task" className="block text-[13px] mb-1 text-[#B7C5DC]">
                  Kim neyi yapacak?
                </label>
                <input id="cl-task" value={closingTask} onChange={(e) => setClosingTask(e.target.value)} placeholder="Görev açıklaması (isteğe bağlı)" style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }} />
              </div>
              <div>
                <label htmlFor="cl-due" className="block text-[13px] mb-1 text-[#B7C5DC]">
                  Hangi tarihe kadar?
                </label>
                <input id="cl-due" type="date" value={closingDue} onChange={(e) => setClosingDue(e.target.value)} style={{ backgroundColor: '#0B1326', color: '#F4F7FF', borderColor: '#43577A' }} />
              </div>
            </div>
            <div className="flex flex-wrap justify-end gap-2.5 pt-2">
              <button type="button" onClick={() => handleCompleteClosing(true)} className="mm-btn-secondary !bg-transparent !text-[#F4F7FF] !border-[#43577A]">
                Tamamını atla
              </button>
              <button type="button" onClick={() => handleCompleteClosing(false)} className="mm-btn-primary">
                Kaydet ve özeti aç
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
