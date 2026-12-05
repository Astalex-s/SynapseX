from logging import getLogger
from time import sleep

from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError

from synapsex.identity.database import database_url

from .reminders import ReminderService

POLL_INTERVAL = 5
MAX_RETRY_INTERVAL = 60


def main() -> None:
    url = database_url()
    if url is None:
        raise RuntimeError("Configure the reminder worker database credentials")
    engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
    service = ReminderService(engine)
    retry = POLL_INTERVAL
    logger = getLogger(__name__)
    while True:
        try:
            processed = service.deliver()
        except DBAPIError:
            logger.warning("Reminder delivery database unavailable; will retry")
            sleep(retry)
            retry = min(MAX_RETRY_INTERVAL, retry * 2)
            continue
        retry = POLL_INTERVAL
        if processed == 0:
            sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
