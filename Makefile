.PHONY: setup setup-all data run eval test lint format typecheck ui reproduce clean

# Core + dev tooling only; runs everything offline.
setup:
	uv sync --all-groups

# Adds the optional extras: `llm` (anthropic SDK) and `ui` (streamlit).
setup-all:
	uv sync --all-groups --all-extras

data:
	uv run python -m clinical_soap_summarizer.cli data

run:
	uv run python -m clinical_soap_summarizer.cli run

eval:
	uv run python -m evals.run

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src evals

format:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy src evals

ui:
	uv run --extra ui streamlit run src/clinical_soap_summarizer/ui/app.py

reproduce: setup data test run eval

clean:
	rm -rf data/synthetic data/runs data/cache
