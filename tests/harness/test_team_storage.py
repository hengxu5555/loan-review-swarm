"""Exercise the actual async driver used when the SDK starts its team stream."""


async def test_sdk_team_sqlite_storage_starts_and_reads_committed_data(tmp_path):
    from openjiuwen.agent_teams.tools.database.config import DatabaseConfig
    from openjiuwen.agent_teams.tools.database.engine import initialize_engine

    engines = await initialize_engine(DatabaseConfig(connection_string=str(tmp_path / "team.db")))
    try:
        async with engines.write_engine.begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE startup_probe (value INTEGER)")
            await conn.exec_driver_sql("INSERT INTO startup_probe VALUES (1)")
        async with engines.read_engine.connect() as conn:
            result = await conn.exec_driver_sql("SELECT value FROM startup_probe")
            assert result.scalar_one() == 1
    finally:
        await engines.read_engine.dispose()
        await engines.write_engine.dispose()
