/* 16x2 I2C LCD + Yeşil/Kırmızı LED fiziksel masa saati önizleme bileşeni (MindMeet_Tasarim.pdf Sayfa 1 & 3) */
export function LcdPreview({
  line1,
  line2,
  greenOn = false,
  greenBlink = false,
  redOn = false,
  redBlink = false,
  compact = false,
}: {
  line1: string;
  line2: string;
  greenOn?: boolean;
  greenBlink?: boolean;
  redOn?: boolean;
  redBlink?: boolean;
  compact?: boolean;
}) {
  const safe1 = (line1 || 'Bugun').slice(0, 16);
  const safe2 = (line2 || 'Plan yok').slice(0, 16);

  return (
    <div
      role="img"
      aria-label={`LCD ekranı: ${safe1} / ${safe2}`}
      className={`rounded-[12px] flex items-center justify-between gap-4 border ${compact ? 'px-4 py-3.5' : 'px-5 py-4'}`}
      style={{
        backgroundColor: 'var(--mm-lcd-bg)',
        borderColor: '#1E2D4B',
      }}
    >
      <div className="min-w-0">
        <div
          className={`mm-mono font-semibold tracking-wide truncate ${compact ? 'text-[16px] leading-6' : 'text-[19px] leading-7'}`}
          style={{ color: 'var(--mm-lcd-text)' }}
        >
          {safe1}
        </div>
        <div
          className={`mm-mono font-medium tracking-wide truncate mt-0.5 ${compact ? 'text-[15px] leading-6' : 'text-[18px] leading-7'}`}
          style={{ color: '#AFC8F5' }}
        >
          {safe2}
        </div>
      </div>
      <div className="flex flex-col gap-2.5 shrink-0" aria-hidden="true">
        <span
          className={`w-2.5 h-2.5 rounded-full ${greenBlink ? 'animate-pulse' : ''}`}
          style={{
            backgroundColor: greenOn || greenBlink ? '#3BD69E' : '#334466',
          }}
        />
        <span
          className={`w-2.5 h-2.5 rounded-full ${redBlink ? 'animate-pulse' : ''}`}
          style={{
            backgroundColor: redOn || redBlink ? '#F2556D' : '#334466',
          }}
        />
      </div>
    </div>
  );
}
