.PHONY: install lint type test check artifacts bench clean

install:
	python -m pip install -e ".[dev,plot]"

lint:
	ruff check src tests

type:
	mypy src

test:
	pytest

check: lint type test

# Rebuild the committed PNGs under artifacts/.
artifacts:
	python -m schemacraft_assistant map --seed 42 --plane 1 --artifacts artifacts
	python -m schemacraft_assistant demo --seed 42 --artifacts artifacts --rolls 2,1,1,3
	python -m schemacraft_assistant bench --planes 60 --seed 0 --artifacts artifacts

# Larger Monte Carlo: 300 planes per policy.
bench:
	python -m schemacraft_assistant bench --planes 300 --seed 0

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache build dist *.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
