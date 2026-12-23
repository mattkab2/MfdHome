# Releasing

This page is for maintainers.
Feature branches merge into `main` by pull request, and a release is a pull request that only changes the version.

Home Assistant reads the version from `addon/config.yaml` on `main`, and then builds the add-on from the tag `v<version>`.
For this reason, only a release pull request may change the add-on's version or `addon/Dockerfile`.

1. **Bump the version** on a `release/<version>` branch, in five places:
   - `pyproject.toml`
   - `addon/config.yaml`
   - `BUILD_VERSION` in `addon/Dockerfile`
   - The heading in `addon/CHANGELOG.md`, dropping "unreleased"
   - "Latest release" in `CLAUDE.md`
2. **Test** with `poetry run pytest`, `poetry run ruff check .` and `poetry run mypy src`.
3. **Merge** the pull request into `main` with a merge commit.
4. **Tag the merge commit** straight away, because an update fails until the tag exists:

   ```bash
   git fetch origin
   git tag -a v<version> -m "mfdhome <version>" origin/main
   git push origin v<version>
   ```

5. **Update in Home Assistant.** Under Settings → Apps → App store, choose ⋮ → Check for updates, and then MFD Home → Update. The image takes a few minutes to build on a Raspberry Pi 5.
6. **Check** the add-on's Log tab and `http://homeassistant.local:8099/`.

A fix that is needed while `main` holds unreleased features ships with them, as part of the next minor release.

## Releases that change the config format

An old add-on can't load the new format, and a new add-on can't load the old one.
Push the changed config first, and then update the add-on.
In between, the running add-on logs that the new config doesn't load and keeps serving the previous one.
If it restarts before the update, the displays show a CONFIG ERROR page until the update is done.

Add an entry with a before and after example to [upgrading.md](upgrading.md).
