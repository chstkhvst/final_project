# Итоговый проект: помощник мастера смены
## Предварительная настройка
Перед первым запуском необходимо получить API-ключ GigaChat, создать файл '.env' в корне проекта на одном уровне с backend и добавить в него переменные в виде:

```bash
GIGACHAT_CREDENTIALS=...
HF_TOKEN=...
HF_MODEL=meta-llama/Llama-3.3-70B-Instruct
GIGACHAT_SCOPE=GIGACHAT_API_PERS
```
Для возможности использовать агента необходимо установить Docker Desktop. В папке проекта backend/corpus_files, где лежит файл docker_compose, необходимо открыть терминал и выполнить команду:
```bash
docker compose up --build
```
## Запуск
После завершения установки нужно перейти по адресу http://localhost:8501 в браузере. Откроется интерфейс чата, в котором можно задавать вопросы агенту
## Результаты
Шаги, выполненные агентом, можно посмотреть, нажав соответствующую кнопку в чате. Логи сохраняются в папку outbox/demo_. Конкретную папку можно посмотреть в панели "Управление". Если необходимо создать заявку, спрашивается подтверждение. 
В каждой папке demo_ 3 файла:
1) shift_report.md содержит сменный лист, в котором указана задача, ответ, и результат создания заявки
2) ticket.jsom/ticket_refusal.json содержит информацию о заявке по результатам запроса
3) trace.json содержит ход работы агента с указанием источников, шагов, потраченных токенов

## Пример работы
<img width="1280" height="690" alt="image" src="https://github.com/user-attachments/assets/e9b52df1-7fbb-4db4-8f95-d68c0fc92b16" />
<img width="1280" height="703" alt="image" src="https://github.com/user-attachments/assets/1dcc4be7-39d3-49db-a636-6180d05a7617" />
<img width="1280" height="682" alt="image" src="https://github.com/user-attachments/assets/7d0f276f-5893-4e31-848f-d83c7d1ac049" />
<img width="1280" height="672" alt="image" src="https://github.com/user-attachments/assets/c02582c0-61c3-4e76-be06-1858eabe72fb" />
<img width="1280" height="678" alt="image" src="https://github.com/user-attachments/assets/8115e37a-97fe-406f-bff2-fe0c266286d7" />

