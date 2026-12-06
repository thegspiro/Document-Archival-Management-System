"""Integration tests for the authority, events and locations routers."""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.arrangement import ArrangementNode
from app.models.authority_record import AuthorityRecord
from app.models.collection_permission import CollectionPermission
from app.models.document import Document
from app.models.document_authority_link import DocumentAuthorityLink
from app.models.document_location_link import DocumentLocationLink
from app.models.event import Event
from app.models.event_authority_link import EventAuthorityLink
from app.models.event_document_link import EventDocumentLink
from app.models.location import Location
from app.services.authority_service import AuthorityService
from tests.integration.conftest import auth_cookies

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person(db_session: AsyncSession) -> AuthorityRecord:
    rec = AuthorityRecord(entity_type="person", authorized_name="Doe, Jane")
    db_session.add(rec)
    await db_session.flush()
    return rec


# ---------------------------------------------------------------------------
# Authority records
# ---------------------------------------------------------------------------


class TestAuthorityCrud:
    async def test_create_get_update_delete(self, client: AsyncClient, staff) -> None:
        archivist = auth_cookies(staff["archivist"])
        resp = await client.post(
            "/api/v1/authority",
            json={"entity_type": "person", "authorized_name": "Smith, John", "dates": "1850-1910"},
            cookies=archivist,
        )
        assert resp.status_code == 201, resp.text
        rec_id = resp.json()["id"]
        assert resp.json()["authorized_name"] == "Smith, John"

        resp = await client.get(f"/api/v1/authority/{rec_id}", cookies=archivist)
        assert resp.status_code == 200
        assert resp.json()["dates"] == "1850-1910"

        resp = await client.patch(
            f"/api/v1/authority/{rec_id}",
            json={"biographical_history": "Farmer."},
            cookies=archivist,
        )
        assert resp.status_code == 200
        assert resp.json()["biographical_history"] == "Farmer."
        assert resp.json()["dates"] == "1850-1910"

        resp = await client.delete(f"/api/v1/authority/{rec_id}", cookies=archivist)
        assert resp.status_code == 403

        admin = auth_cookies(staff["admin"])
        resp = await client.delete(f"/api/v1/authority/{rec_id}", cookies=admin)
        assert resp.status_code == 204
        resp = await client.get(f"/api/v1/authority/{rec_id}", cookies=admin)
        assert resp.status_code == 404

    async def test_viewer_cannot_create(self, client: AsyncClient, staff) -> None:
        resp = await client.post(
            "/api/v1/authority",
            json={"entity_type": "person", "authorized_name": "X"},
            cookies=auth_cookies(staff["viewer"]),
        )
        assert resp.status_code == 403

    async def test_list_filters(self, client: AsyncClient, staff, person) -> None:
        resp = await client.get(
            "/api/v1/authority",
            params={"entity_type": "person", "q": "Doe"},
            cookies=auth_cookies(staff["viewer"]),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["id"] == person.id

    async def test_get_missing_returns_404(self, client: AsyncClient, staff) -> None:
        resp = await client.get("/api/v1/authority/999999", cookies=auth_cookies(staff["viewer"]))
        assert resp.status_code == 404


class TestAuthorityLinks:
    async def test_documents_and_document_links(
        self, client: AsyncClient, staff, person, db_session: AsyncSession, vocab_term
    ) -> None:
        doc = Document(title="Letter", accession_number="2026-0100", creator_id=person.id)
        db_session.add(doc)
        await db_session.flush()
        role = await vocab_term("authority_role", "creator")
        db_session.add(
            DocumentAuthorityLink(document_id=doc.id, authority_id=person.id, role_id=role.id)
        )
        await db_session.flush()

        cookies = auth_cookies(staff["viewer"])
        resp = await client.get(f"/api/v1/authority/{person.id}/documents", cookies=cookies)
        assert resp.status_code == 200, resp.text
        assert [d["id"] for d in resp.json()["items"]] == [doc.id]

        resp = await client.get(f"/api/v1/authority/{person.id}/document-links", cookies=cookies)
        assert resp.status_code == 200, resp.text
        assert resp.json()["items"][0]["document_id"] == doc.id

    async def test_relationships(
        self, client: AsyncClient, staff, person, db_session: AsyncSession, vocab_term
    ) -> None:
        other = AuthorityRecord(entity_type="organization", authorized_name="Acme Mill")
        db_session.add(other)
        await db_session.flush()
        rel_type = await vocab_term("authority_relationship_type", "employed_by")
        cookies = auth_cookies(staff["archivist"])

        resp = await client.post(
            f"/api/v1/authority/{person.id}/relationships",
            json={
                "target_authority_id": other.id,
                "relationship_type_id": rel_type.id,
                "date_start": "1880-01-01",
            },
            cookies=cookies,
        )
        assert resp.status_code == 201, resp.text
        rel_id = resp.json()["id"]

        resp = await client.get(f"/api/v1/authority/{other.id}/relationships", cookies=cookies)
        assert resp.status_code == 200
        assert [r["id"] for r in resp.json()] == [rel_id]

        third = AuthorityRecord(entity_type="person", authorized_name="Unrelated")
        db_session.add(third)
        await db_session.flush()
        resp = await client.delete(
            f"/api/v1/authority/{third.id}/relationships/{rel_id}", cookies=cookies
        )
        assert resp.status_code == 404

        resp = await client.delete(
            f"/api/v1/authority/{person.id}/relationships/{rel_id}", cookies=cookies
        )
        assert resp.status_code == 204
        resp = await client.get(f"/api/v1/authority/{person.id}/relationships", cookies=cookies)
        assert resp.json() == []


class TestNerSuggestions:
    async def test_list_accept_reject(
        self, client: AsyncClient, staff, db_session: AsyncSession
    ) -> None:
        a = AuthorityRecord(entity_type="person", authorized_name="NER One", created_by_ner=True)
        b = AuthorityRecord(entity_type="person", authorized_name="NER Two", created_by_ner=True)
        db_session.add_all([a, b])
        await db_session.flush()

        resp = await client.get(
            "/api/v1/authority/ner-suggestions", cookies=auth_cookies(staff["contributor"])
        )
        assert resp.status_code == 403

        cookies = auth_cookies(staff["archivist"])
        resp = await client.get("/api/v1/authority/ner-suggestions", cookies=cookies)
        assert resp.status_code == 200, resp.text
        assert {i["id"] for i in resp.json()["items"]} == {a.id, b.id}

        resp = await client.post(
            f"/api/v1/authority/ner-suggestions/{a.id}/accept", cookies=cookies
        )
        assert resp.status_code == 200
        resp = await client.post(
            f"/api/v1/authority/ner-suggestions/{b.id}/reject", cookies=cookies
        )
        assert resp.status_code == 200

        resp = await client.get("/api/v1/authority/ner-suggestions", cookies=cookies)
        assert resp.json()["total"] == 0
        await db_session.refresh(a)
        assert a.created_by == staff["archivist"].id
        assert (
            await db_session.execute(select(AuthorityRecord).where(AuthorityRecord.id == b.id))
        ).scalar_one_or_none() is None

        resp = await client.post(
            f"/api/v1/authority/ner-suggestions/{a.id}/accept", cookies=cookies
        )
        assert resp.status_code == 404


class TestWikidata:
    async def test_link_fetch_unlink(self, client: AsyncClient, staff, person, monkeypatch) -> None:
        calls: list[str] = []

        async def fake_fetch(qid: str) -> dict:
            calls.append(qid)
            return {"qid": qid, "label": "Jane Doe"}

        monkeypatch.setattr(
            AuthorityService, "_fetch_wikidata_enrichment", staticmethod(fake_fetch)
        )
        cookies = auth_cookies(staff["archivist"])

        resp = await client.get(f"/api/v1/authority/{person.id}/wikidata", cookies=cookies)
        assert resp.status_code == 404

        resp = await client.post(
            f"/api/v1/authority/{person.id}/wikidata/link", json={"qid": "Q42"}, cookies=cookies
        )
        assert resp.status_code == 200, resp.text
        n = len(calls)

        resp = await client.get(f"/api/v1/authority/{person.id}/wikidata", cookies=cookies)
        assert resp.status_code == 200
        assert resp.json()["label"] == "Jane Doe"
        assert len(calls) == n  # served from cache

        resp = await client.get(
            f"/api/v1/authority/{person.id}/wikidata", params={"refresh": True}, cookies=cookies
        )
        assert resp.status_code == 200
        assert len(calls) == n + 1

        resp = await client.delete(f"/api/v1/authority/{person.id}/wikidata/link", cookies=cookies)
        assert resp.status_code == 204
        resp = await client.get(f"/api/v1/authority/{person.id}", cookies=cookies)
        assert resp.json()["wikidata_qid"] is None


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


class TestEvents:
    async def test_crud_and_links(
        self, client: AsyncClient, staff, person, db_session: AsyncSession, vocab_term
    ) -> None:
        etype = await vocab_term("event_type", "meeting")
        role = await vocab_term("authority_role", "attendee")
        cookies = auth_cookies(staff["contributor"])

        resp = await client.post(
            "/api/v1/events",
            json={"title": "Town meeting", "event_type_id": etype.id, "date_start": "1890-05-01"},
            cookies=cookies,
        )
        assert resp.status_code == 201, resp.text
        event_id = resp.json()["id"]

        resp = await client.get(
            "/api/v1/events", params={"event_type_id": etype.id}, cookies=cookies
        )
        assert resp.status_code == 200
        assert [e["id"] for e in resp.json()["items"]] == [event_id]

        resp = await client.patch(
            f"/api/v1/events/{event_id}", json={"description": "Annual"}, cookies=cookies
        )
        assert resp.status_code == 200
        assert resp.json()["title"] == "Town meeting"
        assert resp.json()["description"] == "Annual"

        doc = Document(title="Minutes", accession_number="2026-0200")
        db_session.add(doc)
        loc = await _make_location(client, staff)
        await db_session.flush()

        resp = await client.post(
            f"/api/v1/events/{event_id}/documents", json={"document_id": doc.id}, cookies=cookies
        )
        assert resp.status_code == 201, resp.text
        doc_link = resp.json()["id"]
        resp = await client.post(
            f"/api/v1/events/{event_id}/authorities",
            json={"authority_id": person.id, "role_id": role.id},
            cookies=cookies,
        )
        assert resp.status_code == 201, resp.text
        resp = await client.post(
            f"/api/v1/events/{event_id}/locations", json={"location_id": loc}, cookies=cookies
        )
        assert resp.status_code == 201, resp.text

        for kind in ("documents", "authorities", "locations"):
            resp = await client.get(f"/api/v1/events/{event_id}/{kind}", cookies=cookies)
            assert resp.status_code == 200, (kind, resp.text)
            body = resp.json()
            items = body["items"] if isinstance(body, dict) else body
            assert len(items) == 1, kind

        resp = await client.get(f"/api/v1/authority/{person.id}/events", cookies=cookies)
        assert resp.status_code == 200
        assert resp.json()[0]["event_id"] == event_id

        resp = await client.get(f"/api/v1/locations/{loc}/events", cookies=cookies)
        assert resp.status_code == 200
        assert resp.json()["items"][0]["event_id"] == event_id

        resp = await client.delete(
            f"/api/v1/events/{event_id}/documents/{doc_link}", cookies=cookies
        )
        assert resp.status_code == 204
        resp = await client.delete(
            f"/api/v1/events/{event_id}/documents/{doc_link}", cookies=cookies
        )
        assert resp.status_code == 404

        resp = await client.delete(f"/api/v1/events/{event_id}", cookies=cookies)
        assert resp.status_code == 403

    async def test_link_to_missing_document_404(
        self, client: AsyncClient, staff, vocab_term
    ) -> None:
        etype = await vocab_term("event_type", "fire")
        cookies = auth_cookies(staff["archivist"])
        resp = await client.post(
            "/api/v1/events", json={"title": "Fire", "event_type_id": etype.id}, cookies=cookies
        )
        event_id = resp.json()["id"]
        resp = await client.post(
            f"/api/v1/events/{event_id}/documents", json={"document_id": 999999}, cookies=cookies
        )
        assert resp.status_code == 404

    async def test_admin_delete(self, client: AsyncClient, staff, vocab_term) -> None:
        etype = await vocab_term("event_type", "flood")
        admin = auth_cookies(staff["admin"])
        resp = await client.post(
            "/api/v1/events", json={"title": "Flood", "event_type_id": etype.id}, cookies=admin
        )
        event_id = resp.json()["id"]
        assert (await client.delete(f"/api/v1/events/{event_id}", cookies=admin)).status_code == 204
        assert (await client.get(f"/api/v1/events/{event_id}", cookies=admin)).status_code == 404


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------


async def _make_location(client: AsyncClient, staff, name: str = "Springfield") -> int:
    resp = await client.post(
        "/api/v1/locations",
        json={"authorized_name": name, "geo_latitude": 39.8, "geo_longitude": -89.6},
        cookies=auth_cookies(staff["archivist"]),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


class TestLocations:
    async def test_crud(self, client: AsyncClient, staff) -> None:
        loc_id = await _make_location(client, staff)
        cookies = auth_cookies(staff["archivist"])

        resp = await client.get("/api/v1/locations", params={"q": "Spring"}, cookies=cookies)
        assert resp.status_code == 200
        assert [i["id"] for i in resp.json()["items"]] == [loc_id]

        resp = await client.patch(
            f"/api/v1/locations/{loc_id}", json={"address": "Main St"}, cookies=cookies
        )
        assert resp.status_code == 200
        assert resp.json()["address"] == "Main St"
        assert resp.json()["geo_latitude"] == pytest.approx(39.8)

        resp = await client.get(f"/api/v1/locations/{loc_id}/documents", cookies=cookies)
        assert resp.status_code == 200
        assert resp.json()["items"] == []

        admin = auth_cookies(staff["admin"])
        assert (
            await client.delete(f"/api/v1/locations/{loc_id}", cookies=admin)
        ).status_code == 204
        assert (await client.get(f"/api/v1/locations/{loc_id}", cookies=admin)).status_code == 404

    async def test_viewer_cannot_create(self, client: AsyncClient, staff) -> None:
        resp = await client.post(
            "/api/v1/locations",
            json={"authorized_name": "Nowhere"},
            cookies=auth_cookies(staff["viewer"]),
        )
        assert resp.status_code == 403


class TestReviewFixes:
    @pytest_asyncio.fixture
    async def docs(self, db_session: AsyncSession, staff) -> dict:
        node = ArrangementNode(level_type="fonds", title="Restricted")
        db_session.add(node)
        await db_session.flush()
        db_session.add_all(
            [
                CollectionPermission(arrangement_node_id=node.id, user_id=staff["viewer"].id),
                CollectionPermission(
                    arrangement_node_id=node.id, user_id=staff["contributor"].id, can_view=True
                ),
            ]
        )
        open_doc = Document(title="Open", accession_number="2026-0500")
        closed_doc = Document(
            title="Closed", accession_number="2026-0501", arrangement_node_id=node.id
        )
        db_session.add_all([open_doc, closed_doc])
        await db_session.flush()
        return {"open": open_doc, "closed": closed_doc}

    async def test_link_lists_hide_restricted_documents(
        self, client: AsyncClient, staff, person, docs, db_session: AsyncSession, vocab_term
    ) -> None:
        etype = await vocab_term("event_type", "meeting")
        role = await vocab_term("authority_role", "subject")
        event = Event(title="Meeting", event_type_id=etype.id)
        loc = Location(authorized_name="Mill Town")
        db_session.add_all([event, loc])
        await db_session.flush()
        for d in docs.values():
            db_session.add_all(
                [
                    EventDocumentLink(event_id=event.id, document_id=d.id),
                    DocumentLocationLink(document_id=d.id, location_id=loc.id),
                    DocumentAuthorityLink(
                        document_id=d.id, authority_id=person.id, role_id=role.id
                    ),
                ]
            )
        db_session.add(
            EventAuthorityLink(event_id=event.id, authority_id=person.id, role_id=role.id)
        )
        await db_session.flush()

        viewer = auth_cookies(staff["viewer"])
        open_id = docs["open"].id
        resp = await client.get(f"/api/v1/events/{event.id}/documents", cookies=viewer)
        assert [(i["document_id"], i["document"]["title"]) for i in resp.json()] == [
            (open_id, "Open")
        ]
        resp = await client.get(f"/api/v1/locations/{loc.id}/documents", cookies=viewer)
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["document"]["id"] == open_id
        resp = await client.get(f"/api/v1/authority/{person.id}/document-links", cookies=viewer)
        assert [i["document"]["id"] for i in resp.json()["items"]] == [open_id]

        resp = await client.get(f"/api/v1/authority/{person.id}/events", cookies=viewer)
        assert resp.json()[0]["event"]["title"] == "Meeting"
        resp = await client.get(f"/api/v1/events/{event.id}/authorities", cookies=viewer)
        assert resp.json()[0]["authority"]["id"] == person.id

    async def test_event_document_links_require_edit_permission(
        self, client: AsyncClient, staff, docs, db_session: AsyncSession, vocab_term
    ) -> None:
        etype = await vocab_term("event_type", "meeting")
        event = Event(title="Meeting", event_type_id=etype.id)
        db_session.add(event)
        await db_session.flush()
        link = EventDocumentLink(event_id=event.id, document_id=docs["closed"].id)
        db_session.add(link)
        await db_session.flush()

        contributor = auth_cookies(staff["contributor"])
        resp = await client.post(
            f"/api/v1/events/{event.id}/documents",
            json={"document_id": docs["closed"].id, "link_type": "produced_by"},
            cookies=contributor,
        )
        assert resp.status_code == 403
        resp = await client.delete(
            f"/api/v1/events/{event.id}/documents/{link.id}", cookies=contributor
        )
        assert resp.status_code == 403
        resp = await client.post(
            f"/api/v1/events/{event.id}/documents",
            json={"document_id": docs["open"].id},
            cookies=contributor,
        )
        assert resp.status_code == 201, resp.text

    async def test_date_updates_are_audited(self, client: AsyncClient, staff, vocab_term) -> None:
        cookies = auth_cookies(staff["archivist"])
        etype = await vocab_term("event_type", "strike")
        event_id = (
            await client.post(
                "/api/v1/events",
                json={"title": "Strike", "event_type_id": etype.id},
                cookies=cookies,
            )
        ).json()["id"]
        resp = await client.patch(
            f"/api/v1/events/{event_id}", json={"date_start": "1900-05-01"}, cookies=cookies
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["date_start"] == "1900-05-01"
        loc_id = (
            await client.post(
                "/api/v1/locations", json={"authorized_name": "Mill"}, cookies=cookies
            )
        ).json()["id"]
        resp = await client.patch(
            f"/api/v1/locations/{loc_id}", json={"date_established": "1850-01-01"}, cookies=cookies
        )
        assert resp.status_code == 200, resp.text

    async def test_wikidata_qid_validation_and_failures(
        self, client: AsyncClient, staff, person, db_session: AsyncSession, monkeypatch
    ) -> None:
        cookies = auth_cookies(staff["archivist"])
        resp = await client.post(
            f"/api/v1/authority/{person.id}/wikidata/link",
            json={"qid": "Q42?action=x"},
            cookies=cookies,
        )
        assert resp.status_code == 422

        calls: list[str] = []

        async def failing(qid: str) -> dict:
            calls.append(qid)
            return {"qid": qid, "error": "Failed to fetch data from Wikidata"}

        monkeypatch.setattr(AuthorityService, "_fetch_wikidata_enrichment", staticmethod(failing))
        resp = await client.post(
            f"/api/v1/authority/{person.id}/wikidata/link", json={"qid": "Q42"}, cookies=cookies
        )
        assert resp.status_code == 200
        for _ in range(2):
            resp = await client.get(f"/api/v1/authority/{person.id}/wikidata", cookies=cookies)
            assert "error" in resp.json()
        assert len(calls) == 3
        await db_session.refresh(person)
        assert person.wikidata_enrichment is None

        async def relinking(qid: str) -> dict:
            await db_session.execute(
                update(AuthorityRecord)
                .where(AuthorityRecord.id == person.id)
                .values(wikidata_qid="Q7")
            )
            return {"qid": qid, "label": "stale"}

        monkeypatch.setattr(AuthorityService, "_fetch_wikidata_enrichment", staticmethod(relinking))
        resp = await client.get(
            f"/api/v1/authority/{person.id}/wikidata", params={"refresh": True}, cookies=cookies
        )
        assert resp.status_code == 409
        await db_session.refresh(person)
        assert person.wikidata_qid == "Q7"
        assert person.wikidata_enrichment is None
