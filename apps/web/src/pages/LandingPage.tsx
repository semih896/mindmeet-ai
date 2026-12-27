import { useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { ArrowRight, CheckCircle2, Clock, Cpu, ShieldCheck, Sparkles } from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useApp, type AuthState } from '../lib/auth';
import { BrandMark } from '../components/BrandMark';
import { LcdPreview } from '../components/LcdPreview';

export function LandingPage() {
  const { auth, applyAuth, notify } = useApp();
  const navigate = useNavigate();
  const [demoLoading, setDemoLoading] = useState(false);
  const [demoError, setDemoError] = useState('');

  if (auth) {
    return <Navigate to="/bugun" replace />;
  }

  async function handleDemoEnter() {
    setDemoLoading(true);
    setDemoError('');
    try {
      const data = await api.post<AuthState>('/api/v1/auth/demo/enter');
      applyAuth(data);
      notify('İzole örnek alana giriş yapıldı (Sınır Tanımazlar).', 'info');
      navigate('/bugun');
    } catch (err) {
      setDemoError(err instanceof ApiError ? err.message : 'Örnek alan açılamadı.');
    } finally {
      setDemoLoading(false);
    }
  }

  return (
    <div className="min-h-[100dvh] flex flex-col" style={{ backgroundColor: 'var(--mm-page)' }}>
      <header
        className="h-[64px] border-b px-4 md:px-8 flex items-center justify-between"
        style={{ backgroundColor: 'var(--mm-surface)', borderColor: 'var(--mm-border)' }}
      >
        <BrandMark />
        <div className="flex items-center gap-2.5">
          <Link to="/giris" className="mm-btn-secondary">
            Giriş yap
          </Link>
          <button type="button" onClick={handleDemoEnter} disabled={demoLoading} className="mm-btn-primary">
            {demoLoading ? 'Açılıyor...' : 'Örneği dene'}
          </button>
        </div>
      </header>

      <main className="flex-1 w-full max-w-[1200px] mx-auto px-4 md:px-8 py-8 md:py-12 space-y-8">
        {/* İlk bakışta ürün vaadi ve gerçek ürün önizlemesi */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          <div className="lg:col-span-6 space-y-5 pt-2">
            <span className="mm-badge mm-badge-accent">MindMeet AI • Sınır Tanımazlar</span>
            <h1>Geçen sefer neye karar verdik, kim neyi üstlendi, bugün neyi sormalıyım?</h1>
            <p className="text-[16px] leading-6 m-0" style={{ color: 'var(--mm-text-muted)' }}>
              Üç sorunun cevabını tek 60 saniyelik hazırlık ekranında ve her bilginin dayandığı gerçek konuşma alıntısıyla
              görün. Masaüstündeki Deneyap Kart toplantı saatiyle takvimi fiziksel olarak takip edin.
            </p>
            {demoError && (
              <div
                role="alert"
                className="p-3 rounded-[10px] text-[14px] border"
                style={{ backgroundColor: 'var(--mm-danger-bg)', color: 'var(--mm-danger)', borderColor: 'var(--mm-danger)' }}
              >
                {demoError}
              </div>
            )}
            <div className="flex flex-wrap gap-3">
              <button type="button" onClick={handleDemoEnter} disabled={demoLoading} className="mm-btn-primary">
                Örneği dene
                <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </button>
              <Link to="/kayit" className="mm-btn-secondary">
                Hesap oluştur
              </Link>
              <Link to="/giris" className="mm-btn-secondary">
                Giriş yap
              </Link>
            </div>
            <p className="text-[13px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
              Örnek alan izole ve kurgusal (Atlas Teknik) verilerle çalışır; gerçek e-posta gönderimi ve fiziksel cihaz çıkışı kapalıdır.
            </p>
          </div>

          {/* Gerçek çalışma ekranı önizleme kartı */}
          <div className="lg:col-span-6 space-y-4">
            <div
              className="mm-card p-5 border-t-[3px]"
              style={{ borderTopColor: 'var(--mm-primary-btn)' }}
            >
              <div className="flex items-center justify-between gap-2 mb-2">
                <span className="text-[12px] font-bold tracking-wider uppercase" style={{ color: 'var(--mm-accent)' }}>
                  SIRADAKİ TOPLANTI
                </span>
                <span className="mm-badge mm-badge-accent mm-tabular">15 dk kaldı</span>
              </div>
              <h2 className="text-[20px]">Atlas Teknik · Tedarik görüşmesi</h2>
              <p className="text-[14px] mt-1 mb-4 flex items-center gap-2 mm-tabular" style={{ color: 'var(--mm-text-muted)' }}>
                <Clock className="w-4 h-4" aria-hidden="true" />
                10.00 – 10.30 · Çevrim içi · 4 katılımcı
              </p>
              <div
                className="p-3.5 rounded-[12px] text-[14px] flex items-start gap-3"
                style={{ backgroundColor: 'var(--mm-selected)' }}
              >
                <Sparkles className="w-4 h-4 mt-1 shrink-0" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
                <div>
                  <div className="font-semibold">Teslim süresi hâlâ açık</div>
                  <div className="mt-0.5" style={{ color: 'var(--mm-text-muted)' }}>
                    Onaylanan süre 30 gün (14 Ara · 00:34). Son teklifte 45 gün önerildi, henüz onay yok.
                  </div>
                </div>
              </div>
            </div>
            <div className="mm-card p-4">
              <div className="flex items-center justify-between mb-2.5">
                <span className="text-[14px] font-semibold flex items-center gap-2">
                  <Cpu className="w-4 h-4" style={{ color: 'var(--mm-accent)' }} aria-hidden="true" />
                  Deneyap Masa Saati Önizlemesi
                </span>
                <span className="mm-badge mm-badge-success">Örnek</span>
              </div>
              <LcdPreview line1="Tedarik" line2="15 dk kaldi" greenOn compact />
            </div>
          </div>
        </section>

        {/* Üç adımlık akış */}
        <section aria-labelledby="uc-adim-baslik" className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <h2 id="uc-adim-baslik" className="sr-only">
            Üç adımlık çalışma akışı
          </h2>
          {[
            {
              step: '01 / GÖRÜŞMEDEN ÖNCE',
              title: '60 saniyelik kaynaklı brifing',
              body: 'Önceki onaylı kararları, henüz onaylanmamış teklif farklarını ve cevapsız soruları tek ekranda görün.',
            },
            {
              step: '02 / CANLI TOPLANTI',
              title: 'Onaylı kayıt ve odak ekranı',
              body: 'Katılımcı bilgilendirmesi olmadan kayıt başlamaz. Mikrofon izni yoksa elle not ve SRT/WAV içe aktarımı tam çalışır.',
            },
            {
              step: '03 / GÖRÜŞMEDEN SONRA',
              title: 'Taslak inceleme ve atomik onay',
              body: 'Yapay zekâ önerileri asla kendiliğinden kesin karara dönüşmez. Kaynak alıntıyı açıp düzeltin ve onaylayın.',
            },
          ].map((c) => (
            <div key={c.step} className="mm-card p-5 space-y-2">
              <div className="text-[12px] font-bold tracking-wider" style={{ color: 'var(--mm-accent)' }}>
                {c.step}
              </div>
              <h3 className="text-[17px]">{c.title}</h3>
              <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
                {c.body}
              </p>
            </div>
          ))}
        </section>

        {/* Veri işleme şeffaflığı */}
        <section className="mm-card p-5 flex flex-col md:flex-row items-start gap-4">
          <div
            className="w-10 h-10 rounded-[10px] flex items-center justify-center shrink-0"
            style={{ backgroundColor: 'var(--mm-selected)', color: 'var(--mm-accent)' }}
          >
            <ShieldCheck className="w-5 h-5" aria-hidden="true" />
          </div>
          <div className="space-y-1.5">
            <h2 className="text-[17px]">Veri işleme, gizlilik ve yetki sınırları</h2>
            <p className="text-[14px] m-0" style={{ color: 'var(--mm-text-muted)' }}>
              Ham ses kayıtları varsayılan olarak kalıcı saklanmaz. Dış AI sağlayıcıları açık izin olmadan kullanılmaz.
              Özel notlar yalnız yazara aittir ve dışa aktarmaya girmez. İK mülakatları genel arama ve masa saatinden tamamen ayrıdır.
              Kurumsal mevzuat uyumu için kendi hukuk biriminizin değerlendirmesi gerekir.
            </p>
            <div className="flex flex-wrap gap-4 pt-1 text-[13px] font-medium" style={{ color: 'var(--mm-success)' }}>
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" aria-hidden="true" /> Zorunlu PostgreSQL RLS izolasyonu
              </span>
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" aria-hidden="true" /> Kanıtsız AI iddiası engelli
              </span>
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" aria-hidden="true" /> Kartta şirket sırrı tutulmaz
              </span>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
