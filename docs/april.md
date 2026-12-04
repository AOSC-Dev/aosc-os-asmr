# APRIL preprocessing

**English** | [简体中文](april.zh-CN.md)

## Overview

Some vendor DEBs need package metadata or file changes before they can be used
on AOSC OS. ASMR stores application-specific APRIL rules as handwritten TOML
and compiles them into JSON alongside the catalog. The APRIL format and its
execution engine belong to upstream April; ASMR maintains the rules for each
application.

Only an application with `external = true` may attach preprocessing to a
`direct-deb` or `browser-assisted-deb` installer. The rules are installation
code: maintainers must review script replacements and file operations as well
as package metadata changes. `app.toml` still cannot contain shell commands or
scripts.

CI validates and compiles these files. It does not execute rules, scripts, or
appam, and it does not download vendor DEBs or patch resources. Passing CI does
not prove that a package installs successfully.

## Example

Add this table to the intended installer in `app.toml`, after its
`[[installers]]` declaration:

```toml
[installers.preprocessing]
kind = "april"
rules = ["preprocessing/april.toml"]
```

The installer must already have `artifact.expected_package_names` containing
`sample-assisted-app`. Write one APRIL object in `preprocessing/april.toml`:

```toml
schema = "0"
name = "sample-assisted-app"
compatible_versions = ">=1.0 && <2.0"

[overrides]
depends = ["+libc6"]
```

This is a format example, not a tested vendor package conversion. The repository
sample lives at `examples/manual/apps/sample-assisted-app/preprocessing/april.toml`.
The compiler emits a single-element JSON array without an ASMR wrapper:

```json
[
  {
    "schema": "0",
    "name": "sample-assisted-app",
    "compatible_versions": ">=1.0 && <2.0",
    "overrides": {"depends": ["+libc6"]}
  }
]
```

The generated installer reference becomes:

```json
{"kind": "april", "rules": ["apps/sample-assisted-app/preprocessing/april.json"]}
```

## Files

```text
manual/apps/<id>/app.toml
manual/apps/<id>/preprocessing/april.toml
manual/apps/<id>/preprocessing/older-release.toml
    ↓ asmr build
dist/v1/apps/<id>.json
dist/v1/apps/<id>/preprocessing/april.json
dist/v1/apps/<id>/preprocessing/older-release.json
```

Each source is a single TOML object with `schema = "0"`. Files must be directly
inside the application's `preprocessing/` directory, without subdirectories.
Names match `[a-z0-9][a-z0-9._-]*\.toml`: begin with a lowercase ASCII letter or
digit, then use lowercase letters, digits, periods, underscores, or hyphens.

`rules` is a nonempty list of distinct application-relative source paths.
References cannot use absolute paths, directory traversal, another application's
files, or symlinks that escape the owning application's preprocessing directory.
Every TOML file in that directory must be referenced by at least one installer.
Several installers may reuse a file; list order is preserved.

Each source produces `apps/<id>/preprocessing/<stem>.json` relative to the
`dist/v1/` root. The builder rewrites installer references to those paths and
includes each JSON file's path, SHA-256 digest, and byte size in `manifest.json`.
Changing a rule changes `catalog_revision`. Edit the TOML sources and commit
them with `app.toml`; do not edit or commit generated `dist/` files.

## Fields

ASMR checks the input types in upstream
[`src/april.rs`](https://github.com/AOSC-Dev/april/blob/ad9ac51e34487d5bbda8c41799b50c22529f5275/src/april.rs)
at revision `ad9ac51e34487d5bbda8c41799b50c22529f5275`, with additional catalog
reference checks. Unknown fields are rejected. The upstream JSON Schema has
known enum-type and `controls` discrepancies; `controls` is not implemented in
the Rust input type and is not supported here.

| Root field | Contract |
| --- | --- |
| `schema` | Required string, exactly `"0"`. |
| `name` | Required string matching one of the referencing installer's `artifact.expected_package_names`. It identifies the original package. |
| `compatible_versions` | Required nonempty string. Passed through without evaluating the version expression in CI. |
| `overrides` | Required table; may be empty. |
| `total_conversion` | Optional boolean; upstream defaults to `false`. When `true`, `overrides` must supply `name`, `version`, `arch`, `installed_size`, `section`, `description`, and `depends`. |
| `files` | Optional table mapping package file paths to operations. |

Editor schemas are `schemas/april.schema.json` for the source object and
`schemas/april-dist.schema.json` for the generated single-element array.

### Package overrides

| Fields under `overrides` | Type |
| --- | --- |
| `name`, `version`, `arch`, `section`, `description` | String |
| `essential` | Boolean |
| `installed_size` | Unsigned 64-bit integer |
| `depends`, `recommends`, `suggests`, `enhances`, `pre_depends`, `breaks`, `conflicts`, `replaces`, `provides`, `conffiles` | Array of strings |
| `scripts` | Table with optional string fields `preinst`, `postinst`, `prerm`, `postrm`, `triggers` |

These are the accepted data types, not a guarantee that every field has a
complete execution path in the pinned engine. Review upstream behavior before
relying on an override. Script values are contents, not ASMR source-file
references; upstream uses an empty script string to request removal.

### File operations

Each `files."<package-path>"` table has an `action`, an optional `phase`
(`unpack` or `postinst`, defaulting to `unpack` upstream), and an `arg` where
required:

| `action` | `arg` |
| --- | --- |
| `remove`, `track`, `mkdir` | Omitted |
| `move`, `copy`, `link`, `patch`, `binary-patch`, `divert`, `overwrite`, `add` | String |
| `chmod` | Integer from 0 to 65535 (Rust `u16`) |

File paths and resource locators inside APRIL are engine inputs. They are
separate from ASMR's rules-file references. ASMR preserves them as data and
does not resolve or fetch patch resources.

## Maintaining and consuming rules

1. Inspect the original DEB's package name, architecture, version, control
   fields, and scripts. Record the reason for each override and the tested
   versions in the pull request.
2. Add the rule and installer reference together. Check every installer that
   reuses the rule when changing it. Review script bodies, file destinations,
   and resource origins as installation code.
3. Run `make check ABBS_TREE=../aosc-os-abbs`, `make check-examples`, and
   `make test`. Build with `python3 tools/asmr.py build --abbs-tree ../aosc-os-abbs`
   and inspect the generated rules and installer paths. For the sample alone,
   use `python3 tools/asmr.py build --root examples`.
4. Document any separate package reconstruction or installation test, including
   its client and April versions. Recheck rules when the vendor changes its DEB.

A consuming client must validate the original DEB and choose one rule matching
that package and version. Preserved list order does not authorize choosing the
first array item blindly. The pinned upstream
[`src/main.rs`](https://github.com/AOSC-Dev/april/blob/ad9ac51e34487d5bbda8c41799b50c22529f5275/src/main.rs)
still marks version selection as TODO and takes the first item; direct
installation is also unimplemented there. This catalog support does not supply
an end-to-end installation implementation or change the client, April, or amo.

Clients that do not support preprocessing must reject that installer entry;
they must not silently skip the rules. Publishers must set
`minimum_client_version` in `manual/repository.toml` according to actual client
support; it is published in the manifest. CI cannot establish that compatibility
from the presence of a rule alone.
