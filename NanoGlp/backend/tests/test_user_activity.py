"""Real auth/activity routers against a private temporary SQLite database."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

import app.models
from app.api.v1.endpoints import auth, access_logs
from app.database import Base, get_db
from app.models.user import User
from app.models.user_access_log import UserAccessLog
from app.models.user_activity import UserActivityOpen, UserActivitySession
from app.utils.security import create_access_token, get_password_hash

NOW = datetime(2026, 11, 9, 6, 0, 0)


class UserActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nanoglp_activity_")
        self.addCleanup(self.tmp.cleanup)
        self.engine = create_engine(
            "sqlite:///" + str(Path(self.tmp.name) / "activity.db"),
            connect_args={"check_same_thread": False},
        )
        self.addCleanup(self.engine.dispose)

        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, autoflush=False)
        with self.sessions() as db:
            self.ids = {}
            for name, role in (("activity_admin", "SYSADMIN"), ("activity_user", "TECHNICIAN"), ("activity_other", "TECHNICIAN")):
                user = User(
                    username=name, full_name=name, role=role, is_active=True,
                    hashed_password=get_password_hash("Activity-test-password"),
                )
                db.add(user)
                db.flush()
                self.ids[name] = user.id
            db.commit()
        self.app = FastAPI()
        self.app.include_router(auth.router, prefix="/api/v1")
        self.app.include_router(access_logs.router, prefix="/api/v1")

        def test_db():
            with self.sessions() as db:
                yield db
        self.app.dependency_overrides[get_db] = test_db
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.clock = patch("app.services.user_activity.activity_now", return_value=NOW)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.session_id = str(uuid4())
        self.opening_id = str(uuid4())

    def headers(self, name="activity_user"):
        return {"Authorization": "Bearer " + create_access_token({"sub": str(self.ids[name])})}

    def opening(self, session_id=None, opening_id=None, name="activity_user"):
        return self.client.post(
            "/api/v1/auth/activity/open", headers=self.headers(name),
            json={"session_id": session_id or self.session_id, "opening_id": opening_id or self.opening_id},
        )

    def heartbeat(self, session_id=None, name="activity_user"):
        return self.client.post(
            "/api/v1/auth/activity/heartbeat", headers=self.headers(name),
            json={"session_id": session_id or self.session_id},
        )

    def presence(self, **params):
        response = self.client.get(
            "/api/v1/access-logs/presence", params=params,
            headers=self.headers("activity_admin"),
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def counts(self):
        with self.sessions() as db:
            return {
                "events": db.query(UserAccessLog).count(),
                "opens": db.query(UserActivityOpen).count(),
                "sessions": db.query(UserActivitySession).count(),
                "logouts": db.query(UserAccessLog).filter_by(event_type="LOGOUT").count(),
                "logins": db.query(UserAccessLog).filter_by(event_type="LOGIN").count(),
            }

    def test_restored_login_open_retry_refresh_and_heartbeat_are_distinct(self):
        response = self.opening()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["last_seen_at"], "2026-11-09T06:00:00+00:00")
        self.assertEqual(self.opening().status_code, 200)
        for minutes in range(1, 5):
            self.now.return_value = NOW + timedelta(minutes=minutes)
            self.assertEqual(self.heartbeat().status_code, 200)
        self.assertEqual(self.counts(), {"events": 1, "opens": 1, "sessions": 1, "logouts": 0, "logins": 0})
        # Another document load uses a new opening ID but the same browser session.
        self.assertEqual(self.opening(opening_id=str(uuid4())).status_code, 200)
        self.assertEqual(self.counts()["events"], 2)
        with self.sessions() as db:
            self.assertEqual([r.event_type for r in db.query(UserAccessLog)], ["APP_OPEN", "APP_OPEN"])
            self.assertEqual(db.get(UserActivitySession, self.session_id).last_seen_at, NOW + timedelta(minutes=4))

    def test_no_signal_uses_last_seen_and_never_invents_a_logout(self):
        self.assertEqual(self.opening().status_code, 200)
        self.now.return_value = NOW + timedelta(seconds=179)
        self.assertEqual(self.presence()["items"][0]["connection_status"], "RECENT")
        self.now.return_value = NOW + timedelta(seconds=180)
        before = self.counts()
        row = self.presence()["items"][0]
        self.assertEqual(row["connection_status"], "NO_SIGNAL")
        self.assertEqual(row["last_seen_at"], "2026-11-09T06:00:00+00:00")
        self.assertIsNone(row["last_logout_at"])
        self.assertEqual(self.counts(), before)
        with self.sessions() as db:
            self.assertIsNone(db.get(UserActivitySession, self.session_id).logged_out_at)
        # A delayed/backgrounded tab can resume without being forced to log in.
        self.assertEqual(self.heartbeat().status_code, 200)
        self.assertEqual(self.presence()["items"][0]["connection_status"], "RECENT")

    def test_multiple_tabs_and_devices_aggregate_and_logout_only_this_browser(self):
        other_device = str(uuid4())
        self.assertEqual(self.opening().status_code, 200)
        self.assertEqual(self.opening(opening_id=str(uuid4())).status_code, 200)
        self.assertEqual(self.opening(session_id=other_device, opening_id=str(uuid4())).status_code, 200)
        self.now.return_value = NOW + timedelta(seconds=150)
        self.assertEqual(self.heartbeat().status_code, 200)
        self.now.return_value = NOW + timedelta(seconds=200)
        self.assertEqual(self.presence()["total"], 1)
        self.assertEqual(self.presence()["items"][0]["connection_status"], "RECENT")
        response = self.client.post(
            "/api/v1/auth/logout", headers=self.headers(), json={"session_id": self.session_id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.heartbeat().status_code, 409)
        self.assertEqual(self.opening(opening_id=str(uuid4())).status_code, 409)
        self.assertEqual(self.heartbeat(session_id=other_device).status_code, 200)
        self.assertEqual(self.presence()["items"][0]["connection_status"], "RECENT")
        self.assertEqual(self.client.post(
            "/api/v1/auth/logout", headers=self.headers(), json={"session_id": other_device},
        ).status_code, 200)
        self.assertEqual(self.presence()["items"][0]["connection_status"], "LOGGED_OUT")

    def test_logout_before_open_blocks_delayed_requests_without_fake_seen_time(self):
        response = self.client.post(
            "/api/v1/auth/logout", headers=self.headers(), json={"session_id": self.session_id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.opening().status_code, 409)
        self.assertEqual(self.heartbeat().status_code, 409)
        row = self.presence()["items"][0]
        self.assertIsNone(row["last_seen_at"])
        self.assertIsNone(row["last_opened_at"])
        self.assertEqual(row["connection_status"], "LOGGED_OUT")
        self.assertEqual(self.counts()["events"], 1)
        # Old callers with no body or {} remain compatible.
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers=self.headers(), json={}).status_code, 200)

    def test_identity_validation_and_admin_only_presence(self):
        self.assertEqual(self.client.post(
            "/api/v1/auth/activity/open",
            json={"session_id": self.session_id, "opening_id": self.opening_id},
        ).status_code, 401)
        self.assertEqual(self.opening().status_code, 200)
        self.assertEqual(self.opening(name="activity_other").status_code, 403)
        self.assertEqual(self.heartbeat(name="activity_other").status_code, 403)
        self.assertEqual(self.client.post(
            "/api/v1/auth/logout", headers=self.headers("activity_other"),
            json={"session_id": self.session_id},
        ).status_code, 403)
        for payload in (
            {"session_id": "bad", "opening_id": self.opening_id},
            {"session_id": str(uuid4()), "opening_id": str(uuid4()), "user_id": 1},
            {"session_id": str(uuid4()), "opening_id": str(uuid4()), "last_seen_at": "2000-01-01"},
        ):
            self.assertEqual(self.client.post(
                "/api/v1/auth/activity/open", headers=self.headers(), json=payload,
            ).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/access-logs/presence").status_code, 401)
        self.assertEqual(self.client.get(
            "/api/v1/access-logs/presence", headers=self.headers(),
        ).status_code, 403)
        self.assertEqual(self.counts()["events"], 1)

    def test_opening_id_cannot_be_reused_for_another_session_and_failure_rolls_back(self):
        self.assertEqual(self.opening().status_code, 200)
        self.assertEqual(self.opening(session_id=str(uuid4())).status_code, 409)
        self.assertEqual(self.counts()["sessions"], 1)
        with patch("app.services.user_activity.record_access", side_effect=RuntimeError("forced")):
            client = TestClient(self.app, raise_server_exceptions=False)
            try:
                self.assertEqual(client.post(
                    "/api/v1/auth/activity/open", headers=self.headers(),
                    json={"session_id": str(uuid4()), "opening_id": str(uuid4())},
                ).status_code, 500)
            finally:
                client.close()
        self.assertEqual(self.counts(), {"events": 1, "opens": 1, "sessions": 1, "logouts": 0, "logins": 0})

    def test_open_events_filter_and_current_presence_filters(self):
        self.assertEqual(self.opening().status_code, 200)
        self.assertEqual(self.opening(session_id=str(uuid4()), opening_id=str(uuid4()), name="activity_other").status_code, 200)
        response = self.client.get(
            "/api/v1/access-logs", headers=self.headers("activity_admin"),
            params={"event_type": "APP_OPEN", "date_from": "2026-11-09", "date_to": "2026-11-09"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 2)
        self.assertEqual(self.presence(user="activity_other")["total"], 1)
        self.assertEqual(self.presence(page_size=1)["total"], 2)
        self.assertEqual(len(self.presence(page_size=1)["items"]), 1)

    def test_logout_committed_by_another_session_wins_before_touch(self):
        from app.services import user_activity
        original = user_activity._owned_session
        for endpoint in ("heartbeat", "open"):
            self.now.return_value = NOW
            session_id, opening_id = str(uuid4()), str(uuid4())
            self.assertEqual(self.opening(session_id, opening_id).status_code, 200)

            def close_after_read(db, current_id, user):
                row = original(db, current_id, user)
                if current_id == session_id:
                    with self.sessions() as other:
                        other.query(UserActivitySession).filter_by(id=current_id).update(
                            {"logged_out_at": NOW + timedelta(seconds=1)}
                        )
                        other.commit()
                return row

            self.now.return_value = NOW + timedelta(seconds=2)
            before = self.counts()
            with patch("app.services.user_activity._owned_session", side_effect=close_after_read):
                if endpoint == "heartbeat":
                    response = self.heartbeat(session_id)
                else:
                    response = self.opening(session_id, str(uuid4()))
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(self.counts(), before)
            with self.sessions() as db:
                self.assertEqual(
                    db.get(UserActivitySession, session_id).logged_out_at,
                    NOW + timedelta(seconds=1),
                )

    def test_new_tables_do_not_change_existing_logs_and_restart_preserves_tracking(self):
        with self.sessions() as db:
            db.add(UserAccessLog(
                user_id=self.ids["activity_user"], username="original-snapshot",
                event_type="LOGIN", created_at=NOW - timedelta(days=1),
            ))
            db.commit()
        # Simulate a pre-upgrade DB: old users/logs exist, new tracking tables do not.
        UserActivityOpen.__table__.drop(self.engine)
        UserActivitySession.__table__.drop(self.engine)
        Base.metadata.create_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.assertIn("user_activity_sessions", inspect(self.engine).get_table_names())
        self.assertEqual(self.opening().status_code, 200)
        with self.sessions() as db:
            old = db.query(UserAccessLog).filter_by(event_type="LOGIN").one()
            self.assertEqual(old.username, "original-snapshot")
            self.assertEqual(old.created_at, NOW - timedelta(days=1))
        self.assertEqual(self.opening().status_code, 200)
        self.assertEqual(self.counts()["opens"], 1)
        # User deletion retains the historical APP_OPEN snapshot.
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE id=:id"), {"id": self.ids["activity_user"]})
        with self.sessions() as db:
            row = db.query(UserAccessLog).filter_by(event_type="APP_OPEN").one()
            self.assertIsNone(row.user_id)
            self.assertEqual(row.username, "activity_user")


if __name__ == "__main__":
    unittest.main()
