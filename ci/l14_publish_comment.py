"""Fixed no-checkout PR comment publisher; model output is data, never code."""
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.request

REPO = "Leed131/paypilot-dz13"
API = "https://api.github.com/repos/" + REPO

def require(ok, message):
    if not ok:
        raise ValueError(message)

def make_body(raw, run_id):
    text = raw.decode("utf-8")
    require(len(raw) <= 32000 and "\0" not in text, "Comment artifact is oversized or invalid.")
    longest = max([len(s) for s in re.findall(chr(96) + "+", text)] + [2])
    fence = chr(96) * (longest + 1)
    return ("<!-- l14-triage run=" + run_id + " -->\n"
            "### CI triage — proposal only\n\n" + fence + "text\n" + text + "\n" + fence +
            "\n\n[Current eval-report](https://github.com/" + REPO + "/actions/runs/" + run_id + ")\n")

def api(method, suffix, token, body=None):
    patterns = {"GET": r"/issues/\d+/comments\?per_page=100", "POST": r"/issues/\d+/comments", "PATCH": r"/issues/comments/\d+"}
    require(method in patterns and re.fullmatch(patterns[method], suffix), "Unsupported GitHub endpoint.")
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(API + suffix, data=data, method=method,
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)

def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pull = event.get("pull_request", {})
    require(os.environ.get("GITHUB_EVENT_NAME") == "pull_request", "Only pull_request publication is supported.")
    require(event.get("repository", {}).get("full_name") == REPO
            and pull.get("head", {}).get("repo", {}).get("full_name") == REPO,
            "Only trusted same-repository PRs are supported.")
    number, run_id = event.get("number"), os.environ.get("GITHUB_RUN_ID", "")
    require(type(number) is int and number > 0 and run_id.isdigit(), "Missing authoritative PR/run identity.")
    comment_path = Path("_l14-comment/comment.md")
    require(comment_path.is_file() and not comment_path.is_symlink() and comment_path.stat().st_size <= 32000,
            "Comment artifact must be a bounded regular file.")
    raw = comment_path.read_bytes()
    expected = os.environ.get("EXPECTED_COMMENT_SHA256", "")
    require(re.fullmatch(r"[a-f0-9]{64}", expected)
            and hashlib.sha256(raw).hexdigest() == expected, "Comment artifact identity mismatch.")
    token = os.environ["GITHUB_TOKEN"]
    body = make_body(raw, run_id)
    marker = "<!-- l14-triage run=" + run_id + " -->"
    existing = api("GET", "/issues/" + str(number) + "/comments?per_page=100", token)
    own = [c for c in existing if c.get("user", {}).get("login") == "github-actions[bot]"
           and str(c.get("body", "")).startswith(marker)]
    require(len(own) <= 1, "Ambiguous existing comment; do not duplicate or overwrite another comment.")
    if own:
        comment_id = own[0].get("id")
        require(type(comment_id) is int, "Invalid existing comment identity.")
        api("PATCH", "/issues/comments/" + str(comment_id), token, {"body": body})
    else:
        api("POST", "/issues/" + str(number) + "/comments", token, {"body": body})
    print("Published one bounded, data-only triage comment.")

if __name__ == "__main__":
    main()
