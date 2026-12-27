#!/bin/sh
# Безусловно переустанавливает хуки pre-commit после каждого pull,
# чтобы изменения .pre-commit-config.yaml подхватывались автоматически.
pre-commit install >/dev/null 2>&1
