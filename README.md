# jStore

An F-Droid repository for apps by Jacksoor. Free software, signed by the
developer.

**Website:** <https://jacksoor.github.io/jStore/>

## Add jStore to your app store

On your phone, open <https://jacksoor.github.io/jStore/> and tap **Add to
F-Droid**, or scan the QR code there. You can also add it by hand:

- **Address:** `https://jacksoor.github.io/jStore/repo`
- **Fingerprint (SHA-256):**
  `CD90EDCD095EF14AFB3CA1563A3FD09BC9AA8001459F6A756B936AE5B790A737`

Check that your app shows this fingerprint when you add the repository.

Clients that work: [F-Droid](https://f-droid.org/),
[Droid-ify](https://github.com/Droid-ify/client) and
[Neo Store](https://github.com/NeoApplications/Neo-Store), or any other
client for F-Droid repositories.

**Obtainium:** you can follow a single app straight from its GitHub releases
(the "Add to Obtainium" link next to each app on the website), or follow the
whole jStore repository: in Obtainium add an app, pick the source
"F-Droid third-party repo", and enter the address above.

## Apps

| App | What it is | Source |
| --- | --- | --- |
| Tessera | Home screen with stable folders, drawer tabs, hidden tabs and themed icons | [Jacksoor/Tessera](https://github.com/Jacksoor/Tessera) · [Add to Obtainium](https://apps.obtainium.imranr.dev/redirect?r=obtainium://add/https://github.com/Jacksoor/Tessera) |
| File Traveler | File manager for local storage, SFTP, FTP(S), SMB and WebDAV, based on Voyager | [Jacksoor/Traveler](https://github.com/Jacksoor/Traveler) · [Add to Obtainium](https://apps.obtainium.imranr.dev/redirect?r=obtainium://add/https://github.com/Jacksoor/Traveler) |

## Same app, same signature

jStore builds nothing. It publishes the signed release APKs from each app's
GitHub releases page, unchanged. The apps keep their developer's signature,
so you can switch between GitHub, Obtainium and jStore without uninstalling.
Before an APK goes into the repository, the publish script checks that it is
the right app and that it is signed with the key listed in the app's
`AllowedAPKSigningKeys`; if not, the run stops and nothing is published.

jStore signs only its index (the list of apps) with its own key, shown above.

## How it works

`.github/workflows/publish.yml` runs every day, on demand, when this repo
changes, and when an app repo sends a `repository_dispatch` event of type
`app-released`. It runs `scripts/publish.sh`, which:

1. downloads the newest 3 releases of each app in `apps.yml` with `gh`,
2. checks each APK's package name and signer,
3. copies the app's fastlane metadata (name, description, icon, screenshots,
   changelogs) from its repo, so nothing is written twice,
4. runs `fdroid update` with the repo key from the secrets,
5. writes the website (`index.html`, QR code) around `repo/` and `archive/`.

The workflow then deploys the result to GitHub Pages. Older versions move to
the archive (`archive_older: 3` in `config.yml`).

### Files

| File | What it holds |
| --- | --- |
| `config.yml` | fdroidserver settings: name, description, address, archive |
| `apps.yml` | the apps: GitHub repo, APK file pattern, fastlane folder; the repo fingerprint |
| `metadata/<appId>.yml` | the F-Droid fields fastlane doesn't cover: license, links, categories, allowed signing key |
| `icon.png` | the repo icon (`scripts/make_icon.py` draws it) |
| `scripts/publish.sh` | the whole build, shared by CI and local runs |
| `scripts/jstore.py` | helpers: reads `apps.yml`, checks APKs, writes the website |

## Add an app

1. The app's GitHub repo must be public, attach a signed release APK to each
   release, and keep fastlane metadata (`fastlane/metadata/android/<locale>/`
   with `title.txt`, `short_description.txt`, `full_description.txt`,
   `images/icon.png`, `images/phoneScreenshots/`, `changelogs/<versionCode>.txt`).
2. Add it to `apps.yml`.
3. Add `metadata/<appId>.yml` with License, AuthorName, SourceCode,
   IssueTracker, Changelog, Categories and `AllowedAPKSigningKeys`: the SHA-256
   of the app's signing certificate (`apksigner verify --print-certs app.apk`,
   the "SHA-256 digest" line, lower case without colons).
4. Push. The workflow publishes it.

To publish right after a release, the app's release workflow can ping jStore:

```yaml
- run: gh api repos/Jacksoor/jStore/dispatches -f event_type=app-released
  env:
    GH_TOKEN: ${{ secrets.JAPPS_DISPATCH_TOKEN }}  # fine-grained token with Contents: write on Jacksoor/jStore
```

## Secrets

The workflow needs four repository secrets (Settings → Secrets and variables
→ Actions):

| Secret | Value |
| --- | --- |
| `JAPPS_KEYSTORE_BASE64` | the repo keystore, base64 (`base64 -i japps.jks`) |
| `JAPPS_KEYSTORE_PASSWORD` | its store password |
| `JAPPS_KEY_ALIAS` | `japps` |
| `JAPPS_KEY_PASSWORD` | its key password |

The secrets, the key alias and the keystore file keep the repository's first
name, jApps.

The keystore and its passwords are never committed. `publish.sh` refuses to
sign with a key whose certificate doesn't match `repo_fingerprint` in
`apps.yml`.

## Run it locally

```sh
python3 -m venv /tmp/fdroid && /tmp/fdroid/bin/pip install -r requirements.txt
export PYTHON=/tmp/fdroid/bin/python FDROID=/tmp/fdroid/bin/fdroid
export ANDROID_HOME=~/Library/Android/sdk          # for apksigner
export JAPPS_KEYSTORE_FILE=~/path/to/japps.jks JAPPS_KEY_ALIAS=japps
export JAPPS_KEYSTORE_PASSWORD=... JAPPS_KEY_PASSWORD=...
scripts/publish.sh
python3 -m http.server --bind 127.0.0.1 --directory build/site
```

## Rotating keys

**An app's signing key** (rare; Android itself only allows it through key
rotation): add the new certificate's SHA-256 to the app's
`AllowedAPKSigningKeys` (it takes a list), publish, and remove the old one
once no published version uses it.

**The jStore repo key:** F-Droid clients pin the fingerprint when you add the
repository, so a new key means everyone has to remove jStore and add it again.
Only do this if the key is lost or leaked:

1. Make a new keystore (`keytool -genkeypair -keystore jstore.jks -storetype PKCS12
   -alias jstore -keyalg RSA -keysize 4096 -validity 10950`).
2. Update the four secrets.
3. Put the new fingerprint into `apps.yml` (`repo_fingerprint`), the comment in
   `config.yml`, and this README.
4. Push, and tell users to re-add the repository.

## License

The scripts and configuration here are GPL-3.0 (see `LICENSE`). Each app has
its own license, shown in the app store.
