#!/bin/bash
set -e

echo "========================================="
echo " Ожидание запуска Qdrant..."
echo "========================================="
# Ждем, пока Qdrant будет готов принимать соединения
until curl -s http://qdrant:6333/readyz > /dev/null; do
  echo "Qdrant еще не готов. Ждем 2 секунды..."
  sleep 2
done
echo "Qdrant запущен и готов к работе!"

echo "========================================="
echo " Запуск нарезки документов"
echo "========================================="

python corpus_files/ingestion.py || echo " Ingestion завершился с ошибкой"

echo "========================================="
echo " Запуск Streamlit-приложения..."
echo "========================================="
exec streamlit run app.py --server.port=8501 --server.address=0.0.0.0