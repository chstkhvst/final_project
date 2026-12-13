FROM python:3.11-slim

# системные зависимости
RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    dos2unix \
    && rm -rf /var/lib/apt/lists/*

# Создаем рабочую директорию
WORKDIR /app

# копируем только requirements.txt для кеширования
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем все остальные файлы проекта
COPY . .

# Конвертируем переносы строк 
RUN dos2unix backend/start.sh && chmod +x backend/start.sh

# Открываем порт Streamlit
EXPOSE 8501

# Проверка работоспособности Streamlit
HEALTHCHECK CMD curl --fail http://localhost:8501/_stcore/health || exit 1

ENTRYPOINT ["./backend/start.sh"]