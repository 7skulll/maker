"""Run with Draft's interpreter, bytecode disabled and a fresh Maker output directory."""

import json
from pathlib import Path
import sys

from maker.integration import ProjectRegistry
from planner import PlannerConfig, PlanRequest, execute
from planner.adapters.maker_export import export_script_package
from planner.adapters.recon_import import import_recon_package

source, output = map(Path, sys.argv[1:])
imp = import_recon_package(source)
response = execute(
    PlanRequest(
        caller="recon:r4",
        account_id=imp.account_id,
        capability="pipeline:short_video",
        payload=imp.video_brief,
        as_of="2026-12-26T10:00:00Z",
    ),
    config=PlannerConfig(
        model="mock", workspace_dir=output / "workspace", cache_enabled=False
    ),
)
assert response.status == "ok"
print(
    json.dumps(
        export_script_package(
            response,
            dest_dir=output / "export",
            project_id="fixture_signal",
            profile_id="knowledge_video",
            parent_package_dir=source,
        ),
        ensure_ascii=False,
    )
)

# Same export through the single shared writer.
registry = ProjectRegistry(output / "registry")
registry.submit(source)
for replayed in (False, True):
    receipt = export_script_package(
        response,
        registry=registry,
        project_id="fixture_signal",
        profile_id="knowledge_video",
        parent_package_dir=source,
    )
    assert receipt["revision"] == 2 and receipt["replayed"] == replayed
    print(json.dumps(receipt, ensure_ascii=False))
