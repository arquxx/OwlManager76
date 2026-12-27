"""Tests for Nexus Mods Collections fetching and default obsolete/adult visibility."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from owlmanager76 import net, nexus_api


def _fake_gql_response(payload: dict) -> net.Response:
    return net.Response(
        status=200,
        headers={},
        body=json.dumps({"data": payload}).encode("utf-8"),
        url=nexus_api.GRAPHQL_URL,
    )


class BrowseDefaultFilterTests(unittest.TestCase):
    def test_browse_mods_defaults_do_not_hide_adult_or_obsolete(self) -> None:
        captured: list[dict] = []

        def fake_request(url, method="GET", headers=None, body=None, **_kw):
            captured.append(json.loads(body.decode("utf-8")))
            return _fake_gql_response({"mods": {"totalCount": 0, "facetsData": {}, "nodes": []}})

        with patch.object(net, "request", side_effect=fake_request):
            nexus_api.browse_mods()

        self.assertEqual(len(captured), 1)
        flt = captured[0]["variables"]["filter"]
        self.assertNotIn("adultContent", flt)
        self.assertNotIn("updatedAt", flt)


class CollectionsApiTests(unittest.TestCase):
    def test_browse_collections_returns_adult_by_default_and_filters_when_asked(self) -> None:
        captured: list[dict] = []

        def fake_request(url, method="GET", headers=None, body=None, **_kw):
            captured.append(json.loads(body.decode("utf-8")))
            return _fake_gql_response(
                {
                    "collectionsV2": {
                        "totalCount": 1,
                        "nodes": [
                            {
                                "id": 22050,
                                "slug": "eojvbo",
                                "name": "PatrickJrs Collection",
                                "summary": "Test collection",
                                "adultContent": True,
                                "endorsements": 163,
                                "totalDownloads": 19763,
                                "tileImage": {"url": "https://media.nexusmods.com/a/4/tile.webp"},
                                "user": {"name": "PatrickJnr"},
                                "latestPublishedRevision": {
                                    "revisionNumber": 89,
                                    "modCount": 74,
                                    "fileSize": "5751866396",
                                    "updatedAt": "2026-12-04T09:25:21Z",
                                },
                                "category": {"name": "Miscellaneous"},
                            }
                        ],
                    }
                }
            )

        with patch.object(net, "request", side_effect=fake_request):
            res = nexus_api.browse_collections()
            nexus_api.browse_collections(hide_adult=True)

        self.assertNotIn("adultContent", captured[0]["variables"]["filter"])
        self.assertEqual(captured[1]["variables"]["filter"]["adultContent"], [{"value": False, "op": "EQUALS"}])
        self.assertEqual(res.total_count, 1)
        self.assertEqual(len(res.items), 1)
        col = res.items[0]
        self.assertEqual(col.slug, "eojvbo")
        self.assertEqual(col.mod_count, 74)
        self.assertEqual(col.revision_number, 89)
        self.assertTrue(col.adult_content)
        self.assertEqual(col.thumbnail_url, "https://media.nexusmods.com/a/4/tile.webp")

    def test_get_collection_mods_deduplicates_and_requests_adult_content(self) -> None:
        captured: list[dict] = []
        mod_node = {
            "modId": 148,
            "name": "Save Everything",
            "author": "Keretus",
            "version": "1.28",
            "downloads": 121215,
            "endorsements": 3769,
            "fileSize": 790,
            "createdAt": "2019-03-07T02:11:57Z",
            "updatedAt": "2024-06-02T21:19:16Z",
            "adultContent": True,
            "summary": "Prevents scrapping favorites",
            "thumbnailUrl": "https://staticdelivery.nexusmods.com/mods/2590/images/thumbnails/148/t.png",
            "modCategory": {"name": "User Interface"},
        }

        def fake_request(url, method="GET", headers=None, body=None, **_kw):
            captured.append(json.loads(body.decode("utf-8")))
            return _fake_gql_response(
                {
                    "collectionRevision": {
                        "revisionNumber": 4,
                        "modCount": 2,
                        "adultContent": True,
                        "modFiles": [
                            {"fileId": 1, "optional": False, "file": {"mod": mod_node}},
                            {"fileId": 2, "optional": True, "file": {"mod": mod_node}},
                        ],
                    }
                }
            )

        with patch.object(net, "request", side_effect=fake_request):
            mods = nexus_api.get_collection_mods("kdlxca", revision=4)

        self.assertTrue(captured[0]["variables"]["viewAdultContent"])
        self.assertEqual(captured[0]["variables"]["slug"], "kdlxca")
        self.assertEqual(len(mods), 1)
        self.assertEqual(mods[0].mod_id, 148)
        self.assertTrue(mods[0].adult_content)


if __name__ == "__main__":
    unittest.main()
