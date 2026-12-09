"""SQLAlchemy Core bridge for Aurora PostgreSQL's RDS Data API."""

from collections.abc import Mapping
from contextlib import contextmanager

from sqlalchemy.dialects.postgresql import dialect as postgresql_dialect
from sqlalchemy.sql.dml import Insert
from sqlalchemy.sql.elements import ClauseElement

from src.infrastructure.persistence.aws_data_api.client import DataAPIClient, DataAPIResult


class DataAPIEngine:
    """Small synchronous SQLAlchemy Core bridge for existing SQL repositories.

    Supports ``connect``/``begin``, Core ``execute`` for one statement, and batched Core
    INSERTs. It does not implement SQLAlchemy's full Engine/DBAPI or Alembic contracts.
    The Data API commits each statement outside an explicit transaction; an explicit
    transaction can expire after three minutes without a statement.
    """

    def __init__(self, client: DataAPIClient):
        self.client = client
        self.dialect = postgresql_dialect(paramstyle="named")

    @classmethod
    def from_env(cls):
        return cls(DataAPIClient.from_env())

    @contextmanager
    def connect(self):
        yield DataAPIConnection(self)

    @contextmanager
    def begin(self):
        transaction = self.client.begin()
        connection = DataAPIConnection(self, transaction=transaction)
        try:
            yield connection
        except BaseException as error:
            if transaction.active:
                try:
                    transaction.rollback()
                except Exception as rollback_error:
                    raise error from rollback_error
            raise
        else:
            transaction.commit()

    def dispose(self):
        """There is no socket pool to close; boto3 owns the reusable client."""


class DataAPIConnection:
    """Translate the repository's SQLAlchemy Core expressions to Data API calls."""

    def __init__(self, engine: DataAPIEngine, transaction=None):
        self.engine = engine
        self.transaction = transaction
        self.dialect = engine.dialect

    def execute(self, statement, parameters=None, **_execution_options):
        if isinstance(parameters, (list, tuple)):
            return self._execute_many(statement, parameters)

        if isinstance(parameters, Mapping) and isinstance(statement, Insert):
            statement = statement.values(**parameters)
            parameters = None

        sql, compiled_parameters = self._compile(statement)
        if parameters:
            compiled_parameters.update(parameters)
        return self._execute(sql, compiled_parameters)

    def _execute_many(self, statement, parameter_sets):
        if not parameter_sets:
            return DataAPIResult({"numberOfRecordsUpdated": 0})
        if not isinstance(statement, Insert):
            raise TypeError("RDS Data API executemany currently supports SQLAlchemy Core INSERT only")

        column_names = tuple(parameter_sets[0])
        sql = None
        compiled_sets = []
        for values in parameter_sets:
            if not isinstance(values, Mapping):
                raise TypeError("SQLAlchemy executemany values must be mappings")
            if set(values) != set(column_names):
                raise ValueError("All executemany INSERT rows must provide the same columns")
            ordered_values = {name: values[name] for name in column_names}
            compiled_sql, compiled_parameters = self._compile(statement.values(**ordered_values))
            if sql is None:
                sql = compiled_sql
            elif compiled_sql != sql:
                raise ValueError("All executemany INSERT rows must use the same columns")
            compiled_sets.append(compiled_parameters)

        if self.transaction is not None:
            count = self.transaction.execute_batch(sql, compiled_sets)
        else:
            count = self.engine.client.execute_batch(sql, compiled_sets)
        return DataAPIResult({"numberOfRecordsUpdated": count})

    def _compile(self, statement):
        if not isinstance(statement, ClauseElement):
            raise TypeError("Data API persistence expects SQLAlchemy Core statements")
        compiled = statement.compile(
            dialect=self.dialect,
            compile_kwargs={"render_postcompile": True},
        )
        sql = str(compiled)
        if "%(" in sql:
            raise ValueError("SQL compilation produced unsupported pyformat parameters")
        return sql, dict(compiled.params)

    def _execute(self, sql, parameters):
        if self.transaction is not None:
            return self.transaction.execute(sql, parameters)
        return self.engine.client.execute(sql, parameters)

    def close(self):
        """Connection contexts do not own a persistent network connection."""
