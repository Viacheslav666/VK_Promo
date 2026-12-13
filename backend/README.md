# VK Promo Cabinet backend (demo only)

Первый локальный срез: создать синтетическую заявку на официальное
продвижение записи сообщества и перечитать её по ID. Ни оплаты, ни запуск
кампании, ни обращение к VK не реализованы. Нет аккаунтов и разграничения
доступа: только локальный запуск с синтетическими данными. Не публиковать
демо в открытой сети. Репозиторий в памяти одного процесса.

```bash
python -m pip install -r requirements.txt
python -m uvicorn vk_promo_demo.main:app --host 127.0.0.1 --port 8000
python -m unittest discover -s tests -v
```

Команды запускаются в каталоге backend. OpenAPI: /openapi.json, Swagger:
 /docs. Демонстрационные номера нельзя использовать как production-данные.
