"""Putting proven tests in front of a human: a pull request, a merge request,
or (by default) nothing at all but the files and the text that would be sent.

Dry run is the default because publishing is the one step here that touches
somebody else's repository. A dry run writes exactly what a live run would send,
the test files, the description and the list of API calls, to a directory,
so the first live run is never the first time anybody has seen the output.

Both forges are driven through their REST APIs with nothing but the standard
library, so the same code runs in a GitHub Action, a GitLab CI job, a GitLab Duo
flow's sandbox (which hands the flow a `GITLAB_TOKEN`) or a laptop. No git
credentials and no checkout are needed to open a change: the commit is made by
the API on the server side.
"""
import base64
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request


class PublishError(Exception):
    pass


def render_body(run, findings: dict | None = None, *, link=None) -> str:
    """The description a reviewer reads. Evidence first, claims nowhere."""
    acc = run.accepted
    swept = [r for r in run.repairs if r.status == "swept"]
    missed = [r for r in run.repairs if r.status == "not_repaired"]
    out = []
    n_killed = len(acc) + len(swept)
    out.append(f"### {len(acc)} new test(s) that catch {n_killed} bug(s) your "
               "suite currently lets through")
    out.append("")
    if findings:
        out.append(f"Mutiny broke this code {findings.get('killed', 0) + findings.get('survived', 0)} "
                   f"ways. The suite caught {findings.get('killed', 0)} and passed "
                   f"{findings.get('survived', 0)}: those are changes you could "
                   "merge today with a green pipeline.")
        out.append("")
    out.append("Every test below was **run, not read**: it passes on the code "
               "as written and fails on the broken version, twice each, in a "
               "fresh copy of the repository. "
               + ("The full suite is green with all of them added."
                  if run.suite_green else
                  "**The full suite did not pass with them added; do not merge.**"
                  if run.suite_green is False else ""))
    out.append("")
    out.append("| where | the change your suite missed | test | on your code | on the change |")
    out.append("|---|---|---|---|---|")
    for r in acc:
        out.append(f"| `{r.path}:{r.line}` | `{_cell(r.original)}` → `{_cell(r.mutated)}` "
                   f"| `{r.test_path}` | passes | **fails** |")
    for r in swept:
        out.append(f"| `{r.path}:{r.line}` | `{_cell(r.original)}` → `{_cell(r.mutated)}` "
                   f"| `{r.killed_by}` (same test) | passes | **fails** |")
    out.append("")
    for r in acc:
        out.append(f"<details><summary><code>{r.test_path}</code>: evidence</summary>")
        out.append("")
        out.append("The change your suite passed:")
        out.append("```diff")
        out.append(r.diff.rstrip())
        out.append("```")
        out.append("What the new test says about it:")
        out.append("```")
        out.append((r.evidence.get("mutant", {}).get("output") or "").rstrip()[-700:])
        out.append("```")
        out.append(f"Written in {r.attempts} attempt(s).")
        out.append("</details>")
        out.append("")
    if missed:
        out.append(f"**{len(missed)} survivor(s) not repaired.** No test the "
                   "agent wrote could tell these apart from your code. Many "
                   "such mutants are *equivalent* (they change the code without "
                   "changing what it does), so they are listed for a human, "
                   "not hidden:")
        out.append("")
        for r in missed:
            out.append(f"- `{r.path}:{r.line}` `{_cell(r.original)}` → `{_cell(r.mutated)}`")
        out.append("")
    out.append(f"<sub>mutiny repair agent · model `{run.model}` · "
               f"{run.model_calls} model call(s) · {run.seconds:.0f}s"
               + (f" · {link}" if link else "") + "</sub>")
    return "\n".join(out)


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("`", "'").replace("\n", " ")[:80]


def title_for(run) -> str:
    n = len(run.accepted)
    files = sorted({r.path for r in run.accepted})
    where = files[0] if len(files) == 1 else f"{len(files)} files"
    return f"mutiny: {n} test(s) that catch what the suite missed in {where}"


class DryRun:
    """Writes what would be sent. Sends nothing."""

    kind = "dry-run"

    def __init__(self, out_dir: str):
        self.out_dir = out_dir
        self.calls = []

    def open_change(self, *, branch, base, files, title, body, message):
        os.makedirs(self.out_dir, exist_ok=True)
        for rel, src in files.items():
            full = os.path.join(self.out_dir, "changes", rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(src)
        with open(os.path.join(self.out_dir, "PR.md"), "w", encoding="utf-8") as f:
            f.write(f"# {title}\n\n{body}\n")
        self.calls = [
            f"create branch {branch} from {base}",
            *[f"commit {rel}" for rel in files],
            f"open a change request {branch} -> {base}: {title}",
        ]
        with open(os.path.join(self.out_dir, "calls.json"), "w", encoding="utf-8") as f:
            json.dump({"branch": branch, "base": base, "title": title,
                       "message": message, "files": sorted(files),
                       "calls": self.calls}, f, indent=1)
        return os.path.join(self.out_dir, "PR.md")

    def comment(self, number, body):
        os.makedirs(self.out_dir, exist_ok=True)
        with open(os.path.join(self.out_dir, f"comment-{number}.md"), "w",
                  encoding="utf-8") as f:
            f.write(body)
        return os.path.join(self.out_dir, f"comment-{number}.md")


class _Rest:
    def __init__(self, api: str, token: str, opener=None):
        self.api = api.rstrip("/")
        self.token = token
        self._open = opener or urllib.request.urlopen

    def _headers(self):
        raise NotImplementedError

    def call(self, method: str, path: str, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.api + path, data=data, method=method,
                                     headers={**self._headers(),
                                              "Content-Type": "application/json"})
        try:
            with self._open(req, timeout=60) as r:
                raw = r.read().decode("utf-8") or "null"
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300] if e.fp else ""
            raise PublishError(f"{method} {path}: HTTP {e.code} {detail}") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise PublishError(f"{method} {path}: {e}") from e


class GitLab(_Rest):
    """Merge requests through the GitLab REST API (v4).

    `Authorization: Bearer` rather than `PRIVATE-TOKEN`, because it is the one
    header every token a pipeline or a Duo flow might hold accepts: personal,
    project and group access tokens and the OAuth token a flow is given.
    """

    kind = "gitlab"

    def __init__(self, project: str, token: str,
                 api: str = "https://gitlab.com/api/v4", opener=None):
        super().__init__(api, token, opener)
        self.project = urllib.parse.quote(str(project), safe="")

    def _headers(self):
        return {"Authorization": f"Bearer {self.token}"}

    def commit(self, *, branch, base, files, message, create_branch=True):
        actions = [{"action": "create", "file_path": rel, "content": src}
                   for rel, src in files.items()]
        payload = {"branch": branch, "commit_message": message, "actions": actions}
        if create_branch:
            payload["start_branch"] = base
        return self.call("POST", f"/projects/{self.project}/repository/commits", payload)

    def open_change(self, *, branch, base, files, title, body, message):
        self.commit(branch=branch, base=base, files=files, message=message)
        mr = self.call("POST", f"/projects/{self.project}/merge_requests", {
            "source_branch": branch, "target_branch": base, "title": title,
            "description": body, "remove_source_branch": True,
            "labels": "mutiny,tests"})
        return mr.get("web_url") if isinstance(mr, dict) else None

    def push(self, *, branch, files, message):
        """Hands-off: commit the tests straight onto an existing branch."""
        out = self.call("POST", f"/projects/{self.project}/repository/commits",
                        {"branch": branch, "commit_message": message,
                         "actions": [{"action": "create", "file_path": rel,
                                      "content": src}
                                     for rel, src in files.items()]})
        return out.get("web_url") if isinstance(out, dict) else None

    def comment(self, number, body):
        out = self.call("POST", f"/projects/{self.project}/merge_requests/{number}/notes",
                        {"body": body})
        return out.get("id") if isinstance(out, dict) else None

    def issue(self, title, body, labels="mutiny"):
        """Plan: what the agent could not fix becomes work for a human."""
        out = self.call("POST", f"/projects/{self.project}/issues",
                        {"title": title, "description": body, "labels": labels})
        return out.get("web_url") if isinstance(out, dict) else None

    def auto_merge(self, number):
        """Hands-off: merge when the pipeline that re-runs on the new tests passes."""
        return self.call("PUT", f"/projects/{self.project}/merge_requests/{number}/merge",
                         {"auto_merge": True, "should_remove_source_branch": True})


class GitHub(_Rest):
    """Pull requests through the GitHub REST API."""

    kind = "github"

    def __init__(self, repo: str, token: str, api: str = "https://api.github.com",
                 opener=None):
        super().__init__(api, token, opener)
        self.repo = repo

    def _headers(self):
        return {"Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28"}

    def open_change(self, *, branch, base, files, title, body, message):
        ref = self.call("GET", f"/repos/{self.repo}/git/ref/heads/{base}")
        sha = ref["object"]["sha"]
        self.call("POST", f"/repos/{self.repo}/git/refs",
                  {"ref": f"refs/heads/{branch}", "sha": sha})
        for rel, src in files.items():
            self.call("PUT", f"/repos/{self.repo}/contents/{rel}", {
                "message": message, "branch": branch,
                "content": base64.b64encode(src.encode()).decode()})
        pr = self.call("POST", f"/repos/{self.repo}/pulls",
                       {"title": title, "head": branch, "base": base, "body": body})
        return pr.get("html_url") if isinstance(pr, dict) else None

    def comment(self, number, body):
        out = self.call("POST", f"/repos/{self.repo}/issues/{number}/comments",
                        {"body": body})
        return out.get("html_url") if isinstance(out, dict) else None


def forge_from_env(kind: str, live: bool, out_dir: str):
    """The publisher to use. Anything but an explicit live run is a dry run.

    Live needs the token and the project, from the variables a CI job already
    has (`CI_PROJECT_ID`, `CI_API_V4_URL`, `GITHUB_REPOSITORY`) or explicit
    `MUTINY_*` overrides. A live run missing either is refused rather than
    quietly downgraded, because "it said it opened a merge request" and "it
    wrote a file" must never be confused.
    """
    if not live or kind in (None, "", "none", "dry-run"):
        return DryRun(out_dir)
    if kind == "gitlab":
        token = os.getenv("MUTINY_GITLAB_TOKEN") or os.getenv("GITLAB_TOKEN")
        project = (os.getenv("MUTINY_GITLAB_PROJECT") or os.getenv("CI_PROJECT_ID")
                   or os.getenv("GITLAB_PROJECT_PATH"))
        api = (os.getenv("MUTINY_GITLAB_API") or os.getenv("CI_API_V4_URL")
               or (os.getenv("GITLAB_BASE_URL", "https://gitlab.com").rstrip("/")
                   + "/api/v4"))
        if not token or not project:
            raise PublishError("a live GitLab run needs MUTINY_GITLAB_TOKEN (or "
                               "GITLAB_TOKEN) and CI_PROJECT_ID (or "
                               "MUTINY_GITLAB_PROJECT)")
        return GitLab(project, token, api)
    if kind == "github":
        token = os.getenv("MUTINY_GITHUB_TOKEN") or os.getenv("GITHUB_TOKEN")
        repo = os.getenv("MUTINY_GITHUB_REPO") or os.getenv("GITHUB_REPOSITORY")
        api = os.getenv("GITHUB_API_URL", "https://api.github.com")
        if not token or not repo:
            raise PublishError("a live GitHub run needs MUTINY_GITHUB_TOKEN (or "
                               "GITHUB_TOKEN) and GITHUB_REPOSITORY (owner/name)")
        return GitHub(repo, token, api)
    raise PublishError(f"unknown forge {kind!r}: github or gitlab")


def publish(run, forge, *, base: str, branch: str | None = None,
            findings: dict | None = None, mr: int | None = None,
            mode: str = "change") -> str | None:
    """Open the change (or push onto `base` in hands-off mode), and comment.

    Refuses when the suite was not green with the tests added: publishing a
    change that breaks the build is the opposite of the point.
    """
    if not run.accepted:
        return None
    if run.suite_green is False:
        raise PublishError("the full suite failed with the new tests added; "
                           "refusing to publish")
    files = run.tests()
    body = render_body(run, findings)
    title = title_for(run)
    message = (title + "\n\nEach test passes on the code as written and fails on "
               "a change the suite used to let through. Written and verified by "
               "mutiny's repair agent.")
    if mode == "push" and hasattr(forge, "push"):
        where = forge.push(branch=base, files=files, message=message)
    else:
        tag = hashlib.sha1("\n".join(sorted(files)).encode()).hexdigest()[:8]
        branch = branch or f"mutiny/tests-{tag}"
        where = forge.open_change(branch=branch, base=base, files=files,
                                  title=title, body=body, message=message)
    if mr is not None:
        forge.comment(mr, body + (f"\n\nOpened: {where}" if where else ""))
    return where
