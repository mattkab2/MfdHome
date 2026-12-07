# Releasing

Trunk-based: feature branches merge into `main` by pull request; a release
is a pull request that only bumps the version. Home Assistant reads
`addon/config.yaml` on `main`, and the Supervisor builds the release tagged
`v<version>` on the device, so only release pull requests change the add-on
version or `addon/Dockerfile`.

1. **Bump** on a `release/<version>` branch off `main`, in five places:
   `pyproject.toml`, `addon/config.yaml`, `BUILD_VERSION` in
   `addon/Dockerfile`, the heading in `addon/CHANGELOG.md` (drop
   "unreleased") and "Latest release" in `CLAUDE.md`. Run `poetry run pytest`,
   `poetry run ruff check .` and `poetry run mypy src`.
2. **Merge** the pull request into `main` with a merge commit.
3. **Tag the merge commit** straight away (the Supervisor clones the tag as
   soon as an update starts):

   ```bash
   git fetch origin
   git tag -a v<version> -m "mfdhome <version>" origin/main
   git push origin v<version>
   ```

4. **Update in Home Assistant:** Settings → Apps → App store, ⋮ → Check for
   updates, then MFD Home → Update. The image builds on the device (a few
   minutes on a Raspberry Pi 5), and the add-on restarts and pulls the house
   config.
5. **Check** the add-on's Log tab and `http://homeassistant.local:8099/`.

A fix needed while `main` holds unreleased features ships with them: cut
that minor release, then the fix as the next patch.

When a release changes the config format (the changelog says so), the old
add-on rejects the new format and the new one the old. Push the config
first: the running add-on logs that the new config doesn't load and keeps
serving the old one. Then update the add-on, which starts on the new
config. (Before 0.8, and on any restart in between, an add-on fails on a
config it can't load.)
