from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import asmr


ROOT = Path(__file__).resolve().parents[1]
APP_ID = "sample-assisted-app"
RULE_PATH = f"apps/{APP_ID}/preprocessing/april.json"


class AprilTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "catalog"
        shutil.copytree(ROOT / "examples", self.root)
        self.app = self.root / "manual/apps" / APP_ID
        self.metadata = self.app / "app.toml"
        self.rule = self.app / "preprocessing/april.toml"
        self.metadata_source = self.metadata.read_text()
        self.rule_source = self.rule.read_text()
        self.output = self.base / "dist"

    def validate(self) -> None:
        catalog, problems = asmr.validate_catalog(self.root)
        self.assertEqual([], problems)
        self.assertIsNotNone(catalog)

    def reject(self) -> None:
        _, problems = asmr.validate_catalog(self.root)
        self.assertTrue(problems)
        with self.assertRaises(ValueError):
            self.build()

    def build(self) -> None:
        asmr.build_catalog(self.root, self.output,
                           generated_at="2026-11-19T00:00:00Z", source_commit="fixture")

    def read_json(self, path: str):
        return json.loads((self.output / path).read_text())

    def snapshot(self):
        return {p.relative_to(self.output): p.read_bytes()
                for p in self.output.rglob("*") if p.is_file()}

    def preprocessing(self, rules=None, kind="april", extra="") -> None:
        source = self.metadata_source
        start = source.index("[installers.preprocessing]")
        end = source.find("\n[", start + 1)
        source = source[:start] + (source[end:] if end >= 0 else "")
        if rules is not None:
            source += (f'\n[installers.preprocessing]\nkind = {json.dumps(kind)}\n'
                       f'rules = {json.dumps(rules)}\n{extra}')
        self.metadata.write_text(source)

    def test_compiles_single_rule_and_records_exact_manifest_bytes(self):
        self.validate()
        self.build()
        self.assertEqual([tomllib.loads(self.rule_source)], self.read_json(RULE_PATH))
        detail = self.read_json(f"apps/{APP_ID}.json")
        self.assertEqual({"kind": "april", "rules": [RULE_PATH]},
                         detail["installers"][0]["preprocessing"])
        self.assertEqual([], list(self.output.rglob("*.toml")))
        manifest = self.read_json("manifest.json")
        entry = next(item for item in manifest["files"] if item["path"] == RULE_PATH)
        data = (self.output / RULE_PATH).read_bytes()
        self.assertEqual(len(data), entry["bytes"])
        self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
        repository = self.read_json("apps/sample-repository-app.json")
        self.assertNotIn("preprocessing", repository["installers"][0])

    def test_old_installer_without_preprocessing_remains_valid(self):
        self.preprocessing()
        shutil.rmtree(self.rule.parent)
        self.validate()
        self.build()
        self.assertNotIn("preprocessing", self.read_json(f"apps/{APP_ID}.json")["installers"][0])

    def test_direct_deb_accepts_preprocessing(self):
        self.metadata.write_text(self.metadata_source.replace(
            'kind = "browser-assisted-deb"', 'kind = "direct-deb"').replace(
            'automation = "user-mediated"', 'automation = "automatic"').replace(
            'landing_url = "https://example.invalid/download"',
            'url = "https://example.invalid/download.deb"'))
        self.validate()
        self.build()

    def test_build_is_reproducible_and_rule_changes_revision_and_digest(self):
        self.build()
        first = self.snapshot()
        manifest = self.read_json("manifest.json")
        self.build()
        self.assertEqual(first, self.snapshot())
        self.rule.write_text(self.rule_source.replace('== 1.0.0', '== 2.0.0'))
        self.build()
        second = self.read_json("manifest.json")
        self.assertNotEqual(manifest["catalog_revision"], second["catalog_revision"])
        digest = lambda m: next(f["sha256"] for f in m["files"] if f["path"] == RULE_PATH)
        self.assertNotEqual(digest(manifest), digest(second))

    def test_failed_build_preserves_all_existing_output(self):
        self.build()
        before = self.snapshot()
        self.rule.write_text("not valid TOML [")
        self.reject()
        self.assertEqual(before, self.snapshot())

    def test_rules_keep_order_and_can_be_shared_by_installers(self):
        (self.rule.parent / "second.toml").write_text(self.rule_source)
        self.preprocessing(["preprocessing/second.toml", "preprocessing/april.toml"])
        text = self.metadata.read_text()
        installer = text[text.index("[[installers]]"):]
        self.metadata.write_text(text + "\n" + installer.replace(
            'id = "upstream-deb"', 'id = "alternate-deb"'))
        self.validate()
        self.build()
        expected = [f"apps/{APP_ID}/preprocessing/second.json", RULE_PATH]
        for installer in self.read_json(f"apps/{APP_ID}.json")["installers"]:
            self.assertEqual(expected, installer["preprocessing"]["rules"])
        self.assertEqual(2, len(list((self.output / f"apps/{APP_ID}/preprocessing").glob("*.json"))))

    def test_preprocessing_rejects_invalid_configuration(self):
        for rules, kind, extra in (([], "april", ""),
                                   (["preprocessing/april.toml"] * 2, "april", ""),
                                   (["preprocessing/april.toml"], "other", ""),
                                   (["preprocessing/april.toml"], " april ", ""),
                                   (["preprocessing/april.toml"], "april", "unknown = true\n"),
                                   ([1], "april", "")):
            with self.subTest(rules=rules, kind=kind, extra=extra):
                self.preprocessing(rules, kind, extra)
                self.reject()

    def test_preprocessing_requires_external_deb_installer(self):
        for source in (self.metadata_source.replace("external = true", "external = false"),
                       self.metadata_source.replace('kind = "browser-assisted-deb"', 'kind = "external-link"'),
                       self.metadata_source.replace('kind = "browser-assisted-deb"', 'kind = "aosc-repository"')):
            with self.subTest(source=source):
                self.metadata.write_text(source)
                self.reject()

    def test_installer_kind_requires_string_with_preprocessing(self):
        for kind in ('[]', '{}'):
            with self.subTest(kind=kind):
                self.metadata.write_text(self.metadata_source.replace(
                    'kind = "browser-assisted-deb"', f'kind = {kind}'))
                self.reject()

    def test_empty_override_strings_and_dependency_items_are_preserved(self):
        source = ('schema = "0"\nname = "sample-assisted-app"\n'
                  'compatible_versions = "== 1.0.0"\n[overrides]\n'
                  'name = ""\nversion = ""\narch = ""\nsection = ""\ndescription = ""\n'
                  'depends = ["", "libc6"]\n')
        for field in ("recommends", "suggests", "enhances", "pre_depends", "breaks",
                      "conflicts", "replaces", "provides", "conffiles"):
            source += f'{field} = [""]\n'
        self.rule.write_text(source)
        self.validate()
        self.build()
        self.assertEqual([tomllib.loads(source)], self.read_json(RULE_PATH))

    def test_rule_name_must_match_expected_package_names(self):
        self.rule.write_text(self.rule_source.replace(f'name = "{APP_ID}"', 'name = "unrelated"'))
        self.reject()

    def test_missing_invalid_and_unreferenced_rules_are_rejected(self):
        self.rule.unlink()
        self.reject()
        self.rule.write_text("schema = [")
        self.reject()
        self.rule.write_text(self.rule_source)
        unused = self.rule.parent / "unused.toml"
        unused.write_text(self.rule_source)
        self.reject()
        unused.unlink()
        nested = self.rule.parent / "nested/foo.toml"
        nested.parent.mkdir()
        nested.write_text(self.rule_source)
        self.reject()

    def test_rule_paths_must_stay_in_flat_app_preprocessing_directory(self):
        outside = self.base / "outside.toml"
        outside.write_text(self.rule_source)
        for reference in (str(outside), "../sample-repository-app/preprocessing/april.toml",
                          "preprocessing/../preprocessing/april.toml",
                          "preprocessing/nested/april.toml", "preprocessing/UPPER.toml",
                          "preprocessing/.hidden.toml", "preprocessing/rule.txt"):
            with self.subTest(reference=reference):
                target = self.app / reference
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.rule_source)
                self.preprocessing(["preprocessing/april.toml", reference])
                self.reject()
                if target.resolve() != self.rule.resolve():
                    target.unlink()

    def test_symlink_rule_cannot_escape_app(self):
        outside = self.base / "outside.toml"
        outside.write_text(self.rule_source)
        self.rule.unlink()
        self.rule.symlink_to(outside)
        self.reject()

    def test_required_fields_and_unknown_schema_are_rejected(self):
        for key in ("schema", "name", "compatible_versions", "overrides"):
            with self.subTest(key=key):
                if key == "overrides":
                    source = self.rule_source.split("[overrides]")[0]
                else:
                    source = "\n".join(line for line in self.rule_source.splitlines()
                                       if not line.startswith(key + " ="))
                self.rule.write_text(source)
                self.reject()
        self.rule.write_text(self.rule_source.replace('schema = "0"', 'schema = "1"'))
        self.reject()

    def test_rule_and_override_unknown_fields_are_rejected(self):
        for source in ('unexpected = true\n' + self.rule_source,
                       self.rule_source.replace("[overrides]", "[overrides]\nunexpected = true")):
            with self.subTest(source=source):
                self.rule.write_text(source)
                self.reject()

    def test_rule_fields_require_exact_types(self):
        minimal = ('schema = "0"\nname = "sample-assisted-app"\n'
                   'compatible_versions = "== 1.0.0"\ntotal_conversion = false\n[overrides]\n')
        changes = [('schema = "0"', 'schema = 0'),
                   ('name = "sample-assisted-app"', 'name = false'),
                   ('compatible_versions = "== 1.0.0"', 'compatible_versions = []'),
                   ('total_conversion = false', 'total_conversion = 0'),
                   ('[overrides]', 'overrides = []')]
        for before, after in changes:
            with self.subTest(field=before):
                self.rule.write_text(minimal.replace(before, after))
                self.reject()
        for field in ('depends = [1]', 'depends = "libc6"', 'description = false',
                      'scripts = { postinst = false }', 'scripts = { unknown = "" }'):
            with self.subTest(field=field):
                self.rule.write_text(minimal + field + "\n")
                self.reject()

    def test_installed_size_requires_unsigned_64_bit_integer(self):
        for value in ("-1", "18446744073709551616", "true", '"1"', "1.5"):
            with self.subTest(value=value):
                self.rule.write_text(self.rule_source.replace("[overrides]", f"[overrides]\ninstalled_size = {value}"))
                self.reject()
        for value in (0, 18446744073709551615):
            with self.subTest(value=value):
                self.rule.write_text(self.rule_source.replace("[overrides]", f"[overrides]\ninstalled_size = {value}"))
                self.validate()

    def test_empty_dependencies_and_scripts_are_allowed_only_in_rule(self):
        self.rule.write_text(self.rule_source.replace('depends = ["libc6"]', 'depends = []'))
        self.validate()
        self.build()
        self.assertEqual([], self.read_json(RULE_PATH)[0]["overrides"]["depends"])
        self.metadata.write_text('script = "echo forbidden"\n' + self.metadata_source)
        self.reject()

    def test_total_conversion_requires_complete_package_metadata(self):
        complete = ('schema = "0"\nname = "sample-assisted-app"\n'
                    'compatible_versions = "== 1.0.0"\ntotal_conversion = true\n'
                    '[overrides]\nname = "converted"\nversion = "1.0"\narch = "amd64"\n'
                    'installed_size = 0\nsection = "utils"\ndescription = "Converted package"\ndepends = []\n')
        self.rule.write_text(complete)
        self.validate()
        for field in ("name", "version", "arch", "installed_size", "section", "description", "depends"):
            with self.subTest(field=field):
                header, overrides = complete.split("[overrides]", 1)
                overrides = "\n".join(line for line in overrides.splitlines()
                                      if not line.startswith(field + " ="))
                self.rule.write_text(header + "[overrides]" + overrides)
                self.reject()

    def test_file_actions_and_phases_accept_rust_argument_types(self):
        base = self.rule_source.split("[files.")[0]
        actions = {"remove": None, "track": None, "mkdir": None, "chmod": 0,
                   "move": "", "copy": "/dest", "link": "/dest", "patch": "patch text",
                   "binary-patch": "data", "divert": "/dest", "overwrite": "", "add": ""}
        for action, argument in actions.items():
            for phase in (None, "unpack", "postinst"):
                with self.subTest(action=action, phase=phase):
                    source = base + f'\n[files."/etc/example"]\naction = "{action}"\n'
                    if argument is not None:
                        source += f'arg = {json.dumps(argument)}\n'
                    if phase is not None:
                        source += f'phase = "{phase}"\n'
                    self.rule.write_text(source)
                    self.validate()

    def test_file_actions_reject_unknown_fields_and_wrong_arguments(self):
        base = self.rule_source.split("[files.")[0]
        invalid = ['action = "unknown"', 'action = " remove "',
                   'action = "remove"\nphase = " unpack "', 'action = "remove"\narg = "unexpected"',
                   'action = "track"\narg = "unexpected"', 'action = "mkdir"\narg = "unexpected"',
                   'action = "remove"\nphase = "preinst"', 'action = "remove"\nunknown = true',
                   'action = "remove"\nphase = true', 'action = "chmod"']
        invalid += [f'action = "chmod"\narg = {value}'
                    for value in ("-1", "65536", "true", '"755"', "1.5")]
        for action in ("move", "copy", "link", "patch", "binary-patch", "divert", "overwrite", "add"):
            invalid.extend([f'action = "{action}"', f'action = "{action}"\narg = 1'])
        for fields in invalid:
            with self.subTest(fields=fields):
                self.rule.write_text(base + '\n[files."/etc/example"]\n' + fields + "\n")
                self.reject()
        self.rule.write_text(base + '\n[files."/etc/example"]\naction = "chmod"\narg = 65535\n')
        self.validate()

    def test_build_does_not_execute_embedded_scripts_or_download_artifacts(self):
        marker = self.base / "executed"
        script = f"touch {marker}"
        self.rule.write_text(self.rule_source.replace('postinst = ""', f'postinst = {json.dumps(script)}'))
        with patch("subprocess.run", side_effect=AssertionError("must not execute commands")), \
             patch("subprocess.Popen", side_effect=AssertionError("must not execute commands")), \
             patch("urllib.request.urlopen", side_effect=AssertionError("must not download")):
            self.validate()
            self.build()
        self.assertFalse(marker.exists())
        self.assertEqual(script, self.read_json(RULE_PATH)[0]["overrides"]["scripts"]["postinst"])


if __name__ == "__main__":
    unittest.main()
