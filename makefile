# All .py files in non-dot subdirectories (exclude virtualenv, build/dist, Claude skills, hidden dirs)
PY_SOURCES := $(shell find . -type f -name '*.py' -not -path './.*' -not -path './.venv/*' -not -path './build/*' -not -path './dist/*' -not -path './skills/*')

#
# Run app
#

# Set TRACE=1 (`make run TRACE=1` or `TRACE=1 make run`) for debug output.
TRACE ?=

.PHONY: run
run: .venv
	. .venv/bin/activate && python3 main.py $(if $(TRACE),--trace)

#
# Virtual environment management
#

.venv: requirements.txt
	# Create virtual environment
	python3 -m venv .venv
	# Install/update dependencies from requirements.txt
	. .venv/bin/activate; python3 -m pip install -r requirements.txt
	# Update modified date of .venv so that make knows it's been updated
	touch .venv

#
# Linting
#

.PHONY: mypy
mypy: .venv
	. .venv/bin/activate && python3 -m mypy --strict $(PY_SOURCES)

.PHONY: pylint
pylint: .venv
	. .venv/bin/activate && python3 -m pylint --jobs 4 --output-format=colorized $(PY_SOURCES)

.PHONY: lint
lint: .venv mypy pylint

#
# Testing
#

.PHONY: test
test: .venv
	. .venv/bin/activate \
	&& python3 -m coverage run --branch -m unittest discover -p "test*.py" \
	&& python3 -m coverage report \
	&& python3 -m coverage html

#
# Watch directories for changes
#

.PHONY: run-watch
run-watch:
	while inotifywait -e close_write,moved_to,create $(PY_SOURCES); do \
		clear; \
		sleep 1; \
		$(MAKE) run; \
	done

.PHONY: lint-watch
lint-watch:
	while inotifywait -e close_write,moved_to,create $(PY_SOURCES); do \
		clear; \
		sleep 1; \
		$(MAKE) lint; \
	done

.PHONY: test-watch
test-watch:
	while inotifywait -e close_write,moved_to,create $(PY_SOURCES); do \
		clear; \
		sleep 1; \
		$(MAKE) test; \
	done

.PHONY: lint-test-watch
lint-test-watch:
	while inotifywait -e close_write,moved_to,create $(PY_SOURCES); do \
		clear; \
		sleep 1; \
		$(MAKE) lint && $(MAKE) test; \
	done

#
# Create distributable package
#

.PHONY: dist
dist: .venv
	. .venv/bin/activate \
	&& pyinstaller --noconfirm --onefile main.py

#
# Editing and Formatting
#

.PHONY: edit
edit:
	${EDITOR} readme.md $(PY_SOURCES) makefile requirements.txt .gitignore

.PHONY: format
format: .venv
	. .venv/bin/activate && python -m black $(PY_SOURCES)
	pandoc readme.md --from markdown --to gfm+smart --output readme.md

#
# Cleanup
#

.PHONY: clean
clean:
	rm -rf .mypy_cache
	rm -rf .venv
	rm -rf __pycache__
	rm -rf tests/__pycache__
	rm -rf htmlcov
	rm -f .coverage
	rm -rf build
	rm -rf dist
	rm -f main.spec
