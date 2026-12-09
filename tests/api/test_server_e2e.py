"""End-to-end tests over HTTP.

By default each test talks to a server started in-process. In CD, the pipeline
deploys a candidate build as a separate process and sets RVL_TARGET_URL, so the
same tests run against the deployed artifact instead.
"""

import json
import os
import urllib.error
import urllib.request
import uuid

import pytest

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def service_url():
    target = os.environ.get("RVL_TARGET_URL")
    if target:
        yield target.rstrip("/")
        return
    from minisnow.api import serve_in_thread
    server, url = serve_in_thread()
    yield url
    server.shutdown()
    server.server_close()


def post(url, sql):
    req = urllib.request.Request(
        url + "/query", data=json.dumps({"sql": sql}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def fresh_table(url):
    name = "t_" + uuid.uuid4().hex[:8]
    status, _ = post(url, f"CREATE TABLE {name} (id INT, region TEXT, amount FLOAT)")
    assert status == 200
    status, _ = post(url, f"INSERT INTO {name} VALUES (1, 'us', 10.0), (2, 'eu', 20.0), "
                          f"(3, NULL, 5.0), (4, 'eu', NULL), (5, 'us', 1.0)")
    assert status == 200
    return name


def test_health(service_url):
    with urllib.request.urlopen(service_url + "/health", timeout=10) as resp:
        body = json.loads(resp.read())
    assert body["status"] == "ok"
    assert body["version"]


def test_query_round_trip(service_url):
    table = fresh_table(service_url)
    status, body = post(service_url, f"SELECT region, COUNT(*) AS n FROM {table} "
                                     f"WHERE region IS NOT NULL GROUP BY region ORDER BY region")
    assert status == 200
    assert body["columns"] == ["region", "n"]
    assert body["rows"] == [["eu", 2], ["us", 2]]


def test_stats_are_reported(service_url):
    table = fresh_table(service_url)
    _, body = post(service_url, f"SELECT id FROM {table} WHERE id > 4")
    assert body["stats"]["partitions_total"] >= 1


def test_bad_sql_is_a_400(service_url):
    status, body = post(service_url, "SELEC nonsense")
    assert status == 400
    assert body["type"] == "ParseError"


def test_unknown_table_is_a_400(service_url):
    status, body = post(service_url, "SELECT * FROM does_not_exist")
    assert status == 400
    assert body["type"] == "CatalogError"


def test_malformed_body_is_a_400(service_url):
    req = urllib.request.Request(service_url + "/query", data=b"not json", method="POST")
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(req, timeout=10)
    assert err.value.code == 400


def test_unknown_path_is_a_404(service_url):
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(service_url + "/nope", timeout=10)
    assert err.value.code == 404
