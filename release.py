#!/usr/bin/env python3
"""Build and publish the weavesShortcuts add-on.

Usage (run in the add-on folder, the one that holds manifest.ini):
    python release.py                 build only
    python release.py --bump patch    raise the version (patch | minor | major) first
    python release.py --publish       build, commit, tag and publish a GitHub release
    python release.py --bump patch --publish
    python release.py --publish --notes "What changed"

Needs for --publish: git and the GitHub CLI (gh), logged in with `gh auth login`,
and the folder must be a git repository with a GitHub remote.
"""
import argparse
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(ROOT, "manifest.ini")
PLUGIN = os.path.join(ROOT, "globalPlugins", "weavesShortcuts", "__init__.py")
NAME = "weavesShortcuts"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def version():
    return re.search(r"^version\s*=\s*(\S+)", read(MANIFEST), re.M).group(1).strip('"')


WHATSNEW = os.path.join(ROOT, "whats-new.txt")


def whats_new():
    """What changed in this version: the lines of whats-new.txt (told to the users after updating)."""
    try:
        return open(WHATSNEW, encoding="utf-8-sig").read().strip()
    except Exception:
        return ""


def published(ver):
    """True if this version was already published (its tag exists here or on GitHub)."""
    tag = "v" + ver
    try:
        if subprocess.run(["git", "tag", "-l", tag], cwd=ROOT, capture_output=True, text=True).stdout.strip():
            return True
        out = subprocess.run(["git", "ls-remote", "--tags", "origin", tag], cwd=ROOT, capture_output=True, text=True)
        return bool(out.stdout.strip())
    except Exception:
        return False


def bump(kind):
    major, minor, patch = (int(x) for x in version().split("."))
    if kind == "major":
        major, minor, patch = major + 1, 0, 0
    elif kind == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    new = "%d.%d.%d" % (major, minor, patch)
    write(MANIFEST, re.sub(r"^version\s*=.*$", "version = %s" % new, read(MANIFEST), flags=re.M))
    write(PLUGIN, re.sub(r'^VERSION = ".*"$', 'VERSION = "%s"' % new, read(PLUGIN), flags=re.M))
    print("Version is now", new)
    return new


def check():
    """The version in the manifest and in the code must be the same."""
    inCode = re.search(r'^VERSION = "(.*)"$', read(PLUGIN), re.M).group(1)
    if inCode != version():
        sys.exit("The version differs: manifest.ini says %s, __init__.py says %s" % (version(), inCode))
    for needed in ("doc/en/readme.html", "globalPlugins/weavesShortcuts/emojiData.py"):
        if not os.path.exists(os.path.join(ROOT, needed)):
            sys.exit("Missing file: " + needed)


def update_ini():
    """What the add-on needs to update itself: the GitHub repository (taken from the git remote,
    or from update-repo.txt) and, for a private repository, a read-only token (update-token.txt).
    The token ends up inside the package: use a fine-grained token that can only read this repository."""
    repo = ""
    path = os.path.join(ROOT, "update-repo.txt")
    if os.path.exists(path):
        repo = open(path, encoding="utf-8").read().strip()
    if not repo:
        try:
            url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True,
                                 text=True, check=True).stdout.strip()
            m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?$", url)
            repo = m.group(1) if m else ""
        except Exception:
            repo = ""
    if not repo:
        return ""
    if is_public(repo):
        return "repo=%s\ntoken=\n" % repo   # anyone may read a public repository: no token is needed
    token = ""
    tpath = os.path.join(ROOT, "update-token.txt")
    if os.path.exists(tpath):
        token = open(tpath, encoding="utf-8-sig").read().strip()
    if not token.startswith(("github_pat_", "ghp_")):
        token = ""
        if not _WARNED:
            _WARNED.append(1)
            print("NOTE: the repository is private, and update-token.txt holds no GitHub token.")
            print("      The office computers will not be able to update. Run 4-set-token.bat,")
            print("      or make the repository public on GitHub.")
    return "repo=%s\ntoken=%s\n" % (repo, token)


_WARNED = []
_PUBLIC = {}


def is_public(repo):
    """Asks GitHub once whether the repository is public."""
    if repo not in _PUBLIC:
        try:
            out = subprocess.run(["gh", "repo", "view", repo, "--json", "visibility", "-q", ".visibility"],
                                 cwd=ROOT, capture_output=True, text=True, timeout=30)
            _PUBLIC[repo] = out.stdout.strip().upper() == "PUBLIC"
        except Exception:
            _PUBLIC[repo] = False
    return _PUBLIC[repo]


def build():
    check()
    out = os.path.join(ROOT, "%s-%s.nvda-addon" % (NAME, version()))
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(MANIFEST, "manifest.ini")
        for top in ("doc", "globalPlugins"):
            for folder, dirs, files in os.walk(os.path.join(ROOT, top)):
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                for name in files:
                    if name.endswith((".pyc", ".bak")):
                        continue
                    full = os.path.join(folder, name)
                    z.write(full, os.path.relpath(full, ROOT).replace(os.sep, "/"))
        text = whats_new()
        if text:
            z.writestr("globalPlugins/weavesShortcuts/whatsnew.txt", text + "\n")
        conf = update_ini()
        if conf:
            z.writestr("globalPlugins/weavesShortcuts/update.ini", conf)
    print("Built", out, "(updates:", "on" if conf else "OFF - no GitHub repository found", ")")
    return out


def run(*cmd):
    print(">", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)


def publish(package, notes):
    tag = "v" + version()
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        sys.exit("This folder is not a git repository. Run: git init, then add your GitHub remote.")
    run("git", "add", "-A", ":!*.nvda-addon")
    # commit only if something changed
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode != 0:
        run("git", "commit", "-m", "Release " + tag)
    run("git", "tag", "-f", tag)
    run("git", "push", "origin", "HEAD")
    run("git", "push", "origin", tag, "--force")
    # replace a release with the same tag, then create it again with the package attached
    subprocess.run(["gh", "release", "delete", tag, "--yes"], cwd=ROOT,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fixed = os.path.join(ROOT, "%s.nvda-addon" % NAME)   # same name every time: one link for good
    with open(package, "rb") as src, open(fixed, "wb") as dst:
        dst.write(src.read())
    run("gh", "release", "create", tag, fixed, "--latest", "--title", "%s %s" % (NAME, version()),
        "--notes", notes or "Weaves Shortcuts %s" % version())
    os.remove(fixed)
    print("Published", tag)
    m = re.search(r"repo=(\S+)", update_ini() or "")
    if m:
        link = "https://github.com/%s/releases/latest/download/%s.nvda-addon" % (m.group(1), NAME)
        print()
        print("Download link (always the newest version):", link)
        show_link(link)


def show_link(link):
    """Copies the link to the clipboard and opens it in a text file."""
    path = os.path.join(ROOT, "download-link.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(link + "\n\nThis link always gives the newest version of Weaves Shortcuts (now %s).\n" % version())
    try:
        subprocess.run(["clip"], input=link.encode("utf-16-le"), check=False)
        print("The link is copied to the clipboard.")
    except Exception:
        pass
    try:
        os.startfile(path)
    except Exception:
        print("The link is in", path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bump", choices=("patch", "minor", "major", "auto"),
                   help="auto: keep the version if it was never published, else raise the last number")
    p.add_argument("--publish", action="store_true")
    p.add_argument("--notes", default="")
    a = p.parse_args()
    if a.bump == "auto":
        if published(version()):
            bump("patch")
        else:
            print("Version", version(), "was not published yet: it is kept.")
    elif a.bump:
        bump(a.bump)
    notes = a.notes.strip()
    if notes:
        write(WHATSNEW, notes + "\n")   # what you typed is also what the users are told
    package = build()
    if a.publish:
        publish(package, notes or whats_new())


if __name__ == "__main__":
    main()
