# -*- coding: UTF-8 -*-
"""Self-update for the office: looks at the newest GitHub release of the add-on's repository
(named in update.ini, which the publish script writes into the package), downloads the
.nvda-addon file and hands it to NVDA, which installs it. No add-on store is involved."""

import json
import os
import re
import tempfile
import urllib.request

API = "https://api.github.com/repos/%s/releases/latest"
TIMEOUT = 20


def _versionTuple(text):
	return tuple(int(x) for x in re.findall(r"\d+", text or "")[:4]) or (0,)


def isNewer(latest, current):
	a, b = _versionTuple(latest), _versionTuple(current)
	n = max(len(a), len(b))
	return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def readConfig(folder):
	"""{'repo': 'owner/name', 'token': ''} from update.ini next to this file, or None."""
	path = os.path.join(folder, "update.ini")
	if not os.path.exists(path):
		return None
	conf = {}
	with open(path, encoding="utf-8") as f:
		for line in f:
			if "=" in line and not line.strip().startswith("#"):
				k, v = line.split("=", 1)
				conf[k.strip().lower()] = v.strip()
	return conf if conf.get("repo") else None


def _request(url, token, accept):
	headers = {"Accept": accept, "User-Agent": "weavesShortcuts-updater"}
	if token:
		headers["Authorization"] = "Bearer " + token
	return urllib.request.Request(url, headers=headers)


def latestRelease(conf):
	"""(version text, asset api url, release notes) of the newest release, or None."""
	with urllib.request.urlopen(_request(API % conf["repo"], conf.get("token"), "application/vnd.github+json"), timeout=TIMEOUT) as r:
		data = json.loads(r.read().decode("utf-8"))
	for asset in data.get("assets", []):
		if asset.get("name", "").endswith(".nvda-addon"):
			return data.get("tag_name", ""), asset["url"], data.get("body") or ""
	return None


def download(conf, assetUrl):
	"""Saves the add-on file in a temporary folder; returns its path."""
	folder = tempfile.mkdtemp(prefix="weavesShortcuts-update-")
	path = os.path.join(folder, "weavesShortcuts-update.nvda-addon")
	with urllib.request.urlopen(_request(assetUrl, conf.get("token"), "application/octet-stream"), timeout=120) as r, open(path, "wb") as f:
		f.write(r.read())
	if os.path.getsize(path) < 1000:
		raise IOError("the downloaded file is too small")
	return path
