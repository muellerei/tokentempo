#!/usr/bin/env bash
# Waits for a run of GitHub Actions and starts its failed jobs again, but only when GitHub had no runner for every
# one of them. Exit 0 when the run succeeded, 1 otherwise, 2 for a wrong call.
# CI_RETRY_WAIT: seconds between two looks at the run (default 30).
set -euo pipefail

# Such a job ends as "cancelled" with no steps, like one cancelled by hand: only its annotation tells them apart
# (measured).
NO_RUNNER="The job was not acquired by Runner of type hosted"
MAX_RERUNS=5

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || [[ ! "$1" =~ ^[0-9]+$ ]]; then
  echo "usage: ci-retry.sh <run-id> [<owner/repo>]" >&2
  exit 2
fi

id="$1"
repo='{owner}/{repo}'  # gh fills this in from the folder it runs in
repo_flag=()
if [ "$#" -eq 2 ]; then
  repo="$2"
  repo_flag=(--repo "$2")
fi

# Reads JSON from stdin as `d` and runs the given Python on it.
json() {
  python3 -I -c "import json, sys; d = json.load(sys.stdin); $1" "${@:2}"
}

reruns=0
judged=0  # the last attempt already started again: GitHub can show it for a moment longer
while :; do
  run="$(gh api "repos/$repo/actions/runs/$id")"
  read -r status attempt conclusion <<< "$(json 'print(d["status"], d["run_attempt"], d["conclusion"])' <<< "$run")"
  if [ "$attempt" -le "$judged" ] || [ "$status" != completed ]; then
    sleep "${CI_RETRY_WAIT:-30}"
    continue
  fi
  if [ "$conclusion" = success ]; then
    echo "run $id succeeded (attempt $attempt)"
    exit 0
  fi

  jobs="$(gh api "repos/$repo/actions/runs/$id/attempts/$attempt/jobs?per_page=100")"
  failed="$(json 'print("\n".join("%s\t%s\t%s" % (j["id"], j["name"], j["html_url"]) for j in d["jobs"] if j["conclusion"] not in ("success", "skipped")))' <<< "$jobs")"
  if [ -z "$failed" ]; then
    echo "run $id ended as $conclusion without a failed job, not started again" >&2
    exit 1
  fi

  other=0
  while IFS=$'\t' read -r job name url; do
    if ! notes="$(gh api "repos/$repo/check-runs/$job/annotations" < /dev/null)"; then
      echo "cannot read the annotations of job $name: $url" >&2
      other=1
    elif ! json 'sys.exit(not any(sys.argv[1] in (a.get("message") or "") for a in d))' "$NO_RUNNER" <<< "$notes"; then
      echo "job $name failed for another reason: $url" >&2
      other=1
    fi
  done <<< "$failed"
  [ "$other" -eq 0 ] || exit 1

  if [ "$reruns" -ge "$MAX_RERUNS" ]; then
    echo "run $id still got no runner after $MAX_RERUNS restarts, giving up" >&2
    exit 1
  fi
  reruns=$((reruns + 1))
  echo "no runner for run $id (attempt $attempt), restart $reruns of $MAX_RERUNS"
  gh run rerun "$id" --failed ${repo_flag[@]+"${repo_flag[@]}"}
  judged="$attempt"
done
