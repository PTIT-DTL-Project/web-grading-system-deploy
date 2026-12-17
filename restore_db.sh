#!/bin/bash
set -e

if [ -f .env ]; then
  set -a
  source .env
  set +a
else
  echo "Lỗi: Không tìm thấy file .env!"
  exit 1
fi

for db in $DB_LIST; do
  echo ">>> Đang tạo database $db trên project mới..."
  psql "${BASE_NEW_URL}/neondb?sslmode=require&channel_binding=require" -c "CREATE DATABASE ${db};" 2>/dev/null || true

  echo ">>> Đang restore dữ liệu vào $db..."
  pg_restore -v --clean --if-exists --no-owner --no-acl -d "${BASE_NEW_URL}/${db}?sslmode=require&channel_binding=require" "${BACKUP_FOLDER}/${db}.dump"
done

echo ">>> Hoàn tất restore!"
