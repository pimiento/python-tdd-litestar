# ============================================================
#  Ключи -k и -m: как передавать и что важнее
# ============================================================
#
# Ключи -k (выражение отбора тестов) и -m (маркер) можно передавать
# двумя способами:
#
#   1) Отдельным ключом just:
#        just t -k i18n
#        just t -m func -k test_вижу
#        just f -k test_вижу
#        just u -k test_i18n
#
#   2) Внутри --args (как обычные аргументы pytest):
#        just t --args="-k i18n -x"
#
# Если ключ указан ТОЛЬКО одним способом — он попадает в pytest как обычно.
#
# Если один и тот же ключ указан ОБА способа (например,
#   just t -k foo --args="-k bar"
# или
#   just t -m slow --args="-m fast"
# ), то в командной строке pytest окажется ДВА одноимённых ключа:
#   pytest ... -k foo -k bar
#   pytest ... -m slow -m fast
# pytest (argparse) берёт ПОСЛЕДНЕЕ значение, поэтому победит тот,
# что указан в --args (он подставляется после {{pytest_km(k, m)}}).
# То есть:
#   -k/ -m отдельным ключом just  →  НЕ приоритетны,
#   --args="-k ..." / "-m ..."    →  ПРИОРИТЕТНЫ (перекрывают).
#
# Рекомендация: не дублируйте. Передавайте -k/-m либо только ключами
# just, либо только через --args. Ключи just удобнее для повседневного
# запуска; --args нужен, когда нужно передать что-то ещё (например,
# -x, -q, --maxfail=1) вместе с -k/-m.
#
# Исключения:
#   * test-func всегда добавляет -m func (или 'func and (...)' —
#     если решите поддержать -m). Пользовательский -m перекрыл бы func,
#     поэтому в текущей версии -m для test-func недоступен.
#   * test-unit и unit-watch всегда добавляют -m unit. Пользовательский
#     -m для них недоступен (см. выше).
#   * stress: -k/-m передаются как ключи just и подставляются перед
#     {{ args }}; при дублировании побеждает --args.
set unstable
set shell := ["bash", "-c"]

# Переменные
port := env("PORT", "8000")
pytest_args := ""
# Уровень логов SQLAlchemy (всё дерево логгеров sqlalchemy) для тестов.
# WARNING (по умолчанию) — SQL не выводится; INFO/DEBUG — выводится.
# Включить: `SQLALCHEMY_LOG_LEVEL=INFO just unit` / `just f` (или =DEBUG)
sql_log_level := env("SQLALCHEMY_LOG_LEVEL", "WARNING")
uv := require("uv")
css_src := "app/static/css/styles.css"
css_out := "app/static/css/site.css"
locales := "app/locales"
msg_pot := locales + "/messages.pot"
uvr := "uv run"
alembic := uvr + " alembic"
granian := uvr + " granian"
pytest := "APP_ENV=test " + uvr + " pytest"
_pytest := uvr + " pytest"
pybabel := uvr + " pybabel"

# Экспорт переменных окружения
export SE_OS := "linux"
export SE_FORCE_BROWSER_DOWNLOAD := "false"
export SE_AVOID_STATS := "true"
export PYTHONPATH := justfile_directory() / "app"
export TAILWINDCSS_VERSION := "v4.3.5"
export GRANIAN_RELOAD_PATHS := "app"
export GRANIAN_RELOAD_IGNORE_DIRS := "app/tests"
export GRANIAN_PROCESS_NAME := "tdd-todo"

# Собирает дополнительные pytest-аргументы из ключей -k и -m.
# Возвращает строку вида '-k expr -m marker ' (с завершающим пробелом,
# если что-то добавлено), иначе пустую строку.
pytest_km(k, m) := \
    (if k != "" { "-k '" + k + "' " } else { "" }) + \
    (if m != "" { "-m '" + m + "' " } else { "" })

# Запуск проекта
[arg("port", pattern='\d+', help="номер IP-порта")]
[arg("app_env", pattern='\w+', help="значение APP_ENV")]
run port=port app_env="prod": translate (css "minify")
    @echo "LiteStar сервер запускается {{ PYTHONPATH }}"
    @APP_ENV={{ app_env }} GRANIAN_PORT={{port}} {{granian}} --host localhost --workers 2 --runtime-threads 2 --interface asgi --no-ws main:app > /dev/null 2>&1 &
    @just sleep {{ port }}

alias runserver := run
alias r := run
alias start := run

[arg("wait", pattern='\d+', help="сколько допустимо ждать запуск сервера")]
[arg("port", pattern='\d+', help="номер IP-порта")]
test-run port=port wait="1": reset-test reset-func-test translate css && (css "minify")
    @echo "LiteStar сервер запускается {{ PYTHONPATH }} (APP_ENV=func DEBUG_FLAG=true)"
    @APP_ENV="func" DEBUG_FLAG=true SQLALCHEMY_LOG_LEVEL={{ sql_log_level }} GRANIAN_PORT={{port}} {{granian}} --host 127.0.0.1 \
      --interface asgi --no-ws --log-level=debug --access-log \
      --access-log-fmt '[%(time)s] %(addr)s "%(method)s %(path)s?%(query_string)s %(protocol)s" %(status)d %(dt_ms).3f' \
      main:app > /dev/null &
    @just sleep {{ port }} {{ wait }}

debug port=port app_env="prod": translate
    @echo "LiteStar сервер запускается {{PYTHONPATH}} (APP_ENV={{app_env}} DEBUG_FLAG=true)"
    @echo "Запускаем слежение за стилями и переводами..."
    @{{uvr}} tailwindcss -i {{css_src}} -o {{css_out}} --watch & \
    CSS_PID=$$!; \
    watchexec -w {{locales}} -e po --postpone -- \
        {{pybabel}} compile -D messages -d {{locales}} & \
    PO_PID=$$!; \
    trap 'echo "Останавливаем сервер..."; kill $$CSS_PID $$PO_PID 2>/dev/null || true; just stop {{port}}; exit 0' INT TERM EXIT; \
    APP_ENV={{app_env}} DEBUG_FLAG=true SQLALCHEMY_LOG_LEVEL=INFO \
    GRANIAN_RELOAD=true GRANIAN_PORT={{port}} \
    {{granian}} --host 127.0.0.1 --interface asgi --no-ws \
        --reload-ignore-patterns '.*\.po$' \
        --log-level=debug --access-log \
        --access-log-fmt '[%(time)s] %(addr)s "%(method)s %(path)s?%(query_string)s %(protocol)s" %(status)d %(dt_ms).3f' \
        main:app


alias d := debug

# Остановить проект
stop port=port:
    @echo 'Останавливаем сервер'
    -@fuser -k {{ port }}/tcp

alias stopserver := stop
alias halt := stop

# Информация о состоянии тестового LiteStar-сервера
status port=port:
    @fuser -u {{ port }}/tcp || echo "Сервер на порту {{ port }} не запущен"

alias s := status

# Проверка линтером
check:
    @echo Running project linters...
    @{{uvr}} ruff check .

alias ch := check

# Красиво подождать 5 секунд
[arg("wait", pattern='\d+', help="Сколько допустимо ждать секунд до запуска сервера")]
[arg("port", pattern='\d+', help="номер IP-порта")]
sleep port=port wait="15":
    #!/usr/bin/env -S {{uvr}} --script
    # /// script
    # requires-python = ">=3.14"
    # dependencies = [
    #     "requests>=2.34.2",
    #     "rich>=15.0.0",
    # ]
    # ///
    import math
    import sys
    import time

    import requests
    from rich.progress import track

    MAX = int({{ wait }})
    FREQ = 0.05

    for _ in track(range(math.ceil(MAX / FREQ)), description="Ожидаем запуск сервера:"):
        try:
            res = requests.get("http://localhost:{{ port }}/статус-сервера", timeout=(2, 4))
        except requests.exceptions.RequestException:
            time.sleep(FREQ)
            continue
        if res.ok:
            sys.exit(0)
        time.sleep(FREQ)
    import subprocess
    print("Ошибка! Не удалось дождаться запуска сервера на порту {{ port }}. Падаем с ошибкой 1")
    subprocess.run(["just", "stop", "{{ port }}"], check=False)
    sys.exit(1)


# Запуск тестов
[arg("args", long, help="аргументы для вызова pytest"),
arg("k", short, help="выражение для pytest -k"),
arg("m", short, help="маркер для pytest -m"),
arg('port', pattern='\d+', help="номер IP-порта")]
test port=port args=pytest_args k="" m="": (test-run port) && (stop port)
    -SQLALCHEMY_LOG_LEVEL={{ sql_log_level }} {{pytest}} --port={{ port }} {{pytest_km(k, m)}}{{ args }}

alias tests := test
alias t := test

# Запуск только функциональных тестов
[arg("args", long, help="аргументы для вызова pytest"),
arg("k", short, help="выражение для pytest -k"),
arg("m", short, help="маркер для pytest -m"),
arg('port', pattern='\d+', help="номер IP-порта")]
test-func port=port args=pytest_args k="" m="":
    @just test {{ port }} --args="-v --gherkin-terminal-reporter -p no:sugar {{ args }}" -k "{{k}}" -m "{{ if m != "" { 'func and (' + m + ')' } else { 'func' } }}"

alias func := test-func
alias f := test-func

# Запуск только unit-тестов
[arg("args", long, help="аргументы для вызова pytest"),
arg("k", short, help="выражение для pytest -k"),
arg("m", short, help="маркер для pytest -m")]
test-unit args=pytest_args k="" m="":
    -SQLALCHEMY_LOG_LEVEL={{ sql_log_level }} {{pytest}} -n=auto {{pytest_km(k, if m != "" { "unit and (" + m + ")" } else { "unit" })}}{{ args }}

alias unit := test-unit
alias u := test-unit

# Создать миграции (используется PROD_DB_URL)
[arg("message", help="сообщение миграции")]
makemigrations message="auto":
    {{ alembic }} revision --autogenerate -m "{{ message }}"

alias mm := makemigrations

# Создать миграции для тестовой БД (используется TEST_DB_URL)
[arg("message", help="сообщение миграции")]
makemigrations-test message="auto":
    APP_ENV=test {{ alembic }} revision --autogenerate -m "{{ message }}"

alias mmt := makemigrations-test

# Применить миграции к продовой БД (PROD_DB_URL)
migrate:
    {{ alembic }} upgrade head

alias m := migrate

downgrade-test:
    APP_ENV=test {{ alembic }} downgrade base

# Применить миграции к тестовой БД (TEST_DB_URL)
migrate-test:
    @echo "Накатываем миграции в тестовой базе"
    APP_ENV=test {{ alembic }} upgrade head

alias mt := migrate-test

reset-test:
    @echo "Сбрасываем записи в тестовой базе"
    @just downgrade-test
    @just migrate-test

alias reset := reset-test
alias res := reset-test
alias rt := reset-test

# Сброс БД живого сервера функциональных тестов (FUNC_TEST_DB_URL)
downgrade-func-test:
    APP_ENV=func {{ alembic }} downgrade base

migrate-func-test:
    @echo "Накатываем миграции в БД функциональных тестов"
    APP_ENV=func {{ alembic }} upgrade head

reset-func-test:
    @echo "Сбрасываем записи в БД функциональных тестов"
    @just downgrade-func-test
    @just migrate-func-test

alias reset-func := reset-func-test
alias rft := reset-func-test

# Показать текущую ревизию Alembic. Если передан аргумент — запустить с APP_ENV=test
[arg("app_env", pattern='\w*', help="значение APP_ENV")]
alembic-current app_env="":
  @{{ if app_env != "" { "APP_ENV=test " } else { "" } }}{{alembic}} history --indicate-current


# Сборка CSS. `just css minify` — с минификацией
css *minify="":
  uv run tailwindcss -i {{css_src}} -o {{css_out}} {{ if minify =~ 'minify' { "--minify" } else { "" } }}


# Запустить watchexec с автоматическим запуском тестов
[arg("args", long, help="аргументы для вызова pytest"),
arg("k", short, help="выражение для pytest -k"),
arg("m", short, help="маркер для pytest -m"),
arg('port', pattern='\d+', help="номер IP-порта")]
watch port=port args=pytest_args k="" m="": (test-run port) && (stop port)
    -watchexec --shell bash --exts py,html,css,js,feature -i {{ css_out }} -- just css && {{pytest}} --port={{ port }} {{pytest_km(k, m)}}{{ args }}

alias w := watch

[arg("args", long, help="аргументы для вызова pytest"),
arg("k", short, help="выражение для pytest -k"),
arg("m", short, help="маркер для pytest -m")]
unit-watch port=port args=pytest_args k="" m="":
    -APP_ENV="test" SQLALCHEMY_LOG_LEVEL={{ sql_log_level }} watchexec --exts py,html -- {{pytest}} {{pytest_km(k, if m != "" { "unit and (" + m + ")" } else { "unit" })}}{{ args }}

alias uw := unit-watch
alias wu := unit-watch

# Стресс-прогон тестов N раз с junit-отчётами по каждому прогону
[arg("runs", pattern='\d+', help="число прогонов"),
arg('port', pattern='\d+', help="number of IP-port"),
arg('wait', pattern='\d+', help="сколько допустимо ждать запуск сервера"),
arg("args", long, help="аргументы для вызова pytest"),
arg("k", short, help="выражение для pytest -k"),
arg("m", short, help="маркер для pytest -m")]
stress runs="10" port=port wait="10" args=pytest_args k="" m="": (test-run port wait) && (stop port)
    #!/usr/bin/env bash
    set -euo pipefail

    PTD="pytest-stress"
    rm -rf "${PTD}"
    mkdir -p "${PTD}"
    fails=0
    greens=0

    # Собираем -k/-m один раз: just-функция возвращает строку с завершающим
    # пробелом, поэтому подстановка ${KM}{{ args }} не склеит токены.
    KM="{{pytest_km(k, m)}}"

    for i in $(seq 1 {{ runs }}); do
      just reset-test

      # PYTHONUNBUFFERED — чтобы pytest писал в лог по мере выполнения,
      # а не одним куском в конце. -v вместо -q — чтобы в логе были имена тестов.
      if ! (FAILURE_SCREENSHOT_DIR="${PTD}/failure_screenshots" PYTHONUNBUFFERED=1 APP_ENV=test DEBUG_FLAG=false \
           timeout 1800 {{_pytest}} --port={{ port }} -v ${KM}{{ args }} --notifier-off \
           --junitxml="${PTD}/junit-run$i.xml" -o junit_family=xunit2 \
           ) > "${PTD}/stdout-run$i.log" 2>&1; then
        fails=$((fails+1))
        echo "=== прогон $i УПАЛ (${greens} | ${fails} | {{ runs }}) ==="
        grep -m1 'randomly-seed' "${PTD}/stdout-run$i.log" || true
        # покажем хвост лога, чтобы сразу видеть причину
        tail -n 40 "${PTD}/stdout-run$i.log"
      else
        greens=$((greens+1))
        echo "=== прогон $i зелёный (${greens} | ${fails} | {{ runs }}) ==="
      fi
    done

    echo "Итог: $(({{ runs }} - fails))/{{ runs }} прогонов зелёные"

    if [ "$fails" -gt 0 ]; then
      echo "Провалено прогонов: $fails"
      exit 1
    fi

# одноразовая инициализация каталогов
translate-init:
    @{{pybabel}} extract -F babel.cfg -o {{msg_pot}} app
    @{{pybabel}} init -D messages -i {{msg_pot}} -d {{locales}} -l en
    @{{pybabel}} init -D messages -i {{msg_pot}} -d {{locales}} -l ru

# рабочий цикл: извлечь -> обновить .po -> скомпилировать .mo
translate:
    @{{pybabel}} extract -F babel.cfg -o {{msg_pot}} app
    @{{pybabel}} update -D messages -i {{msg_pot}} -d {{locales}}
    @{{pybabel}} compile -D messages -d {{locales}}

# Показать это сообщение
[default]
help:
    @just --list
