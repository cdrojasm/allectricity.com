"""Low-level boto3 client for Aurora RDS Data API.

This client accepts SQL strings with Data API named parameters (``:name``). The adjacent
``engine.DataAPIEngine`` compiles the application's SQLAlchemy Core statements and adapts
Data API transactions/results to the repository connection interface. It is a deliberately
small bridge, not a general SQLAlchemy DBAPI dialect or migration engine.
"""

from __future__ import annotations

import json
import os
import time as time_module
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID


class DataAPIError(RuntimeError):
    """Base class for adapter-side errors that occur before an AWS API request."""


class DataAPITransactionClosed(DataAPIError):
    """Raised when a statement is attempted on a transaction that has ended."""


@dataclass(frozen=True)
class DataAPIParameter:
    """A Python value with an optional RDS Data API type hint.

    Hints accepted by Aurora Data API are DATE, DECIMAL, JSON, TIME, TIMESTAMP, and UUID.
    Plain dictionaries and lists are JSON values. PostgreSQL array parameters are not supported
    by Data API; callers must serialize/cast a PostgreSQL array literal explicitly.
    """

    value: Any
    type_hint: str | None = None


class DataAPIRecord(Mapping):
    """Row mapping that also supports SQLAlchemy-like integer positional access."""

    def __init__(self, keys: Sequence[str], values: Sequence[Any]):
        self._keys = tuple(keys)
        self._values = tuple(values)
        self._by_key = dict(zip(self._keys, self._values))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._by_key[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._keys)

    def __len__(self):
        return len(self._keys)

    def __repr__(self):
        return repr(self._by_key)


class _ScalarResult:
    def __init__(self, result: DataAPIResult):
        self._result = result

    def all(self):
        return [row[0] for row in self._result._rows]

    def first(self):
        return self._result._rows[0][0] if self._result._rows else None

    def one_or_none(self):
        if len(self._result._rows) > 1:
            raise DataAPIError("Expected at most one scalar row")
        return self.first()

    def one(self):
        if len(self._result._rows) != 1:
            raise DataAPIError(f"Expected one scalar row; received {len(self._result._rows)}")
        return self._result._rows[0][0]


class DataAPIResult:
    """Materialized result with the small subset used by repository code."""

    def __init__(self, response: Mapping[str, Any]):
        metadata = response.get("columnMetadata") or []
        self.keys = self._column_keys(metadata)
        self._rows = [tuple(self._decode(field, metadata[index] if index < len(metadata) else {})
                            for index, field in enumerate(row))
                      for row in (response.get("records") or [])]
        self.rowcount = int(response.get("numberOfRecordsUpdated", -1))
        self.lastrowid = None  # Data API does not return PostgreSQL generatedFields.

    @staticmethod
    def _column_keys(metadata):
        keys = []
        seen = {}
        for index, column in enumerate(metadata):
            base = column.get("label") or column.get("name") or f"column_{index}"
            seen[base] = seen.get(base, 0) + 1
            keys.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
        return tuple(keys)

    @staticmethod
    def _decode(field: Mapping[str, Any], metadata: Mapping[str, Any]):
        if field.get("isNull"):
            return None
        for key in ("stringValue", "longValue", "doubleValue", "booleanValue", "blobValue"):
            if key in field:
                value = field[key]
                type_name = (metadata.get("typeName") or "").lower()
                if key == "stringValue" and type_name in {"json", "jsonb"}:
                    try:
                        return json.loads(value)
                    except (TypeError, json.JSONDecodeError):
                        return value
                if key == "stringValue" and type_name in {"numeric", "decimal"}:
                    try:
                        return Decimal(value)
                    except (TypeError, ValueError):
                        return value
                if key == "stringValue" and type_name == "uuid":
                    try:
                        return UUID(value)
                    except (TypeError, ValueError, AttributeError):
                        return value
                if key == "stringValue" and type_name == "date":
                    try:
                        return date.fromisoformat(value)
                    except (TypeError, ValueError):
                        return value
                if key == "stringValue" and type_name == "time":
                    try:
                        return time.fromisoformat(value)
                    except (TypeError, ValueError):
                        return value
                if key == "stringValue" and type_name in {"timestamp", "timestamptz", "timestamp with time zone",
                                                          "timestamp without time zone"}:
                    try:
                        return datetime.fromisoformat(value.replace("Z", "+00:00"))
                    except (TypeError, ValueError):
                        return value
                return value
        if "arrayValue" in field:
            array = field["arrayValue"] or {}
            for key in ("stringValues", "longValues", "doubleValues", "booleanValues"):
                if key in array:
                    return list(array[key])
            if "arrayValues" in array:
                return [DataAPIResult._decode_array_value(value) for value in array["arrayValues"]]
        if not field:
            return None
        raise DataAPIError(f"Unsupported Data API result field: {', '.join(field)}")

    @staticmethod
    def _decode_array_value(value):
        if value.get("isNull"):
            return None
        if "arrayValue" in value:
            return DataAPIResult._decode_array_value(value["arrayValue"])
        for key in ("stringValues", "longValues", "doubleValues", "booleanValues"):
            if key in value:
                return list(value[key])
        if "arrayValues" in value:
            return [DataAPIResult._decode_array_value(item) for item in value["arrayValues"]]
        return DataAPIResult._decode(value, {})

    def mappings(self):
        return self

    def scalars(self):
        return _ScalarResult(self)

    def all(self):
        return [DataAPIRecord(self.keys or tuple(f"column_{i}" for i in range(len(row))), row)
                for row in self._rows]

    def first(self):
        return self.all()[0] if self._rows else None

    def one_or_none(self):
        if len(self._rows) > 1:
            raise DataAPIError(f"Expected at most one row; received {len(self._rows)}")
        return self.first()

    def one(self):
        if len(self._rows) != 1:
            raise DataAPIError(f"Expected one row; received {len(self._rows)}")
        return self.first()

    def scalar(self):
        return self._rows[0][0] if self._rows and self._rows[0] else None

    def scalar_one_or_none(self):
        if len(self._rows) > 1:
            raise DataAPIError(f"Expected at most one scalar row; received {len(self._rows)}")
        return self.scalar()

    def scalar_one(self):
        if len(self._rows) != 1 or not self._rows[0]:
            raise DataAPIError(f"Expected one scalar row; received {len(self._rows)}")
        return self._rows[0][0]

    def __iter__(self):
        return iter(self.all())


class DataAPITransaction:
    """An active Data API transaction; its ID is passed on every statement."""

    def __init__(self, client: DataAPIClient, transaction_id: str):
        self.client = client
        self.transaction_id = transaction_id
        self._state = "active"

    @property
    def active(self):
        return self._state == "active"

    def execute(self, sql: str, parameters: Mapping[str, Any] | None = None, **options):
        if not self.active:
            raise DataAPITransactionClosed(f"Transaction is {self._state}")
        return self.client.execute(sql, parameters, transaction_id=self.transaction_id, **options)

    def execute_batch(self, sql: str, parameter_sets: Sequence[Mapping[str, Any]], **options):
        if not self.active:
            raise DataAPITransactionClosed(f"Transaction is {self._state}")
        return self.client.execute_batch(sql, parameter_sets, transaction_id=self.transaction_id, **options)

    def commit(self):
        if not self.active:
            raise DataAPITransactionClosed(f"Transaction is {self._state}")
        self._state = "committing"
        try:
            self.client.client.commit_transaction(
                resourceArn=self.client.resource_arn,
                secretArn=self.client.secret_arn,
                transactionId=self.transaction_id,
            )
        except Exception:
            # A timeout may leave the commit outcome uncertain, so don't retry it implicitly.
            self._state = "outcome_unknown"
            raise
        self._state = "committed"

    def rollback(self):
        if not self.active:
            raise DataAPITransactionClosed(f"Transaction is {self._state}")
        self._state = "rolling_back"
        try:
            self.client.client.rollback_transaction(
                resourceArn=self.client.resource_arn,
                secretArn=self.client.secret_arn,
                transactionId=self.transaction_id,
            )
        except Exception:
            self._state = "outcome_unknown"
            raise
        self._state = "rolled_back"

    def __enter__(self):
        if not self.active:
            raise DataAPITransactionClosed(f"Transaction is {self._state}")
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is None:
            self.commit()
            return False
        try:
            self.rollback()
        except Exception as rollback_error:
            raise exc from rollback_error
        return False


class DataAPIClient:
    """RDS Data API client for one Aurora cluster/database credential pair.

    The boto3 client is reused for the lifetime of this object. Callers can pass a pre-built
    client for test isolation or to customize botocore configuration.
    """

    # Aurora Serverless v2 can take tens of seconds to resume from 0 ACU. Keep
    # retries bounded, but long enough for the cluster to become available.
    _RESUME_RETRY_DELAYS_SECONDS = (1, 2, 4, 8, 8, 8, 8, 8, 8, 8, 8, 8)

    def __init__(self, resource_arn: str, secret_arn: str, database: str, *,
                 client=None, region_name: str | None = None):
        if not resource_arn or not secret_arn or not database:
            raise ValueError("resource_arn, secret_arn, and database are required")
        self.resource_arn = resource_arn
        self.secret_arn = secret_arn
        self.database = database
        if client is None:
            import boto3

            region = region_name or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
            client = boto3.client("rds-data", region_name=region)
        self.client = client

    @classmethod
    def from_env(cls, *, client=None):
        return cls(
            os.environ["AURORA_CLUSTER_ARN"],
            os.environ["AURORA_SECRET_ARN"],
            os.getenv("AURORA_DATABASE_NAME", "spat"),
            client=client,
            region_name=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"),
        )

    def begin(self) -> DataAPITransaction:
        response = self._with_resume_retry(
            lambda: self.client.begin_transaction(
                resourceArn=self.resource_arn,
                secretArn=self.secret_arn,
                database=self.database,
            )
        )
        return DataAPITransaction(self, response["transactionId"])

    def _with_resume_retry(self, operation):
        """Retry only Aurora's explicit resume error for a bounded resume window."""
        for delay in (*self._RESUME_RETRY_DELAYS_SECONDS, None):
            try:
                return operation()
            except Exception as error:
                if not self._is_database_resuming_error(error) or delay is None:
                    raise
                time_module.sleep(delay)

    def _is_database_resuming_error(self, error):
        # Botocore exposes modeled exceptions on the client. The error-code fallback also
        # supports compatible clients and preserves the exact restriction to this condition.
        exception_type = getattr(getattr(self.client, "exceptions", None),
                                 "DatabaseResumingException", None)
        if exception_type is not None and isinstance(error, exception_type):
            return True
        response = getattr(error, "response", None)
        error_detail = response.get("Error") if isinstance(response, Mapping) else None
        return isinstance(error_detail, Mapping) and (
            error_detail.get("Code") == "DatabaseResumingException"
        )

    @contextmanager
    def transaction(self):
        """Begin/commit a transaction and roll it back if the body raises.

        Data API expires transactions after three minutes without a statement. Statements within a
        transaction must be sent sequentially with its transaction ID.
        """
        transaction = self.begin()
        try:
            yield transaction
        except BaseException as error:
            if transaction.active:
                try:
                    transaction.rollback()
                except Exception as rollback_error:
                    raise error from rollback_error
            raise
        else:
            transaction.commit()

    def execute(self, sql: str, parameters: Mapping[str, Any] | None = None, *,
                transaction_id: str | None = None, type_hints: Mapping[str, str] | None = None,
                continue_after_timeout: bool = False) -> DataAPIResult:
        """Execute one SQL statement and decode its rows into mapping-capable records."""
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("sql must be a non-empty string")
        request = {
            "resourceArn": self.resource_arn,
            "secretArn": self.secret_arn,
            "database": self.database,
            "sql": sql,
            "includeResultMetadata": True,
            "continueAfterTimeout": continue_after_timeout,
        }
        if parameters:
            request["parameters"] = self._parameters(parameters, type_hints=type_hints)
        if transaction_id:
            request["transactionId"] = transaction_id
        if transaction_id:
            response = self.client.execute_statement(**request)
        else:
            response = self._with_resume_retry(lambda: self.client.execute_statement(**request))
        return DataAPIResult(response)

    def execute_batch(self, sql: str, parameter_sets: Sequence[Mapping[str, Any]], *,
                      transaction_id: str | None = None,
                      type_hints: Mapping[str, str] | None = None) -> int:
        """Execute one parameterized statement for many parameter sets.

        This maps to Data API BatchExecuteStatement. PostgreSQL Data API parameter arrays are
        unsupported; this is repeated parameter sets for one SQL statement, not a SQL array bind.
        The return value is the number of per-set results, not the number of affected rows;
        BatchExecuteStatement does not report per-set affected-row counts for PostgreSQL.
        """
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("sql must be a non-empty string")
        if not parameter_sets:
            return 0
        request = {
            "resourceArn": self.resource_arn,
            "secretArn": self.secret_arn,
            "database": self.database,
            "sql": sql,
            "parameterSets": [self._parameters(values, type_hints=type_hints)
                              for values in parameter_sets],
        }
        if transaction_id:
            request["transactionId"] = transaction_id
        if transaction_id:
            response = self.client.batch_execute_statement(**request)
        else:
            response = self._with_resume_retry(lambda: self.client.batch_execute_statement(**request))
        return len(response.get("updateResults") or [])

    @classmethod
    def _parameters(cls, parameters: Mapping[str, Any], *, type_hints=None):
        if not isinstance(parameters, Mapping):
            raise TypeError("parameters must be a mapping of Data API named parameters")
        hints = type_hints or {}
        result = []
        for raw_name, raw_value in parameters.items():
            name = str(raw_name).lstrip(":")
            value = raw_value if isinstance(raw_value, DataAPIParameter) else DataAPIParameter(
                raw_value, hints.get(name) or hints.get(raw_name))
            result.append(cls._parameter(name, value))
        return result

    @staticmethod
    def _parameter(name: str, parameter: DataAPIParameter):
        value, type_hint = parameter.value, parameter.type_hint
        if type_hint is not None:
            type_hint = type_hint.upper()
            if type_hint not in {"DATE", "DECIMAL", "JSON", "TIME", "TIMESTAMP", "UUID"}:
                raise ValueError(f"Unsupported RDS Data API type hint: {type_hint}")

        field: dict[str, Any]
        if value is None:
            field = {"isNull": True}
        elif isinstance(value, bool):
            field = {"booleanValue": value}
        elif isinstance(value, int):
            field = {"longValue": value}
        elif isinstance(value, float):
            field = {"doubleValue": value}
        elif isinstance(value, Decimal):
            field, type_hint = {"stringValue": str(value)}, type_hint or "DECIMAL"
        elif isinstance(value, UUID):
            field, type_hint = {"stringValue": str(value)}, type_hint or "UUID"
        elif isinstance(value, datetime):
            # Data API TIMESTAMP hints accept a timezone-free value; normalize aware instants to UTC.
            instant = value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
            field = {"stringValue": instant.isoformat(sep=" ", timespec="milliseconds")}
            type_hint = type_hint or "TIMESTAMP"
        elif isinstance(value, date):
            field, type_hint = {"stringValue": value.isoformat()}, type_hint or "DATE"
        elif isinstance(value, time):
            if value.tzinfo is not None:
                raise ValueError("Data API TIME parameters cannot carry a timezone")
            field, type_hint = {"stringValue": value.isoformat(timespec="milliseconds")}, type_hint or "TIME"
        elif isinstance(value, (dict, list)):
            field, type_hint = {"stringValue": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}, type_hint or "JSON"
        elif isinstance(value, str):
            field = {"stringValue": value}
        elif isinstance(value, (bytes, bytearray, memoryview)):
            field = {"blobValue": bytes(value)}
        else:
            raise TypeError(f"Unsupported Data API parameter value type: {type(value).__name__}")
        item = {"name": name, "value": field}
        if type_hint:
            item["typeHint"] = type_hint
        return item
