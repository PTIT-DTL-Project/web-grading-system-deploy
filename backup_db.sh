#!/bin/bash
set -e # Dừng ngay lập tức nếu có lệnh bị lỗi

# Nạp biến môi trường từ file .env
if [ -f .env ]; then
  set -a
  source .env
  set +a
else
  echo "Lỗi: Không tìm thấy file .env!"
  exit 1
fi

mkdir -p "$BACKUP_FOLDER"

for db in $DB_LIST; do
  echo ">>> Đang dump database: $db ..."
  pg_dump -Fc -v -d "${BASE_OLD_URL}/${db}?sslmode=require&channel_binding=require" -f "${BACKUP_FOLDER}/${db}.dump"
done

echo ">>> Hoàn tất backup!"
