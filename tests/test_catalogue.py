"""Contract checks for the documented policy and handbook coverage catalogues."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_policy_catalogue_entries_are_complete_and_explicitly_registered():
    data = yaml.safe_load((ROOT / "policies/catalogue.yaml").read_text(encoding="utf-8"))
    assert data["catalogue_status"] == "PARTIAL"
    assert data["engine_status"] == "NOT_IMPLEMENTED"
    policies = data["policies"]
    assert policies and len({p["policy_id"] for p in policies}) == len(policies)
    required = {
        "policy_id", "category", "implementation_status", "implementation", "resource_kinds",
        "required_evidence", "optional_evidence", "required_permissions", "detection_conditions",
        "severity_rules", "confidence_rules", "dependency_relationships", "diagnostic_procedure",
        "remediation_guidance", "justification", "validation_procedure", "rollback_guidance",
        "test_fixtures", "known_limitations", "registration_status",
    }
    for policy in policies:
        assert required <= policy.keys()
        assert all(policy[key] for key in ("policy_id", "implementation", "resource_kinds",
                                          "required_evidence", "detection_conditions", "known_limitations"))
        assert policy["registration_status"] == "DOCUMENTED_ONLY"


def test_handbook_mapping_has_all_180_real_issue_ids_and_required_fields():
    data = yaml.safe_load((ROOT / "reports/handbook-180-coverage.yaml").read_text(encoding="utf-8"))
    entries = data["entries"]
    assert data["extraction_status"] == "VERIFIED_180_UNIQUE_IDS"
    assert [entry["issue_id"] for entry in entries] == list(range(1, 181))
    required = {"issue_id", "title", "category", "policy_id", "evidence_sources", "implementation_status",
                "required_permissions", "required_integration", "unit_test_reference",
                "integration_test_reference", "live_validation_status", "remediation_procedure",
                "known_limitations"}
    statuses = {"IMPLEMENTED", "PARTIAL", "OPTIONAL_INTEGRATION", "RUNBOOK_ONLY", "BLOCKED",
                "OUT_OF_SCOPE", "NOT_VERIFIED"}
    for entry in entries:
        assert required <= entry.keys()
        assert entry["implementation_status"] in statuses
        assert entry["live_validation_status"] == "NOT_RUN"
        if entry["remediation_procedure"].startswith("runbooks/"):
            assert (ROOT / entry["remediation_procedure"]).is_file()


def test_additional_issue_index_is_separate_from_handbook_ids():
    data = yaml.safe_load((ROOT / "policies/additional-issues.yaml").read_text(encoding="utf-8"))
    assert data["handbook_issue_ids_used"] is False
    issues = data["issues"]
    assert issues and len({issue["issue_key"] for issue in issues}) == len(issues)
    assert all("handbook_issue_id" not in issue for issue in issues)


def test_all_markdown_runbooks_have_titles_and_process_guidance():
    files = sorted((ROOT / "runbooks").glob("*.md"))
    assert len(files) >= 13
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert text.startswith("# "), path.name
        assert len(text) > 200, path.name
