"""Choose CI work from the event and the complete Git diff, including removed paths."""

from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
# Keep module and class fixtures together. Unclassified and newly discovered tests
# run in core, including unittest's synthetic import-error tests.
SHARDS = ("host", "game", "core")
HUB_MODULES = {
    "test_creator_journeys", "test_game_existing", "test_game_versions", "test_gia_assets", "test_graph_edit", "test_play",
    "test_native_lint", "test_release_behaviors", "test_upstream_tools",
}


def shard(module):
    if module in {"test_mcp_native_workflow", "test_agent_protocols", "test_native_entity_transform"}:
        return "host"
    if module in {"test_game_existing", "test_game_systems", "test_play", "test_game_versions", "test_creator_journeys"}:
        return "game"
    return "core"


# Approximate Windows seconds, for scheduling only. Never use costs to select tests.
PR_SECONDS = {"test_game_existing": 366, "test_game_versions": 125, "test_play": 129,
              "test_creator_journeys": 95, "test_mcp_native_workflow": 300}


def matrix(tests):
    """Only start runners that have work. Keep full discovery for release and weekly runs."""
    if tests == "all":
        return [{"group": group, "tests": "all", "hub": True} for group in SHARDS]
    groups = {group: [] for group in SHARDS}
    modules = {}
    for selector in tests.split():
        modules.setdefault(selector.partition(".")[0], []).append(selector)
    # Only rebalance when several long suites coincide. Keep module fixtures together.
    costs = {name: PR_SECONDS.get(name, 5) if name in selectors else 5
             for name, selectors in modules.items()}
    balance = sum(cost >= 90 for cost in costs.values()) >= 2
    loads = dict.fromkeys(SHARDS, 0)
    for name in sorted(modules, key=costs.get, reverse=True) if balance else modules:
        group = shard(name)
        if balance:
            group = min(SHARDS, key=lambda item: (loads[item], item != group))
        groups[group].extend(modules[name])
        loads[group] += costs[name]
    return [
        {"group": group, "tests": " ".join(selectors),
         "hub": any(name.partition(".")[0] in HUB_MODULES for name in selectors)}
        for group, selectors in groups.items() if selectors
    ]


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def run_shard(group):
    if group not in SHARDS:
        raise ValueError(f"Unknown test group: {group}")
    # Use the same discovery as the serial full suite. Never filter by a fixed
    # filename list: load_tests hooks and failures must be represented too.
    discovered = unittest.defaultTestLoader.discover(str(ROOT / "scripts"))
    selected = unittest.TestSuite(test for test in cases(discovered)
                                  if shard(type(test).__module__) == group)
    if not selected.countTestCases():
        raise ValueError(f"Empty test group: {group}")
    result = unittest.TextTestRunner(verbosity=2).run(selected)
    return 0 if result.wasSuccessful() else 1


# PRs check adapter contracts with Python fixtures. Only Release installs real hosts.
ADAPTERS = (
    ".claude-plugin/*", ".minimax-plugin/*", ".mcp.json", "mcp.json", "minimax.mcp.json",
    "plugin.json", "package.json", "cordis.patch.yml", "locale/*", "docs/dsh/*",
    "install.ps1", "pyproject.toml", "uv.lock", "scripts/runtime-*", "scripts/runtime_policy.py", "scripts/install*",
    "scripts/check-install.ps1", "scripts/configure_runtime.py", "scripts/dsh-*",
    "scripts/test_dsh_host.py", "scripts/mcp_launcher.cjs", "scripts/mcp_worker.py",
    "scripts/miliastra/mcp/*", "scripts/marketplace_release.py", "distribution.json",
)
LOCKS = ("pyproject.toml", "uv.lock", "scripts/runtime-requirements.lock", ".github/sync_runtime.py")
GIL = ("scripts/gil-toolkit.mjs", "scripts/test_gil.mjs")
STATIC = ("site/*", "docs/*", ".github/*", "samples/*.md", "public-files.txt", "scripts/README.md", *GIL)
# npm can include root README files even when package.json does not list them.
NPM_INPUTS = (
    "package.json", "plugin.json", "cordis.patch.yml", "public-files.txt", "distribution.json",
    "PUBLIC_SOURCES.json", "LICENSE", "THIRD_PARTY_NOTICES.md", "VISION.md",
    ".gitignore", ".npmignore", "*/.npmignore", "scripts/*_release.py", "scripts/check_public_scope.py",
)

# These consumers compile component definitions.
COMPONENT_TESTS = "test_components test_compositions test_game_build test_interfaces"
MCP_CAPABILITIES = "test_mcp_native_workflow.NativeWorkflowTests.test_tool_metadata_and_compact_capabilities"
NPM_PREVIEW = "test_release.ReleaseTests.test_npm_preview_uses_only_committed_files_and_discards_output"
SAMPLES = {
    "samples/worked-examples/*": "test_worked_examples test_task_search",
    "samples/screen-button/*": "test_playtest",
    "samples/creator-demos/moon/*": (
        "test_mcp_native_workflow.NativeWorkflowTests.test_moon_chess_pointer_uses_the_delivered_lua "
        "test_release_behaviors.ReleaseBehaviorTests.test_moon_chess_preview_resolves_templates_from_the_selected_level"
    ),
    "samples/creator-demos/mech/mech.py": "test_art_capabilities.MechSampleTests.test_mech_sample_fits_one_element_and_reads_back",
    "samples/creator-demos/png/kingfisher*": (
        "test_mcp_native_workflow.NativeWorkflowTests.test_kingfisher_motion_shares_static_text_and_counts_the_moving_group"
    ),
    "samples/creator-demos/png/beacon-motion/*": (
        "test_release_behaviors.ReleaseBehaviorTests.test_geimg_motion_uses_existing_controls_and_source_coordinates"
    ),
    "samples/creator-demos/png/checkpoint-marker.png": "test_mcp_native_workflow.NativeWorkflowTests.test_fit_mount_previews_the_same_lua",
    "samples/creator-demos/png/fit.json": "test_mcp_native_workflow.NativeWorkflowTests.test_fit_mount_previews_the_same_lua",
    "samples/creator-demos/gil/*": (
        "test_mcp_native_workflow.NativeWorkflowTests.test_trace_preview_write_and_verify "
        "test_native_entity_transform.EntityTransformTests.test_reviewed_copy_reads_disk_and_preserves_existing_files"
    ),
    "samples/creator-demos/gil/entrance.gil": (
        "test_native_lint test_graph_edit test_node_table test_play test_upstream_tools "
        "test_game_existing.ExistingTests.test_a_sky_is_read_and_changed_setting_by_setting"
    ),
}
SUITES = {
    f"{COMPONENT_TESTS} {MCP_CAPABILITIES}": ("miliastra/client/components.py", "miliastra/client/interfaces.py"),
    COMPONENT_TESTS: ("production_core.py", "miliastra/production/*", "game_*"),
    "test_creator_journeys test_game_versions": ("game_*", "production_core.py", "miliastra/production/*", "miliastra/client/final.py",
                              "authoring_io.py", "portable_*", "delivery_verify.py", "miliastra/native/*",
                              "joint_simulator.py", "lua_host.*", "miliastra/play/*"),
    "test_game_existing": ("game_existing.py", "game_read.py", "game_update.py", "game_build.py", "miliastra/native/*"),
    "test_gia_assets": ("miliastra/native/gia_assets.py",),
    "test_game_systems": ("game_systems.py", "game_rules.py", "game_build.py", "game_changes.py", "game_update.py"),
    "test_playtest test_interfaces": ("qianxing_playtest.py",),
    "test_play_page test_interfaces": ("miliastra/client/observations.py",),
    "test_play_page": ("miliastra/client/playtest_tools.mjs", "miliastra/client/serve.py", "game_play.py"),
    "test_play_page test_mcp_native_workflow.NativeWorkflowTests.test_inline_creation_uses_the_same_final_gil_and_leaves_no_project_files": (
        "miliastra/client/browser.py", "platform_version.py",
    ),
    "test_play_page test_components test_compositions": ("miliastra/client/component_review.py",),
    "test_play_page test_game_build test_interfaces": ("miliastra/client/regressions.py",),
    "test_client_types test_chinese_lookup": ("miliastra/client/luals.py", "miliastra/client/check.py", "miliastra/client/api.py"),
    "test_chinese_lookup": ("knowledge*", "platform-sources.json", "capabilit*"),
    "test_platform_maintenance": (
        "platform_maintenance.py", "official-guide-digests.json", "platform_schema.py", "knowledge-sources.json", "platform-sources.json", "editor_comparison.py",
        "check_editor_samples.py", "check_*_sources.py", "knowledge*.py", "node-review.json", "native-nodes.json",
    ),
    "test_resource_evidence test_platform_maintenance": (
        "resource-evidence.json", "resource-preview-73.json", "resource_catalogue.py", "check_resource_sources.py",
        "check_editor_samples.py", "scene-model-candidates.json", "media-resource-observations.json",
    ),
    "test_player_layout": (
        "game_build.py", "game_changes.py", "game_systems.py", "level_authoring.py", "platform_schema.py",
        "miliastra/native/gameplay.py", "miliastra/native/level_rules.py", "miliastra/native/readback.py",
        "check_editor_samples.py",
    ),
    "test_creation_nodes test_graph_versions": (
        "node_build.py", "node_contracts.py", "graph*.py", "platform_version.py", "native-nodes.json",
        "miliastra/native/graph*.py", "miliastra/native/client_nodes.py", "miliastra/native/core.py",
    ),
    "test_person_actions": ("person*", "platform_rules73.py", "platform-sources.json", "resource_catalogue.py"),
    "test_media_review": ("media*", "resource_catalogue.py", "resource-evidence.json", "miliastra/native/ui_check.py"),
    "test_art_capabilities test_resource_evidence test_hybrid_fit": ("model_dimensions.py",),
    "test_scene_diagnostics": ("scene_authoring.py", "miliastra/native/scene*.py", "miliastra/play/ground.py"),
    "test_play73": ("game_play.py", "game_update.py", "miliastra/play/*", "joint_simulator.py"),
    "test_sample_level73": ("sample_level73.py", "editor_comparison.py", "platform_maintenance.py",
                            "level_authoring.py", "miliastra/native/level_rules.py"),
    "test_dynamic_nodes": (
        "miliastra/native/dynamic_nodes.py", "miliastra/native/graph*.py", "miliastra/native/variables.py",
        "node_table.py", "node_build.py", "graph_language.py", "graph_variables.py", "graph_validation.py",
    ),
    "test_node_review": (
        "node-review.json", "prepare_node_review.py", "node_contracts.py", "node_table.py",
        "native-nodes.json", "graph_language.py", "check_contract_sources.py", "node_build.py",
    ),
    "test_preflight_advice": (
        "preflight_advice.py", "project_diagnosis.py", "graph_validation.py", "platform_profiles.py",
        "resource_catalogue.py", "miliastra/native/lint.py", "miliastra/native/core.py",
    ),
    "test_task_search": ("task_search.py", "platform_profiles.py", "platform-sources.json"),
    "test_tool_consistency": (
        "project_target.py", "verification.py", "platform_limits.py", "capability_layers.py",
        "knowledge*", "node_contracts.py", "resource_catalogue.py", "lua_host.mjs",
        "resource-evidence.json", "node-review.json", "official-guide-digests.json", "platform_schema.py",
        "miliastra/client/runtime/session.mjs", "miliastra/client/runtime/layout.mjs",
        "miliastra/client/browser_worker.mjs",
    ),
    "test_platform_consistency": (
        "platform*.py", "platform-sources.json", "knowledge*", "capabilit*", "node_contracts.py",
        "node-contracts.json", "native-nodes.json", "resource_catalogue.py", "qianxing.py",
        "miliastra/mcp/*", "mcp_worker.py", "check_*_sources.py", "validation-contract.json",
    ),
    "test_platform_resources": (
        "platform*.py", "platform-sources.json", "check_resource_sources.py", "resource_catalogue.py", "resource-preview-73.json",
        "scene-model-candidates.json", "miliastra/native/lint.py",
    ),
    "test_scene_target": (
        "platform*.py", "scene_authoring.py", "level_authoring.py", "game_build.py", "game_read.py", "game_update.py",
        "miliastra/native/core.py", "miliastra/native/scene_settings.py", "check_editor_samples.py",
    ),
    "test_playtest test_release_behaviors test_client_types": (
        "client_preview.py", "client_worker.mjs", "miliastra/client/runtime/*", "miliastra/client/draw.py",
        "miliastra/client/ui_tree.py", "miliastra/client/api.py", "client_simulator.*", "lua_host.*", "joint_simulator.py",
    ),
    "test_creator_journeys.CreatorJourneys.test_offline_game_and_marker_cannot_switch_version_or_supply_code test_play_page": (
        "miliastra/client/browser*", "miliastra/client/offline_loader.mjs", "miliastra/client/feedback.py",
        "miliastra/client/replay.html",
    ),
    "test_log_diagnostics": ("log_diagnostics.py",),
    "test_ui_gia test_upstream_tools": ("miliastra/native/ui_gia.py", "miliastra/native/ui_check.py"),
    "test_ui_convert test_ui_gia": ("miliastra/native/ui_*.py", "miliastra/native/pictures.py",
                                    "miliastra/client/ui_tree.py", "media_review.py",
                                    "miliastra/assets/pipeline.py", "level_authoring.py"),
    "test_prefab_tabs": ("miliastra/native/scene_edits.py", "miliastra/native/core.py",
                         "miliastra/native/model_gia.py"),
    "test_regroup": ("miliastra/native/regroup.py", "miliastra/native/world.py", "miliastra/native/model_gia.py",
                     "miliastra/native/scene.py", "scene_authoring.py"),
    "test_studio": ("miliastra/native/studio*", "miliastra/native/scene_edits.py",
                    "miliastra/native/changes.py", "scene_authoring.py", "model_web.py",
                    "model_preview.py", "miliastra/native/model_gia.py"),
    "test_gallery": ("miliastra/assets/gallery.*", "resource_catalogue.py", "resource-preview-73.json",
                     "scene-model-looks.json", "miliastra/assets/pipeline.py", "scene_authoring.py",
                     "model_preview.py", "model_web.py"),
    "test_navigation": ("miliastra/play/navigation.*", "miliastra/play/ground.py", "miliastra/play/space.py",
                        "miliastra/play/client_nodes.py", "miliastra/native/world.py", "scene_authoring.py"),
    "test_upstream_tools test_native_entity_transform test_native_lint": ("scene_pixel_art.py",),
    "test_native_entity_transform test_native_lint": ("miliastra/native/*", "scene_*"),
    "test_art_capabilities": ("model_preview.py", "model_web.py", "scene_authoring.py",
                              "miliastra/native/model_gia.py", "miliastra/native/coplanar.py"),
    "test_game_build": ("miliastra/native/scene_settings.py",),
    "test_hybrid_fit test_fit_geometry test_mesh_fit test_mesh_source test_mesh_direct test_mesh_surface": (
        "scene_authoring.py", "miliastra/native/model_gia.py", "miliastra/native/fit_*.py",
        "miliastra/native/hybrid_fit.py", "miliastra/native/mesh_*.py",
    ),
    "test_scene_contacts": ("miliastra/native/prefabs.py", "miliastra/native/hybrid_fit.py",
                            "miliastra/native/fit_geometry.py", "miliastra/play/routes.py"),
    "test_scene_lod test_scene_district test_region_switch": (
        "miliastra/native/lod*", "miliastra/native/scene_load.py", "miliastra/native/region_switch.py",
        "miliastra/native/district.py", "scene_authoring.py", "game_build.py", "model_web.py",
    ),
    "test_scene_motion": ("miliastra/native/motion*.py", "miliastra/native/rig.py", "scene_authoring.py",
                          "miliastra/production/scene.py", "game_build.py", "model_web.py"),
    "test_scene_terrain": ("miliastra/native/scene_*.py", "scene_*.py", "miliastra/native/terrain_layout.py",
                           "miliastra/native/atmosphere.py", "miliastra/production/scene.py",
                           "miliastra/production/checks.py", "level_authoring.py", "game_build.py"),
    "test_game_systems test_play": ("miliastra/native/hud.py",),
    "test_release_behaviors test_ui_gia": ("asset*", "miliastra/assets/*", "pixel_to_lua.py"),
    "test_mcp_native_workflow": ("miliastra/mcp/*", "mcp_worker.py", "project_index.py", "portable_delivery.py"),
    "test_mcp_native_workflow.NativeWorkflowTests.test_portable_production_and_rebuild_over_stdio "
    "test_release_behaviors.ReleaseBehaviorTests.test_capabilities_checks_evidence_against_the_requested_test_directory": (
        "validation_evidence.py",
    ),
    "test_game_existing test_release_behaviors.ReleaseBehaviorTests.test_client_ui_levels_match_editor_saves_in_version_and_root_registry": (
        "level_authoring.py",
    ),
    "test_storage_history": ("miliastra/storage*.py", "runtime_storage*.lua"),
    "test_graph_edit test_node_table": ("graph_*.py", "node_*.py", "native-nodes.json", "prepare_node_table.py",
                                       "miliastra/native/graph_*.py", "node-contracts.json"),
    "test_game_build.EntryTests.test_every_command_sits_in_one_group_of_the_overview": ("qianxing.py",),
    "test_play": ("miliastra/play/*", "miliastra/native/world.py", "game_play.py", "lua_host.*", "joint_simulator.py"),
    "test_release": ("validation-contract.json",),
    "test_distribution test_release": ("*_release.py", "check_repository.py"),
    "test_public_scope": ("check_public_scope.py",),
}


def matches(path, patterns):
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def needs_npm_check(paths):
    return any(matches(path, NPM_INPUTS) or ("/" not in path and path.lower().startswith("readme"))
               for path in paths)


def plan(event, paths=(), *, draft=False, version_changed=False):
    """Return the Python selection and whether to build a release candidate."""
    if event == "workflow_dispatch" or (event == "push" and version_changed):
        return "all", True
    if event == "schedule":
        return "all", False
    if event != "pull_request" or draft:
        return "", False

    tests = set()
    unmatched = []
    for path in paths:
        if path in (".github/ci_plan.py", ".github/workflows/ci.yml"):
            # Exercise the host and core jobs in addition to the offline pipeline tests.
            tests.update((MCP_CAPABILITIES, NPM_PREVIEW))
            continue
        if path in (".github/dsh_acceptance.py", ".github/workflows/dsh-next.yml"):
            tests.add("test_agent_protocols")
            continue
        adapter = matches(path, ADAPTERS)
        if not adapter and (matches(path, STATIC) or ("/" not in path and path.endswith(".md"))):
            continue
        if path == "PUBLIC_SOURCES.json":
            tests.add("test_public_scope")
            continue
        if path.startswith(("references/", "skills/")):
            tests.add("test_chinese_lookup")
            continue
        if path.startswith("samples/"):
            groups = [group for pattern, group in SAMPLES.items() if fnmatchcase(path, pattern)]
        else:
            name = path.removeprefix("scripts/")
            if path.startswith("scripts/") and re.fullmatch(r"test_\w+\.py", name) and not adapter:
                if (ROOT / path).is_file():
                    tests.add(name[:-3])
                else:
                    unmatched.append(path)
                continue
            groups = [group for group, patterns in SUITES.items() if path.startswith("scripts/") and matches(name, patterns)]
        for group in groups:
            tests.update(group.split())
        if not groups:
            if adapter:
                tests.add("test_agent_protocols")
            else:
                unmatched.append(path)
    if unmatched:
        tests.add(MCP_CAPABILITIES)
        # Git paths can contain line breaks and workflow command escapes.
        names = json.dumps(unmatched[:10]).replace("%", "%25")
        if len(unmatched) > 10:
            names += f" and {len(unmatched) - 10} more paths"
        print(f"::warning::No test mapping for {names}. Running MCP smoke test. Add coverage in .github/ci_plan.py.")
    # A mixed PR can select both a single MCP test and its entire module.
    selected = sorted(t for t in tests if "." not in t or t.partition(".")[0] not in tests)
    return " ".join(selected), False


def for_revision(event, base, head="HEAD", *, draft=False):
    paths = []
    changed = False
    if event in ("push", "pull_request") and not draft:
        if not re.fullmatch(r"[0-9a-f]{40}", base) or not base.strip("0"):
            if event == "pull_request":
                raise ValueError("Missing pull request base")
            changed = True
        elif event == "pull_request":
            diff = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", base, head])
            paths = [os.fsdecode(p) for p in diff.split(b"\0") if p]
        else:
            old, new = (json.loads(subprocess.check_output(["git", "show", f"{rev}:plugin.json"]))["version"]
                        for rev in (base, head))
            changed = old != new
    return plan(event, paths, draft=draft, version_changed=changed), paths


def main():
    selection, paths = for_revision(os.environ["GITHUB_EVENT_NAME"], os.environ.get("BASE", ""),
                                    draft=os.environ.get("DRAFT") == "true")
    tests, packages = selection
    # Only ready PRs have paths. Candidate builds already verify their own TGZ.
    npm_check = needs_npm_check(paths)
    locks = tests == "all" or any(p in LOCKS for p in paths)
    gil = tests == "all" or any(p in GIL for p in paths)
    lint = tests == "all" or any(p.startswith(".github/workflows/") for p in paths)
    groups = matrix(tests)
    print(f"Windows groups: {len(groups)}, npm check: {npm_check}, release candidate: {packages}")
    for job in groups:
        print(f"{job['group']}: {job['tests']}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"tests={tests}", file=output)
        print(f"groups={json.dumps(groups)}", file=output)
        for key, enabled in (("packages", packages), ("npm_check", npm_check),
                             ("locks", locks), ("gil", gil), ("lint", lint)):
            print(f"{key}={str(enabled).lower()}", file=output)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "run":
        sys.exit(run_shard(sys.argv[2]))
    main()
