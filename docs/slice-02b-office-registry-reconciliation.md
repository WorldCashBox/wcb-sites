# Slice 02B — проекция реестра сайтов Office

## Цель

Связать Sites CMS с каноническим реестром платформенных сайтов в Office, не превращая каждый запрос CMS в синхронную зависимость от Office и не вводя отдельный machine secret.

## Граница ответственности

| Данные | Source of truth | Локальное поведение Sites |
|---|---|---|
| `id`, `org_id`, `site_key` | Office | хранит tenant-scoped привязку; не переименовывает `site_key` автоматически |
| `name`, `origins`, `active`, `registry_version` | Office | хранит проверенную проекцию |
| `registry_synced_at` | Sites | фиксирует время успешной сверки строки |
| content types, entries, revisions | Sites | не создаются из реестра Office |

## Операция

`POST /api/v1/registry/reconcile` доступен только пользователю Office с ролью `admin`, валидным access JWT, `aud=sites` и модулем `sites`.

Порядок выполнения:

1. Sites извлекает access token из Bearer-заголовка или httpOnly cookie.
2. Тем же токеном запрашивает полный снимок `GET {OFFICE_URL}/api/v1/platform/sites`.
3. До изменений БД проверяет размер, формат DTO, tenant, origins и уникальность identity.
4. Блокирует локальные строки текущего tenant и применяет весь снимок одной транзакцией.
5. Создаёт audit event для каждой созданной, принятой под управление или обновлённой строки.

Токен не сохраняется и не попадает в audit metadata. Upstream response body и внутренние ошибки Office клиенту не раскрываются.

## Правила reconciliation

- Новый `registry_id` и новый `site_key`: создать только `SiteRef`.
- Совпавший unmanaged `site_key`: принять существующий `SiteRef` под управление Office.
- Более новая `registry_version`: обновить `name`, `origins`, `active` и версию.
- Та же версия и те же данные: отметить строку синхронизированной без audit-события изменения.
- Та же версия, но другие данные: `409 registry_version_drift`.
- Более старая версия: `409 registry_version_stale`.
- Один identity указывает на разные локальные строки: `409 registry_mapping_conflict`.
- Ранее управляемая строка отсутствует в полном снимке: `409 registry_snapshot_incomplete`.
- Unmanaged локальные строки не удаляются и не деактивируются; их количество возвращается в `unmanaged`.

Любая ошибка откатывает все изменения снимка.

## Ответ

Успешный ответ содержит счётчики:

```json
{
  "remote_count": 4,
  "created": 2,
  "adopted": 1,
  "updated": 0,
  "unchanged": 1,
  "unmanaged": 0
}
```

## Не входит в Slice 02B

- автоматическая синхронизация по расписанию или на чтении;
- UI запуска reconciliation;
- создание content manifests для новых сайтов;
- редактирование реестра из Sites;
- preview, releases, publish, receiver, outbox и media storage.

## Эксплуатационная предпосылка

Администратору должен быть выдан модуль `sites` в Office. После изменения grant нужен новый вход, чтобы Office выпустил access token с актуальными `aud` и `modules`.
