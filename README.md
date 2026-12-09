# Release Validation Lab

A small but complete release validation system you can run on a laptop and in
GitHub Actions. It goes with the four-chapter guide *Verification at Agentic
Scale*. Each chapter ends with a build step in this repo.

| Part | What it is | Guide chapter |
| --- | --- | --- |
| `minisnow/` | **The product.** A tiny SQL engine with micro-partitions, pruning, NULL semantics and an HTTP API, owned by six teams. | 1 |
| `tests/` | **Each team's test collateral**, with a `collateral.toml` manifest per team (owner, criticality, budgets, always-run tests). | 1 |
| `rvl/` | **The frameworks team's platform**: run history, ML test selection, efficacy and quarantine, change risk, test integrity, CD with production replay and canary, release certificates, evals and the dashboard. | 2-4 |
| `policy/` | **Policy as code**: risk tiers, blessing rules, quarantine and demotion rules. | 3-4 |
| `evals/` | Seeded faults (for mutation analysis and pipeline evals) and labelled cases for the integrity checker. | 3 |
| `.github/workflows/` | **CI** on every pull request and push to main; **CD** on a tag or by hand; the dashboard is published to GitHub Pages. | 1, 3, 4 |

What is real and what is simulated: the code, the tests, the coverage map,
mutation analysis, selection, integrity checks, the CD pipeline, replay and
canary are all real and run for real. The six months of CI **history** in
`data/history.db` is simulated (`rvl/simulate.py`), because a new repo has
none. The simulation is grounded in the real tests and their measured
coverage. What it invents (which tests are flaky, how often changes are buggy,
the rising share of agent-written changes) is marked `HIDDEN TRUTH` in the
source, and the rest of the lab has to rediscover it from the data.

---

## 1. Set up locally (10 minutes)

You need Python 3.11 or newer and git. The GitHub CLI (`gh`) is optional.

```bash
unzip release-validation-lab.zip && cd release-validation-lab
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q          # 120 tests should pass in about a second
make data                    # simulate history, train the selector, score test efficacy (~30s)
```

`make` is optional. Every target is one or more `python -m rvl ...` commands,
listed in the `Makefile`.

## 2. Put it in your GitHub (10 minutes)

**Public or private?** GitHub Pages (for the dashboard) and branch protection
work on public repositories for free. On a private repository they need a paid
GitHub plan (Pro, Team or Enterprise). Everything else works either way.

**1. Create the repository and push `main`.** With the GitHub CLI:

```bash
git init -b main
git add .
git commit -m "Release validation lab: initial import"
gh auth login                          # once, if you have not already
gh repo create release-validation-lab --public --source=. --remote=origin --push
```

Without the CLI: create an empty repository called `release-validation-lab`
at https://github.com/new (no README, no .gitignore), then:

```bash
git init -b main
git add .
git commit -m "Release validation lab: initial import"
git remote add origin https://github.com/<your-username>/release-validation-lab.git
git push -u origin main
```

The CI workflow runs as soon as you push. Open the *Actions* tab to watch it.

**2. Turn on the dashboard, before your first release tag.**

* *Settings → Pages → Build and deployment → Source*: **GitHub Actions**.
* *Settings → Environments → github-pages → Deployment branches and tags*:
  add a rule for **tags** matching `v*`. Without it, GitHub only lets the
  default branch deploy, and tag-triggered CD runs fail at the publish step.

**3. Protect the judge.** In `.github/CODEOWNERS`, replace
`YOUR-GITHUB-USERNAME` with your username and push. Then in *Settings →
Branches → Add branch protection rule* for `main`: require a pull request,
require status checks to pass (select **presubmit** once it has run once),
and require review from Code Owners. Now nobody, human or agent, can merge a
change that weakens the tests, the policy or the harness without your approval.

**4. Tag the first release** so CD has a baseline:

```bash
git tag v1.3.0 && git push origin v1.3.0
```

## 3. The four builds

### Build 1: the product, the collateral, CI
```bash
python -m pytest -q -m unit                          # one tier at a time
python -m rvl coverage-map                           # which code does each test execute?
git switch -c try-ci
# edit something in minisnow/, commit, then:
git push -u origin try-ci && gh pr create --fill     # watch the CI summary on the pull request
```

### Build 2: predictive test selection and test efficacy
```bash
python -m rvl evaluate                               # recall vs budget, model vs baselines
python -m rvl efficacy                               # quarantine, demote, delete candidates
python -m rvl select --base main --budget 0.1        # tests chosen for your branch
python -m pytest @selected.txt -q
```

### Build 3: CD, replay, canary, evals
```bash
python -m rvl cd                                     # HEAD vs the previous tag -> out/cd/certificate.json
python -m rvl cd --baseline-ref HEAD --candidate-ref WORKTREE --fault F10 --out out/cd-bad   # a bad release
python -m rvl eval pipeline                          # where would each seeded bug be caught?
python -m rvl eval integrity                         # does the integrity checker work?
```

### Build 4: the dashboard
```bash
python -m rvl dashboard && open site/index.html      # Linux: xdg-open; Windows: start
```

## 4. Numbers you should see

All history is simulated, so treat every number as a property of the
simulator, not of real codebases. `python -m rvl robustness` repeats the
experiment over six seeds; at **30% of full-suite runtime**, averaged over
seeds 1, 2, 3, 4, 5 and 7:

| Ranking | Bad changes caught | Hard bad changes (1-3 tests can see the bug) | Failing tests caught |
| --- | --- | --- | --- |
| Model, cost-aware (the default) | 98% | 87% | 94% |
| Model, by probability | 97% | 82% | 77% |
| Coverage only | 97% | 82% | 70% |
| Random (50 shuffles) | 92% | 54% | 43% |

The model is not better than a coverage heuristic here, because the
simulator generates failures from coverage. The lesson is the gap between any
informed ranking and random, and how much a single seed can mislead you.

With the default seed (7), the pipeline eval catches **17 of 19** seeded
faults. **F19** has no test at all. **F18** escapes because the only test that
catches it is quarantined as flaky. Efficacy analysis quarantines 7 tests,
demotes 1, and flags 4 of the 5 deliberately weak tests for deletion.

Exact numbers can differ slightly with other scikit-learn versions.

## 5. Command reference

```
python -m rvl coverage-map     record which source files each test executes
python -m rvl mutate [F01..]   mutation analysis over evals/faults.toml
python -m rvl simulate         generate data/history.db
python -m rvl train            train the selector
python -m rvl evaluate         recall-vs-budget curves
python -m rvl robustness       the same over several seeds (mean and range)
python -m rvl efficacy         quarantine / demote / delete decisions
python -m rvl integrity        check a diff for test-weakening edits
python -m rvl risk             score a diff: tier, CI budget, review, rollout
python -m rvl select           choose tests for a diff
python -m rvl cd               qualify a release candidate
python -m rvl bless            evaluate release policy over a certificate
python -m rvl eval pipeline|integrity|selector
python -m rvl dashboard        build site/index.html
python -m rvl record           add a real pytest run to history
```
