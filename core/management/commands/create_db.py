from urllib.parse import unquote, urlsplit

import psycopg
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from psycopg import sql


class Command(BaseCommand):
    help = "Create the application database (DB_NAME) on the configured server if it is missing."

    def handle(self, *args, **options):
        db = settings.DATABASES["default"]
        target = db["NAME"]

        # CREATE DATABASE cannot run inside the target database, so connect to
        # the maintenance database named in DATABASE_URL (normally "postgres").
        maintenance_db = unquote(urlsplit(settings.DATABASE_URL).path.lstrip("/")) or "postgres"

        if target == maintenance_db:
            self.stdout.write(f'Database "{target}" is the connection database; nothing to create.')
            return

        try:
            with psycopg.connect(
                host=db["HOST"],
                port=db["PORT"],
                user=db["USER"],
                password=db["PASSWORD"],
                dbname=maintenance_db,
                sslmode=db["OPTIONS"].get("sslmode", "require"),
                connect_timeout=15,
                autocommit=True,
            ) as connection, connection.cursor() as cursor:
                cursor.execute("select 1 from pg_database where datname = %s", [target])
                if cursor.fetchone():
                    self.stdout.write(f'Database "{target}" already exists.')
                    return

                cursor.execute(sql.SQL("create database {}").format(sql.Identifier(target)))
                self.stdout.write(self.style.SUCCESS(f'Created database "{target}".'))
        except psycopg.errors.InsufficientPrivilege as exc:
            raise CommandError(
                f'Permission denied creating database "{target}". '
                "Create it in the Supabase dashboard and try again."
            ) from exc
        except psycopg.Error as exc:
            raise CommandError(f"Could not create database: {exc}") from exc
