#!/usr/bin/env python3
"""Helpers for scripts/publish.sh. Run with the Python that has fdroidserver
installed, always with -I (downloaded APKs and metadata are untrusted).

  japps.py apps <apps.yml>                    one tab-separated line per app
  japps.py fingerprint <apps.yml>             the expected repo fingerprint
  japps.py verify-apk <apk> <app-id> <metadata.yml> <tag> <builds.tsv>
  japps.py add-builds <metadata.yml> <builds.tsv>
  japps.py landing <apps.yml> <config.yml> <repo-dir> <site-dir>
"""
import html
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
REPO_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
GLOB_RE = re.compile(r"^[A-Za-z0-9._*?-]+$")
PATH_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def die(msg):
    print(f"japps.py: {msg}", file=sys.stderr)
    sys.exit(1)


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_apps(path):
    data = load_yaml(path)
    apps = data.get("apps") or []
    seen = set()
    out = []
    for a in apps:
        app_id = str(a.get("id", ""))
        repo = str(a.get("repo", ""))
        asset = str(a.get("asset", ""))
        fastlane = str(a.get("fastlane", "fastlane/metadata/android")).strip("/")
        keep = int(a.get("keep", 3))
        if not ID_RE.match(app_id):
            die(f"bad app id {app_id!r}")
        if app_id in seen:
            die(f"app {app_id} listed twice")
        seen.add(app_id)
        if not REPO_RE.match(repo):
            die(f"{app_id}: bad repo {repo!r} (want owner/name)")
        if not GLOB_RE.match(asset) or "/" in asset:
            die(f"{app_id}: bad asset pattern {asset!r}")
        if not PATH_RE.match(fastlane) or ".." in fastlane.split("/"):
            die(f"{app_id}: bad fastlane path {fastlane!r}")
        if not 1 <= keep <= 20:
            die(f"{app_id}: keep must be 1..20")
        out.append(dict(id=app_id, repo=repo, asset=asset, fastlane=fastlane, keep=keep))
    if not out:
        die("apps.yml lists no apps")
    return data, out


def cmd_apps(apps_yml):
    _, apps = load_apps(apps_yml)
    for a in apps:
        print("\t".join([a["id"], a["repo"], a["asset"], a["fastlane"], str(a["keep"])]))


def cmd_fingerprint(apps_yml):
    fp = str(load_yaml(apps_yml).get("repo_fingerprint", "")).lower().replace(":", "")
    if not HEX64_RE.match(fp):
        die("apps.yml: repo_fingerprint must be 64 hex digits")
    print(fp)


def cmd_verify_apk(apk, app_id, metadata_yml, tag, builds_tsv):
    """Exit 0 only if the APK is app_id and signed by an allowed key; then
    append "versionCode, versionName, tag" to builds_tsv."""
    from fdroidserver import common

    allowed = load_yaml(metadata_yml).get("AllowedAPKSigningKeys") or []
    if isinstance(allowed, str):
        allowed = [allowed]
    allowed = {str(k).lower().replace(":", "") for k in allowed}
    if not allowed:
        die(f"{metadata_yml}: AllowedAPKSigningKeys is empty; refusing to publish unverified APKs")
    try:
        found_id, version_code, version_name = common.get_apk_id(apk)
    except Exception as e:  # noqa: BLE001 - any parse failure means "reject"
        die(f"{apk}: can't read APK ({e})")
    if found_id != app_id:
        die(f"{apk}: package is {found_id!r}, expected {app_id!r}")
    signer = common.apk_signer_fingerprint(apk)
    if not signer:
        die(f"{apk}: no usable signature")
    if signer.lower() not in allowed:
        die(f"{apk}: signed by {signer}, which is not in AllowedAPKSigningKeys")
    with open(builds_tsv, "a", encoding="utf-8") as f:
        f.write(f"{int(version_code)}\t{version_name}\t{tag}\n")
    print(f"ok {app_id} {version_name} ({version_code}) signer {signer}")


def cmd_add_builds(metadata_yml, builds_tsv):
    """Add a Builds entry per published APK to the working copy of the app's
    metadata. A binary repo builds nothing, but fdroidserver only attaches the
    fastlane changelogs/<versionCode>.txt ("What's new") to versions that have
    a Builds entry. commit is the release tag the APK came from."""
    meta = load_yaml(metadata_yml)
    builds = {}
    with open(builds_tsv, encoding="utf-8") as f:
        for line in f:
            code, name, tag = line.rstrip("\n").split("\t")
            builds[int(code)] = {"versionName": name, "versionCode": int(code), "commit": tag}
    meta["Builds"] = [builds[c] for c in sorted(builds)]
    with open(metadata_yml, "w", encoding="utf-8") as f:
        yaml.safe_dump(meta, f, sort_keys=False, allow_unicode=True)


def localized(value, prefer=("en-US", "en", "en-GB")):
    if isinstance(value, dict):
        for k in prefer:
            if k in value:
                return value[k]
        return next(iter(value.values()), None) if value else None
    return value


def obtainium_link(repo):
    return ("https://apps.obtainium.imranr.dev/redirect?r=obtainium://add/"
            f"https://github.com/{repo}")


def cmd_landing(apps_yml, config_yml, repo_dir, site_dir):
    import qrcode

    data, apps = load_apps(apps_yml)
    config = load_yaml(config_yml)
    repo_url = str(config["repo_url"]).rstrip("/")
    fp = str(data["repo_fingerprint"]).upper()
    repo_dir, site = Path(repo_dir), Path(site_dir)
    index = json.loads((repo_dir / "index-v2.json").read_text(encoding="utf-8"))

    # The repo URL with the fingerprint is what F-Droid clients expect from a
    # QR code or link; fdroidrepos:// opens the client directly.
    add_url = f"{repo_url}?fingerprint={fp}"
    fdroid_link = "fdroidrepos://" + repo_url.split("://", 1)[1] + f"?fingerprint={fp}"

    site.mkdir(parents=True, exist_ok=True)
    qr = qrcode.QRCode(border=2, box_size=8, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(add_url)
    qr.make(fit=True)
    qr.make_image(fill_color="black", back_color="white").save(site / "qr.png")
    shutil.copyfile(repo_dir / "icons" / "icon.png", site / "icon.png")

    e = html.escape
    rows = []
    for a in apps:
        pkg = index.get("packages", {}).get(a["id"])
        if not pkg:
            print(f"japps.py: warning: {a['id']} is not in the index", file=sys.stderr)
            continue
        meta = pkg.get("metadata", {})
        name = localized(meta.get("name")) or a["id"]
        summary = localized(meta.get("summary")) or ""
        icon = localized(meta.get("icon")) or {}
        icon_src = f"repo{icon['name']}" if isinstance(icon, dict) and icon.get("name") else "icon.png"
        versions = sorted(pkg.get("versions", {}).values(),
                          key=lambda v: v.get("manifest", {}).get("versionCode", 0), reverse=True)
        version = versions[0]["manifest"].get("versionName", "") if versions else ""
        source = meta.get("sourceCode") or f"https://github.com/{a['repo']}"
        rows.append(f"""
      <li class="app">
        <img src="{e(icon_src)}" alt="" width="64" height="64" loading="lazy">
        <div class="info">
          <h3>{e(name)} <span class="ver">{e(version)}</span></h3>
          <p>{e(summary)}</p>
          <p class="links"><a href="{e(source)}">Source code</a>
            <a href="{e(obtainium_link(a['repo']))}">Add to Obtainium</a></p>
        </div>
      </li>""")

    fp_spaced = " ".join(fp[i:i + 2] for i in range(0, len(fp), 2))
    page = PAGE.format(
        name=e(str(config.get("repo_name", "jApps"))),
        description=e(" ".join(str(config.get("repo_description", "")).split())),
        fdroid_link=e(fdroid_link),
        add_url=e(add_url),
        repo_url=e(repo_url),
        fingerprint=e(fp_spaced),
        apps="".join(rows) or "<li>No apps yet.</li>",
    )
    (site / "index.html").write_text(page, encoding="utf-8")
    print(f"landing page: {len(rows)} app(s)")


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name}</title>
<meta name="description" content="{description}">
<link rel="icon" href="icon.png">
<style>
  :root {{ --bg:#f6f7fb; --card:#fff; --text:#1b2748; --muted:#5b6582; --accent:#0e7fc0;
          --border:#dfe3ee; --btn:#1b2748; --btntext:#fff; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg:#111829; --card:#1b2748; --text:#eef1f8; --muted:#a8b1c9; --accent:#5cc3f5;
            --border:#2c3a63; --btn:#fbbf24; --btntext:#1b2748; }}
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text);
         font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }}
  main {{ max-width:720px; margin:0 auto; padding:32px 16px 48px; }}
  header {{ display:flex; gap:16px; align-items:flex-start; }}
  header img {{ width:72px; height:72px; border-radius:16px; }}
  h1 {{ margin:0; font-size:2rem; }}
  .lead {{ margin:4px 0 0; color:var(--muted); }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:16px;
          padding:20px; margin-top:24px; }}
  .add {{ display:flex; gap:20px; flex-wrap:wrap; align-items:center; }}
  .add .qr {{ width:180px; height:180px; border-radius:8px; background:#fff; padding:4px; }}
  .add .how {{ flex:1 1 240px; min-width:0; }}
  .btn {{ display:inline-block; background:var(--btn); color:var(--btntext); text-decoration:none;
         font-weight:600; padding:12px 20px; border-radius:999px; }}
  code, .fp {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:.85rem;
              word-break:break-all; }}
  .fp {{ color:var(--muted); word-break:normal; }}
  h2 {{ font-size:1.25rem; margin:0 0 8px; }}
  ul.apps {{ list-style:none; padding:0; margin:0; }}
  .app {{ display:flex; gap:16px; padding:12px 0; border-top:1px solid var(--border); }}
  .app:first-child {{ border-top:0; }}
  .app img {{ border-radius:14px; flex:none; }}
  .app h3 {{ margin:0; font-size:1.1rem; }}
  .app p {{ margin:2px 0; color:var(--muted); }}
  .ver {{ font-weight:400; color:var(--muted); font-size:.9rem; }}
  .links a {{ margin-right:16px; white-space:nowrap; display:inline-block; }}
  a {{ color:var(--accent); }}
  footer {{ margin-top:24px; color:var(--muted); font-size:.9rem; }}
</style>
</head>
<body>
<main>
  <header>
    <img src="icon.png" alt="">
    <div><h1>{name}</h1><p class="lead">{description}</p></div>
  </header>

  <section class="card add">
    <img class="qr" src="qr.png" alt="QR code of the repository address">
    <div class="how">
      <h2>Add this repository</h2>
      <p>On your phone, tap the button. Or scan the code with F-Droid, Droid-ify or Neo Store.</p>
      <p><a class="btn" href="{fdroid_link}">Add to F-Droid</a></p>
      <p>Address: <code>{add_url}</code></p>
      <p class="fp">Fingerprint: {fingerprint}</p>
    </div>
  </section>

  <section class="card">
    <h2>Apps</h2>
    <ul class="apps">{apps}
    </ul>
  </section>

  <footer>Every app is signed by its developer, the same APK as on its GitHub releases page,
    so you can switch between GitHub, Obtainium and {name} without reinstalling.</footer>
</main>
</body>
</html>
"""


def main(argv):
    if len(argv) < 2:
        die(__doc__)
    cmd, args = argv[1], argv[2:]
    table = {
        "apps": (cmd_apps, 1),
        "fingerprint": (cmd_fingerprint, 1),
        "verify-apk": (cmd_verify_apk, 5),
        "add-builds": (cmd_add_builds, 2),
        "landing": (cmd_landing, 4),
    }
    if cmd not in table or len(args) != table[cmd][1]:
        die(__doc__)
    table[cmd][0](*args)


if __name__ == "__main__":
    main(sys.argv)
