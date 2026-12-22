"""Assembly of the `s3-coach` command tree."""

import typer

from splatoon3_ai_coach.cli.align import align_app
from splatoon3_ai_coach.cli.analyze import analyze
from splatoon3_ai_coach.cli.calibrate import calibrate_timer_command
from splatoon3_ai_coach.cli.capture import capture_app
from splatoon3_ai_coach.cli.catalog import catalog
from splatoon3_ai_coach.cli.coach_inputs import coach_inputs
from splatoon3_ai_coach.cli.coach_match import coach_match
from splatoon3_ai_coach.cli.coach_prototype import coach_prototype
from splatoon3_ai_coach.cli.coach_reannotate_flags import coach_reannotate_flags
from splatoon3_ai_coach.cli.extract import extract
from splatoon3_ai_coach.cli.inspect import inspect
from splatoon3_ai_coach.cli.public_monitor import public_monitor
from splatoon3_ai_coach.cli.public_site import public_admin_app, public_site
from splatoon3_ai_coach.cli.public_site_reports import public_site_reports_app
from splatoon3_ai_coach.cli.refuse import refuse
from splatoon3_ai_coach.cli.review import review_app
from splatoon3_ai_coach.cli.vision_view import vision_view
from splatoon3_ai_coach.cli.vmv_site import vmv_site
from splatoon3_ai_coach.logging_config import configure_logging

app = typer.Typer(no_args_is_help=True, help="Splatoon 3 gameplay analysis.")


@app.callback()
def main(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logging."),
) -> None:
    """Configure shared runtime options."""
    configure_logging(verbose)


app.command("inspect")(inspect)
app.command("extract")(extract)
app.command("analyze")(analyze)
app.command("refuse")(refuse)
app.command("catalog")(catalog)
app.command("calibrate-timer")(calibrate_timer_command)
app.command(
    "vision-view",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)(vision_view)
app.command("vmv-site")(vmv_site)
app.command("public-site")(public_site)
app.command("public-monitor")(public_monitor)
app.add_typer(public_admin_app, name="public-admin")
app.add_typer(public_site_reports_app, name="public-site-reports")
app.command("coach-inputs")(coach_inputs)
app.command("coach-match")(coach_match)
app.command("coach-prototype")(coach_prototype)
app.command("coach-reannotate-flags")(coach_reannotate_flags)
app.add_typer(review_app, name="review")
app.add_typer(align_app, name="align")
app.add_typer(capture_app, name="capture")
