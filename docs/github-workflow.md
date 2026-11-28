# GitHub workflow

## Publish this foundation (repository owner)

The scaffold is local and uncommitted. Inspect it, run checks, then perform the
initial publication yourself. If `main` is protected, use a bootstrap PR instead.

```powershell
git status
git remote -v
git diff --check
git add .
git diff --cached --stat
git commit -m "chore: establish shared JointGuard foundation"
git push origin main
```

The ignore rules exclude secrets, dependencies, build outputs, and local databases.
Still inspect staged filenames. Do not add ignored secrets with `git add -f`.
If remote main has changed, commit locally, fetch/merge it, rerun checks, and push;
never force-push over teammates' work.

In GitHub settings invite the other three collaborators. Configure main to require
a pull request, one teammate review, and the Foundation checks jobs. These settings
are manual account actions, not configured automatically by this repository.

## All members

```powershell
git clone https://github.com/hamdhanhasmy/laminarflow-SLIIT.git
cd laminarflow-SLIIT
git log -1 --oneline
```

Compare the foundation commit before editing. Follow README setup, then use the
common prompt and your own member guide.

Create only your branch:

```powershell
git switch -c feat/chathumini-fleet
# OR: feat/hamdhan-investigation
# OR: feat/dilukshi-risk-evaluation
# OR: feat/pubudini-decision-app
```

## Daily iteration

Commit usable milestones and push at least every couple of hours. Example:

```powershell
python -m pytest backend/tests/fleet backend/tests/contracts -q
git diff --check
git add backend/app/modules/fleet backend/tests/fleet config/simulation.yaml docs/modules/chathumini.md
git commit -m "feat(fleet): implement workload-aware simulation"
git push -u origin feat/chathumini-fleet
```

Use your actual owned paths/branch. Before opening or updating a PR, commit work,
then update from shared main:

```powershell
git fetch origin
git merge origin/main
# Resolve conflicts in the editor, inspect, test, and stage resolved files.
git push
```

Use `git merge --abort` if a conflict needs team discussion. Avoid force-pushing.

Open a PR in GitHub with base main and your feature branch. Or, with GitHub CLI:

```powershell
gh pr create --base main --head feat/chathumini-fleet --title "Implement fleet tools" --body "Adds scenario generation and evidence tools using shared contracts. Includes module tests."
```

Another teammate reviews the behavior, owned paths, contracts, and actual checks.
Merge small usable milestones rather than waiting for four complete modules.
After the branch's final merge, start follow-up branches from updated main.

## Shared changes

Hamdhan coordinates `chore/contracts-*` PRs separately. Update DTO/state, examples,
OpenAPI, generated types, affected adapters, and tests together. Affected members
review; all branches then merge main. Never independently rewrite shared files.

After merges, run the full checks from README and a complete API/dashboard case.
