# Созыв (Telegram-бот)

Telegram-бот для групповых чатов: `/созыв [текст]` отмечает всех участников беседы (аналог `@everyone` в Discord), назначая каждому свой эмодзи-ссылку.

## Возможности

- `/созыв [текст]` (синонимы `/sozyv`, `@everyone`, `@all`, или слово `Созыв` в начале сообщения без слэша) — отмечает участников по 5 человек на сообщение (лимит уведомлений Telegram), сохраняя тему форума и ответ на сообщение.
- `/эмодзи [эмодзи]` (синонимы `/emoji`, или `эмодзи` в начале сообщения) — меняет свой эмодзи-метку на случайный свободный или указанный (поддерживаются составные эмодзи: 👍🏽, 🇷🇺 и т.д.). Работает даже без прав администратора у бота.
- Полный список участников: Bot API не отдаёт список участников группы. Если задан файл с `api_id` и `api_hash` (`SOZYV_API_FILE`, по умолчанию `/etc/sozyv/api`) и установлен `telethon`, бот перед созывом получает актуальный список через MTProto (`channels.getParticipants` — ботам-администраторам он доступен). Без MTProto используется список замеченных участников, а вышедшие удаляются через `getChatMember`.

> **Важно:** для работы `/созыв` бот должен быть администратором беседы (дополнительные права выдавать не нужно).

## Развёртывание (systemd)

1. Установите зависимости в виртуальное окружение (минимум стандартная библиотека Python 3.10+, опционально `telethon` для MTProto):
   ```bash
   sudo useradd -r -s /usr/sbin/nologin sozyv
   sudo mkdir -p /opt/sozyv /etc/sozyv
   sudo cp sozyv.py /opt/sozyv/
   python3 -m venv /opt/sozyv/venv
   /opt/sozyv/venv/bin/pip install telethon
   ```

2. Сохраните токен бота от `@BotFather` в `/etc/sozyv/token` (права `600`, владелец `root`):
   ```bash
   echo "123456:ABC..." | sudo tee /etc/sozyv/token >/dev/null
   sudo chmod 600 /etc/sozyv/token
   ```

3. *(Опционально, для MTProto)* сохраните две строки (`api_id` и `api_hash` с `my.telegram.org`) в `/etc/sozyv/api`:
   ```bash
   sudo chmod 640 /etc/sozyv/api
   sudo chown root:sozyv /etc/sozyv/api
   ```

4. Скопируйте `sozyv.service` в `/etc/systemd/system/sozyv.service` и запустите:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now sozyv
   ```

   *(Если для доступа к Telegram на сервере используется локальный прокси вроде `xray.service`, можно добавить его в `After=` в юните или настроить прокси через окружение.)*

## Переменные окружения

- `CREDENTIALS_DIRECTORY` — каталог с файлом `token` (автоматически выставляется systemd при `LoadCredential=token:...`).
- `SOZYV_TOKEN_FILE` — альтернативный путь к файлу с токеном, если запуск идёт без systemd.
- `STATE_DIRECTORY` — каталог для `state.json` и `mtproto.session` (по умолчанию `/var/lib/sozyv`).
- `SOZYV_API_FILE` — путь к файлу с `api_id` и `api_hash` (по умолчанию `/etc/sozyv/api`).

## Тесты

```bash
python3 -m unittest test_sozyv -v
```

## Лицензия

MIT
