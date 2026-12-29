from export_openapi import TARGET, schema


def test_committed_schema_matches_the_code():
    assert TARGET.read_text(encoding="utf-8") == schema(), "run: just api-types"
