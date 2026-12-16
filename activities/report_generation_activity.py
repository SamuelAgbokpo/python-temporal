import os
import sys
from pathlib import Path

from temporalio import activity


@activity.defn(name="generate_reports_ppt")
def generate_reports_ppt_activity() -> str:
    """Generate the reports PPT using the local platform-temporal report modules."""
    # Default to this repository root (standalone mode).
    reports_root = Path(__file__).resolve().parents[1]

    # Allow override for local experiments.
    override_root = os.getenv("REPORTS_PROJECT_ROOT", "").strip()
    if override_root:
        reports_root = Path(override_root).resolve()

    if str(reports_root) not in sys.path:
        sys.path.insert(0, str(reports_root))

    from reporting.config import Settings
    from reporting.first_slide_report import create_first_slide_report

    output_name = os.getenv("REPORT_OUTPUT_FILE", "growth_general.pptx").strip() or "growth_general.pptx"
    output_file = reports_root / output_name
    env_file = reports_root / ".env"

    settings = Settings.from_env(
        env_path=env_file,
        output_file=output_file,
    )

    activity.logger.info("Starting report generation from: %s", reports_root)
    result = create_first_slide_report(settings)
    activity.logger.info("Report generated: %s", result)
    return str(result)
