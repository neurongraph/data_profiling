# Common commands. Full pipeline reference: README.md and `just pipeline`.

# List available recipes.
default:
    @just --list

# One-time setup: create the venv and install the project.
setup:
    uv sync

# Run the demo server at http://127.0.0.1:8765/ (add --reset to start over).
serve *args:
    uv run python -m smig.serve {{args}}

# Open the executive interactive presentation in the default browser.
present:
    open executive_presentation.html

# Run the whole pipeline, auto-accepting every mapping proposal.
run-all:
    uv run python -m smig.workflow run-all --accept-all

# Run the pipeline but stop at the steward gate (exit 3).
gate:
    uv run python -m smig.workflow run-all

# Record a steward decision: just review --accept BA000.CUSGVN --by "Name" --comment "..."
review *args:
    uv run python -m smig.workflow review {{args}}

# List, check or verify scenarios: just scenarios list|check|verify|injectors|signals
scenarios *args:
    uv run python -m smig.scenarios {{args}}

# Unit tests.
test:
    uv run python -m unittest discover -s tests

# Browser checks (replay and live modes; needs Node and Playwright).
test-ui:
    node tests/validate_ui.js

# Everything: unit tests and browser checks.
check: test test-ui

# Reference of every workflow step and what it writes to out/.
pipeline:
    @echo "generate  clean base data, then the scenarios' injectors"
    @echo "connect   connect the source, baseline and target schemas"
    @echo "metadata  read the dictionaries, keys, reference data and rules"
    @echo "segment   segmentation inputs and derived profiles"
    @echo "profile   column profile, grain, join fan-out, checks C01-C18, findings"
    @echo "propose   mapping proposals"
    @echo "hypotheses  H1-H6"
    @echo "review    steward gate"
    @echo "load      load approved mappings"
    @echo "reconcile row identity, value outcomes, §11 checks, parallel run"
    @echo "verify    presenter check: injected -> detected -> mapped -> reconciled"
    @echo "export    aggregate-only report_data.js + demo_script.md"
    @echo "report    markdown readout report.md"
    @echo "run any: just run STEP, e.g. just run profile"
    @echo "full run: just run-all or just gate"

# Run a single workflow step: just run profile
run step:
    uv run python -m smig.workflow {{step}}
