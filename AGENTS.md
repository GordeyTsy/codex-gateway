# AGENTS.md

Документ предназначен для разработчиков и агентов, работающих с `codex-gateway`. Здесь собраны практические инструкции по запуску, тестированию и отладке сервера, клиента и эмулятора Codex workspace.

## 1. Обзор проекта

`codex-gateway` — HTTPS‑мост для Codex workspaces. Он принимает исходящие HTTPS‑запросы из изолированной среды Codex, открывает TCP‑соединения внутри кластера и прокидывает произвольные протоколы (HTTP, gRPC, базы данных и т.д.).

Компоненты:

| Путь | Описание |
| ---- | -------- |
| `codex_gateway/server/*` | FastAPI‑сервер, управляющий туннелями |
| `codex_gateway/cli/client.py` | CLI (`codex-gateway`) для workspace |
| `codex_gateway/cli/server.py` | CLI (`codex-gateway-server`) для запуска сервера |
| `codex_gateway/cli/admin.py` | CLI для управления токенами и конфигом |
| `deploy/` | Dockerfile и Kubernetes-манифесты |
| `docs/` | Архитектура и гайды по workspace |
| `tests/` | Unit- и e2e-тесты (в том числе через эмулятор) |
| `scripts/generate-dev-certs.sh` | Генерация dev‑сертификатов |

## 2. Требования

- Python 3.12+
- Docker + Docker Compose
- Возможность выполнять скрипты в `bash`
- Для эмуляции: свободные ~4 ГБ RAM и доступ к сети для скачивания образов

## 3. Быстрый старт для разработки

1. Создайте окружение и установите пакет:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e .
   ```
2. Запустите unit‑тесты:
   ```bash
   .venv/bin/pytest
   ```
3. Отредактируйте YAML‑конфиг (пример в `deploy/kubernetes/gateway.yaml`) и запустите сервер локально:
   ```bash
   codex-gateway-server --config config/gateway.yaml
   ```
4. Для клиента внутри Codex workspace:
   ```bash
   codex-gateway \
     --gateway-url https://gateway.example.com \
     --token <секрет> \
     --target db.svc.cluster.local:5432 \
     --listen 127.0.0.1:15432
   ```

Полезные ENV для workspace:

- `CODEX_GATEWAY_URL`
- `CODEX_GATEWAY_TOKEN`
- `CODEX_GATEWAY_TARGET`
- `CODEX_GATEWAY_LISTEN`
- `CODEX_GATEWAY_CA_FILE` (если используется self-signed сертификат)

## 4. Работа с токенами и конфигом

1. Создайте или обновите конфиг:
   ```bash
   codex-gateway-admin create \
     --config config/gateway.yaml \
     --name dev-user \
     --allow "*.svc.cluster.local:443" \
     --note "Доступ к сервисам в неймспейсе dev"
   ```
2. Секреты передаются в Codex workspace как `CODEX_GATEWAY_TOKEN`.
3. Сервер подхватывает изменения `gateway.yaml` без рестарта (читается при каждом запросе).

## 5. Запуск e2e через Codex Workspace Emulator

Скрипт `tests/run_gateway_e2e.sh` выполняет полный цикл:

1. Генерирует dev‑сертификаты.
2. Собирает Docker‑образ `codex-gateway:test`.
3. Поднимает `codex-workspace-emulator` и вспомогательные сервисы (echo‑сервис, Redis, MITM proxy).
4. Проверяет два сценария:
   - Запуск CLI внутри эмулятора (`tests/e2e/workspace_gateway_test.py`).
   - Хостовый тест порт‑форвардинга (`tests/e2e/host_port_forward_test.py`).

Запуск:
```bash
tests/run_gateway_e2e.sh
```

При необходимости сохранить контейнеры для отладки:
```bash
KEEP_E2E_STACK=1 tests/run_gateway_e2e.sh
```
(после отладки не забудьте остановить `docker compose down` для обоих проектов).

## 6. Отладка и распространённые проблемы

| Симптом | Диагностика | Решение |
| ------- | ----------- | ------- |
| `403 target not allowed` | Проверить секцию `allow` в `gateway.yaml` | Добавить host/port или CIDR и перезаписать файл |
| `502 failed to resolve target` | DNS имя недоступно из pod’а с gateway | Убедиться, что сервис существует в выбранном namespace |
| `Server TLS handshake failed` в логах proxy | Сертификат сервера не подписан CA, доверенному MITM proxy | Используйте `scripts/generate-dev-certs.sh` или загрузите production‑сертификат |
| CLI в workspace зависает | Проверьте, что `CODEX_GATEWAY_URL` доступен по HTTPS и токен валиден | Запустите `curl -v https://gateway.../healthz` внутри workspace |

## 7. CI/автоматизация

Рекомендованные шаги для pipeline:

1. `pip install -e .[test]`
2. `.venv/bin/pytest`
3. (опционально) `tests/run_gateway_e2e.sh` на self-hosted runner с Docker

## 8. Стиль кода и ревью

- Python форматирование по PEP 8; зависимостей формата (black/isort) пока нет, но добавление приветствуется.
- Комментарии лаконичны и только когда код сложен для восприятия.
- Чужие изменения в рабочем дереве не трогаем (`git status` перед коммитом).
- Все новые фичи сопровождаем тестами (unit или e2e).

## 9. Полезные команды

```bash
# Генерация токена + конфига
codex-gateway-admin list --config config/gateway.yaml

# Локальный запуск сервера с автоперезапуском
codex-gateway-server --config config/gateway.yaml --reload

# Клиент с кастомным CA
codex-gateway \
  --gateway-url https://localhost:8443 \
  --token <token> \
  --target redis.default.svc.cluster.local:6379 \
  --listen 127.0.0.1:16379 \
  --ca-file dev-certs/ca.crt

# Kubernetes деплой
kubectl apply -f deploy/kubernetes/gateway.yaml
```

## 10. Контактные точки

| Сценарий | Куда смотреть |
| -------- | ------------- |
| Ошибки DNS/доступа | Логи `codex-gateway-e2e-gateway-1` или `kubectl logs` в проде |
| Проблемы HTTPS | Логи `codex-gateway-e2e-proxy-1` (там видно handshake) |
| Поведение клиента | Вывод `codex-gateway` и HTTP‑ответы `/v1/tunnels` |
| Сборка/обновление | `deploy/Dockerfile`, `tests/run_gateway_e2e.sh` |

Документ обновляйте вместе с изменениями архитектуры или процессов. При появлении новых сценариев тестирования добавляйте соответствующие разделы.***

## 11. Codex workspace scripts

- `codex-workspace-scripts/setup-script.sh`
  - Клонирует репозиторий (`CODEX_GATEWAY_REPO`, `CODEX_GATEWAY_REF` задаются через ENV).
  - Создаёт виртуальное окружение, устанавливает `codex-gateway` и dev-зависимости.
  - Запускает `pytest`.
  - Выполняет HTTPS-only smoke checks (`curl http://ipinfo.io`, `ping 8.8.8.8`). В текущем Codex ограничении HTTP-запрос заблокирован — скрипт только выводит предупреждение, но шаг остаётся для финальной интеграции туннеля.

- `codex-workspace-scripts/setup-from-cache-script.sh`
  - Повторяет тесты и сетевые проверки, переиспользуя установленное окружение.

Локальная проверка (без `run-workspace.sh`):

```bash
cd codex-workspace-emulator
HOST_REPO=$(pwd)/.. HOST_REPO_NAME=codex-gateway \
  docker compose up -d proxy
HOST_REPO=$(pwd)/.. HOST_REPO_NAME=codex-gateway \
  docker compose run --rm -e CODEX_SKIP_SUBMODULES=1 workspace run-setup
```

## 12. Автоматический деплой (`scripts/setup.sh`)

1. Скопируйте и заполните `scripts/.env.codex-workspace`.
2. Запустите `scripts/setup.sh`.
3. Скрипт проверит зависимости (`docker compose` или `kubectl`), автоматически сгенерирует CA + серверный сертификат (SAN из `TLS_DOMAINS`), опционально соберёт образ, применит секреты/манифесты и запомнит состояние в `.codex-gateway/install.state`.
4. При повторном запуске предложит снести установку и поставить заново.

Основные переменные:

| Переменная | Назначение |
| ---------- | ---------- |
| `INSTALL_MODE` | `compose` или `kubernetes`. |
| `GATEWAY_IMAGE`, `BUILD_GATEWAY_IMAGE` | Какой образ разворачивать и нужно ли собирать локально. |
| `GATEWAY_CONFIG`, `TLS_CERT`, `TLS_KEY` | Пути к конфигу и файлам, куда установщик положит сгенерированные сертификаты. |
| `TLS_DOMAINS` | SAN‑хосты для dev‑сертификата (включите KeenDNS домен, например `codex-gateway-https-proxy.cyberspace.keenetic.link`). |
| `SSH_IMAGE_REGISTRY` | Необязательный префикс реестра (например, `registry:443/`). При задании образ тэгируется/публикуется туда и используется с этим префиксом в Compose/K8s. |
| `COMPOSE_TLS_PORT`, `COMPOSE_PROJECT` | Параметры Docker Compose. |
| `KUBE_NAMESPACE`, `KUBE_NODE_NAME`, `KUBE_HTTPS_NODEPORT` | Где запускать в kubeadm-кластере (например, нода `gt-dell-730`, NodePort 32443). |
| `KEENDNS_*` | Подсказки для KeenDNS (`https://codex-gateway-https-proxy.cyberspace.keenetic.link`). |

## 13. Обновление документации

При реализации новых сценариев (например, дополнительные проверки сетей или автоматизация с KeenDNS) обновляйте README, AGENTS и `.env`-шаблон, чтобы все шаги оставались синхронизированными.
