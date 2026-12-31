#!/usr/bin/env python3
"""Helpers for scripts/publish.sh. Run with the Python that has fdroidserver
installed, always with -I (downloaded APKs and metadata are untrusted).

  jstore.py apps <apps.yml>                    one tab-separated line per app
  jstore.py fingerprint <apps.yml>             the expected repo fingerprint
  jstore.py verify-apk <apk> <app-id> <metadata.yml> <tag> <builds.tsv>
  jstore.py add-builds <metadata.yml> <builds.tsv>
  jstore.py landing <apps.yml> <config.yml> <repo-dir> <site-dir>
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
    print(f"jstore.py: {msg}", file=sys.stderr)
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
            print(f"jstore.py: warning: {a['id']} is not in the index", file=sys.stderr)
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
        ver = f' <span class="ver">{e(version)}</span>' if version else ""
        # The icon is decorative (the name follows it), hence alt="". The
        # .tilt wrapper gets the 3D press-and-hold effect from the page script.
        rows.append(f"""
      <li class="card app rise" style="--i:{len(rows) + 3}">
        <div class="tilt"><img src="{e(icon_src)}" alt="" width="80" height="80" loading="lazy" draggable="false"></div>
        <div class="info">
          <h3>{e(name)}{ver}</h3>
          <p>{e(summary)}</p>
        </div>
        <p class="links"><a class="chip" href="{e(source)}">Source code</a>
          <a class="chip" href="{e(obtainium_link(a['repo']))}">Add to Obtainium</a></p>
      </li>""")

    # Shown in pairs, as F-Droid clients show it; the pairs are spans without
    # spaces between them, so selecting or copying gives the plain hex string.
    fp_pairs = "".join(f"<span>{fp[i:i + 2]}</span>" for i in range(0, len(fp), 2))
    page = fill(
        PAGE,
        name=e(str(config.get("repo_name", "jStore"))),
        description=e(" ".join(str(config.get("repo_description", "")).split())),
        fdroid_link=e(fdroid_link),
        add_url=e(add_url),
        repo_url=e(repo_url),
        query=e(add_url[len(repo_url):]),
        fingerprint=e(fp),
        fingerprint_pairs=fp_pairs,
        apps="".join(rows) or '\n      <li class="card app">No apps yet.</li>',
    )
    (site / "index.html").write_text(page, encoding="utf-8")
    print(f"landing page: {len(rows)} app(s)")


def fill(template, **values):
    """Put values into the {{name}} placeholders of template. Plain braces
    (CSS, JS) stay as they are; an unknown placeholder is an error."""
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)


# Self-contained on purpose: inline CSS and JS, system fonts, no requests
# beyond the page's own images. Motion is off under prefers-reduced-motion.
PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{{name}}</title>
<meta name="description" content="{{description}}">
<link rel="icon" href="icon.png">
<style>
  :root {
    --bg:#eef2f8; --text:#14203f; --muted:#4a5677; --accent:#0a6aa1;
    --card:rgba(255,255,255,.68); --card-solid:#fff; --border:rgba(20,32,63,.1);
    --inset:rgba(20,32,63,.05); --btn:#1b2748; --btntext:#fff; --btnshadow:rgba(27,39,72,.55);
    --b1:rgba(20,184,166,.34); --b2:rgba(14,165,233,.3); --b3:rgba(255,107,74,.22); --b4:rgba(27,39,72,.16);
    --tile:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='32'%3E%3Crect x='3' y='3' width='26' height='26' rx='5' fill='%2314203f' fill-opacity='.035'/%3E%3C/svg%3E");
    --shadow:0 1px 2px rgba(20,32,63,.05), 0 12px 32px -16px rgba(20,32,63,.25);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg:#0b1222; --text:#eef2fa; --muted:#aab4cc; --accent:#6cc8f7;
      --card:rgba(27,39,72,.55); --card-solid:#18223f; --border:rgba(255,255,255,.09);
      --inset:rgba(0,0,0,.22); --btn:#fbbf24; --btntext:#14203f; --btnshadow:rgba(251,191,36,.35);
      --b1:rgba(20,184,166,.26); --b2:rgba(14,165,233,.24); --b3:rgba(255,107,74,.16); --b4:rgba(168,85,247,.16);
      --tile:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='32'%3E%3Crect x='3' y='3' width='26' height='26' rx='5' fill='%23ffffff' fill-opacity='.03'/%3E%3C/svg%3E");
      --shadow:0 1px 2px rgba(0,0,0,.2), 0 16px 40px -20px rgba(0,0,0,.6);
    }
  }
  * { box-sizing:border-box; }
  html { -webkit-text-size-adjust:100%; }
  body { margin:0; min-height:100vh; background:var(--bg); color:var(--text);
         font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",sans-serif; }

  /* Soft moving mesh in the mosaic colours, with a faint tile grid on top. */
  .backdrop { position:fixed; inset:0; z-index:-1; overflow:hidden; pointer-events:none; background:var(--bg); }
  .backdrop i { position:absolute; width:75vmax; height:75vmax; border-radius:50%;
                background:radial-gradient(closest-side, var(--c), transparent);
                animation:drift 28s ease-in-out infinite alternate; will-change:transform; }
  .backdrop i:nth-child(1) { --c:var(--b1); top:-35vmax; left:-25vmax; }
  .backdrop i:nth-child(2) { --c:var(--b2); top:-30vmax; right:-35vmax; animation-duration:34s; animation-direction:alternate-reverse; }
  .backdrop i:nth-child(3) { --c:var(--b3); bottom:-45vmax; left:-10vmax; animation-duration:40s; }
  .backdrop i:nth-child(4) { --c:var(--b4); bottom:-40vmax; right:-30vmax; animation-duration:31s; animation-direction:alternate-reverse; }
  .backdrop::after { content:""; position:absolute; inset:0; background:var(--tile);
                     -webkit-mask-image:linear-gradient(#000, transparent 70%); mask-image:linear-gradient(#000, transparent 70%); }
  @keyframes drift { to { transform:translate(9vmax, 7vmax) scale(1.12); } }

  main { max-width:760px; margin:0 auto; padding:40px 16px 56px; }
  a { color:var(--accent); text-underline-offset:3px; }
  :focus-visible { outline:3px solid var(--accent); outline-offset:3px; border-radius:6px; }

  .hero { display:flex; gap:20px; align-items:center; }
  .eyebrow { display:flex; align-items:center; gap:10px; margin:0 0 4px; color:var(--muted);
             font-size:.75rem; font-weight:700; letter-spacing:.12em; text-transform:uppercase; }
  .eyebrow b { display:inline-flex; gap:3px; }
  .eyebrow b i { width:8px; height:8px; border-radius:2px; background:var(--c); }
  h1 { margin:0; font-size:clamp(2.4rem, 8vw, 3.25rem); line-height:1.05; font-weight:800; letter-spacing:-.03em; }
  .lead { margin:16px 0 0; max-width:60ch; color:var(--muted); font-size:1.05rem; }
  h2 { margin:0 0 6px; font-size:1.2rem; line-height:1.3; letter-spacing:-.01em; }
  .section-title { margin:40px 4px 12px; }

  .card { background:var(--card); border:1px solid var(--border); border-radius:22px; box-shadow:var(--shadow);
          -webkit-backdrop-filter:blur(18px) saturate(1.4); backdrop-filter:blur(18px) saturate(1.4); }
  @supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))) {
    .card { background:var(--card-solid); }
  }

  /* Add card: the button first on phones, the QR code beside it on wider screens. */
  .add { margin-top:32px; padding:24px; display:grid; gap:20px 28px; grid-template-columns:1fr; }
  .add p { margin:0 0 16px; color:var(--muted); }
  .qr { margin:0; justify-self:start; display:flex; align-items:center; gap:14px; color:var(--muted); font-size:.85rem; }
  .qr figcaption { max-width:16ch; }
  .qr img { width:120px; height:120px; border-radius:14px; background:#fff; padding:6px; box-shadow:var(--shadow); flex:none; }
  @media (min-width:640px) {
    .add { grid-template-columns:1fr auto; padding:28px; }
    .qr { grid-column:2; grid-row:1 / span 2; flex-direction:column; align-self:start; text-align:center; }
    .qr img { width:176px; height:176px; }
    .facts { grid-column:1; }
  }

  .btn { display:inline-flex; align-items:center; gap:10px; padding:14px 24px; border-radius:999px;
         background:var(--btn); color:var(--btntext); text-decoration:none; font-weight:700; font-size:1.05rem;
         box-shadow:inset 0 1px 0 rgba(255,255,255,.18), 0 10px 24px -10px var(--btnshadow);
         transition:transform .15s ease, box-shadow .15s ease, filter .15s ease;
         -webkit-tap-highlight-color:transparent; }
  .btn svg { width:20px; height:20px; flex:none; }
  @media (hover:hover) { .btn:hover { filter:brightness(1.12); box-shadow:inset 0 1px 0 rgba(255,255,255,.18), 0 14px 28px -10px var(--btnshadow); } }
  .btn:active { transform:translateY(1px) scale(.97); filter:brightness(.95); box-shadow:inset 0 2px 6px rgba(0,0,0,.25); }
  .btn:focus-visible { outline-offset:4px; border-radius:999px; }

  .facts { min-width:0; }
  .facts dl { margin:0 0 12px; display:grid; gap:14px; }
  .fact { min-width:0; }
  .fact dt { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:6px;
             font-size:.75rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase; color:var(--muted); }
  .fact dd { margin:0; }
  code { display:block; padding:10px 12px; border-radius:12px; background:var(--inset); border:1px solid var(--border);
         font:.85rem/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; color:var(--text); }
  .addr { word-break:break-all; }
  .addr span { color:var(--muted); }
  .fp { display:grid; grid-template-columns:repeat(8, auto); justify-content:start; gap:0 .9ch; letter-spacing:.04em; }
  .check { margin:0 !important; font-size:.9rem; }

  .copy { display:inline-flex; align-items:center; gap:6px; padding:4px 10px; min-height:30px; border-radius:999px;
          border:1px solid var(--border); background:var(--card-solid); color:var(--text); cursor:pointer;
          font-family:inherit; font-size:.78rem; font-weight:600; line-height:1; letter-spacing:0; text-transform:none; transition:transform .12s ease, background .2s; }
  .copy[hidden] { display:none; }
  .copy svg { width:14px; height:14px; }
  .copy:active { transform:scale(.95); }
  .copy.done { color:#0b7a55; }
  @media (prefers-color-scheme: dark) { .copy.done { color:#5fe0b4; } }
  .vh { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); white-space:nowrap; }

  ul.apps { list-style:none; margin:0; padding:0; display:grid; gap:14px; }
  .app { display:grid; grid-template-columns:auto 1fr; gap:14px 18px; align-items:start; padding:18px; transition:border-color .25s, box-shadow .25s; }
  @media (hover:hover) { .app:hover { border-color:color-mix(in srgb, var(--accent) 35%, var(--border)); } }
  .info { min-width:0; }
  .app h3 { margin:2px 0 2px; font-size:1.2rem; line-height:1.3; }
  .app p { margin:0; color:var(--muted); }
  .ver { display:inline-block; margin-left:6px; padding:1px 8px; border-radius:999px; vertical-align:2px;
         background:var(--inset); border:1px solid var(--border); font-size:.75rem; font-weight:600; color:var(--muted); }
  .app .tilt { grid-row:span 2; }
  .app .links { grid-column:2; display:flex; flex-wrap:wrap; gap:8px; margin:0; }
  .chip { display:inline-block; padding:6px 14px; border-radius:999px; border:1px solid var(--border);
          background:var(--inset); text-decoration:none; font-weight:600; font-size:.9rem; transition:background .2s, transform .12s; }
  @media (hover:hover) { .chip:hover { background:color-mix(in srgb, var(--accent) 12%, transparent); } }
  .chip:active { transform:scale(.96); }
  .chip:focus-visible { border-radius:999px; }

  /* 3D cover tilt: the script sets --rx, --ry (degrees) and --gx, --gy (centre of the soft light spot);
     while the page scrolls, --srx, --sry, --ss (sway, twist, swell) and --sg (how much of the light shows). */
  .tilt { position:relative; flex:none; width:80px; height:80px; border-radius:22%; overflow:hidden;
          transform:perspective(420px) translateY(var(--lift, 0)) rotateX(calc(var(--rx, 0deg) + var(--srx, 0deg))) rotateY(calc(var(--ry, 0deg) + var(--sry, 0deg))) scale(calc(var(--sc, 1) + var(--ss, 0)));
          transition:transform .65s cubic-bezier(.34,1.56,.64,1), box-shadow .45s ease;
          box-shadow:0 8px 18px -8px rgba(15,23,42,.45);
          touch-action:pan-y; -webkit-touch-callout:none; -webkit-user-select:none; user-select:none;
          -webkit-tap-highlight-color:transparent; }
  .tilt::before { content:""; position:absolute; inset:0; z-index:1; border-radius:inherit; pointer-events:none;
                  box-shadow:inset 0 0 0 1px rgba(255,255,255,.14); }
  .tilt img { display:block; width:100%; height:100%; pointer-events:none; }
  .tilt::after { content:""; position:absolute; inset:0; z-index:2; border-radius:inherit; pointer-events:none; opacity:var(--sg, 0);
                 background:radial-gradient(circle farthest-corner at var(--gx, 50%) var(--gy, 0%),
                              rgba(255,255,255,.26), rgba(255,255,255,.1) 35%, rgba(255,255,255,.03) 60%, transparent 85%);
                 transition:opacity .45s ease; }
  .tilt.on { --lift:-4px; --sc:1.07; transition:transform .12s ease-out, box-shadow .3s ease;
             box-shadow:0 22px 34px -14px rgba(15,23,42,.6); will-change:transform; }
  .tilt.on::after { opacity:1; transition:opacity .2s ease; }
  /* Under a finger the icon grows well past it, so the tilt and the light stay visible. */
  .tilt.on.touch { --lift:-14px; --sc:1.5; z-index:5; box-shadow:0 30px 44px -16px rgba(15,23,42,.65); }
  .tilt.on.touch.tap { --lift:-6px; --sc:1.18; }
  /* A mouse click presses the hovering icon in. */
  .tilt.on:not(.touch):active { --lift:0px; --sc:.97; transition:transform .08s ease-out, box-shadow .2s ease; }
  .scrolling .tilt:not(.on) { transition:transform .18s ease-out, box-shadow .45s ease; }
  .scrolling .tilt:not(.on)::after { transition:opacity .18s ease-out; }
  .hero .tilt { width:96px; height:96px; }

  footer { margin:40px 4px 0; color:var(--muted); font-size:.9rem; }
  footer p { margin:0 0 8px; max-width:62ch; }

  .rise { animation:rise .7s cubic-bezier(.2,.8,.2,1) both; animation-delay:calc(var(--i, 0) * 80ms); }
  @keyframes rise { from { opacity:0; transform:translateY(16px); } }

  @media (max-width:420px) {
    main { padding-top:28px; }
    .hero { gap:16px; }
    .hero .tilt { width:76px; height:76px; }
    .add { padding:20px; }
    .app { padding:16px; gap:14px; }
    .app .tilt { grid-row:auto; }
    .app .links { grid-column:1 / -1; }
    .tilt { width:64px; height:64px; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation:none !important; transition:none !important; }
  }
</style>
</head>
<body>
<div class="backdrop" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
<main>
  <header class="hero rise">
    <div class="tilt"><img src="icon.png" alt="" width="96" height="96" draggable="false"></div>
    <div>
      <p class="eyebrow"><b aria-hidden="true"><i style="--c:#14b8a6"></i><i style="--c:#0ea5e9"></i><i style="--c:#ff6b4a"></i><i style="--c:#fbbf24"></i></b>F-Droid repository</p>
      <h1>{{name}}</h1>
    </div>
  </header>
  <p class="lead rise" style="--i:1">{{description}}</p>

  <section class="card add rise" style="--i:2" aria-labelledby="add-title">
    <div class="how">
      <h2 id="add-title">Add this repository</h2>
      <p>On your phone, tap the button. On another device, scan the code with F-Droid, Droid-ify or Neo Store.</p>
      <a class="btn" href="{{fdroid_link}}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>Add to F-Droid</a>
    </div>
    <div class="facts">
    <dl>
      <div class="fact">
        <dt>Address <button class="copy" type="button" data-copy="{{add_url}}" hidden><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg><span class="lbl" aria-live="polite">Copy</span><span class="vh"> address</span></button></dt>
        <dd><code class="addr">{{repo_url}}<span>{{query}}</span></code></dd>
      </div>
      <div class="fact">
        <dt>Fingerprint (SHA-256) <button class="copy" type="button" data-copy="{{fingerprint}}" hidden><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg><span class="lbl" aria-live="polite">Copy</span><span class="vh"> fingerprint</span></button></dt>
        <dd><code class="fp">{{fingerprint_pairs}}</code></dd>
      </div>
    </dl>
    <p class="check">Check that your app shows this fingerprint when you add the repository.</p>
    </div>
    <figure class="qr"><img src="qr.png" alt="QR code of the repository address" width="176" height="176"><figcaption>Scan with F-Droid on another phone</figcaption></figure>
  </section>

  <section aria-labelledby="apps-title">
    <h2 id="apps-title" class="section-title rise" style="--i:3">Apps</h2>
    <ul class="apps">{{apps}}
    </ul>
  </section>

  <footer>
    <p>Every app is signed by its developer: the same APK as on its GitHub releases page,
      so you can switch between GitHub, Obtainium and {{name}} without reinstalling.</p>
  </footer>
</main>
<script>
(() => {
  // Copy buttons (shown only when this script runs).
  const buttons = [...document.querySelectorAll("[data-copy]")];
  for (const b of buttons) {
    const lbl = b.querySelector(".lbl");
    b.hidden = false;
    b.reset = () => { clearTimeout(b.timer); lbl.textContent = "Copy"; b.classList.remove("done"); };
    b.addEventListener("click", async () => {
      for (const o of buttons) if (o !== b) o.reset();
      const text = b.dataset.copy;
      let ok = false;
      try { await navigator.clipboard.writeText(text); ok = true; } catch (_) {
        const t = document.createElement("textarea");
        t.value = text; t.setAttribute("readonly", ""); t.style.cssText = "position:fixed;top:0;opacity:0";
        document.body.append(t); t.select();
        try { ok = document.execCommand("copy"); } catch (_) {}
        t.remove();
      }
      lbl.textContent = ok ? "Copied" : "Copy failed";
      b.classList.toggle("done", ok);
      clearTimeout(b.timer);
      b.timer = setTimeout(b.reset, 1800);
    });
  }

  // 3D cover tilt. Mouse and pen: follows the pointer while hovering.
  // Touch: starts after a short still hold, so a swipe over an icon still scrolls.
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const MAX = 11, MAX_TOUCH = 16, HOLD = 160, SLOP = 8;
  for (const el of document.querySelectorAll(".tilt")) {
    let on = false, timer = 0, frame = 0, box = null, x = .5, y = .5, sx = 0, sy = 0, px = 0, py = 0, max = MAX;
    const paint = () => {
      frame = 0;
      const s = el.style;
      s.setProperty("--rx", ((.5 - y) * 2 * max).toFixed(2) + "deg");
      s.setProperty("--ry", ((x - .5) * 2 * max).toFixed(2) + "deg");
      s.setProperty("--gx", (x * 100).toFixed(1) + "%");
      s.setProperty("--gy", (y * 100).toFixed(1) + "%");
    };
    const aim = (cx, cy) => {
      x = Math.min(1, Math.max(0, (cx - box.left) / box.width));
      y = Math.min(1, Math.max(0, (cy - box.top) / box.height));
      if (!frame) frame = requestAnimationFrame(paint);
    };
    const start = (cx, cy, touch) => {
      if (still.matches) return;
      max = touch ? MAX_TOUCH : MAX;
      el.classList.toggle("touch", !!touch);
      box = el.getBoundingClientRect();  // before the lift, so it stays put
      on = true;
      el.classList.add("on");
      aim(cx, cy);
    };
    const stop = () => {
      clearTimeout(timer); timer = 0;
      if (!on) return;
      on = false;
      cancelAnimationFrame(frame); frame = 0;
      x = y = .5; paint();
      el.classList.remove("on");
    };
    el.addEventListener("pointerenter", e => { if (e.pointerType !== "touch") start(e.clientX, e.clientY); });
    el.addEventListener("pointerleave", e => { if (e.pointerType !== "touch") stop(); });
    el.addEventListener("pointerdown", e => {
      if (e.pointerType !== "touch") return;
      px = sx = e.clientX; py = sy = e.clientY;
      clearTimeout(timer);
      timer = setTimeout(() => { timer = 0; start(sx, sy, true); }, HOLD);
    });
    el.addEventListener("pointermove", e => {
      if (on) aim(e.clientX, e.clientY);
      else if (timer) {
        sx = e.clientX; sy = e.clientY;
        if (Math.hypot(sx - px, sy - py) > SLOP) stop();
      }
    });
    // A quick tap gives a short bounce towards where it landed.
    el.addEventListener("pointerup", e => {
      if (e.pointerType !== "touch") return;
      if (!timer) return stop();
      clearTimeout(timer); timer = 0;
      start(e.clientX, e.clientY, true);
      el.classList.add("tap");
      setTimeout(() => { stop(); el.classList.remove("tap"); }, 170);
    });
    el.addEventListener("pointercancel", e => { if (e.pointerType === "touch") stop(); });
    // Once the tilt holds the finger, the page doesn't scroll and no long-press menu opens.
    el.addEventListener("touchmove", e => { if (on && e.cancelable) e.preventDefault(); }, { passive: false });
    el.addEventListener("contextmenu", e => { if (on || timer) e.preventDefault(); });
  }

  // While the page scrolls, the icons swing in 3D: they lean with the scroll speed, tip towards the
  // middle of the screen by where they are, twist a little each their own way, and spring back once
  // the page stops. A hint that they can be tilted.
  if (!still.matches) {
    const icons = [...document.querySelectorAll(".tilt")], root = document.documentElement;
    const SWAY = 14, POS = 7, TWIST = 5;
    let lastY = scrollY, lastT = 0, v = 0, raf = 0, idle = 0;
    const sway = () => {
      raf = 0;
      const now = performance.now(), y = scrollY;
      if (lastT) v = v * .6 + ((y - lastY) / Math.max(8, now - lastT)) * .4;  // px per ms, smoothed
      lastY = y; lastT = now;
      const a = Math.max(-SWAY, Math.min(SWAY, v * 8)), k = Math.abs(a) / SWAY, h = innerHeight || 1;
      icons.forEach((el, i) => {
        if (el.classList.contains("on")) return;
        const b = el.getBoundingClientRect();
        const pos = Math.max(-1, Math.min(1, ((b.top + b.height / 2) / h) * 2 - 1));  // -1 top .. 1 bottom
        const rx = a + pos * POS * Math.max(k, .35);
        const st = el.style;
        st.setProperty("--srx", rx.toFixed(2) + "deg");
        st.setProperty("--sry", ((i % 2 ? 1 : -1) * TWIST * k).toFixed(2) + "deg");
        st.setProperty("--ss", (.06 * k).toFixed(3));
        st.setProperty("--sg", Math.min(.9, .25 + k).toFixed(2));
        st.setProperty("--gx", (50 + (i % 2 ? 20 : -20) * k).toFixed(1) + "%");
        st.setProperty("--gy", rx > 0 ? "0%" : "100%");
      });
    };
    const settle = () => {
      root.classList.remove("scrolling");
      v = 0; lastT = 0;
      for (const el of icons) {
        const st = el.style;
        st.setProperty("--srx", "0deg"); st.setProperty("--sry", "0deg"); st.setProperty("--ss", "0"); st.setProperty("--sg", "0");
      }
    };
    // Once after loading, each icon nods once, in turn, so a page too short to scroll shows it too.
    icons.forEach((el, i) => setTimeout(() => {
      if (el.classList.contains("on") || root.classList.contains("scrolling")) return;
      el.style.setProperty("--srx", "-9deg"); el.style.setProperty("--sg", ".7");
      el.style.setProperty("--gx", "50%"); el.style.setProperty("--gy", "100%");
      setTimeout(() => { if (!root.classList.contains("scrolling")) { el.style.setProperty("--srx", "0deg"); el.style.setProperty("--sg", "0"); } }, 260);
    }, 900 + i * 140));
    addEventListener("scroll", () => {
      root.classList.add("scrolling");
      if (!raf) raf = requestAnimationFrame(sway);
      clearTimeout(idle);
      idle = setTimeout(settle, 140);
    }, { passive: true });
  }
})();
</script>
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
