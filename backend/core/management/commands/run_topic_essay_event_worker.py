import time

import psycopg
from django.conf import settings
from django.core.management.base import BaseCommand

from core.topic_essay_sync import EVENT_CHANNEL, process_queue_item, recover_pending_jobs


def _connect():
    database = settings.DATABASES['default']
    args = {
        'dbname': database['NAME'],
        'user': database['USER'],
        'password': database.get('PASSWORD') or '',
        'autocommit': True,
        'connect_timeout': 5,
    }
    if database.get('HOST'):
        args['host'] = database['HOST']
    if database.get('PORT'):
        args['port'] = database['PORT']
    return psycopg.connect(**args)


class Command(BaseCommand):
    help = 'Wait for PostgreSQL notifications and process durable Nextcloud essay events.'

    def handle(self, *args, **options):
        self.stdout.write('topic_essay_event_worker=starting')
        while True:
            try:
                with _connect() as conn:
                    conn.execute(f'LISTEN {EVENT_CHANNEL}')
                    pending = recover_pending_jobs()
                    self.stdout.write(f'topic_essay_event_worker=recovered:{pending}')
                    for notification in conn.notifies():
                        try:
                            process_queue_item(int(notification.payload))
                        except (TypeError, ValueError):
                            self.stderr.write('Ignored invalid essay queue notification payload.')
                        except Exception:
                            self.stderr.write('Essay event worker item failed; reconnecting to recover durable jobs.')
                            break
            except (psycopg.OperationalError, psycopg.InterfaceError):
                self.stderr.write('Essay event listener connection lost; reconnecting.')
                time.sleep(2)
            except KeyboardInterrupt:
                self.stdout.write('topic_essay_event_worker=stopped')
                return
