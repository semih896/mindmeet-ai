import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { BrandMark } from '../components/BrandMark';
import { LcdPreview } from '../components/LcdPreview';
import { formatDurationHms, formatMsClock, toTrUpper } from '../lib/i18n';

describe('MindMeet AI tasarım ve bileşen testleri', () => {
  it('BrandMark MindMeet ve AI ibaresini üretir', () => {
    render(<BrandMark />);
    expect(screen.getByText('MindMeet')).toBeInTheDocument();
    expect(screen.getByText('AI')).toBeInTheDocument();
  });

  it('LcdPreview 16 karakter sınırını ve erişilebilir etiketi korur', () => {
    render(<LcdPreview line1="Tedarik gorusmesi cok uzun baslik" line2="15 dk kaldi" greenOn />);
    expect(screen.getByRole('img', { name: /Tedarik gorusmes/i })).toBeInTheDocument();
  });

  it('Türkçe büyük harf dönüşümü (tr-TR) ve zaman biçimleri doğru çalışır', () => {
    expect(toTrUpper('istanbul ışığı')).toBe('İSTANBUL IŞIĞI');
    expect(formatMsClock(74000)).toBe('01:14');
    expect(formatDurationHms(105)).toBe('00:01:45');
  });
});
