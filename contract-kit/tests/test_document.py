"""docs/contract.md and docs/contract.schema.json say the same."""
import json
import re

import pytest
from jsonschema import Draft202012Validator

from contract_kit import schema, tables

DOC = tables.DOC.read_text(encoding="utf-8")
EXAMPLES = re.findall(r"```json ([a-z_]+)\n(.*?)```", DOC, re.S)


def test_the_schema_is_a_schema():
    Draft202012Validator.check_schema(schema.SCHEMA)


def test_the_tables_come_from_the_schema():
    assert tables.render(DOC) == DOC, "run: uv run --project contract-kit python -m contract_kit.tables --write"
    assert tables.COPY.read_text(encoding="utf-8") == tables.copy(), "run the same: the gateway's copy is old"


def test_every_part_of_the_schema_is_in_the_document():
    shown = set(re.findall(r"<!-- table: ([a-z_]+) -->", DOC))
    # named in the text, or a single value a table spells out
    elsewhere = {"run", "skipped", "message", "request", "answer", "error", "commands", "delivered_commands", "command_state",
                 "time", "address", "who", "record_id", "fingerprint", "version", "page"}
    assert shown | elsewhere == set(schema.DEFS) and not shown & elsewhere


def test_run_report_is_written_by_hand_and_agrees():
    part = DOC[DOC.index("## `run.report`"):DOC.index("### A report alone")]
    assert re.findall(r"^\| `([a-z_]+)` \|", part, re.M) == [*schema.DEFS["run"]["properties"], *schema.DEFS["run"]["properties"]["outcome"]["enum"]]
    for limit in ("1 to 200 characters each", "first 50", "at most 200 characters", "1 to 10080"):
        assert limit in part


@pytest.mark.parametrize("part, text", EXAMPLES)
def test_every_example_is_right(part, text):
    value = json.loads(text)
    assert schema.problems(part, value) == [] and schema.unknown(part, value) == []
    for m in value["messages"] if part == "request" else ():
        assert schema.problems("message", m) == [] and schema.unknown("message", m) == []


def test_the_document_has_an_example_of_each_message_and_answer():
    assert {p for p, _ in EXAMPLES} == {"declaration", "request", "answer", "message", "take", "commands", "command_report"}
    assert "```json\n" not in DOC.replace("```json\n{\"contract\": 1, \"id\": \"5f0c", "")


def test_the_open_words_are_all_explained():
    links, kinds = schema.DEFS["link"]["properties"]["type"]["examples"], schema.DEFS["command"]["properties"]["kind"]["examples"]
    for heading, words in (("### Links by address", links), ("### Collecting", kinds), ("### Kinds", schema.DEFS["record"]["properties"]["kind"]["enum"])):
        part = DOC[DOC.index(heading):]
        part = part[:part.index("\n### ", 5)]
        for w in words:
            assert re.search(rf"^\| `{w}` \|", part, re.M), (heading, w)


def test_the_stand_in_keeps_the_limits_of_the_document():
    from contract_kit import standin
    limits = DOC[DOC.index("## Limits"):]
    assert f"| messages in a request | {standin.MAX_MESSAGES} |" in limits
    assert f"| size of a request | {standin.MAX_BYTES:,} bytes |" in limits
    assert f"| records in a listing | {schema.DEFS['listing']['properties']['records']['maxItems']:,} |" in limits
    assert f"| commands collected at once | {schema.DEFS['take']['properties']['limit']['maximum']} |" in limits
    assert f"| hold on a command | {standin.LEASE // 60} minutes |" in limits
    assert f"| a command waits | {standin.COMMAND_AGE // 3600} hours |" in limits


def test_every_link_inside_the_document_works():
    def anchor(heading):
        return re.sub(r"[^\w\- ]", "", heading.replace("`", "").lower()).strip().replace(" ", "-")
    there = {anchor(h) for h in re.findall(r"^#+ (.+)$", DOC, re.M)}
    assert set(re.findall(r"\]\(#([^)]+)\)", DOC)) <= there
    for name in re.findall(r"\]\((?!http)([^)#]+)", DOC):
        assert (tables.DOC.parent / name).exists(), name
