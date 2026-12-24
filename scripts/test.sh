#!/usr/bin/env bash
# Runs every test. The parts don't depend on each other, so they run at the same time.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOGS="$(mktemp -d)"
trap 'rm -rf "$LOGS"' EXIT
cd "$ROOT/manager"
uv sync --quiet

# The app tests are split by name. The last part is everything that the others leave out.
A="views or a_view or favorites or columns or delete"
B="conflicts or drag or clicks or rename or one_pane"
C="open_and_go_up or copy_move"
D="search or find or filter or sidebar or tab or tag or settings"
E="command or duplicate or menu or folders or undo"
names=(files app-1 app-2 app-3 app-4 app-5 app-6 swift)
part() { uv run pytest -q -p no:cacheprovider "$@"; }
part tests/test_core.py tests/test_operations.py >"$LOGS/files" 2>&1 & pids=($!)
part tests/test_app.py -k "$A" >"$LOGS/app-1" 2>&1 & pids+=($!)
part tests/test_app.py -k "($B) and not ($A)" >"$LOGS/app-2" 2>&1 & pids+=($!)
part tests/test_app.py -k "($C) and not ($A) and not ($B)" >"$LOGS/app-3" 2>&1 & pids+=($!)
part tests/test_app.py -k "($D) and not ($A) and not ($B) and not ($C)" >"$LOGS/app-4" 2>&1 & pids+=($!)
part tests/test_app.py -k "($E) and not ($A) and not ($B) and not ($C) and not ($D)" >"$LOGS/app-5" 2>&1 & pids+=($!)
part tests/test_app.py -k "not ($A) and not ($B) and not ($C) and not ($D) and not ($E)" >"$LOGS/app-6" 2>&1 & pids+=($!)
swift test --package-path "$ROOT" >"$LOGS/swift" 2>&1 & pids+=($!)

failed=0
for index in "${!names[@]}"; do
    if wait "${pids[$index]}"; then
        echo "ok      ${names[$index]}: $(tail -1 "$LOGS/${names[$index]}")"
    else
        failed=1
        echo "FAILED  ${names[$index]}"
        tail -60 "$LOGS/${names[$index]}"
    fi
done
exit "$failed"
