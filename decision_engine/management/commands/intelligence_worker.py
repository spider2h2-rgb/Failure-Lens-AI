from time import sleep

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from actions.services import verify_one
from ai_agent.worker import investigate_one
from decision_engine.inference import evaluate_one
from ml_engine.training import train_one


class Command(BaseCommand):
    help = "Run one Phase 3 worker lane. Use separate processes for inference, training and investigation."

    def add_arguments(self, parser):
        parser.add_argument("lane", choices=["inference", "training", "investigation"])
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        try:
            while True:
                close_old_connections()
                lane = options["lane"]
                if lane == "inference":
                    progressed = evaluate_one()
                elif lane == "training":
                    progressed = train_one()
                else:
                    checked = verify_one()
                    progressed = investigate_one() or checked
                if options["once"]:
                    self.stdout.write("Worker pass complete." if progressed else "No eligible work in this pass.")
                    return
                if not progressed:
                    sleep(2)
        except KeyboardInterrupt:
            self.stdout.write("Intelligence worker stopped.")
