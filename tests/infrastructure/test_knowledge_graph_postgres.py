"""SQLite contract tests for the PostgreSQL knowledge graph adapter."""

from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from src.infrastructure.persistence.knowledge_graph_schema import metadata
from src.infrastructure.persistence.postgres_knowledge_graph import PostgresKnowledgeGraph
from tests.infrastructure.test_knowledge_extraction import LLM_PAYLOAD, MEMORIA, FakeAgents
from src.infrastructure.processing.document_sources import DOCX_MIME
from src.infrastructure.processing.knowledge_extraction import extract_knowledge


def test_relational_graph_persists_run_claims_evidence_and_token_accounting():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    metadata.create_all(engine)
    graph = PostgresKnowledgeGraph(engine)
    project_id = "postgres-adapter-test"
    upload = {"id": "upload-1", "project_id": project_id, "owner_id": "user-1",
              "filename": "memoria.docx", "object_key": "user-1/memoria.docx"}
    _, result = extract_knowledge(upload, MEMORIA, DOCX_MIME, graph,
                                  agents=FakeAgents(LLM_PAYLOAD))

    assert graph.run_exists(result["run_id"])
    assert graph.project_llm_tokens(project_id) == result["metrics"]["llm_tokens"]
    claims = graph.list_claims(project_id)
    assert claims["total"] >= 1
    assert any(claim["evidence"] for claim in claims["items"])
    assert graph.list_runs(project_id)[0]["run_id"] == result["run_id"]
    graph.close()
