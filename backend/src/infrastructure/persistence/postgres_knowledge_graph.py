"""PostgreSQL persistence adapter for provenance-first knowledge claims."""

import os
import time
from collections import Counter

from sqlalchemy import create_engine, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from src.application.ports.knowledge_graph import KnowledgeGraphRepository
from src.domain.knowledge_graph.claims import (
    ACCEPTED, LIVE_STATUSES, OPEN_STATUSES, REJECTED, REVIEWED_FIELDS, SUPERSEDED, stable_key,
)
from src.domain.knowledge_graph.taxonomy import ENTITY_TYPES, RELATION_RULES
from src.infrastructure.persistence.knowledge_graph_schema import (
    kg_claim_evidence, kg_claim_links, kg_claims, kg_documents, kg_entities, kg_evidence,
    kg_question_claims, kg_questions, kg_review_decisions, kg_runs,
)


def _json_run(run):
    return {key: value for key, value in run.items() if key not in {"claims", "questions"}}


class PostgresKnowledgeGraph(KnowledgeGraphRepository):
    """Relational implementation. Pass the application's shared SQLAlchemy engine when wired."""

    def __init__(self, engine_or_url):
        self._owns_engine = isinstance(engine_or_url, str)
        self.engine = create_engine(engine_or_url, pool_pre_ping=True) if self._owns_engine else engine_or_url

    @classmethod
    def from_env(cls):
        if os.getenv("SPAT_RUNTIME", "local").strip().lower() == "aws":
            from src.infrastructure.persistence.identity_store import SQLIdentityStore

            return cls(SQLIdentityStore.from_env().engine)
        url = os.getenv("DATABASE_URL")
        return cls(url) if url else None

    def close(self):
        if self._owns_engine:
            self.engine.dispose()

    def health_check(self):
        """Check connectivity and that the KG migration has been applied."""
        with self.engine.connect() as conn:
            conn.execute(select(kg_runs.c.run_id).limit(0))

    def _insert_ignore(self, conn, table, values, keys):
        dialect = conn.dialect.name
        if dialect == "postgresql":
            stmt = pg_insert(table).values(**values).on_conflict_do_nothing(index_elements=keys)
        elif dialect == "sqlite":
            stmt = sqlite_insert(table).values(**values).on_conflict_do_nothing(index_elements=keys)
        else:
            conn.execute(table.insert().values(**values))
            return
        conn.execute(stmt)

    def _upsert(self, conn, table, values, keys, update_values):
        dialect = conn.dialect.name
        if dialect == "postgresql":
            stmt = pg_insert(table).values(**values).on_conflict_do_update(
                index_elements=keys, set_=update_values)
        elif dialect == "sqlite":
            stmt = sqlite_insert(table).values(**values).on_conflict_do_update(
                index_elements=keys, set_=update_values)
        else:
            row = conn.execute(select(table).filter_by(**{k: values[k] for k in keys})).first()
            if row:
                conn.execute(update(table).filter_by(**{k: values[k] for k in keys}).values(**update_values))
            else:
                conn.execute(table.insert().values(**values))
            return
        conn.execute(stmt)

    def run_exists(self, run_id):
        with self.engine.connect() as conn:
            return conn.execute(select(kg_runs.c.run_id).where(kg_runs.c.run_id == run_id)).first() is not None

    def save_run(self, run):
        now = int(time.time())
        with self.engine.begin() as conn:
            if conn.execute(select(kg_runs.c.run_id).where(kg_runs.c.run_id == run["run_id"])).first():
                return False
            doc = {key: run.get(key) for key in ("upload_id", "project_id", "owner_id", "filename",
                   "object_key", "mime_type", "content_sha256")}
            prior_doc = conn.execute(select(kg_documents).where(
                kg_documents.c.upload_id == run["upload_id"])).mappings().first()
            doc.update(latest_run_id=run["run_id"], updated_at=now,
                       created_at=prior_doc["created_at"] if prior_doc else now)
            self._upsert(conn, kg_documents, doc, ["upload_id"], {k: v for k, v in doc.items() if k != "created_at"})
            run_payload = _json_run(run)
            run_payload.update(llm_tokens=int(run.get("llm_tokens") or 0),
                               superseded_by=None, started_at=int(run.get("started_at") or now))
            run_row = {
                "run_id": run["run_id"],
                "project_id": run["project_id"],
                "upload_id": run["upload_id"],
                "started_at": run_payload["started_at"],
                "status": run_payload.get("status") or "unknown",
                "llm_tokens": run_payload["llm_tokens"],
                "superseded_by": None,
                "payload": run_payload,
            }
            self._insert_ignore(conn, kg_runs, run_row, ["run_id"])
            old_runs = conn.execute(select(kg_runs.c.run_id).where(
                kg_runs.c.upload_id == run["upload_id"], kg_runs.c.run_id != run["run_id"],
                kg_runs.c.superseded_by.is_(None))).scalars().all()
            for old_id in old_runs:
                conn.execute(update(kg_runs).where(kg_runs.c.run_id == old_id).values(
                    superseded_by=run["run_id"]))
                old_claims = conn.execute(select(kg_claims.c.claim_id, kg_claims.c.status,
                    kg_claims.c.payload).where(kg_claims.c.run_id == old_id)).mappings().all()
                for old in old_claims:
                    if old["status"] in OPEN_STATUSES:
                        payload = dict(old["payload"] or {})
                        payload.update(status=SUPERSEDED, superseded_by_run=run["run_id"], updated_at=now)
                        conn.execute(update(kg_claims).where(kg_claims.c.claim_id == old["claim_id"]).values(
                            status=SUPERSEDED, updated_at=now, payload=payload))
            # Upsert stable project entities. Existing identity/name remains canonical.
            entities = {}
            for claim in run.get("claims", []):
                if claim["kind"] == "entity":
                    entities[claim["entity_key"]] = (claim["entity_type"], claim["name"])
                elif claim["kind"] == "attribute":
                    entities.setdefault(claim["entity_key"], (claim["entity_type"], claim["subject_name"]))
                elif claim["kind"] == "relation":
                    entities.setdefault(claim["source_key"], (claim["source_type"], claim["source_name"]))
                    entities.setdefault(claim["target_key"], (claim["target_type"], claim["target_name"]))
            for key, (etype, name) in entities.items():
                if etype not in ENTITY_TYPES:
                    raise ValueError(f"Unknown entity type {etype}")
                self._insert_ignore(conn, kg_entities, {"entity_key": key, "project_id": run["project_id"],
                    "entity_type": etype, "name": name, "created_at": now}, ["entity_key"])
            for claim in run.get("claims", []):
                payload = dict(claim)
                payload.update(project_id=run["project_id"], upload_id=run["upload_id"], run_id=run["run_id"],
                               model=run.get("model"), extractor_prompt_version=run.get("extractor_prompt_version"),
                               created_at=now, updated_at=now)
                row = {"claim_id": claim["claim_id"], "project_id": run["project_id"],
                    "upload_id": run["upload_id"], "run_id": run["run_id"], "kind": claim["kind"],
                    "status": claim.get("status", "proposed"), "entity_key": claim.get("entity_key"),
                    "entity_type": claim.get("entity_type"), "attribute": claim.get("attribute"),
                    "created_at": now, "updated_at": now, "payload": payload}
                self._insert_ignore(conn, kg_claims, row, ["claim_id"])
                for evidence in claim.get("evidence", []):
                    locator = evidence["locator"]
                    eid = stable_key(run["upload_id"], run["text_sha256"], evidence["start"], evidence["end"])
                    self._insert_ignore(conn, kg_evidence, {"evidence_id": eid, "upload_id": run["upload_id"],
                        "quote": evidence["quote"], "start_offset": evidence["start"], "end_offset": evidence["end"],
                        "locator": locator, "ocr_quality": evidence.get("ocr_quality"),
                        "ocr_needs_review": bool(evidence.get("ocr_needs_review", False)),
                        "text_sha256": run["text_sha256"]}, ["evidence_id"])
                    self._insert_ignore(conn, kg_claim_evidence, {"claim_id": claim["claim_id"], "evidence_id": eid},
                                        ["claim_id", "evidence_id"])
            # Resolve claim-to-claim links only after all rows in the run exist; references can
            # point forward within the extraction result.
            for claim in run.get("claims", []):
                for field, link_type in (("contradicts", "CONTRADICTS"), ("duplicate_of", "DUPLICATE_OF")):
                    for other_id in claim.get(field, []):
                        if conn.execute(select(kg_claims.c.claim_id).where(kg_claims.c.claim_id == other_id)).first():
                            self._insert_ignore(conn, kg_claim_links, {"source_claim_id": claim["claim_id"],
                                "target_claim_id": other_id, "link_type": link_type},
                                ["source_claim_id", "target_claim_id", "link_type"])
            for stale in conn.execute(select(kg_questions.c.key).where(
                    kg_questions.c.upload_id == run["upload_id"], kg_questions.c.status == "pending")).scalars():
                linked = conn.execute(select(kg_claims.c.claim_id).join(kg_question_claims).where(
                    kg_question_claims.c.question_key == stale,
                    kg_claims.c.status.in_(LIVE_STATUSES))).first()
                if not linked:
                    conn.execute(update(kg_questions).where(kg_questions.c.key == stale).values(
                        status="obsolete", updated_at=now))
            for question in run.get("questions", []):
                values = {"key": question["key"], "project_id": run["project_id"],
                    "upload_id": run["upload_id"], "kind": question.get("kind", "conflict"),
                    "question": question["question"], "status": "pending", "resolution": None,
                    "resolved_by": None, "resolved_at": None, "created_at": now, "updated_at": now}
                self._upsert(conn, kg_questions, values, ["key"], {"status": "pending", "updated_at": now,
                    "question": values["question"], "kind": values["kind"], "resolution": None,
                    "resolved_by": None, "resolved_at": None})
                conn.execute(delete(kg_question_claims).where(kg_question_claims.c.question_key == question["key"]))
                for cid in question.get("claim_ids", []):
                    if conn.execute(select(kg_claims.c.claim_id).where(kg_claims.c.claim_id == cid)).first():
                        self._insert_ignore(conn, kg_question_claims, {"question_key": question["key"], "claim_id": cid},
                                            ["question_key", "claim_id"])
        return True

    def _claim_dict(self, conn, row):
        result = dict(row["payload"] or {})
        result.update(claim_id=row["claim_id"], project_id=row["project_id"], upload_id=row["upload_id"],
            run_id=row["run_id"], kind=row["kind"], status=row["status"], entity_key=row["entity_key"],
            entity_type=row["entity_type"], attribute=row["attribute"], created_at=row["created_at"],
            updated_at=row["updated_at"])
        doc = conn.execute(select(kg_documents.c.filename).where(kg_documents.c.upload_id == row["upload_id"])).first()
        result["filename"] = doc[0] if doc else None
        return result

    def load_project_claims(self, project_id, exclude_open_upload_id=None, limit=5000):
        stmt = select(kg_claims).where(kg_claims.c.project_id == project_id,
            kg_claims.c.status.in_(LIVE_STATUSES | {REJECTED}))
        if exclude_open_upload_id:
            stmt = stmt.where(or_(kg_claims.c.upload_id != exclude_open_upload_id,
                                  kg_claims.c.status.not_in(OPEN_STATUSES)))
        with self.engine.connect() as conn:
            return [self._claim_dict(conn, row) for row in conn.execute(stmt.order_by(kg_claims.c.created_at).limit(limit)).mappings()]

    def list_claims(self, project_id, *, status=None, upload_id=None, kind=None, entity_type=None,
                    attribute=None, limit=50, skip=0):
        stmt = select(kg_claims).where(kg_claims.c.project_id == project_id)
        for col, value in ((kg_claims.c.status, status), (kg_claims.c.upload_id, upload_id),
                           (kg_claims.c.kind, kind), (kg_claims.c.entity_type, entity_type),
                           (kg_claims.c.attribute, attribute)):
            if value is not None: stmt = stmt.where(col == value)
        with self.engine.connect() as conn:
            total = conn.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            rows = conn.execute(stmt.order_by(kg_claims.c.created_at.desc(), kg_claims.c.claim_id)
                                .offset(skip).limit(limit)).mappings().all()
            items = []
            for row in rows:
                item = self._claim_dict(conn, row)
                evs = conn.execute(select(kg_evidence).join(kg_claim_evidence).where(
                    kg_claim_evidence.c.claim_id == row["claim_id"])).mappings().all()
                item["evidence"] = [{"quote": e["quote"], "locator": e["locator"],
                                      "locator_json": e["locator"], "page": (e["locator"] or {}).get("page"),
                                      "sheet": (e["locator"] or {}).get("sheet"), "row": (e["locator"] or {}).get("row")}
                                     for e in evs]
                item["conflict_count"] = conn.execute(select(func.count()).select_from(kg_claim_links).join(
                    kg_claims, or_(kg_claims.c.claim_id == kg_claim_links.c.source_claim_id,
                                   kg_claims.c.claim_id == kg_claim_links.c.target_claim_id)).where(
                    kg_claim_links.c.link_type == "CONTRADICTS", kg_claims.c.status.in_(LIVE_STATUSES),
                    or_(kg_claim_links.c.source_claim_id == row["claim_id"],
                        kg_claim_links.c.target_claim_id == row["claim_id"]))).scalar_one()
                items.append(item)
        return {"items": items, "total": total, "limit": limit, "skip": skip}

    def get_claim(self, project_id, claim_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(kg_claims).where(kg_claims.c.project_id == project_id,
                kg_claims.c.claim_id == claim_id)).mappings().first()
            if not row: return None
            claim = self._claim_dict(conn, row)
            run = conn.execute(select(kg_runs.c.payload).where(kg_runs.c.run_id == row["run_id"])).scalar_one_or_none() or {}
            claim["run"] = {k: run.get(k) for k in ("run_id", "method", "model", "parser_version", "taxonomy_version",
                "schema_version", "extractor_prompt_name", "extractor_prompt_version", "consolidator_prompt_name",
                "consolidator_prompt_version", "started_at", "status")}
            claim["evidence"] = []
            for ev in conn.execute(select(kg_evidence, kg_documents.c.filename, kg_documents.c.mime_type)
                .join(kg_claim_evidence, kg_claim_evidence.c.evidence_id == kg_evidence.c.evidence_id)
                .join(kg_documents, kg_documents.c.upload_id == kg_evidence.c.upload_id)
                .where(kg_claim_evidence.c.claim_id == claim_id)).mappings():
                claim["evidence"].append({**dict(ev), "filename": ev["filename"], "mime_type": ev["mime_type"]})
            links = conn.execute(select(kg_claim_links).where(or_(kg_claim_links.c.source_claim_id == claim_id,
                kg_claim_links.c.target_claim_id == claim_id))).mappings().all()
            claim["conflicts"], claim["duplicates"], claim["superseded"] = [], [], []
            for link in links:
                other_id = link["target_claim_id"] if link["source_claim_id"] == claim_id else link["source_claim_id"]
                other = conn.execute(select(kg_claims).where(kg_claims.c.claim_id == other_id)).mappings().first()
                if not other: continue
                val = self._claim_dict(conn, other)
                if link["link_type"] == "CONTRADICTS": claim["conflicts"].append(val)
                elif link["link_type"] == "DUPLICATE_OF": claim["duplicates"].append({k: val.get(k) for k in ("claim_id", "status", "upload_id")})
                else: claim["superseded"].append({k: val.get(k) for k in ("claim_id", "status")})
            claim["decisions"] = conn.execute(select(kg_review_decisions.c.payload).where(
                kg_review_decisions.c.claim_id == claim_id).order_by(kg_review_decisions.c.decided_at)).scalars().all()
            claim["questions"] = [dict(q) for q in conn.execute(select(kg_questions).join(kg_question_claims)
                .where(kg_question_claims.c.claim_id == claim_id)).mappings().all()]
            return claim

    def accepted_attribute_claims(self, project_id, entity_key, attribute, qualifier):
        with self.engine.connect() as conn:
            rows = conn.execute(select(kg_claims).where(kg_claims.c.project_id == project_id,
                kg_claims.c.entity_key == entity_key, kg_claims.c.attribute == attribute,
                kg_claims.c.status == ACCEPTED)).mappings().all()
            return [self._claim_dict(conn, row) for row in rows
                    if (row["payload"] or {}).get("qualifier", "") == (qualifier or "")]

    def apply_decision(self, project_id, claim_id, *, expected_status, changes, decision, supersede_ids=()):
        now = decision["decided_at"]
        with self.engine.begin() as conn:
            row = conn.execute(select(kg_claims).where(kg_claims.c.project_id == project_id,
                kg_claims.c.claim_id == claim_id).with_for_update()).mappings().first()
            if not row or row["status"] != expected_status: return False
            payload = dict(row["payload"] or {})
            payload.update({field: None for field in REVIEWED_FIELDS})
            payload.update(changes)
            payload.update(reviewed_by=decision["actor_id"], reviewed_at=now, updated_at=now)
            conn.execute(update(kg_claims).where(kg_claims.c.claim_id == claim_id).values(
                status=changes.get("status", row["status"]), updated_at=now, payload=payload))
            self._insert_ignore(conn, kg_review_decisions, {"decision_id": decision["decision_id"],
                "project_id": project_id, "claim_id": claim_id, "actor_id": decision["actor_id"],
                "decided_at": now, "payload": decision}, ["decision_id"])
            for other_id in supersede_ids:
                other = conn.execute(select(kg_claims).where(kg_claims.c.project_id == project_id,
                    kg_claims.c.claim_id == other_id).with_for_update()).mappings().first()
                if other:
                    other_payload = dict(other["payload"] or {})
                    other_payload.update(status=SUPERSEDED, superseded_by_claim=claim_id, updated_at=now)
                    conn.execute(update(kg_claims).where(kg_claims.c.claim_id == other_id).values(
                        status=SUPERSEDED, updated_at=now, payload=other_payload))
                    self._insert_ignore(conn, kg_claim_links, {"source_claim_id": claim_id,
                        "target_claim_id": other_id, "link_type": "SUPERSEDES"},
                        ["source_claim_id", "target_claim_id", "link_type"])
            if row["kind"] == "relation" and (payload.get("relation_type") not in RELATION_RULES):
                raise ValueError(f"Unknown relation {payload.get('relation_type')}")
        return True

    def list_questions(self, project_id, status="pending", limit=50, skip=0):
        stmt = select(kg_questions).where(kg_questions.c.project_id == project_id)
        if status is not None: stmt = stmt.where(kg_questions.c.status == status)
        with self.engine.connect() as conn:
            total = conn.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            rows = conn.execute(stmt.order_by(kg_questions.c.created_at.desc()).offset(skip).limit(limit)).mappings().all()
            items = []
            for q in rows:
                claims, docs = [], []
                linked = conn.execute(select(kg_claims).join(kg_question_claims).where(
                    kg_question_claims.c.question_key == q["key"])).mappings().all()
                for c in linked:
                    item = self._claim_dict(conn, c)
                    claims.append({k: item.get(k) for k in ("claim_id", "kind", "status", "subject_name",
                        "attribute", "value_literal", "unit_literal", "name", "entity_type", "upload_id")})
                doc = conn.execute(select(kg_documents.c.upload_id, kg_documents.c.filename).where(
                    kg_documents.c.upload_id == q["upload_id"])).mappings().first()
                if doc: docs.append(dict(doc))
                items.append({**dict(q), "claims": claims, "documents": docs,
                              "open_claims": sum(c["status"] in OPEN_STATUSES for c in claims)})
        return {"items": items, "total": total, "limit": limit, "skip": skip}

    def resolve_question(self, project_id, key, *, actor_id, status, resolution):
        now = int(time.time())
        with self.engine.begin() as conn:
            result = conn.execute(update(kg_questions).where(kg_questions.c.project_id == project_id,
                kg_questions.c.key == key).values(status=status, resolution=resolution, resolved_by=actor_id,
                                                    resolved_at=now, updated_at=now))
            if not result.rowcount: return None
            return dict(conn.execute(select(kg_questions).where(kg_questions.c.key == key)).mappings().one())

    def entity_map(self, project_id, limit=300):
        with self.engine.connect() as conn:
            entities = conn.execute(select(kg_entities).where(kg_entities.c.project_id == project_id)
                .order_by(kg_entities.c.entity_type, kg_entities.c.name).limit(limit)).mappings().all()
            nodes = []
            for e in entities:
                claims = conn.execute(select(kg_claims).where(kg_claims.c.project_id == project_id,
                    kg_claims.c.entity_key == e["entity_key"], kg_claims.c.status.in_(LIVE_STATUSES))).mappings().all()
                nodes.append({"entity_key": e["entity_key"], "entity_type": e["entity_type"], "name": e["name"],
                    "claims": [{k: (c["payload"] or {}).get(k, c[k] if k in c else None) for k in
                    ("claim_id", "kind", "status", "attribute", "value_literal", "unit_literal", "qualifier")} for c in claims]})
            keys = {n["entity_key"] for n in nodes}
            edges = []
            for c in conn.execute(select(kg_claims).where(kg_claims.c.project_id == project_id,
                kg_claims.c.kind == "relation", kg_claims.c.status.in_(LIVE_STATUSES))).mappings():
                p = c["payload"] or {}; source, target = p.get("source_key"), p.get("target_key")
                if source in keys and target in keys:
                    edges.append({"claim_id": c["claim_id"], "type": p.get("relation_type"),
                                  "status": c["status"], "source": source, "target": target})
        return {"nodes": nodes, "edges": edges[:limit * 3], "truncated": len(nodes) >= limit}

    def list_runs(self, project_id, upload_id=None, limit=50):
        stmt = select(kg_runs.c.payload).where(kg_runs.c.project_id == project_id)
        if upload_id: stmt = stmt.where(kg_runs.c.upload_id == upload_id)
        with self.engine.connect() as conn:
            return conn.execute(stmt.order_by(kg_runs.c.started_at.desc()).limit(limit)).scalars().all()

    def summary(self, project_id):
        with self.engine.connect() as conn:
            counts = conn.execute(select(kg_claims.c.status, kg_claims.c.kind, func.count())
                .where(kg_claims.c.project_id == project_id).group_by(kg_claims.c.status, kg_claims.c.kind)).all()
            by_status, by_kind = Counter(), Counter()
            for status, kind, n in counts: by_status[status] += n; by_kind[kind] += n
            questions = dict(conn.execute(select(kg_questions.c.status, func.count())
                .where(kg_questions.c.project_id == project_id).group_by(kg_questions.c.status)).all())
            conflict_rows = conn.execute(select(kg_claim_links).join(
                kg_claims, kg_claims.c.claim_id == kg_claim_links.c.source_claim_id).where(
                kg_claim_links.c.link_type == "CONTRADICTS",
                kg_claims.c.project_id == project_id)).mappings().all()
            conflicts = 0
            for link in conflict_rows:
                statuses = conn.execute(select(kg_claims.c.status).where(kg_claims.c.claim_id.in_(
                    [link["source_claim_id"], link["target_claim_id"]]))).scalars().all()
                if len(statuses) == 2 and all(s in LIVE_STATUSES for s in statuses): conflicts += 1
            entities = conn.execute(select(func.count()).select_from(kg_entities).where(
                kg_entities.c.project_id == project_id)).scalar_one()
            documents = []
            for d in conn.execute(select(kg_documents).where(kg_documents.c.project_id == project_id)
                                  .order_by(kg_documents.c.filename)).mappings():
                run = conn.execute(select(kg_runs.c.payload).where(kg_runs.c.run_id == d["latest_run_id"])).scalar_one_or_none() or {}
                documents.append({"upload_id": d["upload_id"], "filename": d["filename"], "mime_type": d["mime_type"],
                    "run_id": run.get("run_id"), "run_status": run.get("status"), "started_at": run.get("started_at"),
                    "metrics": run.get("metrics")})
        return {"claims": {"total": sum(by_status.values()), "by_status": dict(by_status), "by_kind": dict(by_kind)},
                "questions": questions, "open_conflicts": conflicts, "entities": entities, "documents": documents}

    def project_llm_tokens(self, project_id):
        with self.engine.connect() as conn:
            return int(conn.execute(select(func.coalesce(func.sum(kg_runs.c.llm_tokens), 0)).where(
                kg_runs.c.project_id == project_id)).scalar_one())
