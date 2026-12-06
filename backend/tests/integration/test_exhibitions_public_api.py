"""Integration tests for exhibitions, the public API and permanent URLs."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.arrangement import ArrangementNode
from app.models.authority_record import AuthorityRecord
from app.models.document import Document
from app.models.document_file import DocumentFile
from app.models.document_page import DocumentPage
from app.models.event import Event
from app.models.event_document_link import EventDocumentLink
from app.models.exhibition import Exhibition, ExhibitionPage, ExhibitionPageBlock
from app.models.public_page import PublicPage
from app.models.system_setting import SystemSetting
from tests.integration.conftest import auth_cookies

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def archive(db_session: AsyncSession) -> dict:
    fonds = ArrangementNode(level_type="fonds", title="Mill Records", is_public=True)
    hidden = ArrangementNode(level_type="fonds", title="Board Minutes", is_public=False)
    db_session.add_all([fonds, hidden])
    await db_session.flush()
    series = ArrangementNode(
        level_type="series", title="Letters", is_public=True, parent_id=hidden.id
    )
    db_session.add(series)
    creator = AuthorityRecord(entity_type="person", authorized_name="Doe, Jane", is_public=True)
    db_session.add(creator)
    await db_session.flush()
    common = {"arrangement_node_id": fonds.id, "creator_id": creator.id}
    docs = {
        "public": Document(
            title="Public letter",
            accession_number="2026-1000",
            is_public=True,
            appraisal_notes="staff only",
            geo_latitude=39.8,
            geo_longitude=-89.6,
            date_start=date(1900, 1, 1),
            **common,
        ),
        "private": Document(
            title="Private memo",
            accession_number="2026-1001",
            tombstone_disclosure="none",
            **common,
        ),
        "embargoed": Document(
            title="Embargoed",
            accession_number="2026-1002",
            is_public=True,
            embargo_end_date=date.today() + timedelta(days=30),
            **common,
        ),
        "unavailable": Document(
            title="Secret title",
            accession_number="2026-1003",
            is_public=True,
            availability_status="temporarily_unavailable",
            unavailable_until=date(2030, 1, 1),
            tombstone_disclosure="accession_only",
            **common,
        ),
        "deaccessioned": Document(
            title="Gone",
            accession_number="2026-1004",
            is_public=True,
            availability_status="deaccessioned",
            tombstone_disclosure="collection_and_accession",
            ark_id="ark:/12345/2026-1004",
            **common,
        ),
    }
    db_session.add_all(docs.values())
    await db_session.flush()
    return {"fonds": fonds, "hidden": hidden, "series": series, "creator": creator, **docs}


class TestExhibitionAdmin:
    async def test_full_builder_flow(self, client: AsyncClient, staff) -> None:
        cookies = auth_cookies(staff["archivist"])
        resp = await client.post(
            "/api/v1/exhibitions",
            json={"title": "Mill Life", "slug": "mill-life", "credits": "Staff"},
            cookies=cookies,
        )
        assert resp.status_code == 201, resp.text
        ex_id = resp.json()["id"]

        resp = await client.patch(
            f"/api/v1/exhibitions/{ex_id}", json={"is_published": True}, cookies=cookies
        )
        assert resp.status_code == 200
        assert resp.json()["credits"] == "Staff"
        assert resp.json()["published_at"] is not None

        resp = await client.post(
            f"/api/v1/exhibitions/{ex_id}/pages",
            json={"title": "Intro", "slug": "intro"},
            cookies=cookies,
        )
        assert resp.status_code == 201, resp.text
        page_id = resp.json()["id"]

        block_ids = []
        for text in ("one", "two"):
            resp = await client.post(
                f"/api/v1/exhibitions/{ex_id}/pages/{page_id}/blocks",
                json={"block_type": "html", "content": {"html": f"<p>{text}</p>"}},
                cookies=cookies,
            )
            assert resp.status_code == 201, resp.text
            block_ids.append(resp.json()["id"])

        resp = await client.post(
            f"/api/v1/exhibitions/{ex_id}/pages/{page_id}/blocks/reorder",
            json={"block_ids": list(reversed(block_ids))},
            cookies=cookies,
        )
        assert resp.status_code == 200
        resp = await client.patch(
            f"/api/v1/exhibitions/{ex_id}/pages/{page_id}/blocks/{block_ids[0]}",
            json={"layout": "left"},
            cookies=cookies,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["sort_order"] == 1

        resp = await client.get(f"/api/v1/exhibitions/{ex_id}/pages", cookies=cookies)
        assert [p["id"] for p in resp.json()] == [page_id]
        resp = await client.patch(
            f"/api/v1/exhibitions/{ex_id}/pages/{page_id}",
            json={"menu_title": "Start"},
            cookies=cookies,
        )
        assert resp.json()["menu_title"] == "Start"

        resp = await client.delete(f"/api/v1/exhibitions/{ex_id}", cookies=cookies)
        assert resp.status_code == 403
        admin = auth_cookies(staff["admin"])
        resp = await client.delete(
            f"/api/v1/exhibitions/{ex_id}/pages/{page_id}/blocks/{block_ids[1]}", cookies=admin
        )
        assert resp.status_code == 204
        resp = await client.delete(f"/api/v1/exhibitions/{ex_id}/pages/{page_id}", cookies=admin)
        assert resp.status_code == 204
        resp = await client.delete(f"/api/v1/exhibitions/{ex_id}", cookies=admin)
        assert resp.status_code == 204
        resp = await client.get(f"/api/v1/exhibitions/{ex_id}", cookies=admin)
        assert resp.status_code == 404

    async def test_viewer_cannot_create(self, client: AsyncClient, staff) -> None:
        resp = await client.post(
            "/api/v1/exhibitions",
            json={"title": "X", "slug": "x"},
            cookies=auth_cookies(staff["viewer"]),
        )
        assert resp.status_code == 403


class TestPublicDocuments:
    async def test_visibility_rules(self, client: AsyncClient, archive) -> None:
        resp = await client.get(f"/api/v1/public/documents/{archive['public'].id}")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["document"]["title"] == "Public letter"
        assert "appraisal_notes" not in body["document"]
        assert body["content_advisory"] is None
        for key in ("private", "embargoed", "unavailable", "deaccessioned"):
            resp = await client.get(f"/api/v1/public/documents/{archive[key].id}")
            assert resp.status_code == 404, key

    async def test_content_advisory_inherited_from_collection(
        self, client: AsyncClient, archive, db_session: AsyncSession
    ) -> None:
        archive["fonds"].has_content_advisory = True
        await db_session.flush()
        resp = await client.get(f"/api/v1/public/documents/{archive['public'].id}")
        assert resp.json()["content_advisory"].startswith("This item may contain language")

    async def test_pages_withhold_non_public_content(
        self, client: AsyncClient, archive, db_session: AsyncSession
    ) -> None:
        f = DocumentFile(document_id=archive["public"].id, filename="a.tif", stored_path="x/a.tif")
        db_session.add(f)
        await db_session.flush()
        db_session.add_all(
            [
                DocumentPage(
                    document_file_id=f.id, page_number=1, ocr_text="hello", is_public=True
                ),
                DocumentPage(document_file_id=f.id, page_number=2, ocr_text="secret"),
            ]
        )
        await db_session.flush()
        resp = await client.get(f"/api/v1/public/documents/{archive['public'].id}/pages")
        assert resp.status_code == 200, resp.text
        pages = resp.json()
        assert [p["page_number"] for p in pages] == [1, 2]
        assert pages[0]["ocr_text"] == "hello"
        assert pages[1]["ocr_text"] is None

    async def test_search_and_map_items(self, client: AsyncClient, archive) -> None:
        resp = await client.get("/api/v1/public/search")
        assert resp.status_code == 200, resp.text
        assert [d["id"] for d in resp.json()["items"]] == [archive["public"].id]

        resp = await client.get("/api/v1/public/map-items", params={"node_id": archive["fonds"].id})
        assert resp.status_code == 200, resp.text
        assert [d["id"] for d in resp.json()] == [archive["public"].id]
        resp = await client.get("/api/v1/public/map-items", params={"date_from": "1950-01-01"})
        assert resp.json() == []


class TestPublicBrowse:
    async def test_collections_require_public_ancestors(self, client: AsyncClient, archive) -> None:
        resp = await client.get("/api/v1/public/collections")
        assert resp.status_code == 200, resp.text
        assert [c["id"] for c in resp.json()] == [archive["fonds"].id]
        resp = await client.get(f"/api/v1/public/collections/{archive['series'].id}")
        assert resp.status_code == 404
        resp = await client.get(f"/api/v1/public/collections/{archive['fonds'].id}")
        assert resp.status_code == 200
        assert [d["id"] for d in resp.json()["documents"]] == [archive["public"].id]

    async def test_authority_event_location_pages(
        self, client: AsyncClient, archive, db_session: AsyncSession, vocab_term
    ) -> None:
        resp = await client.get(f"/api/v1/public/authority/{archive['creator'].id}")
        assert resp.status_code == 200, resp.text
        assert [d["id"] for d in resp.json()["documents"]] == [archive["public"].id]

        etype = await vocab_term("event_type", "strike")
        public_ev = Event(title="Strike", event_type_id=etype.id, is_public=True)
        private_ev = Event(title="Meeting", event_type_id=etype.id)
        db_session.add_all([public_ev, private_ev])
        await db_session.flush()
        db_session.add_all(
            [
                EventDocumentLink(event_id=public_ev.id, document_id=archive["public"].id),
                EventDocumentLink(event_id=public_ev.id, document_id=archive["private"].id),
            ]
        )
        await db_session.flush()
        resp = await client.get("/api/v1/public/events")
        assert [e["id"] for e in resp.json()] == [public_ev.id]
        resp = await client.get(f"/api/v1/public/events/{public_ev.id}")
        assert [d["id"] for d in resp.json()["documents"]] == [archive["public"].id]
        assert (await client.get(f"/api/v1/public/events/{private_ev.id}")).status_code == 404
        assert (await client.get("/api/v1/public/locations")).json() == []

    async def test_static_pages(self, client: AsyncClient, db_session: AsyncSession) -> None:
        db_session.add_all(
            [
                PublicPage(title="About", slug="about", body_html="<p>Hi</p>", is_published=True),
                PublicPage(title="Draft", slug="draft", body_html="<p>-</p>"),
            ]
        )
        await db_session.flush()
        resp = await client.get("/api/v1/public/pages")
        assert [p["slug"] for p in resp.json()] == ["about"]
        assert (await client.get("/api/v1/public/pages/about")).status_code == 200
        assert (await client.get("/api/v1/public/pages/draft")).status_code == 404


class TestPublicExhibitions:
    async def test_published_exhibition_resolves_only_public_documents(
        self, client: AsyncClient, archive, db_session: AsyncSession
    ) -> None:
        ex = Exhibition(title="Mill", slug="mill", is_published=True)
        draft = Exhibition(title="Draft", slug="draft-ex")
        db_session.add_all([ex, draft])
        await db_session.flush()
        page = ExhibitionPage(exhibition_id=ex.id, title="Intro", slug="intro")
        hidden_page = ExhibitionPage(exhibition_id=ex.id, title="H", slug="h", is_public=False)
        db_session.add_all([page, hidden_page])
        await db_session.flush()
        db_session.add(
            ExhibitionPageBlock(
                page_id=page.id,
                block_type="gallery",
                content={
                    "items": [
                        {"document_id": archive["public"].id},
                        {"document_id": archive["private"].id},
                    ]
                },
            )
        )
        await db_session.flush()

        resp = await client.get("/api/v1/public/exhibitions")
        assert [e["slug"] for e in resp.json()] == ["mill"]
        assert (await client.get("/api/v1/public/exhibitions/draft-ex")).status_code == 404
        resp = await client.get("/api/v1/public/exhibitions/mill")
        assert resp.status_code == 200, resp.text
        assert [p["slug"] for p in resp.json()["pages"]] == ["intro"]
        resp = await client.get("/api/v1/public/exhibitions/mill/pages/intro")
        assert resp.status_code == 200, resp.text
        block = resp.json()["blocks"][0]
        assert [d["id"] for d in block["documents"]] == [archive["public"].id]
        assert (await client.get("/api/v1/public/exhibitions/mill/pages/h")).status_code == 404


class TestPermanentUrls:
    async def test_states(self, client: AsyncClient, archive) -> None:
        resp = await client.get("/d/2026-1000")
        assert resp.status_code == 200
        assert "Public letter" in resp.text

        resp = await client.get("/d/2026-1001")
        assert resp.status_code == 410
        assert "Private memo" not in resp.text
        assert "no longer publicly available" in resp.text

        resp = await client.get("/d/2026-1003")
        assert resp.status_code == 503
        assert "Secret title" not in resp.text
        assert "2026-1003" in resp.text and "2030-01-01" in resp.text

        resp = await client.get("/d/2026-1004")
        assert resp.status_code == 410
        assert "Mill Records" in resp.text and "Gone" not in resp.text

        assert (await client.get("/d/9999-0000")).status_code == 404

    async def test_ark_redirect(
        self, client: AsyncClient, archive, db_session: AsyncSession
    ) -> None:
        assert (await client.get("/ark/12345/2026-1004")).status_code == 404
        db_session.add(SystemSetting(key="institution.naan", value={"value": "12345"}))
        await db_session.flush()
        resp = await client.get("/ark/12345/2026-1004")
        assert resp.status_code == 301
        assert resp.headers["location"].endswith("/d/2026-1004")
        assert (await client.get("/ark/99999/2026-1004")).status_code == 404
