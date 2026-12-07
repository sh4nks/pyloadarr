#!/usr/bin/env bash
#
# Merges pyLoad's develop branch into the checked-out branch on a branch of its own and
# opens a pull request for it in this repository. Run by .github/workflows/merge-upstream.yml.
#
# Needs: a full clone, GH_TOKEN, GITHUB_REPOSITORY. START_CI=true starts "Lint & Test" on the
# merge branch, for tokens whose pull requests do not start workflows by themselves.

set -euo pipefail

upstream_url=https://github.com/pyload/pyload.git
upstream_branch=develop
merge_branch=upstream-merge
fork_owned_list=.github/upstream-merge-keep-ours.txt
ci_workflow=lint-and-test.yml

report() {
    echo "$1" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
}

is_fork_owned() {
    local path=$1 pattern
    for pattern in "${fork_owned_patterns[@]}"; do
        # shellcheck disable=SC2053  # the pattern is meant to be a glob
        if [[ $path == $pattern ]]; then
            return 0
        fi
    done
    return 1
}

keep_fork_state_of() {
    local path=$1
    if git cat-file -e "HEAD:$path" 2>/dev/null; then
        git checkout --quiet HEAD -- "$path"
    else
        git rm --quiet --force --ignore-unmatch -- "$path"
    fi
}

mapfile -t fork_owned_patterns < <(grep --invert-match --extended-regexp '^[[:space:]]*(#|$)' "$fork_owned_list")
base_branch=${GITHUB_REF_NAME:-$(git rev-parse --abbrev-ref HEAD)}

open_pull_request=$(gh pr list --repo "$GITHUB_REPOSITORY" --head "$merge_branch" --state open \
    --json number --jq '.[0].number // empty')
if [[ -n $open_pull_request ]]; then
    report "Pull request #$open_pull_request with an earlier merge is still open. Merge or close it to get a newer one."
    exit 0
fi

git fetch --quiet "$upstream_url" "$upstream_branch"
upstream_tip=$(git rev-parse FETCH_HEAD)
upstream_short=$(git rev-parse --short "$upstream_tip")

if git merge-base --is-ancestor "$upstream_tip" HEAD; then
    report "Nothing new on pyLoad's $upstream_branch ($upstream_short)."
    exit 0
fi

last_merged=$(git merge-base HEAD "$upstream_tip")
new_commits=$(git rev-list --count "HEAD..$upstream_tip")
changed_plugins=$(git diff --name-only "$last_merged" "$upstream_tip" -- src/pyload/plugins | wc -l)

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git switch --quiet --force-create "$merge_branch"
git merge --quiet --no-ff --no-commit "$upstream_tip" || true
if ! git rev-parse --verify --quiet MERGE_HEAD > /dev/null; then
    report "git could not start merging pyLoad's $upstream_branch ($upstream_short)."
    exit 1
fi

mapfile -d '' -t touched_paths < <(
    {
        git diff --name-only -z --diff-filter=U
        git diff --cached --name-only -z HEAD
    } | sort --zero-terminated --unique
)
for path in "${touched_paths[@]}"; do
    if is_fork_owned "$path"; then
        keep_fork_state_of "$path"
    fi
done

mapfile -d '' -t conflicts < <(git diff --name-only -z --diff-filter=U)
if ((${#conflicts[@]})); then
    report "Merging pyLoad's $upstream_branch ($upstream_short) needs a merge by hand. Conflicts:"
    for path in "${conflicts[@]}"; do
        report "- \`$path\`"
    done
    git merge --abort
    exit 1
fi

git commit --quiet --message "Merge pyLoad $upstream_branch ($upstream_short)"

skipped_changes=()
while IFS= read -r -d '' path; do
    if is_fork_owned "$path"; then
        skipped_changes+=("$path")
    fi
done < <(git diff --name-only -z "$last_merged" "$upstream_tip")

body=$(mktemp)
{
    echo "Merges pyLoad's \`$upstream_branch\` at pyload/pyload@$upstream_tip:"
    echo "$new_commits new commits, $changed_plugins changed plugin files."
    echo
    echo "**Merge this with a merge commit.** A squash or a rebase drops the link to pyLoad's"
    echo "history, and the next merge would meet every one of these changes again."
    echo
    if ((${#skipped_changes[@]})); then
        echo "### Upstream changes that were not applied"
        echo
        echo "pyLoad changed these paths, which this repository deleted or maintains itself"
        echo "(\`$fork_owned_list\`). They are left as they are here. Check whether a change matters,"
        echo "above all: a new dependency in \`setup.cfg\`, a version bump in \`VERSION\`, and fixes"
        echo "to \`json_blueprint.py\` or the old themes that the new web interface needs as well."
        echo
        for path in "${skipped_changes[@]}"; do
            echo "- [\`$path\`](https://github.com/pyload/pyload/commits/$upstream_tip/$path)"
        done
    else
        echo "pyLoad changed none of the paths this repository deleted or maintains itself."
    fi
} > "$body"

if ! git push --quiet --force origin "$merge_branch"; then
    report "Pushing \`$merge_branch\` failed. If GitHub refused it because the merged commits change workflow files, store a token with the workflow permission as the secret \`UPSTREAM_MERGE_TOKEN\`."
    exit 1
fi
pull_request_url=$(gh pr create --repo "$GITHUB_REPOSITORY" --base "$base_branch" --head "$merge_branch" \
    --title "Merge pyLoad $upstream_branch ($upstream_short)" --body-file "$body")
report "Opened $pull_request_url"

if [[ ${START_CI:-false} == true ]]; then
    gh workflow run "$ci_workflow" --repo "$GITHUB_REPOSITORY" --ref "$merge_branch"
fi
