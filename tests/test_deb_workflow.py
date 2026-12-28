"""Verify the Debian package handoff without publishing a release."""
from pathlib import Path

import yaml


def test_deb_upload_uses_release_permissions_and_downloaded_package():
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/deb.yml"
    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
    build = jobs["build"]
    publish = jobs["apt-repo"]

    def action(step):
        return step.get("uses", "").split("@")[0]

    assert build["permissions"]["contents"] == "read"
    assert publish["needs"] == "build"
    assert publish["if"] == "github.event_name == 'release'"
    assert publish["permissions"]["contents"] == "write"
    uploads = [
        job
        for job, config in jobs.items()
        for step in config["steps"]
        if action(step) == "softprops/action-gh-release"
    ]
    assert uploads == ["apt-repo"]

    artifact = next(s["with"] for s in build["steps"] if action(s) == "actions/upload-artifact")
    steps = publish["steps"]
    download = next(i for i, s in enumerate(steps) if action(s) == "actions/download-artifact")
    upload = next(i for i, s in enumerate(steps) if action(s) == "softprops/action-gh-release")
    index = next(i for i, s in enumerate(steps) if "dpkg-scanpackages" in s.get("run", ""))
    assert download < upload < index
    destination = steps[download]["with"]
    assert artifact["name"] == destination["name"]
    assert artifact["path"] == "dist-deb/*.deb"
    assert steps[upload]["with"]["files"] == destination["path"] + "/*.deb"
    assert steps[upload]["with"]["fail_on_unmatched_files"] is True
