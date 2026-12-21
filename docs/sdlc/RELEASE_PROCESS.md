# Release Process

This document describes the release process for this repository.

## Versioning

We follow [Semantic Versioning](https://semver.org/):

- **MAJOR**: Breaking changes
- **MINOR**: New features (backward compatible)
- **PATCH**: Bug fixes (backward compatible)

## Release Steps

1. **Prepare Release**
   - Update version numbers
   - Update CHANGELOG.md
   - Ensure all tests pass
   - Ensure CI checks pass

2. **Create Release Tag**

   ```bash
   git tag -a v1.0.0 -m "Release v1.0.0"
   git push origin v1.0.0
   ```

3. **Create GitHub Release**
   - Go to Releases page
   - Click "Draft a new release"
   - Select the tag
   - Add release notes from CHANGELOG.md
   - Publish release

4. **Post-Release**
   - Update documentation if needed
   - Announce release (if applicable)

## Release Checklist

See [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) for detailed checklist.

## Automated Releases

Releases are fully automated via GitHub Actions workflow
`.github/workflows/release.yml`.

### Automation Features

1. **Automatic Version Detection**
   - Analyzes commits since last tag
   - Determines version bump (major/minor/patch) from conventional commits
   - Major: Breaking changes (`!` or `BREAKING CHANGE:`)
   - Minor: New features (`feat:`)
   - Patch: Bug fixes and other changes

2. **Automatic Tag Creation**
   - Creates semantic version tag (e.g., `v1.2.3`)
   - Pushes tag to repository

3. **Automatic Release Notes Generation**
   - Extracts from `CHANGELOG.md` (preferred method)
   - Falls back to commit messages if CHANGELOG.md extraction fails
   - Includes full changelog comparison links
   - Creates GitHub Release with notes

4. **CHANGELOG.md Integration**
   - Extracts from `[Unreleased]` section
   - Extracts from version-specific sections
   - Handles missing CHANGELOG.md gracefully

### Release Workflow

The release workflow triggers automatically on every push to `main` branch
(excluding documentation-only changes).

**To skip a release**: Include `[skip release]` in the commit message.

### Manual Release Process

If automated releases are not desired, follow the manual process:

1. Update `CHANGELOG.md` with new version section
2. Create and push tag: `git tag -a v1.0.0 -m "Release v1.0.0" && git push origin v1.0.0`
3. Create GitHub Release manually with notes from CHANGELOG.md

### Related Documentation

- [Changelog Guide](../CHANGELOG_GUIDE.md) - How to maintain CHANGELOG.md
- [Conventional Commits](../../CONTRIBUTING.md#commit-messages) - Commit message format
