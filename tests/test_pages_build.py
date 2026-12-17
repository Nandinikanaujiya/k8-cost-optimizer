import json
import os

from scripts.build_pages import build_site


def test_static_pages_build_generates_site_and_snapshots(tmp_path):
    build_site(str(tmp_path))

    index_path = tmp_path / "index.html"
    assert index_path.is_file()
    html_text = index_path.read_text(encoding="utf-8")
    assert "window.__PAGES_MODE__ = true;" in html_text

    assert (tmp_path / ".nojekyll").is_file()

    sample_json = tmp_path / "data" / "GCP_24h_30.json"
    assert sample_json.is_file()
    parsed = json.loads(sample_json.read_text(encoding="utf-8"))
    assert parsed["metadata"]["provider"] == "GCP"
    assert len(parsed["recommendations"]) > 0

    for provider in ("GCP", "AWS", "Azure"):
        for ext in ("csv", "json", "html"):
            assert os.path.isfile(tmp_path / "reports" / f"k8s_cost_report_{provider}.{ext}")
