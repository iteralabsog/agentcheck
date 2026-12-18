from pathlib import Path

from shared.schemas.generate_ts import TS_PATH, render_typescript


def test_generated_typescript_matches_the_models():
    rendered = render_typescript()
    assert "export interface TargetConfig" in rendered
    assert "export interface VerificationResult" in rendered
    assert "campaign.cancelled" in rendered
    assert TS_PATH == Path(__file__).resolve().parents[2] / "frontend" / "src" / "types" / "contracts.ts"
    assert TS_PATH.read_text(encoding="utf-8") == rendered
