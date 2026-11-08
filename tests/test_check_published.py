"""发布后冒烟检查的离线测试。

check_published 走的是网络，这里把 http_get 换成本地内存数据，
只验证「manifest + 各国文件都能被校验、各国分支都走到了」。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from scripts import build, check_published, fetch_cn, fetch_jp
from scripts.common import ValidationError, write_json_atomic

FIXTURE = Path(__file__).parent / "fixtures" / "jp_sample.csv"


def jp_document(year: int, official_days: dict[date, str]) -> dict:
    return {
        "schemaVersion": 1,
        "country": "JP",
        "year": year,
        "source": "内閣府",
        "sourceUrl": "https://example.com/gaiyou.html",
        "days": fetch_jp.build_year_days(year, official_days),
    }


def sg_document(year: int = 2026) -> dict:
    return {
        "schemaVersion": 1,
        "country": "SG",
        "year": year,
        "status": "published",
        "source": "Ministry of Manpower, Singapore",
        "sourceUrl": "https://example.com/public-holidays",
        "days": [
            {"date": f"{year}-01-01", "name": "New Year's Day", "type": "holiday"},
            {"date": f"{year}-02-17", "name": "Chinese New Year", "type": "holiday"},
            {"date": f"{year}-02-18", "name": "Chinese New Year", "type": "holiday"},
            {"date": f"{year}-04-03", "name": "Good Friday", "type": "holiday"},
            {"date": f"{year}-05-01", "name": "Labour Day", "type": "holiday"},
            {"date": f"{year}-06-01", "name": "Vesak Day", "type": "holiday"},
            {"date": f"{year}-08-09", "name": "National Day", "type": "holiday"},
            {"date": f"{year}-12-25", "name": "Christmas Day", "type": "holiday"},
        ],
    }


@pytest.fixture()
def published_dir(tmp_path: Path, official_days: dict) -> Path:
    """搭一个和 docs/v1 结构一致的目录：JP + CN(pending) + SG。"""
    write_json_atomic(tmp_path / "jp" / "2026.json", jp_document(2026, official_days))
    write_json_atomic(tmp_path / "cn" / "2027.json", fetch_cn.build_pending(2027))
    write_json_atomic(tmp_path / "sg" / "2026.json", sg_document())
    manifest = build.build_manifest(tmp_path, None)
    write_json_atomic(tmp_path / "manifest.json", manifest)
    return tmp_path


@pytest.fixture()
def official_days() -> dict:
    return fetch_jp.parse_csv(FIXTURE.read_text(encoding="utf-8"))


def test_check_passes_for_all_countries(
    published_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.common as common

    def fake_get(url: str, **kwargs) -> bytes:
        relative = url.removeprefix("https://example.test/v1/")
        return (published_dir / relative).read_bytes()

    monkeypatch.setattr(common, "http_get", fake_get)
    monkeypatch.setattr(check_published, "http_get", fake_get)

    check_published.check("https://example.test/v1")


def test_check_rejects_unexpected_file(
    published_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_get(url: str, **kwargs) -> bytes:
        # xx 文件返回和 sg 相同的字节，让 sha256 检查通过，
        # 从而走到「未知国家路径」的分支。
        if url.endswith("xx/2026.json"):
            return (published_dir / "sg/2026.json").read_bytes()
        relative = url.removeprefix("https://example.test/v1/")
        return (published_dir / relative).read_bytes()

    # manifest 里塞一个未知国家的文件，模拟发布目录混入了不认识的东西。
    manifest = json.loads((published_dir / "manifest.json").read_text())
    entry = manifest["files"]["sg/2026.json"]
    manifest["files"]["xx/2026.json"] = entry
    (published_dir / "manifest.json").write_text(json.dumps(manifest))

    monkeypatch.setattr(check_published, "http_get", fake_get)
    with pytest.raises(ValidationError, match="unexpected remote file"):
        check_published.check("https://example.test/v1")
