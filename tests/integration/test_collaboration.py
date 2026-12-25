from benchmarks.collaboration_benchmark import fixture_report


def test_collaboration_import_is_project_scoped_and_scored_on_server(client, unique):
    first, other = [client.post("/api/v1/projects", json={"name": unique("collaboration")})
                    .json()["id"] for _ in range(2)]
    path = "/api/v1/collaboration-rounds"
    ctx = {"project_id": first}
    data = fixture_report().model_dump()
    created = client.post(path, params=ctx, json=data)
    assert created.status_code == 201, created.text
    summary = created.json()
    assert summary["baseline"]["correct"] == summary["collaboration"]["correct"] == 36
    assert summary["fallbacks"] == 9 and summary["integrity"] and not summary["promotion"]
    assert client.post(path, params=ctx, json=data).json()["id"] == summary["id"]
    url = path + "/" + summary["id"]
    rows = client.get(url, params=ctx).json()["rows"]
    assert len(rows) == 36 and sum(row["collaboration"]["fallback"] for row in rows) == 9
    assert client.get(url, params={"project_id": other}).status_code == 404
    data["pairs"][0]["evidence_sha256"] = "0" * 64
    assert client.post(path, params=ctx, json=data).status_code == 400


def test_hallucinated_evidence_falls_back_and_fails_integrity():
    from app.collaboration import Round, compare

    data = fixture_report().model_dump()
    data["pairs"][0]["review"]["answer"]["evidence_ids"] = ["invented"]
    report = compare(Round.model_validate(data))
    assert not report["integrity"]
    assert report["fallbacks"] == 10
    assert not report["promotion"]
