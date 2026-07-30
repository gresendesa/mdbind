"""
Tests for the CLI 'mdgraph validate' command (B-015).
"""
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mdbind.cli import app

FIXTURES = Path(__file__).parent / "fixtures"
runner = CliRunner()


def _uri(filename: str, section_id: str) -> str:
    return str((FIXTURES / filename).resolve()) + "#" + section_id


class TestValidateClean:
    def test_validate_clean_repo_exits_zero(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\nContent.\n",
            encoding="utf-8",
        )
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](doc.md#a)\n", encoding="utf-8")
        result = runner.invoke(app, ["validate", "--root", str(tmp_path)])
        assert result.exit_code == 0
        assert "no issues found" in result.output.lower() or "OK" in result.output

    def test_validate_clean_repo_json(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\nContent.\n",
            encoding="utf-8",
        )
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](doc.md#a)\n", encoding="utf-8")
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["errors"] == 0
        assert data["summary"]["warnings"] == 0
        assert data["summary"]["total_sections"] == 2

    def test_validate_json_schema_keys(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text("# S\n\n```yaml\nsection: s\n```\n", encoding="utf-8")
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: s](doc.md#s)\n", encoding="utf-8")
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        data = json.loads(result.output)
        assert "errors" in data
        assert "warnings" in data
        assert "summary" in data
        assert "total_sections" in data["summary"]
        assert "total_edges" in data["summary"]


class TestValidateBrokenRef:
    def test_broken_include_detected(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            "[@include: label](doc.md#nonexistent)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path)])
        assert result.exit_code == 1

    def test_broken_include_in_json(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            "[@include: label](doc.md#nonexistent)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["summary"]["errors"] >= 1
        types = [e["type"] for e in data["errors"]]
        assert "broken_include" in types

    def test_broken_ref_detected(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            "[@ref: label](doc.md#ghost)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        types = [e["type"] for e in data["errors"]]
        assert "broken_ref" in types

    def test_broken_ref_in_unbound_subsection_is_detected(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            "## Dependencies\n\n"
            "[@ref: missing](doc.md#missing)\n",
            encoding="utf-8",
        )

        result = runner.invoke(
            app, ["validate", "--root", str(tmp_path), "--json"]
        )

        assert result.exit_code == 1
        data = json.loads(result.output)
        assert "broken_ref" in [error["type"] for error in data["errors"]]


class TestValidateCycle:
    def test_include_cycle_detected(self, tmp_path):
        md = tmp_path / "doc.md"
        # A includes B, B includes A
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            f"[@include: b](doc.md#b)\n\n"
            "# Section B\n\n```yaml\nsection: b\n```\n\n"
            f"[@include: a](doc.md#a)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        data = json.loads(result.output)
        types = [e["type"] for e in data["errors"]]
        assert "cycle" in types

    def test_self_cycle_detected(self, tmp_path):
        md = tmp_path / "doc.md"
        abs_path = md.resolve()
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            f"[@include: self]({abs_path}#a)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        data = json.loads(result.output)
        types = [e["type"] for e in data["errors"]]
        assert "cycle" in types or data["summary"]["errors"] >= 1


class TestValidateSummary:
    def test_summary_counts_edges(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            "# Section B\n\n```yaml\nsection: b\n```\n\n"
            f"[@ref: a](doc.md#a)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        data = json.loads(result.output)
        assert data["summary"]["total_sections"] == 2
        assert data["summary"]["total_edges"] == 1

    def test_multiple_errors_reported(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\n```\n\n"
            "[@include: x](doc.md#x)\n"
            "[@ref: y](doc.md#y)\n",
            encoding="utf-8",
        )
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        data = json.loads(result.output)
        assert data["summary"]["errors"] >= 2


class TestValidateSchema:
    def _write_schema(self, tmp_path, name="section.schema.json", content=None):
        schema_dir = tmp_path / "scrum" / "schema"
        schema_dir.mkdir(parents=True)
        schema = schema_dir / name
        schema.write_text(
            content
            or json.dumps({
                "type": "object",
                "required": ["id", "schema", "status"],
                "properties": {
                    "id": {"type": "string"},
                    "schema": {"type": "string"},
                    "status": {"enum": ["todo", "doing", "done"]},
                    "owner": {"type": "string"},
                },
                "additionalProperties": True,
            }),
            encoding="utf-8",
        )
        return schema

    def test_section_without_schema_keeps_current_validation_behavior(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text("# Section A\n\n```yaml\nsection: a\nstatus: freeform\n```\n", encoding="utf-8")
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](doc.md#a)\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["errors"] == 0

    def test_local_json_schema_valid_metadata_passes(self, tmp_path):
        self._write_schema(tmp_path)
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n"
            "```yaml\n"
            "section: a\n"
            "schema: scrum/schema/section.schema.json\n"
            "status: done\n"
            "```\n",
            encoding="utf-8",
        )
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](doc.md#a)\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["errors"] == 0

    def test_local_json_schema_invalid_metadata_fails_with_additive_fields(self, tmp_path):
        self._write_schema(tmp_path)
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n"
            "```yaml\n"
            "section: a\n"
            "schema: scrum/schema/section.schema.json\n"
            "status: blocked\n"
            "```\n",
            encoding="utf-8",
        )
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](doc.md#a)\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        error = data["errors"][0]
        assert error["type"] == "schema_validation_error"
        assert error["uri"].endswith("#a")
        assert error["schema"] == "scrum/schema/section.schema.json"
        assert error["schema_path"].endswith("scrum/schema/section.schema.json")
        assert error["path"] == "status"
        assert "status" in error["detail"] or "one of" in error["detail"]

    def test_local_yaml_schema_validates(self, tmp_path):
        self._write_schema(
            tmp_path,
            name="section.schema.yaml",
            content=(
                "type: object\n"
                "required: [id, schema, priority]\n"
                "properties:\n"
                "  id:\n"
                "    type: string\n"
                "  schema:\n"
                "    type: string\n"
                "  priority:\n"
                "    type: integer\n"
            ),
        )
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n"
            "```yaml\n"
            "section: a\n"
            "schema: scrum/schema/section.schema.yaml\n"
            "priority: 2\n"
            "```\n",
            encoding="utf-8",
        )
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](doc.md#a)\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["errors"] == 0

    def test_root_validation_resolves_schema_relative_to_section_file(self, tmp_path):
        docs = tmp_path / "docs"
        schema_dir = docs / "schema"
        schema_dir.mkdir(parents=True)
        schema = schema_dir / "section.schema.json"
        schema.write_text(
            json.dumps({
                "type": "object",
                "required": ["id", "schema", "status"],
                "properties": {
                    "id": {"type": "string"},
                    "schema": {"type": "string"},
                    "status": {"enum": ["todo", "doing", "done"]},
                },
            }),
            encoding="utf-8",
        )
        md = docs / "doc.md"
        md.write_text(
            "# Section A\n\n"
            "```yaml\n"
            "section: a\n"
            "schema: schema/section.schema.json\n"
            "status: done\n"
            "```\n",
            encoding="utf-8",
        )
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: a](docs/doc.md#a)\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["errors"] == 0

    def test_missing_schema_file_is_deterministic_error(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\nschema: scrum/schema/missing.json\n```\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        error = data["errors"][0]
        assert error["type"] == "schema_not_found"
        assert error["schema"] == "scrum/schema/missing.json"
        assert "not found" in error["detail"]

    def test_invalid_schema_document_is_deterministic_error(self, tmp_path):
        self._write_schema(tmp_path, content="- not\n- a\n- mapping\n")
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n"
            "```yaml\n"
            "section: a\n"
            "schema: scrum/schema/section.schema.json\n"
            "status: done\n"
            "```\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        error = data["errors"][0]
        assert error["type"] == "schema_invalid"
        assert "mapping" in error["detail"] or "invalid schema" in error["detail"]

    def test_web_uri_schema_fails_when_unreachable(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# Section A\n\n```yaml\nsection: a\nschema: https://example.com/schema.json\n```\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        error = data["errors"][0]
        assert error["type"] == "schema_unreachable_uri"
        assert error["schema"] == "https://example.com/schema.json"
        assert "failed to fetch remote schema" in error["detail"]


class TestValidateFile:
    def test_validate_file_exits_zero_without_reading_sibling_files(self, tmp_path):
        good = tmp_path / "good.md"
        bad = tmp_path / "bad.md"
        good.write_text("# Good\n\n```yaml\nsection: good\n```\n", encoding="utf-8")
        bad.write_text(
            "# Duplicate A\n\n```yaml\nsection: duplicate\n```\n\n"
            "# Duplicate B\n\n```yaml\nsection: duplicate\n```\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--file", str(good), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["total_sections"] == 1
        assert data["summary"]["errors"] == 0

    def test_validate_file_json_output_shape(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text("# S\n\n```yaml\nsection: s\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--file", str(md), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert "errors" in data
        assert "warnings" in data
        assert "summary" in data
        assert data["summary"]["total_edges"] == 0

    def test_validate_file_ignores_external_ref_not_indexed(self, tmp_path):
        one = tmp_path / "one.md"
        two = tmp_path / "two.md"
        one.write_text(
            "# One\n\n"
            "```yaml\nsection: one\n```\n\n"
            "[@ref: two](two.md#two)\n"
            "[@include: two](two.md#two)\n",
            encoding="utf-8",
        )
        two.write_text("# Two\n\n```yaml\nsection: two\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--file", str(one), "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["total_sections"] == 1
        assert data["summary"]["errors"] == 0

    def test_validate_file_reports_same_file_ref_as_broken(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# One\n\n```yaml\nsection: one\n```\n\n[@ref: missing](#missing)\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--file", str(md), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["summary"]["total_sections"] == 1
        assert data["errors"][0]["type"] == "broken_ref"

    def test_validate_root_reports_external_ref_as_broken(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text(
            "# One\n\n```yaml\nsection: one\n```\n\n[@ref: missing](missing.md#missing)\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["errors"][0]["type"] == "broken_ref"

    def test_validate_file_rejects_root_conflict(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text("# S\n\n```yaml\nsection: s\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--file", str(md)])

        assert result.exit_code == 1
        assert "--root and --file cannot be used together" in result.output

    def test_validate_file_missing_file_json(self, tmp_path):
        missing = tmp_path / "missing.md"

        result = runner.invoke(app, ["validate", "--file", str(missing), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["errors"][0]["type"] == "parse_error"
        assert "file not found" in data["errors"][0]["detail"]

    def test_validate_file_schema_uses_section_file_parent(self, tmp_path):
        schema_dir = tmp_path / "schema"
        schema_dir.mkdir()
        schema = schema_dir / "section.schema.json"
        schema.write_text(
            json.dumps({
                "type": "object",
                "required": ["id", "schema", "status"],
                "properties": {
                    "id": {"type": "string"},
                    "schema": {"type": "string"},
                    "status": {"enum": ["todo", "doing", "done"]},
                },
            }),
            encoding="utf-8",
        )
        md = tmp_path / "doc.md"
        md.write_text(
            "# S\n\n"
            "```yaml\n"
            "section: s\n"
            "schema: schema/section.schema.json\n"
            "status: blocked\n"
            "```\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["validate", "--file", str(md), "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        error = data["errors"][0]
        assert error["type"] == "schema_validation_error"
        assert error["path"] == "status"
        assert error["schema_path"].endswith("schema/section.schema.json")


class TestValidateTemplateConformity:
    def test_missing_constitution_reported(self, tmp_path):
        md = tmp_path / "doc.md"
        md.write_text("# S\n\n```yaml\nsection: s\n```\n", encoding="utf-8")
        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        types = [e["type"] for e in data["errors"]]
        assert "missing_constitution" in types

    def test_unreachable_file_reported(self, tmp_path):
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n", encoding="utf-8")
        
        orphan = tmp_path / "orphan.md"
        orphan.write_text("# Orphan\n\n```yaml\nsection: orphan\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        types = [e["type"] for e in data["errors"]]
        assert "unreachable_file" in types
        # Check specific uri reported
        uris = [e["uri"] for e in data["errors"] if e["type"] == "unreachable_file"]
        assert "orphan.md" in uris

    def test_reachable_file_passes(self, tmp_path):
        const = tmp_path / "CONSTITUTION.md"
        const.write_text(
            "# Constitution\n\n```yaml\nsection: constitution\n```\n\n[@ref: linked](linked.md#linked)\n",
            encoding="utf-8"
        )
        
        linked = tmp_path / "linked.md"
        linked.write_text("# Linked\n\n```yaml\nsection: linked\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["summary"]["errors"] == 0


class TestValidateTemplate:
    def test_validate_template_fails_missing_constitution(self, tmp_path):
        # Missing CONSTITUTION.md
        result = runner.invoke(app, ["validate-template", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert not data["compliant"]
        assert any("Rule 1 Fail" in err for err in data["errors"])

    def test_validate_template_fails_missing_llm_and_mdb(self, tmp_path):
        # CONSTITUTION.md exists, but LLM.md and mdb.md are missing
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n", encoding="utf-8")
        result = runner.invoke(app, ["validate-template", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert not data["compliant"]
        errs = "".join(data["errors"])
        assert "Rule 3 Fail" in errs
        assert "Rule 4 Fail" in errs

    def test_validate_template_fails_unreachable_file(self, tmp_path):
        # CONSTITUTION.md exists, instructions/LLM.md exists, mdb.md exists
        # But instructions/LLM.md and mdb.md are not reachable. Also has an orphan file.
        const = tmp_path / "CONSTITUTION.md"
        const.write_text("# Constitution\n\n```yaml\nsection: constitution\n```\n", encoding="utf-8")
        
        llm_dir = tmp_path / "instructions"
        llm_dir.mkdir()
        (llm_dir / "LLM.md").write_text("# LLM\n\n```yaml\nsection: instructions.llm\n```\n", encoding="utf-8")
        (tmp_path / "mdb.md").write_text("# mdb\n\n```yaml\nsection: mdb\n```\n", encoding="utf-8")
        (tmp_path / "orphan.md").write_text("# Orphan\n\n```yaml\nsection: orphan\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate-template", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert not data["compliant"]
        errs = "".join(data["errors"])
        assert "Rule 2 Fail" in errs
        assert "Rule 3 Fail" in errs
        assert "Rule 4 Fail" in errs

    def test_validate_template_passes_all_rules(self, tmp_path):
        # Everything linked and compliant
        const = tmp_path / "CONSTITUTION.md"
        const.write_text(
            "# Constitution\n\n```yaml\nsection: constitution\n```\n\n"
            "[@ref: llm](instructions/LLM.md#instructions.llm)\n"
            "[@ref: mdb](mdb.md#mdb)\n",
            encoding="utf-8"
        )
        
        llm_dir = tmp_path / "instructions"
        llm_dir.mkdir()
        (llm_dir / "LLM.md").write_text("# LLM\n\n```yaml\nsection: instructions.llm\n```\n", encoding="utf-8")
        (tmp_path / "mdb.md").write_text("# mdb\n\n```yaml\nsection: mdb\n```\n", encoding="utf-8")

        result = runner.invoke(app, ["validate-template", "--root", str(tmp_path), "--json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["compliant"]
        assert len(data["errors"]) == 0

