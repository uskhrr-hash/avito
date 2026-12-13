# Разработка avito.shinaufa

**Эталон — прод** (`/opt/avito_tires_parser` на booking VPS).  
**Локаль — зеркало** для правок: `~/dev/avito` (WSL).  
**На прод — только через Git** (`git push` → на сервере `deploy/update-on-server.sh`).

## Цикл

1. Локально: правки в `~/dev/avito`, при необходимости тесты (`pytest`, venv).
2. `git add` / `git commit` / `git push origin main`.
3. На сервере (или с ПК):
   ```bash
   ssh root@185.198.152.108 'cd /opt/avito_tires_parser && bash deploy/update-on-server.sh'
   ```
   Либо с WSL из репозитория:
   ```bash
   bash tools/deploy-prod.sh
   ```

## Не в Git

`secrets.local.yaml`, `config.local.yaml`, `data/*.db`, фото в `/opt/avito_tires_photos/`, логи — см. [deploy/DEPLOY.md](deploy/DEPLOY.md).

## Старый путь

Код в `shinomontazh/local_lab/avito_stock_migrate` — **устаревшее зеркало**; новые изменения только в репозитории **uskhrr-hash/avito**.

## Первичная синхронизация с прода (один раз)

Если прод ушёл вперёд без push:

```bash
# с WSL, из ~/dev/avito
bash tools/sync-from-prod.sh   # rsync кода с VPS (без секретов и data/)
git add -A && git status       # проверить, что нет secrets
git commit -m "..." && git push origin main
ssh root@185.198.152.108 'cd /opt/avito_tires_parser && git pull --ff-only'
```

После выравнивания дальше работаем только **локально → push → pull на прод**.