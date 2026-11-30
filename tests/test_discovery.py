import json
import pathlib

def test_agent_json_structure():
    """Ensure the discovery manifest contains required top‑level fields."""
    path = pathlib.Path(__file__).parent.parent / ".well-known" / "agent.json"
    assert path.is_file(), ".well-known/agent.json should exist"
    data = json.loads(path.read_text())
    for key in ("name", "description", "endpoints", "pricing"):
        assert key in data, f"Missing required key '{key}' in agent.json"

def test_llms_txt_nonempty():
    """The llms.txt file must be present and contain at least one entry."""
    path = pathlib.Path(__file__).parent.parent / "llms.txt"
    assert path.is_file(), "llms.txt should exist"
    content = path.read_text().strip()
    assert content, "llms.txt should not be empty"