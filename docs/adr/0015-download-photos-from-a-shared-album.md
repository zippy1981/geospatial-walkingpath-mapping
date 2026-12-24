# 0015. Download photos from a Google Photos shared album, and never commit them

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

The photographs of the entrances are kept in a Google Photos shared album. They are
several megabytes each, and would bloat the repository's history permanently. The
repository is public, while the album is only visible to people who have its link.

## Decision

- `walkpath photos download` downloads the originals, with their EXIF data (including GPS
  position), into `photos/`. Photos that are already there are skipped.
- `photos/` and common photo file types are git-ignored.
- The photo list comes from the JSON embedded in the album's public web page, so no Google
  account, API key or OAuth consent is needed.
- The album link works like a password, so it is not committed. It is read with
  [Dynaconf](https://www.dynaconf.com/) from `album_url` in the git-ignored `.secrets.toml`
  or `DYNACONF_ALBUM_URL`, or passed as an argument.

## Alternatives considered

- **Google Photos APIs.** The Library API can only read media the app itself uploaded, and
  the Picker API needs the user to sign in and pick photos by hand each time.
- **Git LFS.** Still publishes the photos with the repository, and has storage quotas.
- **Committing the link in `settings.toml`.** Simplest for contributors, but publishes the album.

## Consequences

- The page format is undocumented and can change. The command then fails with an error
  instead of silently downloading nothing.
- Only the album's first page of photos is read. A larger album is reported as an error,
  and paging must be added if that happens.
- CI has no photos, so tests use fake responses.
