#!/usr/bin/env bash
# Build the jStore F-Droid repository and its landing page.
# CI (.github/workflows/publish.yml) and local runs both use this script.
#
# Needs: bash, git, gh (logged in, or GH_TOKEN set), keytool, shasum or
# sha256sum, apksigner (Android build-tools, found via ANDROID_HOME), and a
# Python with fdroidserver and qrcode (requirements.txt).
#
# Environment:
#   JAPPS_KEYSTORE_BASE64   the repo keystore, base64   } one of these two
#   JAPPS_KEYSTORE_FILE     path to the repo keystore   }
#   JAPPS_KEYSTORE_PASSWORD, JAPPS_KEY_ALIAS, JAPPS_KEY_PASSWORD
#   PYTHON   Python with fdroidserver (default: python3)
#   FDROID   the fdroid command (default: fdroid)
#   BUILD_DIR  where everything goes (default: ./build). Inside it:
#     work/       fdroid's working folder (work/tmp keeps the APK cache, i.e.
#                 the "added" dates; CI caches it between runs)
#     downloads/  release APKs and fastlane checkouts (wiped every run)
#     site/       the finished website: index.html, qr.png, repo/, archive/
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
FDROID="${FDROID:-fdroid}"
BUILD="${BUILD_DIR:-$ROOT/build}"
WORK="$BUILD/work"
DL="$BUILD/downloads"
SITE="$BUILD/site"

log() { printf '\n==> %s\n' "$*"; }
warn() { if [ -n "${GITHUB_ACTIONS:-}" ]; then echo "::warning::$*"; else echo "warning: $*" >&2; fi; }
fail() { if [ -n "${GITHUB_ACTIONS:-}" ]; then echo "::error::$*"; else echo "error: $*" >&2; fi; exit 1; }
helper() { "$PYTHON" -I "$ROOT/scripts/jstore.py" "$@"; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum | cut -d' ' -f1; else shasum -a 256 | cut -d' ' -f1; fi; }

for v in JAPPS_KEYSTORE_PASSWORD JAPPS_KEY_ALIAS JAPPS_KEY_PASSWORD; do
  [ -n "${!v:-}" ] || fail "$v is not set"
done
command -v gh >/dev/null || fail "gh is not installed"

# --- fresh folders (keep work/tmp: fdroid's cache of first-seen dates) -------
rm -rf "$WORK/repo" "$WORK/archive" "$WORK/metadata" "$WORK/config.yml" \
       "$WORK/icon.png" "$WORK/keystore.p12" "$DL" "$SITE"
mkdir -p "$WORK/repo" "$WORK/metadata" "$DL" "$SITE"

# --- repo signing key ------------------------------------------------------
KEYSTORE="$WORK/keystore.p12"
trap 'rm -f "$KEYSTORE"' EXIT
if [ -n "${JAPPS_KEYSTORE_BASE64:-}" ]; then
  (umask 077; printf '%s' "$JAPPS_KEYSTORE_BASE64" | tr -d ' \r\n' | base64 -d > "$KEYSTORE")
elif [ -n "${JAPPS_KEYSTORE_FILE:-}" ]; then
  (umask 077; cp "$JAPPS_KEYSTORE_FILE" "$KEYSTORE")
else
  fail "set JAPPS_KEYSTORE_BASE64 or JAPPS_KEYSTORE_FILE"
fi

log "Checking the repo signing key"
expected_fp="$(helper fingerprint "$ROOT/apps.yml")"
actual_fp="$(keytool -exportcert -keystore "$KEYSTORE" -alias "$JAPPS_KEY_ALIAS" \
  -storepass:env JAPPS_KEYSTORE_PASSWORD 2>/dev/null | sha256)"
[ "$actual_fp" = "$expected_fp" ] ||
  fail "the keystore's certificate is $actual_fp, but apps.yml expects $expected_fp"
echo "repo fingerprint: $actual_fp"

# --- fdroid config: committed settings + signing entries from the environment
cp "$ROOT/config.yml" "$WORK/config.yml"
cat >> "$WORK/config.yml" <<EOF

# Added by scripts/publish.sh; values come from the environment.
keystore: $KEYSTORE
keystorepass: {env: JAPPS_KEYSTORE_PASSWORD}
keypass: {env: JAPPS_KEY_PASSWORD}
repo_keyalias: {env: JAPPS_KEY_ALIAS}
EOF
chmod 600 "$WORK/config.yml"
cp "$ROOT/icon.png" "$WORK/icon.png"

# --- apps --------------------------------------------------------------------
helper apps "$ROOT/apps.yml" > "$DL/apps.tsv"
while IFS=$'\t' read -r app_id repo asset fastlane keep; do
  log "$app_id from $repo"
  [ -f "$ROOT/metadata/$app_id.yml" ] || fail "metadata/$app_id.yml is missing"
  cp "$ROOT/metadata/$app_id.yml" "$WORK/metadata/"

  tags="$(gh release list -R "$repo" --exclude-drafts --exclude-pre-releases \
            --limit "$keep" --json tagName --jq '.[].tagName')"
  [ -n "$tags" ] || fail "$repo has no published releases"
  count=0
  builds="$DL/$app_id/builds.tsv"
  mkdir -p "$DL/$app_id"
  : > "$builds"
  for tag in $tags; do
    dir="$DL/$app_id/apks/$tag"
    mkdir -p "$dir"
    # A release without a matching APK is skipped; a failed download is an error.
    names="$(gh release view "$tag" -R "$repo" --json assets --jq '.assets[].name')"
    matched=no
    for n in $names; do
      # shellcheck disable=SC2053  # $asset is a glob on purpose
      [[ "$n" == $asset ]] && matched=yes
    done
    if [ "$matched" = no ]; then
      warn "$repo $tag: no asset matching $asset, skipped"
      continue
    fi
    gh release download "$tag" -R "$repo" -p "$asset" -D "$dir" ||
      fail "$repo $tag: download failed"
    for apk in "$dir"/*.apk; do
      [ -f "$apk" ] || continue
      # Only APKs that are this app and carry the developer's signature.
      helper verify-apk "$apk" "$app_id" "$ROOT/metadata/$app_id.yml" "$tag" "$builds" ||
        fail "$repo $tag: $(basename "$apk") failed verification; not publishing"
      cp "$apk" "$WORK/repo/"
      count=$((count + 1))
    done
  done
  [ "$count" -gt 0 ] || fail "$app_id: no APKs to publish"
  helper add-builds "$WORK/metadata/$app_id.yml" "$builds"

  # Description, icon, screenshots and changelogs from the app's fastlane folder.
  src="$DL/$app_id/source"
  git clone --quiet --depth 1 --filter=blob:none --sparse "https://github.com/$repo.git" "$src"
  git -C "$src" sparse-checkout set "$fastlane"
  [ -d "$src/$fastlane" ] || fail "$repo has no $fastlane folder"
  mkdir -p "$WORK/metadata/$app_id"
  cp -R "$src/$fastlane/." "$WORK/metadata/$app_id/"
  find "$WORK/metadata/$app_id" -type l -delete   # no links out of the folder
done < "$DL/apps.tsv"

# --- index -------------------------------------------------------------------
log "fdroid update"
(cd "$WORK" && "$FDROID" update --pretty)
[ -f "$WORK/repo/index-v2.json" ] && [ -f "$WORK/repo/entry.jar" ] ||
  fail "fdroid update didn't produce a signed index"

# --- website -----------------------------------------------------------------
log "Landing page"
cp -R "$WORK/repo" "$SITE/repo"
[ -d "$WORK/archive" ] && cp -R "$WORK/archive" "$SITE/archive"
helper landing "$ROOT/apps.yml" "$ROOT/config.yml" "$WORK/repo" "$SITE"
log "Done: $SITE"
