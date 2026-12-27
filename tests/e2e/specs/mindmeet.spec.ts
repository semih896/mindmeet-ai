import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import fs from 'node:fs';
import path from 'node:path';

const SHOTS_DIR = path.resolve(process.cwd(), '../../docs/screenshots');
fs.mkdirSync(SHOTS_DIR, { recursive: true });

test.describe('MindMeet AI Uçtan Uca, Erişilebilirlik (axe) ve Duyarlı Tasarım Testleri', () => {
  test('1. Ana sayfa, izole örnek alan girişi, tüm kritik ekranlar, ekran görüntüleri ve axe denetimi', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');

    await expect(page.getByText('MindMeet', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: /Örneği dene/i }).first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, '01-landing-1440.png'), fullPage: true });

    // Axe WCAG 2.1/2.2 AA denetimi — Landing
    const axeLanding = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
    const seriousLanding = axeLanding.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious');
    expect(seriousLanding, JSON.stringify(seriousLanding, null, 2)).toEqual([]);

    // İzole örnek alana giriş ("Örneği dene")
    await page.getByRole('button', { name: /Örneği dene/i }).first().click();
    await page.waitForURL('**/bugun');
    await expect(page.getByRole('heading', { name: 'Bugün' })).toBeVisible();
    await expect(page.getByText(/Atlas Teknik/i).first()).toBeVisible();
    await expect(page.getByText(/Masa saati/i).first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, '02-bugun-1440.png'), fullPage: true });

    // Sayfa yenileme kalıcılık testi (KABUL.md Aşama 1)
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Bugün' })).toBeVisible();

    // Axe denetimi — /bugun
    const axeBugun = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
    const seriousBugun = axeBugun.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious');
    expect(seriousBugun, JSON.stringify(seriousBugun, null, 2)).toEqual([]);

    // Ctrl+K klavye arama paleti testi
    await page.keyboard.press('Control+k');
    await expect(page.getByPlaceholder(/Toplantı, karar, kişi ara/i)).toBeVisible();
    await page.keyboard.press('Escape');

    // Hazırlığı aç -> 30 gün onaylı vs 45 gün teklif farkı görünmeli!
    await page.getByRole('link', { name: /Hazırlığı aç/i }).click();
    await page.waitForURL('**/hazirlik');
    await expect(page.getByText(/30 gün/i).first()).toBeVisible();
    await expect(page.getByText(/45 gün/i).first()).toBeVisible();
    await expect(page.getByText(/Nakliye/i).first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, '03-hazirlik-1440.png'), fullPage: true });

    // Canlı toplantı gece mavisi odak ekranı (ana menü gizli olmalı!)
    const prepUrl = page.url();
    const liveUrl = prepUrl.replace('/hazirlik', '/canli');
    await page.goto(liveUrl);
    await expect(page.getByText(/CANLI TOPLANTI/i)).toBeVisible();
    await expect(page.getByRole('button', { name: /Kaydı başlat/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, '04-canli-1440.png'), fullPage: true });

    // Kurumsal hafıza: "İlk sipariş kaç adetti?" -> 500 + alıntı; "Garanti kaç yıl?" -> bulamadım!
    await page.goto('/hafiza');
    await page.getByRole('button', { name: 'İlk sipariş kaç adetti?' }).click();
    await expect(page.getByText(/500 adet/i).first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, '05-hafiza-1440.png'), fullPage: true });

    await page.getByRole('button', { name: 'Garanti kaç yıl?' }).click();
    await expect(page.getByText(/Erişebildiğim kayıtlarda bulamadım/i)).toBeVisible();

    // Masa saati (/cihazlar) ekranı ve hızlandırılmış simülatör
    await page.goto('/cihazlar');
    await expect(page.getByText(/LCD önizlemesi/i)).toBeVisible();
    await expect(page.getByText(/Kartın yanıtı, alarmı duyduğunu doğrulamaz/i)).toBeVisible();
    await expect(page.getByText(/Simülasyon \(izole\)/i)).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, '06-cihazlar-1440.png'), fullPage: true });

    // Teklif karşılaştırma, İK, Raporlar, Takvim, Görevler, Kararlar, Kurumlar, Bildirimler, Ayarlar — boş rota YOK!
    for (const [route, expectedHeading] of [
      ['/takvim', 'Takvim'],
      ['/toplantilar', 'Toplantılar'],
      ['/gorevler', 'Görevler'],
      ['/kararlar', 'Kararlar'],
      ['/kurumlar', 'Kurumlar'],
      ['/karsilastir', 'Teklif ve seçenek karşılaştırma'],
      ['/mulakatlar', 'Mülakatlar'],
      ['/raporlar', 'Raporlar'],
      ['/bildirimler', 'Bildirimler'],
      ['/ayarlar', 'Ayarlar ve kişiselleştirme'],
    ] as const) {
      await page.goto(route);
      await expect(page.getByRole('heading', { name: new RegExp(expectedHeading, 'i') }).first()).toBeVisible();
    }
  });

  test('2. Mobil (320, 390, 430), Tablet (768) ve Masaüstü (1024, 1440) yatay taşma = 0 ve mobil ekran görüntüsü', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: /Örneği dene/i }).first().click();
    await page.waitForURL('**/bugun');

    const viewports = [
      { width: 320, height: 640 },
      { width: 390, height: 844 },
      { width: 430, height: 932 },
      { width: 768, height: 1024 },
      { width: 1024, height: 768 },
      { width: 1440, height: 900 },
    ];

    for (const vp of viewports) {
      await page.setViewportSize(vp);
      await page.goto('/bugun');
      await expect(page.getByRole('heading', { name: 'Bugün' })).toBeVisible();

      // Yatay taşma kontrolü (scrollWidth <= clientWidth + 1px)
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `Yatay taşma tespit edildi @ ${vp.width}px: +${overflow}px`).toBeLessThanOrEqual(1);

      if (vp.width === 390) {
        // Mobil alt gezinme çubuğunda 5 sekme: Bugün, Takvim, Asistan, İşler, Diğer
        const mobileNav = page.getByRole('navigation', { name: 'Mobil alt menü' });
        await expect(mobileNav).toBeVisible();
        await expect(mobileNav.getByText('Bugün')).toBeVisible();
        await expect(mobileNav.getByText('Takvim')).toBeVisible();
        await expect(mobileNav.getByText('Asistan')).toBeVisible();
        await expect(mobileNav.getByText('İşler')).toBeVisible();
        await expect(mobileNav.getByText('Diğer')).toBeVisible();
        await page.screenshot({ path: path.join(SHOTS_DIR, '07-bugun-mobile-390.png'), fullPage: true });
      }
    }
  });

  test('3. Yeni hesap kaydı, toplantı planlama, canlı not ekleme, AI analizi ve görev onayı tam dikey akışı', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto('/kayit');
    const uniqueEmail = `e2e.${Date.now()}@test.example`;
    await page.getByLabel('Ad Soyad').fill('Deniz Yılmaz');
    await page.getByLabel('E-posta').fill(uniqueEmail);
    await page.getByLabel(/Parola/i).fill('GucluParola2026!');
    await page.getByLabel('Çalışma alanı adı').fill('E2E Test Ekibi');
    await page.getByRole('button', { name: /Kayıt ol ve devam et/i }).click();

    await page.waitForURL('**/kurulum');
    await page.getByRole('button', { name: /Şimdi atla/i }).click();
    await page.waitForURL('**/bugun');

    // Boş gün iki eylemi: Toplantı planla & Notları içe aktar
    await expect(page.getByRole('link', { name: /Toplantı planla/i }).first()).toBeVisible();
    await expect(page.getByRole('link', { name: /Notları içe aktar/i })).toBeVisible();

    // Yeni toplantı oluştur
    await page.goto('/toplantilar/yeni');
    await page.getByLabel(/Toplantı başlığı/i).fill('E2E Tedarik Testi');
    await page.getByRole('button', { name: /Toplantıyı kaydet/i }).click();
    await page.waitForURL('**/hazirlik');

    // Canlı toplantıya geç, elle konuşma ekle (mikrofon izni gerektirmeden!)
    await page.getByRole('button', { name: /Toplantıyı başlat/i }).click();
    await page.waitForURL('**/canli');
    await page.getByLabel('Konuşma veya canlı not metni').fill('İlk siparişi 500 adet olarak onayladık.');
    await page.getByRole('button', { name: 'Ekle', exact: true }).click();
    await expect(page.getByText(/İlk siparişi 500 adet olarak onayladık/i).first()).toBeVisible();

    await page.getByRole('button', { name: /Kaydı bitir/i }).click();
    await page.getByRole('button', { name: /Tamamını atla/i }).click();
    await page.waitForURL('**/ozet');

    // AI önerisini onayla ve kalıcı olarak kararlar sekmesinde gör
    await expect(page.getByText(/öneri inceleme bekliyor/i)).toBeVisible();
    await page.getByRole('button', { name: /^Onayla$/i }).first().click();
    await expect(page.getByRole('tab', { name: /Kararlar \(1\)/i })).toBeVisible();
  });
});
