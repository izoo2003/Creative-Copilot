"""The migration runner splits scripts without cutting quoted SQL."""

from copilot.db import sql_statements


def test_splits_on_semicolons() -> None:
    assert sql_statements("CREATE EXTENSION vector;\nSELECT 1;") == [
        "CREATE EXTENSION vector",
        "SELECT 1",
    ]


def test_keeps_semicolon_inside_a_string() -> None:
    assert sql_statements("SELECT 'a;b';") == ["SELECT 'a;b'"]


def test_keeps_semicolon_inside_a_dollar_quote() -> None:
    script = (
        "CREATE FUNCTION f() RETURNS void AS $$ BEGIN PERFORM 1; END $$ LANGUAGE plpgsql;"
    )
    assert sql_statements(script) == [
        "CREATE FUNCTION f() RETURNS void AS $$ BEGIN PERFORM 1; END $$ LANGUAGE plpgsql"
    ]


def test_ignores_semicolons_in_comments() -> None:
    script = "SELECT 1; -- comment;\nSELECT 2; /* still; */\nSELECT 3;"
    assert sql_statements(script) == ["SELECT 1", "SELECT 2", "SELECT 3"]
