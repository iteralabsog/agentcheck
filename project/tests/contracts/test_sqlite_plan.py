from platform_backend.database import connect_memory


def test_planned_schema_creates_tables_without_being_the_mock_store():
    connection = connect_memory()
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()
    names = {row[0] for row in rows}
    assert {"targets", "campaigns", "events", "findings"} <= names
    connection.close()
