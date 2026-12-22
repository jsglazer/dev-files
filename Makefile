# make app     build and sign build/DevFiles.app
# make dmg     build, notarize and package dist/DevFiles-<version>.dmg
# make test    every test, in parallel
# make lint    ruff and SwiftLint
# make check   test and lint
.PHONY: app dmg test lint check

app:
	scripts/build-app.sh

dmg:
	scripts/make-dmg.sh

test:
	scripts/test.sh

lint:
	cd manager && uv run ruff check . && uv run ruff format --check .
	swiftlint lint --quiet --strict

check: test lint
