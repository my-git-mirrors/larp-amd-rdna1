"""Publish packaged files and their links on a GitLab release."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

api = os.environ["CI_API_V4_URL"]
project = os.environ["CI_PROJECT_ID"]
tag = os.environ["RELEASE_TAG"]
token = os.environ["CI_JOB_TOKEN"]
base = f"{api}/projects/{project}"
encoded_tag = quote(tag, safe="")


def request(url, method="GET", data=None, content_type="application/json"):
    headers = {"JOB-TOKEN": token, "Content-Type": content_type}
    with urlopen(Request(url, data=data, headers=headers, method=method), timeout=120) as response:
        return json.load(response)


release_url = f"{base}/releases/{encoded_tag}"
try:
    release = request(release_url)
except HTTPError as exc:
    if exc.code != 404:
        raise
    release = request(f"{base}/releases", "POST", json.dumps({"name": tag, "tag_name": tag, "description": os.environ["RELEASE_NOTES"]}).encode())
else:
    request(release_url, "PUT", json.dumps({"description": os.environ["RELEASE_NOTES"]}).encode())

links = {link["name"]: link for link in release["assets"]["links"]}
files = [path for path in Path("output").iterdir() if path.is_file()]
if not files:
    raise RuntimeError("No release files found")
for path in files:
    name = quote(path.name, safe="")
    url = f"{base}/packages/generic/larp-appimage/{encoded_tag}/{name}"
    request(url, "PUT", path.read_bytes(), "application/octet-stream")
    payload = json.dumps({"name": path.name, "url": url}).encode()
    if path.name in links:
        request(f"{release_url}/assets/links/{links[path.name]['id']}", "PUT", payload)
    else:
        request(f"{release_url}/assets/links", "POST", payload)
