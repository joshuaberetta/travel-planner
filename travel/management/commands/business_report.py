"""Keep this week's business figures and email them to the site's owner.

    python manage.py business_report            # keep and email
    python manage.py business_report --json     # print, for an agent to read
    python manage.py business_report --no-email # keep only

Run weekly from cron (Monday morning). The figures are counts only.
"""

import json

from django.core.management.base import BaseCommand

from travel import business, insights, notify


class Command(BaseCommand):
    help = "Store the week's business figures and email them to the owner."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Print the figures as JSON.")
        parser.add_argument("--no-email", action="store_true", help="Store without emailing.")

    def handle(self, *args, **opts):
        row = business.keep()
        insights.keep()
        if opts["json"]:
            self.stdout.write(json.dumps({"now": row.figures, "weeks": business.history()}))
            return
        report = business.text(row.figures)
        if not opts["no_email"]:
            notify.signup_alert("The week in figures", report.splitlines())
        self.stdout.write(report)
