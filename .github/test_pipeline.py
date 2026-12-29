"""Offline CI and release checks. Tests never run npm, create tags or upload packages."""

import ast
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import ci_plan
import dsh_acceptance
import release
import sync_runtime


class WorkflowPolicy(unittest.TestCase):
    def test_platform_changes_check_shared_target_and_evidence(self):
        tests, release_candidate = ci_plan.plan("pull_request", ["scripts/platform_version.py"])
        self.assertFalse(release_candidate)
        self.assertLessEqual({"test_platform_consistency", "test_platform_resources", "test_scene_target"},
                             set(tests.split()))
        for name in ("platform-sources.json", "node-contracts.json", "knowledge-sources.json",
                     "resource_catalogue.py", "miliastra/mcp/service.py"):
            with self.subTest(name=name):
                tests, _ = ci_plan.plan("pull_request", ["scripts/" + name])
                self.assertIn("test_platform_consistency", tests.split())

    def test_platform_review_runs_only_for_full_checks(self):
        ci = (ci_plan.ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("if: steps.plan.outputs.tests == 'all'\n        env:\n          GITHUB_TOKEN: ${{ github.token }}\n"
                      "        run: python -B scripts/platform_maintenance.py --online", ci)
        self.assertIn("name: platform-review", ci)
        for event, changes in (("schedule", {}), ("push", {"version_changed": True}), ("workflow_dispatch", {})):
            self.assertEqual(ci_plan.plan(event, [], **changes)[0], "all")
        for path, module in (("scripts/official-guide-digests.json", "test_platform_maintenance"),
                             ("scripts/node-review.json", "test_node_review"),
                             ("scripts/miliastra/native/dynamic_nodes.py", "test_dynamic_nodes"),
                             ("samples/worked-examples/multiplayer/game.json", "test_worked_examples")):
            selected, _ = ci_plan.plan("pull_request", [path])
            self.assertIn(module, selected.split())

    def test_preview_is_independent_and_uses_the_triggering_run(self):
        folder = ci_plan.ROOT / ".github/workflows"
        ci = (folder / "ci.yml").read_text(encoding="utf-8")
        preview = (folder / "dsh-next.yml").read_text(encoding="utf-8")
        self.assertNotIn("--tag next", ci)
        self.assertIn("--record", ci)
        self.assertIn("workflow_run:", preview)
        self.assertIn("branches: [dev]", preview)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", preview)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", preview)
        self.assertIn("ref: ${{ github.event.workflow_run.head_sha }}", preview)
        self.assertIn("run-id: ${{ github.event.workflow_run.id }}", preview)
        self.assertIn("if: needs.candidate.outputs.artifact != ''", preview)
        self.assertIn("artifact-ids: ${{ needs.candidate.outputs.artifact }}", preview)
        self.assertIn("dsh_acceptance.py candidate --tag next", preview)

    def test_actions_are_reviewed_and_pinned(self):
        approved = {
            "actions/checkout", "actions/setup-python", "actions/setup-node",
            "actions/upload-artifact", "actions/download-artifact", "actions/configure-pages",
            "actions/upload-pages-artifact", "actions/deploy-pages", "astral-sh/setup-uv",
        }
        for path in (ci_plan.ROOT / ".github/workflows").glob("*.y*ml"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("#") or not re.search(r"""\buses['"]?\s*:""", line):
                    continue
                with self.subTest(workflow=path.name, line=number):
                    match = re.fullmatch(r"\s*(?:-\s+)?uses:\s+([\w.-]+/[\w.-]+)@[0-9a-f]{40}\s*(?:#.*)?", line)
                    self.assertIsNotNone(match, line)
                    self.assertIn(match[1], approved)

    def test_lock_drift_never_writes_in_check_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            target = root / "scripts/runtime-requirements.lock"
            target.write_bytes(b"old\r\n")
            payload = b"updated\n"

            def uv(command, **kwargs):
                if command[1] == "export":
                    self.assertIn("--locked", command)
                    self.assertEqual(Path(command[-1]).parent, target.parent)
                    Path(command[-1]).write_bytes(payload)

            with patch.object(sync_runtime.subprocess, "run", side_effect=uv) as run:
                with self.assertRaises(SystemExit):
                    sync_runtime.sync(root, check=True)
                self.assertIn("--check", run.call_args_list[0].args[0])
                self.assertEqual(target.read_bytes(), b"old\r\n")
                sync_runtime.sync(root, check=False)
                self.assertEqual(target.read_bytes(), b"updated\r\n")
                sync_runtime.sync(root, check=True)
                self.assertEqual(target.read_bytes(), b"updated\r\n")
                payload = b""
                with self.assertRaisesRegex(SystemExit, "exported no dependencies"):
                    sync_runtime.sync(root, check=False)
                self.assertEqual(target.read_bytes(), b"updated\r\n")
                self.assertEqual(list(target.parent.iterdir()), [target])


class CiPlan(unittest.TestCase):
    def test_shards_partition_nested_discovery_including_unknown_modules(self):
        names = ["test_game_existing", "test_play", "test_mcp_native_workflow",
                 "test_new_feature", "unittest.loader"]
        cases = [type("Case", (unittest.TestCase,), {"__module__": name})() for name in names]
        suite = unittest.TestSuite([unittest.TestSuite(cases[:2]), *cases[2:]])
        with patch.object(unittest.defaultTestLoader, "discover", return_value=suite), \
                patch.object(unittest.TextTestRunner, "run") as run:
            for group in ci_plan.SHARDS:
                self.assertEqual(ci_plan.run_shard(group), 0)
            self.assertCountEqual([case for call in run.call_args_list for case in call.args[0]], cases)
            run.return_value.wasSuccessful.return_value = False
            self.assertEqual(ci_plan.run_shard("game"), 1)
        with self.assertRaises(ValueError):
            ci_plan.run_shard("typo")

    def test_repository_only(self):
        fast = ("", False)
        self.assertEqual(ci_plan.plan("pull_request", ["install.ps1"], draft=True), fast)
        self.assertEqual(ci_plan.plan("pull_request", ["docs/a.md", "site/build.py", "README.en.md"]), fast)
        self.assertEqual(ci_plan.plan("push", ["plugin.json", "scripts/mcp_worker.py"]), fast)
        self.assertEqual(ci_plan.plan("pull_request", ["samples/creator-demos/moon/README.md"]), fast)
        self.assertEqual(ci_plan.matrix(""), [])

    def test_unmatched_changes_warn_once_and_keep_matched_tests(self):
        paths = ["scripts/new_shared.py", "scripts/test_removed.py", "samples/odd\n%0A.json"]
        with patch("builtins.print") as log:
            self.assertEqual(ci_plan.plan("pull_request", paths), (ci_plan.MCP_CAPABILITIES, False))
            log.assert_called_once()
            message = log.call_args.args[0]
            self.assertIn("::warning::", message)
            self.assertIn("new_shared.py", message)
            self.assertNotIn("\n", message)
            self.assertNotIn("%0A", message)
            selected, _ = ci_plan.plan("pull_request", paths + ["scripts/test_components.py"])
            self.assertEqual(selected.split(), ["test_components", ci_plan.MCP_CAPABILITIES])
            self.assertEqual(ci_plan.plan("pull_request", paths + ["scripts/mcp_worker.py"]),
                             ("test_mcp_native_workflow test_platform_consistency", False))

    def test_pr_matrix_runs_each_selector_in_one_nonempty_group(self):
        tests, packages = ci_plan.plan("pull_request", [
            ".github/workflows/ci.yml", ".github/ci_plan.py", "scripts/test_graph_edit.py",
        ])
        self.assertFalse(packages)
        self.assertEqual(ci_plan.matrix(tests), [
            {"group": "host", "tests": ci_plan.MCP_CAPABILITIES, "hub": False},
            {"group": "core", "tests": "test_graph_edit " + ci_plan.NPM_PREVIEW, "hub": True},
        ])
        tests, _ = ci_plan.plan("pull_request", ["scripts/test_game_versions.py"])
        self.assertEqual(ci_plan.matrix(tests), [{"group": "game", "tests": "test_game_versions", "hub": True}])

    def test_expensive_pr_modules_run_in_parallel_without_splitting_fixtures(self):
        selectors = ("test_play test_game_existing test_game_versions test_creator_journeys "
                     "test_misc.Case.first test_misc.Case.second").split()
        jobs = ci_plan.matrix(" ".join(selectors))
        self.assertEqual(len(jobs), 3)
        self.assertCountEqual([test for job in jobs for test in job["tests"].split()], selectors)
        for job in jobs:
            names = job["tests"].split()
            self.assertEqual("test_misc.Case.first" in names, "test_misc.Case.second" in names)
            self.assertEqual(job["hub"], bool(set(names) & ci_plan.HUB_MODULES))
            if "test_game_existing" in names:
                self.assertEqual(names, ["test_game_existing"])

    def test_hub_mapping_covers_editor_fixtures(self):
        for source in (ci_plan.ROOT / "scripts").glob("test_*.py"):
            if "editor_levels" in source.read_text(encoding="utf-8"):
                self.assertIn(source.stem, ci_plan.HUB_MODULES)

    def test_npm_preview_stays_in_the_repository_job(self):
        for path in ("README.md", "README.en.md", "README.fr.md", "package.json", "plugin.json",
                     "public-files.txt", "distribution.json", "PUBLIC_SOURCES.json", "scripts/prepare_release.py",
                     "scripts/package_release.py", "scripts/marketplace_release.py", "scripts/check_public_scope.py"):
            with self.subTest(path=path):
                self.assertTrue(ci_plan.needs_npm_check([path]))
                self.assertFalse(ci_plan.plan("pull_request", [path])[1])
        self.assertFalse(ci_plan.needs_npm_check(["docs/README.md", "site/build.py", "scripts/playtest_session.py"]))
        with patch.object(ci_plan.subprocess, "check_output", return_value=b"README.en.md\0public-files.txt\0"):
            selection, paths = ci_plan.for_revision("pull_request", "a" * 40)
            self.assertEqual(selection, ("", False))
            self.assertTrue(ci_plan.needs_npm_check(paths))
            for event, draft in (("pull_request", True), ("schedule", False), ("workflow_dispatch", False)):
                _, paths = ci_plan.for_revision(event, "a" * 40, draft=draft)
                self.assertFalse(ci_plan.needs_npm_check(paths))

    def test_component_consumers_and_mcp_selection(self):
        component = "scripts/miliastra/client/components.py"
        expected = {"test_components", "test_compositions", "test_game_build", "test_interfaces"}
        selected, packages = ci_plan.plan("pull_request", [component])
        self.assertFalse(packages)
        self.assertEqual(set(selected.split()), expected | {ci_plan.MCP_CAPABILITIES})
        mixed, _ = ci_plan.plan("pull_request", [component, "scripts/mcp_worker.py", "scripts/test_game_build.py"])
        self.assertEqual(mixed.split(), sorted(expected | {"test_mcp_native_workflow", "test_platform_consistency"}))

    def test_targeted_suites_and_shared_code(self):
        paths = ["scripts/miliastra/client/regressions.py", "scripts/test_components.py", "README.md"]
        self.assertEqual(ci_plan.plan("pull_request", paths), ("test_components test_game_build test_interfaces test_play_page", False))
        cases = {
            "scripts/validation_evidence.py": {"test_mcp_native_workflow", "test_release_behaviors"},
            "scripts/level_authoring.py": {"test_sample_level73", "test_player_layout", "test_game_existing", "test_release_behaviors", "test_scene_target", "test_scene_terrain"},
            "scripts/miliastra/native/lod_depth.mjs": {"test_scene_lod", "test_scene_district", "test_region_switch",
                                                      "test_native_entity_transform", "test_native_lint",
                                                      "test_creator_journeys", "test_game_versions", "test_game_existing"},
            "scripts/miliastra/storage.py": {"test_storage_history"},
            "scripts/miliastra/client/draw.py": {"test_playtest", "test_release_behaviors", "test_client_types"},
            "scripts/miliastra/client/runtime/layout.mjs": {"test_tool_consistency", "test_playtest", "test_release_behaviors", "test_client_types"},
            "samples/creator-demos/moon/moon.lua": {"test_mcp_native_workflow", "test_release_behaviors"},
            "samples/screen-button/main.lua": {"test_playtest"},
            ".github/dsh_acceptance.py": {"test_agent_protocols"},
            ".github/workflows/dsh-next.yml": {"test_agent_protocols"},
        }
        # GIA controls also use the shared level writer.
        cases["scripts/level_authoring.py"].update({"test_ui_gia", "test_ui_convert"})
        for path, modules in cases.items():
            with self.subTest(path=path):
                tests, _ = ci_plan.plan("pull_request", [path])
                self.assertEqual({name.partition(".")[0] for name in tests.split()}, modules)

    def test_selectors_reference_existing_tests_without_importing_windows_dependencies(self):
        groups = [*ci_plan.SUITES, *ci_plan.SAMPLES.values(), ci_plan.MCP_CAPABILITIES, ci_plan.NPM_PREVIEW]
        for selector in {name for group in groups for name in group.split()}:
            with self.subTest(selector=selector):
                module, *parts = selector.split(".")
                source = ci_plan.ROOT / "scripts" / f"{module}.py"
                self.assertTrue(source.is_file())
                if parts:
                    node = ast.parse(source.read_bytes())
                    for part in parts:
                        names = {child.name: child for child in node.body
                                 if isinstance(child, (ast.ClassDef, ast.FunctionDef))}
                        self.assertIn(part, names)
                        node = names[part]

    def test_prs_use_offline_contracts_even_for_installer_and_host_changes(self):
        packaging = ["scripts/prepare_release.py", "scripts/check_repository.py"]
        self.assertEqual(ci_plan.plan("pull_request", packaging), ("test_distribution test_release", False))
        for path in ("docs/dsh/overview.zh.md", "scripts/mcp_launcher.cjs", "scripts/test_dsh_host.py",
                     "uv.lock", "plugin.json", "install.ps1"):
            self.assertEqual(ci_plan.plan("pull_request", [path]), ("test_agent_protocols", False))
        paths = ["scripts/mcp_worker.py", "scripts/miliastra/client/regressions.py", "scripts/mcp_launcher.cjs"]
        self.assertEqual(ci_plan.plan("pull_request", paths),
                         ("test_agent_protocols test_game_build test_interfaces test_mcp_native_workflow test_platform_consistency test_play_page", False))

    def test_overlapping_suites_preserve_game_regressions(self):
        for path, expected in {
            "game_play.py": {"test_play", "test_game_build"},
            "game_existing.py": {"test_game_existing", "test_game_build"},
            "game_systems.py": {"test_game_systems", "test_game_build"},
            "lua_host.py": {"test_play", "test_client_types"},
            "joint_simulator.py": {"test_play", "test_playtest", "test_creator_journeys"},
            "game_update.py": {"test_game_versions", "test_game_existing", "test_game_systems"},
            "miliastra/play/routes.py": {"test_play"},
            "miliastra/native/hud.py": {"test_game_systems", "test_play"},
            "miliastra/native/world.py": {"test_play"},
            "miliastra/native/scene_settings.py": {"test_game_build"},
            "model_preview.py": {"test_art_capabilities"},
            "model_web.py": {"test_art_capabilities"},
            "miliastra/native/readback.py": {"test_game_existing", "test_native_lint"},
        }.items():
            with self.subTest(path=path):
                selected, _ = ci_plan.plan("pull_request", ["scripts/" + path])
                self.assertTrue(expected <= set(selected.split()), selected)

    def test_full_ci_events(self):
        self.assertEqual(ci_plan.plan("push", version_changed=True), ("all", True))
        self.assertEqual(ci_plan.plan("workflow_dispatch"), ("all", True))
        self.assertEqual(ci_plan.plan("schedule"), ("all", False))
        self.assertEqual(ci_plan.matrix("all"), [
            {"group": name, "tests": "all", "hub": True} for name in ("host", "game", "core")
        ])

    def test_workflow_outputs_separate_pr_selection_and_release(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "outputs"

            def outputs(event, paths=()):
                out.write_text("", encoding="utf-8")
                with patch.dict(ci_plan.os.environ, GITHUB_EVENT_NAME=event, BASE="a" * 40, DRAFT="false",
                                GITHUB_OUTPUT=str(out)), patch.object(ci_plan.subprocess, "check_output",
                                return_value=b"".join(path.encode() + b"\0" for path in paths)):
                    ci_plan.main()
                return dict(row.split("=", 1) for row in out.read_text(encoding="utf-8").splitlines())

            pr = outputs("pull_request", [".github/workflows/ci.yml", "scripts/mcp_launcher.cjs", "uv.lock"])
            self.assertEqual((pr["lint"], pr["locks"], pr["gil"], pr["packages"]), ("true", "true", "false", "false"))
            jobs = json.loads(pr["groups"])
            self.assertEqual([row["group"] for row in jobs], ["host", "core"])
            self.assertCountEqual([test for row in jobs for test in row["tests"].split()], pr["tests"].split())
            gil = outputs("pull_request", ["scripts/gil-toolkit.mjs"])
            self.assertEqual((gil["gil"], gil["tests"]), ("true", ""))
            for event in ("schedule", "workflow_dispatch"):
                full = outputs(event)
                self.assertEqual(full["tests"], "all")
                self.assertEqual(json.loads(full["groups"]), ci_plan.matrix("all"))
                self.assertEqual(full["packages"], "true" if event == "workflow_dispatch" else "false")

    def test_version_is_compared_only_after_merge(self):
        with patch.object(ci_plan.subprocess, "check_output", side_effect=[
            b"plugin.json\0install.ps1\0", b'{"version":"1.0.0"}', b'{"version":"1.0.1"}',
        ]):
            self.assertEqual(ci_plan.for_revision("pull_request", "a" * 40)[0], ("test_agent_protocols", False))
            self.assertEqual(ci_plan.for_revision("push", "a" * 40)[0], ("all", True))


class HostAcceptance(unittest.TestCase):
    def test_only_same_verified_artifact_runtime_and_latest_are_reusable(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dsh_acceptance.sys, "platform", "win32"), \
                patch.object(dsh_acceptance.shutil, "which", return_value="npm.cmd"), \
                patch.object(dsh_acceptance.subprocess, "check_output") as query, \
                patch.object(dsh_acceptance, "exercise") as smoke, patch.object(release, "verify") as verify, \
                patch.dict(dsh_acceptance.os.environ, {"GITHUB_STEP_SUMMARY": ""}):
            folder = Path(tmp)
            archive = folder / f"{release.PACKAGE}-1.2.3.tgz"
            archive.write_bytes(b"candidate")
            args = (folder, "1.2.3", "revision", "7")
            query.side_effect = lambda cmd, **kw: "v24" if cmd[0] == "node" else '"0.3.0"'
            dsh_acceptance.accept(*args, record=True)
            smoke.assert_called_once()
            smoke.reset_mock()
            dsh_acceptance.accept(*args, record=False)
            smoke.assert_not_called()
            receipt = folder / "dsh-acceptance.json"
            original = json.loads(receipt.read_bytes())
            for key in original:
                with self.subTest(field=key):
                    receipt.write_text(json.dumps({**original, key: "changed"}))
                    dsh_acceptance.accept(*args, record=False)
                    smoke.assert_called_once()
                    smoke.reset_mock()
            receipt.unlink()
            smoke.side_effect = RuntimeError("host failed")
            with self.assertRaises(RuntimeError):
                dsh_acceptance.accept(*args, record=True)
            self.assertFalse(receipt.exists())
            verify.side_effect = ValueError("bad digest")
            with self.assertRaisesRegex(ValueError, "digest"):
                dsh_acceptance.accept(*args, record=False)

    def test_next_is_tried_only_when_ahead_of_latest(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dsh_acceptance.sys, "platform", "win32"), \
                patch.object(dsh_acceptance.shutil, "which", return_value="npm.cmd"), \
                patch.object(dsh_acceptance.subprocess, "check_output") as query, \
                patch.object(dsh_acceptance, "exercise") as smoke, patch.object(release, "verify"), \
                patch.dict(dsh_acceptance.os.environ, {"GITHUB_STEP_SUMMARY": ""}):
            for host, latest, newer in (
                ("0.4.0-rc.1", "0.3.0", True),
                ("0.4.0-rc.1", "0.4.0", False),
                ("0.4.0", "0.4.0", False),
                ("0.4.0", "0.4.0-rc.2", True),
                ("0.4.0-rc.2", "0.4.0-rc.10", False),
                ("0.4.0-beta.2", "0.4.0-beta", True),
                ("0.4.0-rc.1+foo", "0.4.0-rc.1+bar", False),
                ("0.9.1", "0.10.0", False),
            ):
                with self.subTest(host=host, latest=latest):
                    smoke.reset_mock()
                    tags = {"next": host, "latest": latest}
                    query.side_effect = lambda cmd, **kw: json.dumps(tags[cmd[2].rsplit("@", 1)[1]])
                    dsh_acceptance.preview(Path(tmp), "1.2.3", "revision")
                    if newer:
                        smoke.assert_called_once_with("npm.cmd", Path(tmp) / f"{release.PACKAGE}-1.2.3.tgz", host)
                    else:
                        smoke.assert_not_called()


class Candidate(unittest.TestCase):
    def setUp(self):
        self.run = {
            "id": 7,
            "head_sha": "revision",
            "head_branch": "dev",
            "head_repository": {"full_name": release.REPO},
            "path": ".github/workflows/ci.yml",
            "event": "push",
            "status": "completed",
            "conclusion": "success",
        }
        self.jobs = [
            {"name": "Build and exercise packages", "conclusion": "success"},
            {"name": "Repository and workflows", "conclusion": "success"},
            {"name": "Windows and Python 3.12.10", "conclusion": "success"},
        ]
        self.artifact = {"id": 9, "name": "release-candidate", "expired": False}
        mock = patch.object(release, "api", side_effect=self.api)
        mock.start()
        self.addCleanup(mock.stop)

    def api(self, path):
        if path.startswith("workflows/ci.yml/runs?"):
            return {"workflow_runs": [self.run]}
        if path == "runs/7":
            return self.run
        if path.startswith("runs/7/jobs"):
            return {"jobs": self.jobs}
        if path.startswith("runs/7/artifacts"):
            return {"artifacts": [self.artifact]}
        self.fail(path)

    def test_only_successful_main_ci_for_this_commit(self):
        self.assertEqual(release.select("revision"), (7, 9))
        for changed in (
            {"head_sha": "other"},
            {"head_branch": "feature"},
            {"event": "pull_request"},
            {"head_repository": {"full_name": "fork/project"}},
            {"conclusion": "failure"},
            {"path": ".github/workflows/unrelated.yml"},
            {"status": "in_progress"},
        ):
            with (
                self.subTest(changed=changed),
                patch.dict(self.run, changed),
                self.assertRaises(ValueError),
            ):
                release.select("revision")
        for item, key, value in (
            (self.jobs[0], "conclusion", "skipped"),
            (self.jobs[0], "name", "other"),
            (self.artifact, "expired", True),
            (self.artifact, "name", "other"),
        ):
            with patch.dict(item, {key: value}), self.assertRaises(ValueError):
                release.select("revision")

    def test_npm_recovery_checks_original_run(self):
        self.assertEqual(release.select("revision", "7"), (7, 9))
        self.run.update(
            path=".github/workflows/release.yml", event="workflow_dispatch", conclusion="failure"
        )
        with self.assertRaises(ValueError):
            release.select("revision", "7")
        self.jobs[0]["name"] = "github-release"
        self.assertEqual(release.select("revision", "7"), (7, 9))
        with self.assertRaises(ValueError):
            release.select("other", "7")

    def test_both_archives_and_notes_are_bound_to_the_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            version = "1.2.3"
            tgz = f"{release.PACKAGE}-{version}.tgz"
            digest = hashlib.sha256(b"data").hexdigest()
            assets = {tgz: digest, release.agent_plugins_zip_name(version): digest}
            report = {
                "version": version,
                "tag": "v1.2.3",
                "source_commit": "revision",
                "notes_sha256": digest,
                "assets": assets,
                "npm": {"filename": tgz},
            }
            (root / "release-review.json").write_text(json.dumps(report))
            for name in assets:
                (root / f"{name}.sha256").write_text(f"{digest}  {name}\n")
                (root / name).write_bytes(b"data")
            (root / "release-notes.md").write_bytes(b"data")
            release.verify(root, version, "revision")
            with self.assertRaises(ValueError):
                release.verify(root, version, "other")
            for name in [*assets, "release-notes.md", f"{tgz}.sha256"]:
                file = root / name
                original = file.read_bytes()
                file.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    release.verify(root, version, "revision")
                file.write_bytes(original)


class Registry(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.archive = Path(folder.name) / f"{release.PACKAGE}-1.2.3.tgz"
        self.archive.write_bytes(b"checked")
        self.history = {"name": release.PACKAGE, "versions": {}}
        self.metadata = {
            "name": release.PACKAGE,
            "version": "1.2.3",
            "dist": {
                "attestations": {"provenance": True},
                "tarball": f"{release.REGISTRY}/-/{self.archive.name}",
            },
            "_npmUser": {
                "trustedPublisher": {"id": "github"},
                "email": "npm-oidc-no-reply@github.com",
            },
        }
        self.missing = HTTPError(release.REGISTRY, 404, "not ready", {}, None)
        for name, module, attr in (
            ("upload", release.subprocess, "run"),
            ("fetch", release, "read_registry"),
            ("sleep", release.time, "sleep"),
        ):
            mock = patch.object(module, attr)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)

    def publish(self, *responses):
        self.fetch.side_effect = [json.dumps(self.history), *responses]
        release.publish_npm(self.archive, "1.2.3", "approved")

    def test_version_precedes_tarball_and_latest(self):
        self.publish(
            self.missing,
            self.missing,
            json.dumps(self.metadata),
            self.missing,
            b"checked",
            '{"version":"1.2.2"}',
            b"checked",
            '{"version":"1.2.3"}',
        )
        self.upload.assert_called_once()
        self.assertEqual(self.sleep.call_count, 3)

    def test_only_the_exact_hosted_build_path_survives_download(self):
        repo = "miliastra-wonderland-plugin"
        self.metadata["_resolved"] = (
            f"/home/runner/work/{repo}/{repo}/candidate/{self.archive.name}"
        )
        self.publish(json.dumps(self.metadata), b"checked", '{"version":"1.2.3"}')
        self.metadata["_resolved"] = f"/home/runner/work/other/other/candidate/{self.archive.name}"
        with self.assertRaisesRegex(ValueError, "source path"):
            self.publish(json.dumps(self.metadata))
        self.upload.assert_not_called()

    def test_existing_version_never_republished(self):
        self.history["versions"]["1.2.3"] = {}
        self.publish(self.missing, json.dumps(self.metadata), b"checked", '{"version":"1.2.3"}')
        self.upload.assert_not_called()

    def test_integrity_and_provenance_errors_stop_immediately(self):
        with self.assertRaisesRegex(ValueError, "bytes"):
            self.publish(json.dumps(self.metadata), b"unexpected")
        self.metadata.pop("_npmUser")
        with self.assertRaisesRegex(ValueError, "provenance"):
            self.publish(json.dumps(self.metadata))
        self.upload.assert_not_called()
        self.sleep.assert_not_called()

    def test_availability_timeout_does_not_retry_publish(self):
        with self.assertRaises(TimeoutError):
            self.publish(*([self.missing] * 36))
        self.upload.assert_called_once()
