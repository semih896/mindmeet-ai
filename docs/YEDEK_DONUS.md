# MindMeet AI • Günlük Yedekleme, Geri Yükleme Tatbikatı ve Silme Politikası

## 1. Günlük Otomatik Yedekleme

PostgreSQL veritabanı ve özel dosya deposu için günlük şifreli yedekleme önerilir (varsayılan saklama süresi: **30 gün**):

```bash
#!/usr/bin/env bash
set -euo pipefail
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP_DIR=/var/backups/mindmeet
mkdir -p "$BACKUP_DIR"

# 1. PostgreSQL mantıksal yedeği (custom format)
docker compose -f /opt/mindmeet/infra/compose.yaml -f /opt/mindmeet/infra/compose.prod.yaml \
  exec -T db pg_dump -U mindmeet_admin -Fc mindmeet > "$BACKUP_DIR/db_${STAMP}.dump"

# 2. Silinmiş kayıt kimliklerinin denetim listesi (geri yükleme sonrası tekrar silme için!)
docker compose -f /opt/mindmeet/infra/compose.yaml -f /opt/mindmeet/infra/compose.prod.yaml \
  exec -T db psql -U mindmeet_admin -d mindmeet -Atc \
  "SELECT target_type || ':' || target_id FROM deletion_jobs WHERE status='completed';" \
  > "$BACKUP_DIR/deleted_tombstones_${STAMP}.txt"

# 3. 30 günden eski yedekleri temizle
find "$BACKUP_DIR" -type f -mtime +30 -delete
```

## 2. Geri Yükleme Tatbikatı (Ayda En Az 1 Kez)

1. Geçici bir geri yükleme veritabanı oluşturun (`mindmeet_restore_test`).
2. `pg_restore --clean --if-exists -U mindmeet_admin -d mindmeet_restore_test db_<STAMP>.dump` çalıştırın.
3. Uygulama rolü izinlerini ve `FORCE ROW LEVEL SECURITY` durumunu doğrulayın:
   ```sql
   SELECT tablename, rowsecurity, forcerowsecurity FROM pg_tables
   JOIN pg_class ON relname = tablename
   WHERE schemaname = 'public' AND tablename IN ('meetings', 'notes', 'interview_reviews');
   ```
4. **Geri Yükleme Sonrası Silme Listesi (Tombstone Replay):** Yedek tarihinden sonra kullanıcı tarafından silinmiş kayıtları (`deleted_tombstones_*.txt` listesindeki `meeting:<uuid>`, `workspace:<uuid>` vb.) geri yüklenen veritabanından tekrar silin ve ilgili ham ses dosyalarını S3/volume alanından kaldırın.
5. Sağlık kontrolünü (`/health/ready`) ve örnek sorguyu doğruladıktan sonra tatbikat veritabanını kapatın.

## 3. Kurumsal Hukuki Not

MindMeet AI ham sesleri varsayılan olarak kalıcı saklamaz ve silme işlemlerinde metin, ses, embedding indeksi ve paylaşımları temizler. Ancak KVKK/GDPR saklama süreleri, aydınlatma metinleri ve yedek imha politikaları kurumunuzun hukuk birimi tarafından değerlendirilmelidir; araç otomatik mevzuat uyumu iddia etmez.
