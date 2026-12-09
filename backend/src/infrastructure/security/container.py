from dataclasses import dataclass
import os
from src.application.use_cases.identity import IdentityService
from src.application.use_cases.identity_admin import IdentityAdmin
from src.application.use_cases.budgets import Budgets
from src.infrastructure.persistence.identity_store import SQLIdentityStore
from src.infrastructure.persistence.knowledge_graph_store import Neo4jKnowledgeGraph
from src.infrastructure.persistence.postgres_knowledge_graph import PostgresKnowledgeGraph
from src.application.ports.knowledge_graph import KnowledgeGraphRepository
from src.infrastructure.security.providers import (
    HS256Tokens,
    ArgonPasswords,
    GoogleIdentity,
    FernetMessages,
)


@dataclass
class Services:
    identity: IdentityService
    admin: IdentityAdmin
    budgets: Budgets
    store: SQLIdentityStore
    knowledge_graph: KnowledgeGraphRepository | None = None


def _knowledge_graph(store):
    backend = os.getenv("SPAT_KNOWLEDGE_GRAPH_BACKEND", "neo4j").strip().lower()
    if backend == "postgres":
        return PostgresKnowledgeGraph(store.engine)
    if backend == "neo4j":
        return Neo4jKnowledgeGraph.from_env()
    raise ValueError("SPAT_KNOWLEDGE_GRAPH_BACKEND must be 'neo4j' or 'postgres'")


def build_services(settings):
    store = SQLIdentityStore.from_env(settings.database_url)
    passwords = ArgonPasswords()
    identity = IdentityService(
        store,
        HS256Tokens(settings),
        passwords,
        GoogleIdentity(settings.google_client_id),
        FernetMessages(settings.mail_key),
        settings,
    )
    return Services(identity, IdentityAdmin(store, passwords), Budgets(store), store,
                    _knowledge_graph(store))
