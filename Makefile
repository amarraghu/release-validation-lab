# Release validation lab. Every target is a thin wrapper over `python -m rvl ...`
# so you can read exactly what runs. On Windows, run the python commands directly.

PY ?= python3

.PHONY: help setup test data select cd bad-release eval dashboard all clean

help:
	@echo "make setup       install dependencies"
	@echo "make test        run the full test suite"
	@echo "make data        build history, train the selector, score test efficacy (~30s)"
	@echo "make select      pick tests for your branch vs origin/main"
	@echo "make cd          run the CD pipeline: HEAD vs the previous tag"
	@echo "make bad-release rehearse a bad release (fault F10 injected into the candidate)"
	@echo "make eval        pipeline + integrity evals"
	@echo "make dashboard   build site/index.html"
	@echo "make all         data + eval + cd + dashboard"

setup:
	$(PY) -m pip install -r requirements.txt

test:
	$(PY) -m pytest -q

# coverage map and mutation results are committed; rebuild them with
#   python -m rvl coverage-map && python -m rvl mutate
data:
	$(PY) -m rvl simulate
	$(PY) -m rvl train
	$(PY) -m rvl evaluate
	$(PY) -m rvl efficacy

select:
	$(PY) -m rvl integrity --base origin/main
	$(PY) -m rvl risk --base origin/main
	$(PY) -m rvl select --base origin/main --out selected.txt
	$(PY) -m pytest @selected.txt -q

cd:
	$(PY) -m rvl cd

bad-release:
	$(PY) -m rvl cd --baseline-ref HEAD --candidate-ref WORKTREE --fault F10 --out out/cd-bad

eval:
	$(PY) -m rvl eval pipeline
	$(PY) -m rvl eval integrity

dashboard:
	$(PY) -m rvl dashboard

all: data eval cd dashboard

clean:
	rm -rf out site selected.txt selected.json data/history.db data/selector_model.pkl
